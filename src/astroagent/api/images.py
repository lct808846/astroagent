"""v78E-2a 图像 API：检索、分面、详情、缩略图、预览、流式下载（支持 Range）。

- 登录校验由 IdentityAccess 中间件统一完成（非 PUBLIC 路径一律要求登录）
- 全部是 GET，不涉及 CSRF
- 下载只支持 local / external 存储。S3BlobStore.open 会把整个对象读入内存，暂不开放
"""

import io
import math
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal
from urllib.parse import quote

import numpy as np
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.nddata import Cutout2D, NoOverlapError
from astropy.wcs import WCS
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError
from starlette.background import BackgroundTask

from astroagent.api.catalogs import Context
from astroagent.errors import ServiceError
from astroagent.image_blobstore import (
    BlobError,
    BlobRef,
    ExternalBlobStore,
    LocalBlobStore,
    build_store,
)
from astroagent.image_db import SCHEMA
from astroagent.image_ingest import PREVIEW_PX, PreviewStore, pick_hdu, plane_of, render_png
from astroagent.image_service import (
    ImageSearch,
    _uuid,
    get_image,
    get_image_row,
    image_facets,
    require_image_library,
    search_images,
)

router = APIRouter(prefix="/api/v1/images", tags=["images"])

CHUNK = 1024 * 1024
SEARCH_TIMEOUT = "30s"
_LIST_PARAMS = frozenset(
    {
        "band",
        "filters",
        "collection",
        "facility",
        "instrument",
        "dataproduct_type",
        "calib_level",
        "data_rights",
    }
)
_STORE_CLASS = {"local": LocalBlobStore, "external": ExternalBlobStore}
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _blobs():
    return build_store()


def _previews() -> PreviewStore:
    return PreviewStore()


@contextmanager
def _quiet(store, user):
    """账号有效性检查，不写审计。用于缩略图、预览这类高频读取。逻辑与 access() 一致。"""
    with store.auth.connect() as db:
        if not db.execute(
            "SELECT to_regclass('astronomy_catalog.metadata') AS installed"
        ).fetchone()["installed"]:
            raise ServiceError(503, "catalog_not_installed", "共享星表数据库等待本机管理员安装。")
        require_image_library(db)
        db.execute("SELECT set_config('statement_timeout', %s, true)", ("5s",))
        row = db.execute(
            "SELECT admin FROM public.auth_users WHERE id=%s AND generation=%s "
            "AND active AND NOT disabled",
            (user["id"], user["generation"]),
        ).fetchone()
        if not row:
            raise ServiceError(403, "account_unavailable", "账号暂不可用。")
        yield db


def parse_query(request: Request) -> ImageSearch:
    """手工解析查询参数：列表参数支持重复出现或逗号分隔，空值忽略。"""
    data: dict = {}
    for key in request.query_params.keys():
        values = [v.strip() for v in request.query_params.getlist(key)]
        if key in _LIST_PARAMS:
            items = [p.strip() for v in values for p in v.split(",") if p.strip()]
            if items:
                data[key] = items
        elif values and values[-1] != "":
            data[key] = values[-1]
    try:
        return ImageSearch.model_validate(data)
    except ValidationError as exc:
        detail = "；".join(
            f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()[:3]
        )
        raise ServiceError(422, "image_query_invalid", f"检索条件无效：{detail}") from None


@router.get("/search")
def search(request: Request, ctx: Context):
    store, user = ctx
    q = parse_query(request)
    with store.access(user, "image_search", timeout=SEARCH_TIMEOUT) as db:
        require_image_library(db)
        return search_images(db, q, admin=bool(user.get("admin")))


@router.get("/facets")
def facets(request: Request, ctx: Context):
    store, user = ctx
    q = parse_query(request)
    with store.access(user, "image_facets", timeout=SEARCH_TIMEOUT) as db:
        require_image_library(db)
        return image_facets(db, q, admin=bool(user.get("admin")))


@router.get("/{image_id}")
def detail(image_id: str, ctx: Context):
    store, user = ctx
    iid = _uuid(image_id)
    with store.access(user, "image_detail", str(iid)) as db:
        require_image_library(db)
        item = get_image(db, iid, admin=bool(user.get("admin")))
        if item is None:
            raise ServiceError(404, "image_not_found", "图像不存在。")
    return item


