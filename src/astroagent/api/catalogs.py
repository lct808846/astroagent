"""Global multimodal astronomy data archive API (catalogs, 1D spectra, 2D FITS images)."""

import gzip
from pathlib import PurePosixPath
from typing import Annotated
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import Json

from astroagent.api.auth import actor, runtime
from astroagent.api.conversations import Service
from astroagent.catalog_advanced import MAX_QUERY_ROWS, execute_advanced
from astroagent.catalog_analysis import match_positions
from astroagent.catalog_domain import domain_store_for
from astroagent.catalog_formats import shared_export
from astroagent.catalog_media import (
    MAX_CATALOG_UPLOAD_BYTES,
    STANDARD_SPECTRAL_LINES,
    inspect_asset_bytes,
    prepare_image_version,
    prepare_spectrum_version,
    render_fits_image_png,
    spectrum_preview_to_parsed_table,
)
from astroagent.catalog_plot3d import catalog_plot_data
from astroagent.catalog_schemas import (
    AssetType,
    CatalogAssetUpdate,
    CatalogBand,
    CatalogCopy,
    CatalogDetail,
    CatalogExport,
    CatalogFacets,
    CatalogFromProjectTable,
    CatalogGroup,
    CatalogGroupCreate,
    CatalogIndexResponse,
    CatalogInspectResponse,
    CatalogLocator,
    CatalogMatchCopy,
    CatalogMatchExport,
    CatalogMatchRequest,
    CatalogMatchResult,
    CatalogMultiMatchCopy,
    CatalogMultiMatchExport,
    CatalogMultiMatchRequest,
    CatalogMultiMatchResult,
    CatalogPage,
    CatalogPlotDataRequest,
    CatalogPolicy,
    CatalogPositionRequest,
    CatalogPreview,
    CatalogPublish,
    CatalogQueryInput,
    CatalogRegionExport,
    CatalogRegionItem,
    CatalogRegionPreview,
    CatalogRegionSearch,
    CatalogReorder,
    CatalogResource,
    CatalogResult,
    CatalogRows,
    CatalogSearchCompile,
    CatalogSqlExport,
    CatalogSqlPreview,
    CatalogSqlRequest,
    CatalogTask,
    CatalogTaskRequest,
    ImageColormap,
    ImageInterval,
    ImageStretch,
    MatchPreview,
    MultiMatchPreview,
    PositionPreview,
    SpectrumPreviewResponse,
    TargetResolveInput,
    TargetResolveResult,
)
from astroagent.catalog_service import (
    catalog_columns,
    compile_search_sql,
    copy_to_project,
    crossmatch,
    crossmatch_multi,
    export_bundle,
    export_region,
    prepare_version,
    provenance,
    publish_project_table,
    read_selection,
    region_search,
    require_permission,
    resolve_query,
    result_table,
)
from astroagent.catalog_store import CatalogStore
from astroagent.errors import ServiceError
from astroagent.simbad import SimbadService
from astroagent.table_io import ParsedTable, sha256_hex
from astroagent.table_schemas import AnalysisDataset

router = APIRouter(prefix="/api/v1/catalogs", tags=["catalogs"])
admin_router = APIRouter(prefix="/api/v1/admin/catalogs", tags=["administration"])
Version = Annotated[int, Query(ge=1, le=2147483647)]


def _context(request: Request):
    return domain_store_for(request, runtime(request).catalogs), actor(request)


Context = Annotated[tuple[CatalogStore, dict], Depends(_context)]


def _read_file(file):
    name = PurePosixPath((file.filename or "").replace("\\", "/")).name
    if not name or len(name) > 255 or any(ord(char) < 32 for char in name):
        raise ServiceError(422, "catalog_filename_invalid", "文件名无效。")
    raw = file.file.read(MAX_CATALOG_UPLOAD_BYTES + 1)
    if not raw or len(raw) > MAX_CATALOG_UPLOAD_BYTES:
        raise ServiceError(413, "catalog_file_size", "文件须在 25 MiB 以内且不能为空。")
    return name, raw


