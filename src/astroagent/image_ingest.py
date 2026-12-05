"""v78 天文图像入库：FITS 解析、ObsCore 字段映射、缩略图生成、写库。

只依赖 astropy / numpy / Pillow，不引用 catalog_media 的内部函数，
避免与现有星表逻辑相互影响。
"""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from astropy.io import fits
from astropy.visualization import AsinhStretch, ZScaleInterval
from astropy.wcs import WCS
from PIL import Image

from astroagent.image_blobstore import BlobRef, build_store
from astroagent.image_db import SCHEMA, sky_tile

THUMB_PX, PREVIEW_PX = 256, 1024
HEADER_LIMIT = 300
SKIP_KEYS = {"COMMENT", "HISTORY", "", "END"}

# FITS 关键字 -> ObsCore 字段（按顺序取第一个存在的）
KEYMAP: dict[str, tuple[str, ...]] = {
    "obs_collection": ("SURVEY", "PROJECT", "OBSCOLL"),
    "obs_id": ("OBSID", "EXPID", "FRAMEID", "RUN"),
    "facility_name": ("TELESCOP", "OBSERVAT", "FACILITY"),
    "instrument_name": ("INSTRUME", "DETECTOR", "CAMERA"),
    "target_name": ("OBJECT", "TARGNAME", "TARGET"),
    "em_filter": ("FILTER", "FILTER1", "FILTNAM", "BAND"),
    "t_exptime": ("EXPTIME", "EXPOSURE", "ITIME", "TELAPSE"),
    "airmass": ("AIRMASS", "SECZ"),
    "seeing": ("SEEING", "FWHM", "L1FWHM"),
    "sky_background": ("SKYBRITE", "SKYLEVEL", "BACKGRND"),
}

# 常见滤光片 -> 波段（用于分类筛选）
BAND_RULES: tuple[tuple[str, str], ...] = (
    (r"^(U|u|u')$", "UV"),
    (r"^(B|V|R|I|g|r|i|z|y|g'|r'|i'|z'|SDSS.*|F\d{3}W)$", "Optical"),
    (r"^(J|H|K|Ks|K')$", "Infrared"),
    (r"^(DSS|POSS).*", "Optical"),
    (r"^(W1|W2|W3|W4|IRAC.*|MIPS.*)$", "Infrared"),
)


class IngestError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def _clean(v: Any, limit: int = 180) -> str:
    if v is None or isinstance(v, (fits.card.Undefined,)):
        return ""
    s = str(v).strip().replace("\x00", "")
    return s[:limit]


def _num(v: Any) -> float | None:
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _card_value(v: Any) -> Any:
    """FITS 头取值：布尔与有限数值按原类型保留，其余转为字符串。"""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v if math.isfinite(float(v)) else _clean(v)
    return _clean(v)


def _first(header: fits.Header, keys: tuple[str, ...]) -> Any:
    for k in keys:
        if k in header:
            return header[k]
    return None


def infer_band(filter_name: str, header: fits.Header) -> str:
    f = (filter_name or "").strip()
    for pat, band in BAND_RULES:
        if re.match(pat, f):
            return band
    for key in ("WAVELENG", "WAVELEN", "LAMBDA"):
        wl = _num(header.get(key))
        if wl:  # 单位按埃或微米猜测
            um = wl / 10000.0 if wl > 100 else wl
            if um < 0.4:
                return "UV"
            if um < 0.75:
                return "Optical"
            if um < 25:
                return "Infrared"
            return "Radio"
    return ""


def parse_obs_time(header: fits.Header) -> tuple[datetime | None, float | None, float | None]:
    """返回 (观测时刻, t_min, t_max)，时间以 MJD 表示。"""
    mjd = _num(_first(header, ("MJD-OBS", "MJD_OBS", "MJD")))
    dt = None
    raw = _clean(_first(header, ("DATE-OBS", "DATE_OBS", "DATEOBS")))
    if raw:
        for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(raw[:26], fmt).replace(tzinfo=UTC)
                break
            except ValueError:
                continue
    if mjd is None and dt is not None:
        mjd = (dt - datetime(1858, 11, 17, tzinfo=UTC)).total_seconds() / 86400.0
    if mjd is None:
        return dt, None, None
    exp = _num(_first(header, KEYMAP["t_exptime"])) or 0.0
    return dt, mjd, mjd + exp / 86400.0


