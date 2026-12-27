"""v78E-1 图像检索服务（只含逻辑，不含路由）。

- 条件对应 ObsCore：位置 / 视场 / 时间 / 波段 / 来源 / 产品 / 质量 / 权限 / FITS 头
- 位置检索两段式：SQL 先粗筛（球面距离 + 赤纬边界），Python 再用足迹四边形精筛
- 精筛在以查询点为切点的切平面上进行：大圆边在切平面上是直线，检索圆仍是圆
- 所有函数接收 db（行为字典的 psycopg 连接）
"""

from __future__ import annotations

import json
import math
import re
import threading
from collections import OrderedDict
from copy import deepcopy
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from astroagent.errors import ServiceError
from astroagent.image_db import SCHEMA, angular_sep_deg, tiles_for_cone

T = f"{SCHEMA}.images"
MAX_CANDIDATES = 20000
MAX_PAGE_SIZE = 200

MatchMode = Literal["center", "covers", "overlaps"]
SortKey = Literal[
    "distance",
    "created",
    "obs_date",
    "target_name",
    "s_ra",
    "s_dec",
    "s_fov",
    "t_exptime",
    "file_size",
]
CalibLevel = Annotated[int, Field(ge=0, le=3)]
_KEY_RE = re.compile(r"^[A-Z0-9_\-]{1,40}$")
_LIST_FIELDS = (
    "band",
    "filters",
    "collection",
    "facility",
    "instrument",
    "dataproduct_type",
    "data_rights",
)


class ImageSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # 文本
    q: str = Field("", max_length=120)
    target_name: str = Field("", max_length=120)
    obs_id: str = Field("", max_length=120)
    # 位置（角度单位：度）
    ra: float | None = Field(None, ge=0, le=360)
    dec: float | None = Field(None, ge=-90, le=90)
    radius: float = Field(0.1, ge=0, le=90)
    match: MatchMode = "overlaps"
    # 视场（度）与像素尺度（角秒/像素）
    fov_min: float | None = Field(None, ge=0)
    fov_max: float | None = Field(None, ge=0)
    scale_min: float | None = Field(None, ge=0)
    scale_max: float | None = Field(None, ge=0)
    # 时间
    obs_from: datetime | None = None
    obs_to: datetime | None = None
    mjd_min: float | None = None
    mjd_max: float | None = None
    exptime_min: float | None = Field(None, ge=0)
    exptime_max: float | None = Field(None, ge=0)
    # 波段（波长单位：纳米）
    band: list[str] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)
    wave_min: float | None = Field(None, ge=0)
    wave_max: float | None = Field(None, ge=0)
    # 来源
    collection: list[str] = Field(default_factory=list)
    facility: list[str] = Field(default_factory=list)
    instrument: list[str] = Field(default_factory=list)
    # 产品
    dataproduct_type: list[str] = Field(default_factory=list)
    calib_level: list[CalibLevel] = Field(default_factory=list)
    # 观测质量
    seeing_max: float | None = Field(None, ge=0)
    airmass_max: float | None = Field(None, ge=0)
    sky_background_max: float | None = Field(None, ge=0)
    # 权限
    data_rights: list[str] = Field(default_factory=list)
    downloadable_only: bool = False
    include_archived: bool = False
    # FITS 头与关联
    header_key: str = Field("", max_length=40)
    header_value: str = Field("", max_length=120)
    linked_catalog_id: UUID | None = None
    # 排序与分页
    sort: SortKey | None = None
    order: Literal["asc", "desc"] | None = None
    page: int = Field(1, ge=1, le=100000)
    page_size: int = Field(48, ge=1, le=MAX_PAGE_SIZE)

    @field_validator(*_LIST_FIELDS)
    @classmethod
    def _clean_list(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for s in v:
            s = str(s).strip()
            if s and len(s) <= 80 and s not in out:
                out.append(s)
        if len(out) > 30:
            raise ValueError("单个条件最多 30 个取值")
        return out

    @field_validator("obs_from", "obs_to")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        if v is None or v.tzinfo is not None:
            return v
        return v.replace(tzinfo=UTC)

    @field_validator("header_key")
    @classmethod
    def _key(cls, v: str) -> str:
        v = v.strip().upper()
        if v and not _KEY_RE.match(v):
            raise ValueError("FITS 关键字只能包含字母、数字、下划线和连字符")
        return v

    @model_validator(mode="after")
    def _check(self) -> ImageSearch:
        if (self.ra is None) != (self.dec is None):
            raise ValueError("ra 与 dec 必须同时提供")
        pairs = (
            ("fov_min", "fov_max"),
            ("scale_min", "scale_max"),
            ("mjd_min", "mjd_max"),
            ("exptime_min", "exptime_max"),
            ("wave_min", "wave_max"),
            ("obs_from", "obs_to"),
        )
        for lo, hi in pairs:
            a, b = getattr(self, lo), getattr(self, hi)
            if a is not None and b is not None and a > b:
                raise ValueError(f"{lo} 不能大于 {hi}")
        if self.header_value and not self.header_key:
            raise ValueError("指定 header_value 时必须同时指定 header_key")
        return self

    @property
    def has_position(self) -> bool:
        return self.ra is not None and self.dec is not None


# ---------------------------------------------------------------- 条件拼装

_PUBLIC_SQL = (
    "(data_rights = 'public' OR "
    "(data_rights = 'proprietary' AND release_date IS NOT NULL AND release_date <= now()))"
)
_DL_SQL = f"(downloadable AND {_PUBLIC_SQL})"

_SEP_SQL = (
    "degrees(2 * asin(least(1.0, sqrt("
    "power(sin(radians(s_dec - %s) / 2), 2) + "
    "cos(radians(s_dec)) * cos(radians(%s)) * power(sin(radians(s_ra - %s) / 2), 2)))))"
)

SORT_COLS = {
    "created": "created",
    "obs_date": "obs_date",
    "target_name": "target_name",
    "s_ra": "s_ra",
    "s_dec": "s_dec",
    "s_fov": "s_fov",
    "t_exptime": "t_exptime",
    "file_size": "file_size",
}
_DEFAULT_ORDER = {"distance": "asc", "target_name": "asc", "s_ra": "asc", "s_dec": "asc"}

LIST_COLS = (
    "id, filename, target_name, obs_collection, obs_id, facility_name, instrument_name, "
    "dataproduct_type, calib_level, s_ra, s_dec, s_fov, s_radius, s_pixel_scale, "
    "s_xel1, s_xel2, s_region, t_min, t_max, t_exptime, obs_date, em_band, em_filter, "
    "airmass, seeing, sky_background, data_rights, release_date, downloadable, file_size, "
    "store_mode, thumb_digest, linked_catalog_id, archived, created"
)


def _dl_expr(admin: bool) -> str:
    return "TRUE" if admin else _DL_SQL


def _like(text: str) -> str:
    esc = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{esc}%"


def _header_value(text: str) -> Any:
    t = text.strip()
    low = t.lower()
    if low in ("true", "false"):
        return low == "true"
    if re.fullmatch(r"[+-]?\d+", t):
        return int(t)
    if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?", t):
        f = float(t)
        if math.isfinite(f):
            return f
    return t


def require_image_library(db) -> None:
    if not db.execute("SELECT to_regclass(%s) AS installed", (T,)).fetchone()["installed"]:
        raise ServiceError(
            503, "image_library_not_installed", "天文图像库尚未初始化，请等待本机管理员安装。"
        )


def _where(
    q: ImageSearch, admin: bool, skip: frozenset[str] = frozenset(), *, model: bool = False
) -> tuple[str, list]:
    """返回 (SQL 条件, 参数)。skip 中的分组不加入，用于分面统计。"""
    parts: list[str] = []
    params: list[Any] = []

    def add(group: str, sql: str, *p: Any) -> None:
        if group in skip:
            return
        parts.append(sql)
        params.extend(p)

    if model:
        add("release", _PUBLIC_SQL)
    if model or not (admin and q.include_archived):
        add("visible", "NOT archived")
    if q.q:
        pat = _like(q.q)
        add(
            "text",
            "(target_name ILIKE %s OR obs_id ILIKE %s OR filename ILIKE %s OR "
            "facility_name ILIKE %s OR instrument_name ILIKE %s OR obs_collection ILIKE %s)",
            *([pat] * 6),
        )
    if q.target_name:
        add("target", "target_name ILIKE %s", _like(q.target_name))
    if q.obs_id:
        add("obsid", "obs_id ILIKE %s", _like(q.obs_id))
    # 视场与分辨率
    if q.fov_min is not None:
        add("fov", "s_fov >= %s", q.fov_min)
    if q.fov_max is not None:
        add("fov", "s_fov <= %s", q.fov_max)
    if q.scale_min is not None:
        add("scale", "s_pixel_scale >= %s", q.scale_min)
    if q.scale_max is not None:
        add("scale", "s_pixel_scale <= %s", q.scale_max)
    # 时间
    if q.obs_from is not None:
        add("time", "obs_date >= %s", q.obs_from)
    if q.obs_to is not None:
        add("time", "obs_date <= %s", q.obs_to)
    if q.mjd_min is not None:
        add("time", "t_max >= %s", q.mjd_min)
    if q.mjd_max is not None:
        add("time", "t_min <= %s", q.mjd_max)
    if q.exptime_min is not None:
        add("exptime", "t_exptime >= %s", q.exptime_min)
    if q.exptime_max is not None:
        add("exptime", "t_exptime <= %s", q.exptime_max)
    # 波段
    if q.band:
        add("band", "em_band = ANY(%s)", q.band)
    if q.filters:
        add("filter", "em_filter = ANY(%s)", q.filters)
    if q.wave_max is not None:
        add("wave", "em_min <= %s", q.wave_max * 1e-9)
    if q.wave_min is not None:
        add("wave", "em_max >= %s", q.wave_min * 1e-9)
    # 来源与产品
    if q.collection:
        add("collection", "obs_collection = ANY(%s)", q.collection)
    if q.facility:
        add("facility", "facility_name = ANY(%s)", q.facility)
    if q.instrument:
        add("instrument", "instrument_name = ANY(%s)", q.instrument)
    if q.dataproduct_type:
        add("product", "dataproduct_type = ANY(%s)", q.dataproduct_type)
    if q.calib_level:
        add("calib", "calib_level = ANY(%s)", q.calib_level)
    # 质量
    if q.seeing_max is not None:
        add("quality", "seeing <= %s", q.seeing_max)
    if q.airmass_max is not None:
        add("quality", "airmass <= %s", q.airmass_max)
    if q.sky_background_max is not None:
        add("quality", "sky_background <= %s", q.sky_background_max)
    # 权限
    if q.data_rights:
        add("rights", "data_rights = ANY(%s)", q.data_rights)
    if q.downloadable_only and not admin:
        add("download", _DL_SQL)
    # FITS 头与关联
    if q.header_key:
        if q.header_value:
            add("header", "fits_header @> %s", Jsonb({q.header_key: _header_value(q.header_value)}))
        else:
            add("header", "jsonb_exists(fits_header, %s)", q.header_key)
    if q.linked_catalog_id is not None:
        add("linked", "linked_catalog_id = %s", q.linked_catalog_id)
    return (" AND ".join(parts) or "TRUE"), params


# ---------------------------------------------------------------- 位置精筛


def _gnomonic(ra0: float, dec0: float, ra: float, dec: float) -> tuple[float, float] | None:
    """球面点投影到以 (ra0, dec0) 为切点的切平面。夹角不足 90° 才有定义。"""
    a0, d0, a, d = (math.radians(x) for x in (ra0, dec0, ra, dec))
    cos_c = math.sin(d0) * math.sin(d) + math.cos(d0) * math.cos(d) * math.cos(a - a0)
    if cos_c <= 1e-9:
        return None
    xi = math.cos(d) * math.sin(a - a0) / cos_c
    eta = (math.cos(d0) * math.sin(d) - math.sin(d0) * math.cos(d) * math.cos(a - a0)) / cos_c
    return xi, eta


def _origin_inside(poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > 0) != (y2 > 0):
            x_cross = x1 + (0 - y1) * (x2 - x1) / (y2 - y1)
            if x_cross > 0:
                inside = not inside
    return inside


def _seg_dist0(p: tuple[float, float], q: tuple[float, float]) -> float:
    x1, y1 = p
    x2, y2 = q
    dx, dy = x2 - x1, y2 - y1
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, -(x1 * dx + y1 * dy) / length))
    return math.hypot(x1 + t * dx, y1 + t * dy)