def _attachment(data, filename, media_type="application/zip"):
    return Response(
        data,
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _first_page(offset):
    if offset:
        raise ServiceError(422, "catalog_preview_offset", "预览只支持从首行开始。")


@router.post("/preview/sql")
def preview_sql(payload: CatalogSqlRequest, context: Context) -> CatalogSqlPreview:
    _first_page(payload.offset)
    store, user = context
    with store.access(user, "catalog_advanced_sql") as db:
        table, more, refs, ordered = execute_advanced(
            db, store, user, payload.statement, preview=True
        )
        return CatalogSqlPreview(
            columns=table.columns,
            rows=table.rows,
            has_more=more,
            references=refs,
            total_rows=None if more else len(table.rows),
            preview_limit=50,
            returned_rows=len(table.rows),
            ordered=ordered,
        )


@router.post("/preview/region", response_model=list[CatalogRegionPreview])
def preview_region(payload: CatalogRegionSearch, context: Context):
    if len(payload.catalogs) != 1:
        raise ServiceError(422, "catalog_preview_region", "请选择一张星表预览。")
    return region_search(*context, payload, preview=True)


@router.post("/sql", response_model=CatalogRows)
def advanced_sql(payload: CatalogSqlRequest, context: Context):
    store, user = context
    with store.access(user, "catalog_advanced_sql") as db:
        table, more, _ = execute_advanced(db, store, user, payload.statement, offset=payload.offset)
        return CatalogRows(columns=table.columns, rows=table.rows, has_more=more)


@router.post("/sql/export")
def export_advanced_sql(payload: CatalogSqlExport, context: Context):
    store, user = context
    with store.access(user, "catalog_advanced_sql_export", timeout="60s") as db:
        table, truncated, refs = execute_advanced(
            db, store, user, payload.statement, limit=MAX_QUERY_ROWS, export=True
        )
    return _attachment(
        export_bundle(
            table,
            payload.format,
            {"sources": refs, "statement": payload.statement, "truncated": truncated},
        ),
        "catalog-sql.zip",
    )


@router.get("/tasks", response_model=list[CatalogTask])
def list_catalog_tasks(request: Request):
    return runtime(request).catalog_tasks.list(actor(request))


@router.get("/tasks/{task_id}", response_model=CatalogTask)
def get_catalog_task(task_id: UUID, request: Request):
    return runtime(request).catalog_tasks.get(actor(request), task_id)


@router.post("/tasks", response_model=CatalogTask, status_code=202)
def submit_catalog_task(payload: CatalogTaskRequest, request: Request):
    return runtime(request).catalog_tasks.submit(actor(request), payload)


@router.delete("/tasks/{task_id}", status_code=204)
def delete_catalog_task(task_id: UUID, request: Request):
    runtime(request).catalog_tasks.delete(actor(request), task_id)
    return Response(status_code=204)


@router.get("/tasks/{task_id}/download")
def download_catalog_task(task_id: UUID, request: Request):
    path = runtime(request).catalog_tasks.download(actor(request), task_id)
    return FileResponse(
        path,
        filename="catalog-result.zip",
        media_type="application/zip",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/position-match", response_model=CatalogRows)
def position_match(payload: CatalogPositionRequest, context: Context):
    store, user = context
    with store.access(user, "catalog_position_match") as db:
        ref = payload.reference
        detail = store.detail(db, user, ref.catalog_id, ref.version)
        return match_positions(db, detail, payload)


@router.post("/position-match/export")
def export_position_match(payload: CatalogPositionRequest, context: Context):
    store, user = context
    with store.access(user, "catalog_position_export") as db:
        ref = payload.reference
        detail = store.detail(db, user, ref.catalog_id, ref.version)
        require_permission([detail], "allow_download")
        result = match_positions(db, detail, payload, export=True)
    table = ParsedTable(result.columns, result.rows, "csv", "ICRS", None)
    return _attachment(
        export_bundle(
            table,
            "csv",
            {
                "catalog_id": str(ref.catalog_id),
                "version": detail.data.version,
                "radius_arcsec": payload.radius_arcsec,
                "mode": payload.mode,
            },
        ),
        "position-match.zip",
    )


@router.get("/resources", response_model=list[CatalogResource])
def list_catalog_resources(context: Context):
    store, user = context
    with store.access(user, "catalog_resources_list") as db:
        return store.resources(db)


@router.post("/resources", response_model=CatalogResource, status_code=201)
def publish_catalog_resource(
    context: Context,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form(min_length=1, max_length=160)],
    category: Annotated[str, Form(pattern="^(data|code|document|other)$")],
    version: Annotated[str, Form(max_length=40)] = "",
    description: Annotated[str, Form(max_length=2000)] = "",
):
    store, user = context
    with store.access(user, "catalog_resource_publish") as db:
        store.require_admin(db, user)
        if not title.strip():
            raise ServiceError(422, "catalog_resource_title", "资源名称不能为空。")
        name, raw = _read_file(file)
        digest = sha256_hex(raw)
        store.put_original(raw, digest)
        return db.execute(
            "INSERT INTO astronomy_catalog.resources"
            "(id,title,category,version,description,filename,sha256,size) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (
                uuid4(),
                title.strip(),
                category,
                version.strip(),
                description.strip(),
                name,
                digest,
                len(raw),
            ),
        ).fetchone()