def pick_hdu(hdul: fits.HDUList, hdu_index: int | None = None) -> int:
    """选出二维图像所在的 HDU。"""
    if hdu_index is not None:
        if hdu_index < 0 or hdu_index >= len(hdul):
            raise IngestError("fits_hdu_invalid", "指定的 HDU 序号不存在。")
        return hdu_index
    for i, h in enumerate(hdul):
        if getattr(h, "data", None) is not None and np.ndim(h.data) >= 2:
            return i
    raise IngestError("fits_no_image", "该 FITS 文件中没有二维图像数据。")


def plane_of(data: np.ndarray) -> np.ndarray:
    """多维数据取第一个二维切片。"""
    arr = np.asarray(data)
    while arr.ndim > 2:
        arr = arr[0]
    if arr.ndim != 2:
        raise IngestError("fits_not_2d", "无法从该数据中取出二维图像。")
    return arr


def wcs_footprint(header: fits.Header, h: int, w: int) -> dict[str, Any]:
    """计算中心坐标、视场、像素尺度与四角足迹。无 WCS 时返回空结果。"""
    out: dict[str, Any] = {
        "has_wcs": False,
        "s_ra": None,
        "s_dec": None,
        "s_fov": None,
        "s_radius": None,
        "s_pixel_scale": None,
        "corners": [],
    }
    try:
        with __import__("warnings").catch_warnings():
            __import__("warnings").simplefilter("ignore")
            wcs = WCS(header).celestial
        if wcs.naxis != 2 or not wcs.has_celestial:
            return out
        corners = wcs.all_pix2world([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], 0)
        cen = wcs.all_pix2world([[(w - 1) / 2, (h - 1) / 2]], 0)[0]
    except Exception:
        return out
    pts = [
        (float(a) % 360.0, float(b))
        for a, b in corners
        if math.isfinite(float(a)) and math.isfinite(float(b))
    ]
    if len(pts) != 4 or not all(math.isfinite(x) for x in cen):
        return out
    ra0, dec0 = float(cen[0]) % 360.0, float(cen[1])
    if not (-90.0 <= dec0 <= 90.0):
        return out
    sep = [_sep(ra0, dec0, a, b) for a, b in pts]
    radius = max(sep)
    try:
        from astropy.wcs.utils import proj_plane_pixel_scales

        scale = float(np.mean(np.abs(proj_plane_pixel_scales(wcs)))) * 3600.0
    except Exception:
        scale = radius * 2 * 3600.0 / max(h, w) if max(h, w) else None
    out.update(
        has_wcs=True,
        s_ra=round(ra0, 6),
        s_dec=round(dec0, 6),
        s_radius=round(radius, 6),
        s_fov=round(radius * 2, 6),
        s_pixel_scale=round(scale, 4) if scale else None,
        corners=pts,
    )
    return out


def _sep(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    p1, p2 = math.radians(dec1), math.radians(dec2)
    a = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(math.radians(ra2 - ra1) / 2) ** 2
    )
    return math.degrees(2 * math.asin(min(1.0, math.sqrt(max(0.0, a)))))