def footprint_hits(corners: list, ra: float, dec: float, radius: float, mode: str) -> bool:
    """足迹四边形与查询点（covers）或检索圆（overlaps）的几何关系。

    足迹数据异常或有角点距查询点 ≥90° 时无法投影，保守返回 True（由 SQL 粗筛兜底）。
    """
    pts: list[tuple[float, float]] = []
    for c in corners:
        try:
            p = _gnomonic(ra, dec, float(c[0]), float(c[1]))
        except (TypeError, ValueError, IndexError):
            return True
        if p is None:
            return True
        pts.append(p)
    if len(pts) < 3:
        return True
    if _origin_inside(pts):
        return True
    if mode == "covers":
        return False
    limit = math.tan(math.radians(min(radius, 89.9)))
    n = len(pts)
    return any(_seg_dist0(pts[i], pts[(i + 1) % n]) <= limit for i in range(n))


def _position_sql(q: ImageSearch) -> tuple[str, list]:
    ra, dec = float(q.ra), float(q.dec)
    r = 0.0 if q.match == "covers" else q.radius
    sep_params = [dec, dec, ra]
    if q.match == "center":
        return (
            f"s_ra IS NOT NULL AND sky_tile = ANY(%s) AND dec_max >= %s AND dec_min <= %s "
            f"AND {_SEP_SQL} <= %s",
            [tiles_for_cone(ra, dec, r), dec - r, dec + r, *sep_params, r],
        )
    return (
        f"s_ra IS NOT NULL AND dec_max >= %s AND dec_min <= %s AND {_SEP_SQL} <= %s + s_radius",
        [dec - r, dec + r, *sep_params, r],
    )