@router.get("/resources/{resource_id}/download")
def download_catalog_resource(resource_id: UUID, context: Context):
    store, user = context
    with store.access(user, "catalog_resource_download", resource_id) as db:
        row = db.execute(
            "UPDATE astronomy_catalog.resources SET downloads=downloads+1 "
            "WHERE id=%s RETURNING filename,sha256",
            (resource_id,),
        ).fetchone()
        if not row:
            raise ServiceError(404, "catalog_resource_missing", "下载资源不存在。")
        return _attachment(
            store.original(row["sha256"]), row["filename"], "application/octet-stream"
        )


@router.delete("/resources/{resource_id}", status_code=204)
def delete_catalog_resource(resource_id: UUID, context: Context):
    store, user = context
    with store.access(user, "catalog_resource_delete", resource_id) as db:
        store.require_admin(db, user)
        db.execute("DELETE FROM astronomy_catalog.resources WHERE id=%s", (resource_id,))
    return Response(status_code=204)


@router.post("/{catalog_id}/plot-data")
def run_catalog_plot_data(
    catalog_id: UUID, version: Version, payload: CatalogPlotDataRequest, context: Context
):
    store, user = context
    with store.access(user, "catalog_statistics", catalog_id, version) as db:
        return catalog_plot_data(db, store.detail(db, user, catalog_id, version), payload)


@router.get("/{catalog_id}/csv-archive")
def download_csv_archive(catalog_id: UUID, version: Version, context: Context):
    from astroagent.catalog_schemas import MAX_CATALOG_ROWS, CatalogQuery

    store, user = context
    with store.access(user, "catalog_csv_archive", catalog_id, version, timeout="30s") as db:
        detail = store.detail(db, user, catalog_id, version)
        require_permission([detail], "allow_download")
        result = read_selection(db, detail, CatalogQuery(row_limit=MAX_CATALOG_ROWS), all_rows=True)
    raw, _ = shared_export(result_table(detail, result), "csv")
    return _attachment(
        gzip.compress(raw, compresslevel=4, mtime=0),
        f"{detail.entry.key}.csv.gz",
        "application/gzip",
    )