def _png(ctx, image_id: str, kind: str, request: Request) -> Response:
    store, user = ctx
    iid = _uuid(image_id)
    col = "thumb_digest" if kind == "thumb" else "preview_digest"
    with _quiet(store, user) as db:
        row = db.execute(
            f"SELECT {col} AS digest FROM {SCHEMA}.images WHERE id = %s AND NOT archived", (iid,)
        ).fetchone()
    digest = row["digest"] if row else ""
    if not digest:
        raise ServiceError(404, "image_preview_missing", "没有可用的预览图。")
    data = _previews().get(digest, kind)
    if data is None:
        raise ServiceError(404, "image_preview_missing", "没有可用的预览图。")
    etag = f'"{digest}"'
    headers = {
        "ETag": etag,
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=data, media_type="image/png", headers=headers)


@router.get("/{image_id}/thumb")
def thumb(image_id: str, request: Request, ctx: Context):
    return _png(ctx, image_id, "thumb", request)


@router.get("/{image_id}/preview")
def preview(image_id: str, request: Request, ctx: Context):
    return _png(ctx, image_id, "preview", request)


def _open_blob(row: dict):
    mode = row["store_mode"]
    if mode == "s3":
        raise ServiceError(
            501, "image_download_s3_unsupported", "对象存储中的图像暂不支持在线下载。"
        )
    cls = _STORE_CLASS.get(mode)
    blob = _blobs()
    if cls is None or not isinstance(blob, cls):
        raise ServiceError(503, "image_store_mismatch", "该图像所在的存储当前未启用。")
    ref = BlobRef(mode, row["locator"], int(row["file_size"] or 0), row["sha256"] or "")
    try:
        return blob.open(ref)
    except BlobError as exc:
        raise ServiceError(
            503, getattr(exc, "code", "blob_unavailable"), "暂时无法读取图像文件。"
        ) from None


def _iter(fh, start: int, length: int) -> Iterator[bytes]:
    try:
        fh.seek(start)
        left = length
        while left > 0:
            buf = fh.read(min(CHUNK, left))
            if not buf:
                break
            left -= len(buf)
            yield buf
    finally:
        fh.close()


def _disposition(name: str) -> str:
    clean = re.sub(r"[\x00-\x1f\x7f\\/\"]", "_", name or "").strip() or "image.fits"
    ascii_name = re.sub(r"[^\x20-\x7e]", "_", clean)
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(clean, safe='')}"


@router.get("/{image_id}/download")
def download(image_id: str, request: Request, ctx: Context):
    store, user = ctx
    iid = _uuid(image_id)
    # 先取出文件位置并释放数据库连接，再读文件，避免大文件传输期间一直占着连接
    with store.access(user, "image_download", str(iid)) as db:
        require_image_library(db)
        row = get_image_row(db, iid, admin=bool(user.get("admin")))
        if row is None:
            raise ServiceError(404, "image_not_found", "图像不存在。")
        if not row["can_download"]:
            raise ServiceError(
                403, "image_download_forbidden", "该图像在数据保护期内或已禁止下载。"
            )

    fh = _open_blob(row)
    handed_over = False
    try:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        start, end, status = 0, size - 1, 200
        header = request.headers.get("range", "").strip()
        m = _RANGE.match(header) if header else None
        if m and (m.group(1) or m.group(2)):  # 多区间或格式不符：忽略 Range，返回完整文件
            a, b = m.groups()
            if a == "":
                n = int(b)
                start, end = max(0, size - n), size - 1
                bad = n == 0 or size == 0
            else:
                start = int(a)
                end = min(int(b), size - 1) if b else size - 1
                bad = start >= size or start > end
            if bad:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            status = 206
        length = max(0, end - start + 1)
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(length),
            "Content-Disposition": _disposition(row["filename"]),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        }
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        handed_over = True
        return StreamingResponse(
            _iter(fh, start, length),
            status_code=status,
            media_type="application/fits",
            headers=headers,
            background=BackgroundTask(fh.close),
        )
    finally:
        if not handed_over:
            fh.close()