def _exact(q: ImageSearch, row: dict) -> tuple[bool, float]:
    ra, dec = float(q.ra), float(q.dec)
    r = 0.0 if q.match == "covers" else q.radius
    sep = angular_sep_deg(ra, dec, row["s_ra"], row["s_dec"])
    if q.match == "center":
        return sep <= r + 1e-9, sep
    corners = (row["s_region"] or {}).get("corners") or []
    if len(corners) < 3:
        return True, sep
    return footprint_hits(corners, ra, dec, r, q.match), sep


# ---------------------------------------------------------------- 检索


def _effective_sort(q: ImageSearch) -> tuple[str, str]:
    sort = q.sort or ("distance" if q.has_position else "created")
    if sort == "distance" and not q.has_position:
        sort = "created"
    return sort, (q.order or _DEFAULT_ORDER.get(sort, "desc"))


def _item(row: dict, sep: float | None = None) -> dict[str, Any]:
    d = dict(row)
    d["id"] = str(d["id"])
    d["has_thumb"] = bool(d.pop("thumb_digest", ""))
    lid = d.get("linked_catalog_id")
    d["linked_catalog_id"] = str(lid) if lid else None
    region = d.pop("s_region", None) or {}
    d["corners"] = region.get("corners") or []
    d["distance_deg"] = None if sep is None else round(sep, 6)
    return d


def _page(items: list, total: int, q: ImageSearch, truncated: bool) -> dict[str, Any]:
    return {
        "items": items,
        "total": total,
        "page": q.page,
        "page_size": q.page_size,
        "pages": max(1, math.ceil(total / q.page_size)),
        "truncated": truncated,
    }


_CACHE_LOCK = threading.Lock()
_FACET_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_POSITION_CACHE: OrderedDict[str, tuple[list[tuple[Any, float, Any]], bool]] = OrderedDict()
_MAX_FACET_CACHE = 96
_MAX_POSITION_CACHE = 64


def _data_version(db) -> str:
    row = db.execute(
        f"SELECT count(*) AS n, count(*) FILTER (WHERE NOT archived) AS a, "
        f"max(updated) AS u FROM {T}"
    ).fetchone()
    u = row["u"].isoformat() if hasattr(row["u"], "isoformat") else str(row["u"] or "")
    return f"{row['n']}:{row['a']}:{u}"