@router.get("", response_model=CatalogPage)
def list_catalogs(
    context: Context,
    search: Annotated[str, Query(max_length=128)] = "",
    group_id: UUID | None = None,
    asset_type: AssetType | None = None,
    band: CatalogBand | None = None,
    ra_deg: Annotated[float | None, Query(ge=0, lt=360)] = None,
    dec_deg: Annotated[float | None, Query(ge=-90, le=90)] = None,
    radius_deg: Annotated[float | None, Query(gt=0, le=180)] = None,
    tags: Annotated[list[str] | None, Query()] = None,
    facility: Annotated[list[str] | None, Query()] = None,
    target_name: str | None = None,
    obs_mjd_min: float | None = None,
    obs_mjd_max: float | None = None,
    allow_download: bool = False,
    allow_copy: bool = False,
    allow_model_summary: bool = False,
    allow_model_rows: bool = False,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
):
    if any(val is not None for val in (ra_deg, dec_deg, radius_deg)) and not all(
        val is not None for val in (ra_deg, dec_deg, radius_deg)
    ):
        raise ServiceError(422, "catalog_cone_incomplete", "天区检索需同时提供 RA、Dec 和半径。")
    store, user = context
    with store.access(user, "directory") as db:
        return store.list(
            db,
            user,
            search.strip(),
            page,
            group_id=group_id,
            asset_type=asset_type,
            band=band or None,
            ra_deg=ra_deg,
            dec_deg=dec_deg,
            radius_deg=radius_deg,
            tags=tags,
            facility=facility,
            target_name=target_name,
            obs_mjd_min=obs_mjd_min,
            obs_mjd_max=obs_mjd_max,
            allow_download=allow_download,
            allow_copy=allow_copy,
            allow_model_summary=allow_model_summary,
            allow_model_rows=allow_model_rows,
        )


@router.get("/index", response_model=CatalogIndexResponse)
def catalog_index(
    context: Context, group_id: UUID | None = None, asset_type: AssetType | None = None
):
    store, user = context
    with store.access(user, "directory") as db:
        return store.lightweight_index(db, user, group_id=group_id, asset_type=asset_type)


@router.get("/facets", response_model=CatalogFacets)
def catalog_facets(context: Context):
    store, user = context
    with store.access(user, "facets") as db:
        return store.facets(db)


@router.post("/resolve-target", response_model=TargetResolveResult)
def resolve_target(payload: TargetResolveInput, context: Context):
    store, user = context
    with store.access(user, "resolve_target"):
        res = SimbadService(timeout=15.0).query(payload.target_name)
    if (
        res.status == "success"
        and res.data is not None
        and res.data.ra_deg is not None
        and res.data.dec_deg is not None
    ):
        return TargetResolveResult(
            target_name=payload.target_name,
            main_id=res.data.main_id,
            ra_deg=round(float(res.data.ra_deg) % 360.0, 6),
            dec_deg=round(float(res.data.dec_deg), 6),
            otype=res.data.otype,
            sp_type=res.data.sp_type,
            source_url=res.source.url,
        )
    if res.status in {"not_found", "ambiguous"} or (
        res.status == "success" and res.data is not None
    ):
        raise ServiceError(
            404,
            "target_not_found",
            f"未在 SIMBAD 解析到「{payload.target_name}」的精确坐标，请手动填写 RA/Dec。",
        )
    raise ServiceError(
        503,
        "simbad_unavailable",
        res.error.message if res.error else "SIMBAD 天体解析暂不可用，请手动输入坐标。",
    )


@router.post("/groups", response_model=CatalogGroup, status_code=201)
@admin_router.post("/groups", response_model=CatalogGroup, status_code=201)
def create_group(payload: CatalogGroupCreate, context: Context):
    store, user = context
    with store.access(user, "create_group") as db:
        return store.create_group(db, user, payload.name)


@router.patch("/groups/{group_id}", response_model=CatalogGroup)
def rename_group(group_id: UUID, payload: CatalogGroupCreate, context: Context):
    store, user = context
    with store.access(user, "rename_group", group_id) as db:
        return store.rename_group(db, user, group_id, payload.name)


@router.delete("/groups/{group_id}", status_code=204)
def delete_group(group_id: UUID, context: Context):
    store, user = context
    with store.access(user, "delete_group", group_id) as db:
        store.delete_group(db, user, group_id)
    return Response(status_code=204)