def render_png(plane: np.ndarray, max_px: int) -> bytes:
    """zscale + asinh 拉伸后输出灰度 PNG，按北上方向翻转。"""
    arr = np.asarray(plane, dtype=np.float64)
    step = max(1, math.ceil(max(arr.shape) / max_px))
    arr = arr[::step, ::step]
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    try:
        lo, hi = ZScaleInterval().get_limits(arr)
    except Exception:
        lo, hi = float(arr.min()), float(arr.max())
    if not math.isfinite(lo) or not math.isfinite(hi) or hi <= lo:
        lo, hi = float(arr.min()), float(arr.max() or 1.0)
    norm = np.clip((arr - lo) / (hi - lo if hi > lo else 1.0), 0, 1)
    norm = AsinhStretch()(norm)
    img = Image.fromarray((np.flipud(norm) * 255).astype(np.uint8), mode="L")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def inspect_fits(raw: bytes, hdu_index: int | None = None) -> dict[str, Any]:
    """解析 FITS，返回 ObsCore 元数据、FITS 头与两张预览图。"""
    try:
        hdul = fits.open(io.BytesIO(raw), memmap=False)
    except Exception as exc:
        raise IngestError("fits_unreadable", "无法解析该 FITS 文件。") from exc
    with hdul:
        idx = pick_hdu(hdul, hdu_index)
        hdu = hdul[idx]
        header = hdu.header
        plane = plane_of(hdu.data)
        h, w = plane.shape
        cards: dict[str, Any] = {}
        for card in header.cards[: HEADER_LIMIT * 2]:
            k = str(card.keyword).strip().upper()
            if k in SKIP_KEYS or k in cards:
                continue
            v = card.value
            cards[k] = _card_value(v)
            if len(cards) >= HEADER_LIMIT:
                break
        meta: dict[str, Any] = {
            k: ""
            for k in (
                "obs_collection",
                "obs_id",
                "facility_name",
                "instrument_name",
                "target_name",
                "em_filter",
            )
        }
        for field, keys in KEYMAP.items():
            val = _first(header, keys)
            meta[field] = (
                _num(val)
                if field in ("t_exptime", "airmass", "seeing", "sky_background")
                else _clean(val)
            )
        meta["em_band"] = infer_band(str(meta.get("em_filter") or ""), header)
        dt, t_min, t_max = parse_obs_time(header)
        meta.update(
            obs_date=dt, t_min=t_min, t_max=t_max, s_xel1=int(w), s_xel2=int(h), hdu_index=int(idx)
        )
        meta.update(wcs_footprint(header, h, w))
        meta["fits_header"] = cards
        meta["thumb_png"] = render_png(plane, THUMB_PX)
        meta["preview_png"] = render_png(plane, PREVIEW_PX)
        return meta


class PreviewStore:
    """缩略图与预览图始终存本机（体积小），与原始文件存储分离。"""

    def __init__(self, root: Path | None = None) -> None:
        base = Path(os.environ.get("ASTROAGENT_DATA_DIR") or ".astroagent")
        self.root = Path(root or (base / "image-previews"))

    def put(self, data: bytes, suffix: str) -> str:
        digest = hashlib.sha256(data).hexdigest()
        p = self.root / digest[:2] / f"{digest}.{suffix}.png"
        if not p.exists():
            p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, p)
        return digest

    def get(self, digest: str, suffix: str) -> bytes | None:
        p = self.root / digest[:2] / f"{digest}.{suffix}.png"
        return p.read_bytes() if p.is_file() else None


INSERT_SQL = f"""
INSERT INTO {SCHEMA}.images (
    id, store_mode, locator, sha256, file_size, filename, access_format,
    obs_collection, obs_id, facility_name, instrument_name, target_name,
    dataproduct_type, calib_level,
    s_ra, s_dec, s_fov, s_radius, s_pixel_scale, s_xel1, s_xel2,
    s_region, sky_tile, ra_min, ra_max, dec_min, dec_max,
    t_min, t_max, t_exptime, obs_date,
    em_band, em_filter, airmass, seeing, sky_background,
    data_rights, downloadable, thumb_digest, preview_digest,
    hdu_index, fits_header, created_by
) VALUES (
    %(id)s, %(store_mode)s, %(locator)s, %(sha256)s, %(file_size)s, %(filename)s, %(access_format)s,
    %(obs_collection)s, %(obs_id)s, %(facility_name)s, %(instrument_name)s, %(target_name)s,
    %(dataproduct_type)s, %(calib_level)s,
    %(s_ra)s, %(s_dec)s, %(s_fov)s, %(s_radius)s, %(s_pixel_scale)s, %(s_xel1)s, %(s_xel2)s,
    %(s_region)s, %(sky_tile)s, %(ra_min)s, %(ra_max)s, %(dec_min)s, %(dec_max)s,
    %(t_min)s, %(t_max)s, %(t_exptime)s, %(obs_date)s,
    %(em_band)s, %(em_filter)s, %(airmass)s, %(seeing)s, %(sky_background)s,
    %(data_rights)s, %(downloadable)s, %(thumb_digest)s, %(preview_digest)s,
    %(hdu_index)s, %(fits_header)s, %(created_by)s
)
ON CONFLICT (store_mode, locator) DO NOTHING
RETURNING id
"""