def _canonical_filter_key(q: ImageSearch, *, exclude: set[str]) -> str:
    payload = q.model_dump(mode="json", exclude=exclude)
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _cache_get(cache: OrderedDict, key: str):
    with _CACHE_LOCK:
        value = cache.get(key)
        if value is not None:
            cache.move_to_end(key)
        return value


def _cache_put(cache: OrderedDict, key: str, value: Any, max_size: int) -> None:
    with _CACHE_LOCK:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > max_size:
            cache.popitem(last=False)


def clear_image_caches() -> None:
    with _CACHE_LOCK:
        _FACET_CACHE.clear()
        _POSITION_CACHE.clear()


def search_images(
    db, q: ImageSearch, *, admin: bool = False, model: bool = False
) -> dict[str, Any]:
    where, params = _where(q, admin, model=model)
    dl = _dl_expr(admin)
    sort, order = _effective_sort(q)
    offset = (q.page - 1) * q.page_size

    if not q.has_position:
        total = db.execute(f"SELECT count(*) AS n FROM {T} WHERE {where}", params).fetchone()["n"]
        col = SORT_COLS.get(sort, "created")
        rows = db.execute(
            f"SELECT {LIST_COLS}, {dl} AS can_download FROM {T} WHERE {where} "
            f"ORDER BY {col} {order} NULLS LAST, id LIMIT %s OFFSET %s",
            [*params, q.page_size, offset],
        ).fetchall()
        return _page([_item(r) for r in rows], total, q, False)

    # Reuse exact position-search hit IDs & distances across pages/sorts for the same data version
    # (F13).
    version = _data_version(db)
    sort_col = SORT_COLS.get(sort)
    pos_key = (
        f"pos:{int(admin)}:{int(model)}:{version}:{sort_col or ''}:{order}:"
        + _canonical_filter_key(q, exclude={"page", "page_size", "sort", "order"})
    )
    cached = _cache_get(_POSITION_CACHE, pos_key)
    if cached is not None:
        compact_hits, truncated = cached
    else:
        psql, pparams = _position_sql(q)
        select = "id, s_ra, s_dec, s_region" + (f", {sort_col} AS sv" if sort_col else "")
        cand = db.execute(
            f"SELECT {select} FROM {T} WHERE {where} AND {psql} LIMIT %s",
            [*params, *pparams, MAX_CANDIDATES + 1],
        ).fetchall()
        truncated = len(cand) > MAX_CANDIDATES
        cand = cand[:MAX_CANDIDATES]

        hits: list[tuple[Any, float, Any]] = []
        for row in cand:
            ok, sep = _exact(q, row)
            if ok:
                hits.append((row["id"], sep, row.get("sv")))

        desc = order == "desc"
        if sort == "distance":
            hits.sort(key=lambda h: (h[1], str(h[0])), reverse=desc)
        else:
            with_v = [h for h in hits if h[2] is not None]
            no_v = [h for h in hits if h[2] is None]
            with_v.sort(key=lambda h: (h[2], str(h[0])), reverse=desc)
            hits = with_v + no_v
        compact_hits = hits
        _cache_put(_POSITION_CACHE, pos_key, (compact_hits, truncated), _MAX_POSITION_CACHE)

    total = len(compact_hits)
    page_hits = compact_hits[offset : offset + q.page_size]
    if not page_hits:
        return _page([], total, q, truncated)
    ids = [h[0] for h in page_hits]
    seps = {h[0]: h[1] for h in page_hits}
    rows = {
        r["id"]: r
        for r in db.execute(
            f"SELECT {LIST_COLS}, {dl} AS can_download FROM {T} WHERE id = ANY(%s)", [ids]
        ).fetchall()
    }
    return _page([_item(rows[i], seps[i]) for i in ids if i in rows], total, q, truncated)


# ---------------------------------------------------------------- 分面统计

FACET_COLS = {
    "collection": "obs_collection",
    "facility": "facility_name",
    "instrument": "instrument_name",
    "band": "em_band",
    "filter": "em_filter",
    "product": "dataproduct_type",
    "calib": "calib_level",
    "rights": "data_rights",
}
RANGE_GROUPS = frozenset({"fov", "scale", "quality", "time", "exptime", "wave"})
RANGE_COLS = ("s_fov", "s_pixel_scale", "t_exptime", "seeing", "airmass", "obs_date")