@router.post("/inspect", response_model=CatalogInspectResponse)
@router.post("/groups/{group_id}/inspect", response_model=CatalogInspectResponse)
def inspect(
    context: Context,
    file: Annotated[UploadFile, File()],
    group_id: UUID | None = None,
):
    store, user = context
    with store.access(user, "inspect", group_id) as db:
        store.require_admin(db, user)
        name, raw = _read_file(file)
        return inspect_asset_bytes(raw, name)


@router.post("/publish", response_model=CatalogDetail)
def publish(
    context: Context,
    file: Annotated[UploadFile, File()],
    metadata: Annotated[Json[CatalogPublish], Form()],
):
    store, user = context
    payload = metadata
    with store.access(user, "publish", payload.group_id) as db:
        store.require_admin(db, user)
        filename, raw = _read_file(file)
        table = None
        coordinates = None
        sky_center = None
        preview_payload = None
        if payload.asset_type == "catalog":
            description, table, coordinates = prepare_version(payload, filename, raw)
        elif payload.asset_type == "spectrum":
            description, preview_payload, sky_center = prepare_spectrum_version(
                payload, filename, raw
            )
        else:
            description, sky_center = prepare_image_version(payload, filename, raw)
    # Recheck admin privilege after parsing and persist version atomically.
    with store.access(user, "publish_commit", payload.group_id) as db:
        return store.publish(
            db,
            user,
            payload,
            description,
            table=table,
            coordinates=coordinates,
            raw=raw,
            sky_center=sky_center,
            preview_payload=preview_payload,
        )


@router.post("/search/compile")
def search_compile(payload: CatalogSearchCompile, context: Context):
    return compile_search_sql(*context, payload)


@router.post("/region/columns")
def region_columns(payload: CatalogLocator, context: Context):
    return catalog_columns(*context, payload)


@router.post("/region", response_model=list[CatalogRegionItem])
def regional_search(payload: CatalogRegionSearch, context: Context):
    return region_search(*context, payload)


def _match_details(store, db, user, match):
    return [
        store.detail(db, user, side.catalog_id, side.version) for side in (match.left, match.right)
    ]


@router.post("/match", response_model=CatalogMatchResult)
def match(payload: CatalogMatchRequest, context: Context):
    store, user = context
    with store.access(user, "crossmatch_left", payload.left.catalog_id, payload.left.version) as db:
        details = _match_details(store, db, user, payload)
        _, page, _ = crossmatch(db, details, payload)
        store.audit(
            db, user, payload.right.catalog_id, payload.right.version, "crossmatch_right", "ok"
        )
        return page


@router.post("/match/export")
def match_export(payload: CatalogMatchExport, context: Context):
    store, user = context
    match_request = payload.match
    with store.access(
        user, "crossmatch_export_left", match_request.left.catalog_id, match_request.left.version
    ) as db:
        details = _match_details(store, db, user, match_request)
        require_permission(details, "allow_download")
        table, _, metadata = crossmatch(db, details, match_request)
        store.audit(
            db,
            user,
            match_request.right.catalog_id,
            match_request.right.version,
            "crossmatch_export_right",
            "ok",
        )
        return _attachment(export_bundle(table, payload.format, metadata), "crossmatch.zip")


@router.post("/match/copy", response_model=AnalysisDataset)
def match_copy(payload: CatalogMatchCopy, context: Context, tenant: Service):
    store, user = context
    match_request = payload.match
    with store.access(
        user, "crossmatch_copy_left", match_request.left.catalog_id, match_request.left.version
    ) as db:
        details = _match_details(store, db, user, match_request)
        require_permission(details, "allow_copy")
        table, _, metadata = crossmatch(db, details, match_request)
        store.audit(
            db,
            user,
            match_request.right.catalog_id,
            match_request.right.version,
            "crossmatch_copy_right",
            "ok",
        )
        return copy_to_project(
            tenant,
            payload.project_id,
            "天文数据库交叉匹配",
            table,
            metadata,
            conversation_id=payload.conversation_id,
        )


def _multi_match_details(store, db, user, match):
    return [
        store.detail(db, user, side.catalog_id, side.version)
        for side in (match.primary, *match.secondaries)
    ]