@router.get("/{image_id}/cutout")
def cutout(
    image_id: str,
    ctx: Context,
    x_min: int | None = None,
    y_min: int | None = None,
    x_max: int | None = None,
    y_max: int | None = None,
    ra: float | None = None,
    dec: float | None = None,
    fov_deg: float | None = None,
    format: Literal["fits", "png", "bounds"] = "fits",
) -> Response:
    """按像素框或天球框裁切原始 FITS，返回 FITS 或 PNG。权限等同下载。"""
    store, user = ctx
    iid = _uuid(image_id)
    pixel_given = None not in (x_min, y_min, x_max, y_max)
    sky_given = None not in (ra, dec, fov_deg)
    if pixel_given == sky_given:
        raise ServiceError(
            422,
            "cutout_params_invalid",
            "请提供像素框 (x_min,y_min,x_max,y_max) 或天球框 (ra,dec,fov_deg) 二选一。",
        )
    if pixel_given:
        if x_min >= x_max or y_min >= y_max:
            raise ServiceError(
                422, "cutout_params_invalid", "像素框范围无效：需满足 x_min<x_max 且 y_min<y_max。"
            )
    else:
        if not (0 < fov_deg <= 60):
            raise ServiceError(422, "cutout_params_invalid", "fov_deg 必须在 (0, 60] 范围内。")

    geometry_only = format == "bounds"
    access = (
        _quiet(store, user) if geometry_only else store.access(user, "image_download", str(iid))
    )
    with access as db:
        if not geometry_only:
            require_image_library(db)
        row = get_image_row(db, iid, admin=bool(user.get("admin")))
        if row is None:
            raise ServiceError(404, "image_not_found", "图像不存在。")
        if not row["can_download"]:
            raise ServiceError(
                403, "image_download_forbidden", "该图像在数据保护期内或已禁止下载。"
            )

    # Geometry requests need the header and shape, not the image samples.
    with _open_blob(row) as fh:
        source = fh if geometry_only else io.BytesIO(fh.read())
        try:
            with fits.open(source, memmap=False) as hdul:
                idx = pick_hdu(hdul, row["hdu_index"])
                hdu = hdul[idx]
                header = hdu.header.copy()
                if geometry_only:
                    if len(hdu.shape) < 2 or any(n <= 0 for n in hdu.shape):
                        raise ValueError("no image plane")
                    plane = np.broadcast_to(np.uint8(0), hdu.shape[-2:])
                else:
                    plane = plane_of(hdu.data)
        except ServiceError:
            raise
        except Exception as exc:
            raise ServiceError(422, "fits_unreadable", "无法解析该 FITS 文件。") from exc

    if pixel_given:
        try:
            wcs = WCS(header)
            if not wcs.has_celestial:
                wcs = None
        except Exception:
            wcs = None
        position = ((x_min + x_max) / 2, (y_min + y_max) / 2)
        size = (y_max - y_min, x_max - x_min)
    else:
        try:
            wcs = WCS(header)
            if not wcs.has_celestial:
                raise ValueError("no celestial wcs")
        except Exception as exc:
            raise ServiceError(
                422, "wcs_unavailable", "该图像缺少有效的天球坐标信息，无法按坐标裁切。"
            ) from exc
        position = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame="icrs")
        size = fov_deg * u.deg

        if not pixel_given:
            try:
                _px, _py = wcs.world_to_pixel(position)
                _ok = math.isfinite(float(_px)) and math.isfinite(float(_py))
            except Exception:
                _ok = False
            if not _ok:
                raise ServiceError(422, "cutout_out_of_bounds", "裁切中心不在该图像覆盖范围内。")
    try:
        cut = Cutout2D(plane, position, size, wcs=wcs, mode="trim")
    except (NoOverlapError, ValueError) as exc:
        raise ServiceError(422, "cutout_out_of_bounds", "裁切范围与图像无重叠。") from exc
    if cut.data.size == 0:
        raise ServiceError(422, "cutout_out_of_bounds", "裁切范围与图像无重叠。")

    if geometry_only:
        ys, xs = cut.slices_original
        height, width = plane.shape
        return JSONResponse(
            {
                "x_min": xs.start,
                "x_max": xs.stop,
                "y_min": ys.start,
                "y_max": ys.stop,
                "width": width,
                "height": height,
            },
            headers={"Cache-Control": "private, no-store"},
        )

    if format == "png":
        payload = render_png(cut.data, PREVIEW_PX)
        return Response(
            content=payload, media_type="image/png", headers={"Cache-Control": "private, no-store"}
        )

    out_header = header
    if cut.wcs is not None:
        out_header.update(cut.wcs.to_header())
    buf = io.BytesIO()
    fits.PrimaryHDU(data=cut.data, header=out_header).writeto(buf)
    name = (row["filename"] or image_id).rsplit(".", 1)[0] + "_cutout.fits"
    return Response(
        content=buf.getvalue(),
        media_type="application/fits",
        headers={"Content-Disposition": _disposition(name), "Cache-Control": "private, no-store"},
    )