def image_facets(db, q: ImageSearch, *, admin: bool = False, model: bool = False) -> dict[str, Any]:
    """各筛选项的可选值与数量。每个分面不受自身条件限制，其余条件照常生效。位置条件不参与。"""
    version = _data_version(db)
    cache_key = f"facets:{int(admin)}:{int(model)}:{version}:" + _canonical_filter_key(
        q, exclude={"page", "page_size", "sort", "order", "ra", "dec", "radius", "match"}
    )
    cached = _cache_get(_FACET_CACHE, cache_key)
    if cached is not None:
        return deepcopy(cached)
    facets: dict[str, list] = {}
    for group, col in FACET_COLS.items():
        where, params = _where(q, admin, skip=frozenset({group}), model=model)
        rows = db.execute(
            f"SELECT {col} AS value, count(*) AS n FROM {T} WHERE {where} "
            f"GROUP BY {col} ORDER BY n DESC, {col} LIMIT 200",
            params,
        ).fetchall()
        facets[group] = [
            {"value": r["value"], "count": r["n"]} for r in rows if r["value"] not in ("", None)
        ]
    where, params = _where(q, admin, skip=RANGE_GROUPS, model=model)
    sel = ", ".join(f"min({c}) AS {c}_min, max({c}) AS {c}_max" for c in RANGE_COLS)
    row = db.execute(f"SELECT {sel}, count(*) AS n FROM {T} WHERE {where}", params).fetchone()
    ranges = {c: {"min": row[f"{c}_min"], "max": row[f"{c}_max"]} for c in RANGE_COLS}
    result = {"facets": facets, "ranges": ranges, "total": row["n"]}
    _cache_put(_FACET_CACHE, cache_key, result, _MAX_FACET_CACHE)
    return deepcopy(result)


# ---------------------------------------------------------------- 详情


def _uuid(value: Any) -> UUID:
    try:
        return UUID(str(value))
    except ValueError:
        raise ServiceError(404, "image_not_found", "图像不存在。") from None


def project_images(db, ids, *, admin=False, for_model=False):
    visibility = f"AND {_PUBLIC_SQL}" if for_model else ""
    rows = db.execute(
        f"SELECT {LIST_COLS}, sha256, {_dl_expr(admin)} AS can_download "
        f"FROM {T} WHERE id = ANY(%s::uuid[]) AND NOT archived {visibility} ORDER BY created DESC",
        (ids,),
    ).fetchall()
    return [_item(row) for row in rows]


def get_model_image(db, image_id: UUID) -> dict[str, Any] | None:
    row = db.execute(
        f"SELECT {LIST_COLS}, {_DL_SQL} AS can_download, (preview_digest <> '') AS has_preview "
        f"FROM {T} WHERE id = %s AND NOT archived AND {_PUBLIC_SQL}",
        (image_id,),
    ).fetchone()
    return _item(row) if row else None


def get_image_row(db, image_id: Any, *, admin: bool = False) -> dict | None:
    """内部使用：含 locator、摘要等字段，路由层用它取文件位置。"""
    sql = f"SELECT *, {_dl_expr(admin)} AS can_download FROM {T} WHERE id = %s"
    if not admin:
        sql += " AND NOT archived"
    return db.execute(sql, (_uuid(image_id),)).fetchone()


def get_image(db, image_id: Any, *, admin: bool = False) -> dict[str, Any] | None:
    """对外详情：含完整 FITS 头与足迹。非管理员看不到文件位置。"""
    row = get_image_row(db, image_id, admin=admin)
    if row is None:
        return None
    d = dict(row)
    d["id"] = str(d["id"])
    for k in ("dataset_id", "linked_catalog_id"):
        d[k] = str(d[k]) if d.get(k) else None
    region = d.pop("s_region", None) or {}
    d["corners"] = region.get("corners") or []
    d["has_thumb"] = bool(d.get("thumb_digest"))
    d["has_preview"] = bool(d.get("preview_digest"))
    for k in (
        "thumb_digest",
        "preview_digest",
        "sky_tile",
        "ra_min",
        "ra_max",
        "dec_min",
        "dec_max",
    ):
        d.pop(k, None)
    if not admin:
        d.pop("locator", None)
    return d