def _audit_multi_secondaries(store, db, user, match, action):
    for side in match.secondaries:
        store.audit(db, user, side.catalog_id, side.version, action, "ok")


@router.post("/match/multi", response_model=CatalogMultiMatchResult)
def match_multi(payload: CatalogMultiMatchRequest, context: Context):
    store, user = context
    with store.access(
        user, "crossmatch_left", payload.primary.catalog_id, payload.primary.version
    ) as db:
        details = _multi_match_details(store, db, user, payload)
        _, page, _ = crossmatch_multi(db, details, payload)
        _audit_multi_secondaries(store, db, user, payload, "crossmatch_right")
        return page


@router.post("/match/multi/export")
def match_multi_export(payload: CatalogMultiMatchExport, context: Context):
    store, user = context
    req = payload.match
    with store.access(
        user, "crossmatch_export_left", req.primary.catalog_id, req.primary.version
    ) as db:
        details = _multi_match_details(store, db, user, req)
        require_permission(details, "allow_download")
        table, _, metadata = crossmatch_multi(db, details, req)
        _audit_multi_secondaries(store, db, user, req, "crossmatch_export_right")
        return _attachment(export_bundle(table, payload.format, metadata), "crossmatch_multi.zip")


@router.post("/match/multi/copy", response_model=AnalysisDataset)
def match_multi_copy(payload: CatalogMultiMatchCopy, context: Context, tenant: Service):
    store, user = context
    req = payload.match
    with store.access(
        user, "crossmatch_copy_left", req.primary.catalog_id, req.primary.version
    ) as db:
        details = _multi_match_details(store, db, user, req)
        require_permission(details, "allow_copy")
        table, _, metadata = crossmatch_multi(db, details, req)
        _audit_multi_secondaries(store, db, user, req, "crossmatch_copy_right")
        return copy_to_project(
            tenant, payload.project_id, "天文数据库多表交叉匹配", table, metadata
        )


@router.post("/from-project-table", response_model=CatalogDetail)
def publish_from_project_table(payload: CatalogFromProjectTable, context: Context, tenant: Service):
    store, user = context
    return publish_project_table(store, tenant, user, payload)


@router.get("/{catalog_id}", response_model=CatalogDetail)
def catalog(catalog_id: UUID, context: Context, version: Version | None = None):
    store, user = context
    with store.access(user, "detail", catalog_id, version) as db:
        result = store.detail(db, user, catalog_id, version)
        if version is None:
            store.audit(db, user, catalog_id, result.data.version, "detail_version", "ok")
        return result


@router.patch("/{catalog_id}", response_model=CatalogDetail)
def update_metadata(catalog_id: UUID, payload: CatalogAssetUpdate, context: Context):
    store, user = context
    with store.access(user, "update_metadata", catalog_id) as db:
        return store.update_metadata(db, user, catalog_id, payload)


@router.post("/{catalog_id}/order", status_code=204)
def reorder_catalog(catalog_id: UUID, payload: CatalogReorder, context: Context):
    store, user = context
    with store.access(user, "catalog_reorder", catalog_id) as db:
        store.reorder(db, user, catalog_id, payload)
    return Response(status_code=204)


@router.put("/{catalog_id}/policy", response_model=CatalogDetail)
def set_policy(catalog_id: UUID, policy: CatalogPolicy, context: Context):
    store, user = context
    with store.access(user, "change_policy", catalog_id) as db:
        return store.change_policy(db, user, catalog_id, policy)


@router.post("/{catalog_id}/archive", status_code=204)
def archive(catalog_id: UUID, context: Context):
    store, user = context
    with store.access(user, "archive", catalog_id) as db:
        store.archive(db, user, catalog_id)
    return Response(status_code=204)