def build_row(
    meta: dict[str, Any],
    ref: BlobRef,
    filename: str,
    previews: tuple[str, str],
    *,
    created_by: str = "",
    collection: str = "",
    calib_level: int = 2,
    data_rights: str = "public",
) -> dict[str, Any]:
    ra, dec, radius = meta.get("s_ra"), meta.get("s_dec"), meta.get("s_radius")
    bbox: dict[str, Any] = {"ra_min": None, "ra_max": None, "dec_min": None, "dec_max": None}
    tile = None
    if ra is not None and dec is not None:
        r = radius or 0.0
        cosd = max(0.01, math.cos(math.radians(min(89.9, abs(dec)))))
        bbox = {
            "ra_min": (ra - r / cosd) % 360.0,
            "ra_max": (ra + r / cosd) % 360.0,
            "dec_min": max(-90.0, dec - r),
            "dec_max": min(90.0, dec + r),
        }
        tile = sky_tile(ra, dec)
    from psycopg.types.json import Jsonb

    return {
        "id": str(uuid.uuid4()),
        "store_mode": ref.mode,
        "locator": ref.locator,
        "sha256": ref.sha256 or "",
        "file_size": ref.size,
        "filename": filename,
        "access_format": "application/fits",
        "obs_collection": collection or meta.get("obs_collection") or "",
        "obs_id": meta.get("obs_id") or "",
        "facility_name": meta.get("facility_name") or "",
        "instrument_name": meta.get("instrument_name") or "",
        "target_name": meta.get("target_name") or "",
        "dataproduct_type": "image",
        "calib_level": calib_level,
        "s_ra": ra,
        "s_dec": dec,
        "s_fov": meta.get("s_fov"),
        "s_radius": radius,
        "s_pixel_scale": meta.get("s_pixel_scale"),
        "s_xel1": meta.get("s_xel1"),
        "s_xel2": meta.get("s_xel2"),
        "s_region": Jsonb({"corners": meta.get("corners") or []}),
        "sky_tile": tile,
        **bbox,
        "t_min": meta.get("t_min"),
        "t_max": meta.get("t_max"),
        "t_exptime": meta.get("t_exptime"),
        "obs_date": meta.get("obs_date"),
        "em_band": meta.get("em_band") or "",
        "em_filter": meta.get("em_filter") or "",
        "airmass": meta.get("airmass"),
        "seeing": meta.get("seeing"),
        "sky_background": meta.get("sky_background"),
        "data_rights": data_rights,
        "downloadable": True,
        "thumb_digest": previews[0],
        "preview_digest": previews[1],
        "hdu_index": meta.get("hdu_index") or 0,
        "fits_header": Jsonb(meta.get("fits_header") or {}),
        "created_by": created_by,
    }


def ingest_bytes(
    db,
    raw: bytes,
    filename: str,
    *,
    store=None,
    previews=None,
    register_path: str | None = None,
    **kw,
) -> dict[str, Any]:
    """完整入库流程，返回新建记录的摘要信息。"""
    store = store or build_store()
    previews = previews or PreviewStore()
    meta = inspect_fits(raw, kw.pop("hdu_index", None))
    digest = hashlib.sha256(raw).hexdigest()
    if register_path:
        ref = store.register(register_path, digest)  # 登记模式：不复制文件
    else:
        ref = store.put(io.BytesIO(raw), digest, len(raw))  # 本机或对象存储
    pv = (
        previews.put(meta.pop("thumb_png"), "thumb"),
        previews.put(meta.pop("preview_png"), "preview"),
    )
    row = build_row(meta, ref, filename, pv, **kw)
    cur = db.execute(INSERT_SQL, row)
    got = cur.fetchone()
    return {
        "id": row["id"] if got else None,
        "inserted": bool(got),
        "sha256": digest,
        "size": ref.size,
        "mode": ref.mode,
        "s_ra": row["s_ra"],
        "s_dec": row["s_dec"],
        "s_radius": row["s_radius"],
        "target": row["target_name"],
        "band": row["em_band"],
        "filter": row["em_filter"],
        "size_px": (row["s_xel1"], row["s_xel2"]),
        "header_cards": len(meta.get("fits_header") or {}),
    }