def _load_or_rebuild_spectrum_preview(store: CatalogStore, detail: CatalogDetail) -> dict:
    preview = store.get_preview_json(detail.data.sha256)
    if preview is not None:
        return preview
    raw = store.original(detail.data.sha256)
    spec_meta = detail.data.spectrum_meta or {}

    class _CompatPayload:
        expected_sha256 = detail.data.sha256
        hdu_index = detail.data.hdu_index
        wavelength_column = spec_meta.get("wavelength_column")
        flux_column = spec_meta.get("flux_column")
        error_column = None
        redshift = spec_meta.get("redshift")
        icrs_ra = detail.entry.icrs_ra
        icrs_dec = detail.entry.icrs_dec
        radius_deg = detail.entry.radius_deg
        obs_mjd = detail.entry.obs_mjd

    _, preview, _ = prepare_spectrum_version(_CompatPayload(), detail.data.filename, raw)
    store.put_preview_json(detail.data.sha256, preview)
    return preview


@router.get("/{catalog_id}/spectrum", response_model=SpectrumPreviewResponse)
def spectrum_preview(catalog_id: UUID, context: Context, version: Version | None = None):
    store, user = context
    with store.access(user, "spectrum_preview", catalog_id, version) as db:
        detail = store.detail(db, user, catalog_id, version)
        if detail.entry.asset_type != "spectrum":
            raise ServiceError(422, "catalog_not_spectrum", "该数据资产不是一维光谱。")
        preview = _load_or_rebuild_spectrum_preview(store, detail)
        return SpectrumPreviewResponse(
            reference=CatalogLocator(catalog_id=detail.entry.id, version=detail.data.version),
            wavelength=preview["wavelength"],
            flux=preview["flux"],
            error=preview.get("error"),
            wavelength_unit=preview.get("wavelength_unit") or "Angstrom",
            flux_unit=preview.get("flux_unit") or "",
            redshift=preview.get("redshift"),
            header_cards=preview.get("header_cards") or detail.data.header_cards,
            spectral_lines=list(STANDARD_SPECTRAL_LINES),
        )


@router.get("/{catalog_id}/image-preview")
def image_preview(
    catalog_id: UUID,
    context: Context,
    version: Version | None = None,
    interval: ImageInterval = "zscale",
    stretch: ImageStretch = "asinh",
    cmap: ImageColormap = "gray",
    invert: bool = False,
):
    store, user = context
    with store.access(user, "image_preview", catalog_id, version) as db:
        detail = store.detail(db, user, catalog_id, version)
        if detail.entry.asset_type != "image":
            raise ServiceError(422, "catalog_not_image", "该数据资产不是二维 FITS 图像。")
        cache_key = f"hdu{detail.data.hdu_index or 0}_{interval}_{stretch}_{cmap}_{int(invert)}"
        png_bytes = store.cached_image_png(
            detail.data.sha256,
            cache_key,
            lambda: render_fits_image_png(
                store.original(detail.data.sha256),
                detail.data.hdu_index,
                interval=interval,
                stretch=stretch,
                cmap=cmap,
                invert=invert,
            ),
        )
        return Response(
            png_bytes,
            media_type="image/png",
            headers={
                "Cache-Control": "private, max-age=300",
                "X-Content-Type-Options": "nosniff",
            },
        )


@router.post("/{catalog_id}/preview", response_model=CatalogPreview)
def preview(catalog_id: UUID, payload: CatalogQueryInput, version: Version, context: Context):
    _first_page(payload.offset)
    store, user = context
    with store.access(user, "query", catalog_id, version) as db:
        detail = store.detail(db, user, catalog_id, version)
        return read_selection(db, detail, resolve_query(detail, payload), preview=True)


@router.post("/{catalog_id}/query", response_model=CatalogResult)
def query(catalog_id: UUID, payload: CatalogQueryInput, version: Version, context: Context):
    store, user = context
    with store.access(user, "query", catalog_id, version) as db:
        detail = store.detail(db, user, catalog_id, version)
        return read_selection(db, detail, resolve_query(detail, payload))


@router.get("/{catalog_id}/original")
def original(catalog_id: UUID, version: Version, context: Context):
    store, user = context
    with store.access(user, "download_original", catalog_id, version) as db:
        detail = store.detail(db, user, catalog_id, version)
        require_permission([detail], "allow_download")
        return _attachment(
            store.original(detail.data.sha256), detail.data.filename, "application/octet-stream"
        )


@router.post("/region/export")
def region_export(payload: CatalogRegionExport, context: Context):
    store, user = context
    return _attachment(export_region(store, user, payload), "region-search.zip")


@router.post("/{catalog_id}/export")
def export(catalog_id: UUID, payload: CatalogExport, version: Version, context: Context):
    store, user = context
    with store.access(user, "export", catalog_id, version) as db:
        detail = store.detail(db, user, catalog_id, version)
        require_permission([detail], "allow_download")
        result = read_selection(db, detail, resolve_query(detail, payload.query), all_rows=True)
        zipped = export_bundle(
            result_table(detail, result), payload.format, provenance(detail, result)
        )
        return _attachment(zipped, f"{detail.entry.key}-v{version}.zip")


@router.post("/{catalog_id}/copy", response_model=AnalysisDataset)
def copy(
    catalog_id: UUID, payload: CatalogCopy, version: Version, context: Context, tenant: Service
):
    return copy_catalog(catalog_id, payload, version, context, tenant)


def copy_catalog(catalog_id, payload, version, context, tenant, *, for_model=False):
    store, user = context
    with store.access(user, "copy", catalog_id, version) as db:
        detail = store.detail(db, user, catalog_id, version)
        require_permission([detail], "allow_copy")
        if for_model:
            require_permission([detail], "allow_model_summary")
            require_permission([detail], "allow_model_rows")
        if detail.entry.asset_type == "spectrum":
            preview = _load_or_rebuild_spectrum_preview(store, detail)
            table = spectrum_preview_to_parsed_table(detail, preview)
            meta = {
                "catalog_id": str(detail.entry.id),
                "version": detail.data.version,
                "asset_type": "spectrum",
                "institution": detail.data.institution,
                "source_table": detail.data.source_table,
                "citation": detail.data.citation,
                "coverage": detail.data.coverage,
                "source_sha256": detail.data.sha256,
            }
            return copy_to_project(
                tenant,
                payload.project_id,
                detail.entry.name,
                table,
                meta,
                conversation_id=payload.conversation_id,
            )
        if detail.entry.asset_type != "catalog":
            raise ServiceError(
                422,
                "catalog_copy_unsupported",
                "FITS 图像暂不支持作为表格复制到项目对话，请直接下载原始 FITS 文件。",
            )
        if payload.query is None:
            raise ServiceError(422, "catalog_query_required", "星表复制到项目对话需指定查询条件。")
        result = read_selection(db, detail, resolve_query(detail, payload.query), all_rows=True)
        return copy_to_project(
            tenant,
            payload.project_id,
            detail.entry.name,
            result_table(detail, result),
            provenance(detail, result),
            conversation_id=payload.conversation_id,
        )


def _match_preview(page, schema):
    return schema(
        **page.model_dump(),
        preview_limit=50,
        returned_rows=len(page.rows),
        has_more=page.total_rows > len(page.rows),
    )


@router.post("/preview/match", response_model=MatchPreview)
def preview_match(payload: CatalogMatchRequest, context: Context):
    _first_page(payload.offset)
    return _match_preview(match(payload, context), MatchPreview)


@router.post("/preview/match/multi", response_model=MultiMatchPreview)
def preview_match_multi(payload: CatalogMultiMatchRequest, context: Context):
    _first_page(payload.offset)
    return _match_preview(match_multi(payload, context), MultiMatchPreview)


@router.post("/preview/position-match", response_model=PositionPreview)
def preview_position_match(payload: CatalogPositionRequest, context: Context):
    _first_page(payload.offset)
    store, user = context
    with store.access(user, "catalog_position_match") as db:
        ref = payload.reference
        detail = store.detail(db, user, ref.catalog_id, ref.version)
        return match_positions(db, detail, payload, preview=True)
