"""Authorized queries, exports and analysis handoff for shared astronomy tables."""

import io
import json
import math
import re
import threading
import zipfile
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from uuid import NAMESPACE_URL, uuid5

from psycopg import sql

from astroagent.catalog_formats import shared_export
from astroagent.catalog_query import parse_catalog_statement
from astroagent.catalog_schemas import (
    MAX_CATALOG_ROWS,
    MAX_CATALOG_UPLOAD_BYTES,
    CatalogCoordinates,
    CatalogFromProjectTable,
    CatalogLocator,
    CatalogMatchResult,
    CatalogPolicy,
    CatalogPreview,
    CatalogPublish,
    CatalogQuery,
    CatalogRegionItem,
    CatalogRegionPreview,
    CatalogResult,
)
from astroagent.errors import ServiceError
from astroagent.table_io import ParsedTable, export_table_bytes, parse_table_bytes, sha256_hex
from astroagent.table_ops import _build_skycoord, run_crossmatch
from astroagent.table_schemas import (
    MAX_TABLE_COLUMNS,
    CrossmatchOperatorRequest,
    TableColumnMeta,
    TableLineage,
)

MATCH_MAX_ROWS = 1000
_MATCH_SLOTS = threading.BoundedSemaphore(1)
_COMPARISONS = {token: sql.SQL(token) for token in ("=", "!=", "<", "<=", ">", ">=")}
_NUMERIC_CELL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?\Z")


def _invalid(message, code="catalog_query_invalid"):
    return ServiceError(422, code, message)


def require_permission(details, permission):
    if any(not getattr(detail.entry.policy, permission) for detail in details):
        raise ServiceError(403, "catalog_action_denied", "数据发布策略未授权此操作。")


def prepare_version(payload, filename, raw, *, table=None):
    if sha256_hex(raw) != payload.expected_sha256:
        raise ServiceError(409, "catalog_upload_changed", "文件与预检结果不同，请重新检查。")
    if table is None:
        table = parse_table_bytes(
            raw,
            filename,
            hdu_index=payload.hdu_index,
            max_rows=MAX_CATALOG_ROWS,
            max_bytes=MAX_CATALOG_UPLOAD_BYTES,
        )
    for index, column in enumerate(table.columns):
        if column.kind in {"integer", "number"} and any(
            row[index] is not None and not _NUMERIC_CELL.fullmatch(row[index].strip())
            for row in table.rows
        ):
            table.columns[index] = column.model_copy(update={"kind": "text"})
    if any(cell and "\x00" in cell for row in table.rows for cell in row):
        raise _invalid("表格内容含有不可保存的空字符。")
    columns = {column.name: (index, column) for index, column in enumerate(table.columns)}
    if payload.source_id_column not in columns:
        raise _invalid("请选择原表源编号列。")
    id_index, id_meta = columns[payload.source_id_column]
    if any(not row[id_index] for row in table.rows):
        raise _invalid("原表源编号列不能包含空值。")
    table.columns[id_index] = id_meta.model_copy(update={"kind": "identifier"})
    coordinates = [(None, None)] * len(table.rows)
    if payload.coordinates:
        coords = payload.coordinates
        if table.coordinate_frame and table.coordinate_frame.strip().lower() != coords.frame:
            raise _invalid("登记的坐标系与原文件的坐标系不同。")
        if table.ref_epoch and coords.reference_epoch and table.ref_epoch != coords.reference_epoch:
            raise _invalid("登记的历元与原文件的历元不同。")
        for field in (coords.longitude, coords.latitude):
            if field not in columns or columns[field][1].kind not in {"integer", "number"}:
                raise _invalid("请登记两个数值坐标字段。")
            unit = (columns[field][1].unit or "").lower()
            if unit not in {"", "deg", "degree", "degrees"}:
                raise _invalid("共享星表的登记坐标须以度为单位。")
            index = columns[field][0]
            table.columns[index] = table.columns[index].model_copy(update={"unit": "deg"})
        if coords.longitude == coords.latitude:
            raise _invalid("经度和纬度须使用不同字段。")
        sky, mask = _build_skycoord(table, coords.longitude, coords.latitude, coords.frame, "deg")
        if sky is None:
            raise _invalid("坐标字段没有有效坐标。")
        icrs = sky.icrs
        position_rows = iter(zip(icrs.ra.deg.tolist(), icrs.dec.deg.tolist(), strict=True))
        coordinates = [next(position_rows) if valid else (None, None) for valid in mask]
        if not mask.all():
            table.warnings = [*(table.warnings or []), "缺失或无效坐标的记录不参加天区查询。"]
    metadata = payload.model_dump(
        mode="json",
        include={
            "institution",
            "source_table",
            "citation",
            "source_url",
            "collected_on",
            "coverage",
            "source_id_column",
            "coordinates",
        },
    )
    metadata.update(
        filename=filename,
        format=table.format,
        row_count=len(table.rows),
        columns=[column.model_dump(mode="json") for column in table.columns],
        coordinate_frame=payload.coordinates.frame.upper()
        if payload.coordinates
        else table.coordinate_frame,
        reference_epoch=(payload.coordinates.reference_epoch if payload.coordinates else None)
        or table.ref_epoch,
        warnings=table.warnings or [],
    )
    return metadata, table, coordinates


def resolve_query(detail, request):
    if request.statement is not None:
        return parse_catalog_statement(
            request.statement, detail.entry.key, detail.data, request.offset
        )
    return request.query


def _column(columns, name):
    if name not in columns:
        available = ", ".join(list(columns)[:32])
        raise _invalid(f"此版本没有字段「{name}」，可用字段：{available}。")
    return columns[name]


def _expression(index, column):
    cell = sql.SQL("(cells ->> {})").format(sql.Literal(index))
    if column.kind in {"integer", "number"}:
        return sql.SQL("({})::numeric").format(cell)
    return sql.SQL('({}) COLLATE "C"').format(cell)


def _sky_bounds(cone):
    dec, radius = cone.dec_deg, cone.radius_deg
    bottom, top = max(-90.0, dec - radius), min(90.0, dec + radius)
    if bottom == -90 or top == 90:
        ranges = [(0, 360)]
    else:
        cr = math.radians(radius)
        half = math.degrees(math.asin(min(1.0, math.sin(cr) / math.cos(math.radians(dec))))) + 1e-10
        left, right = cone.ra_deg - half, cone.ra_deg + half
        ranges = (
            [(0, right), (left + 360, 360)]
            if left < 0
            else [(left, 360), (0, right - 360)]
            if right > 360
            else [(left, right)]
        )
    sql_box = sql.SQL("point(icrs_ra,icrs_dec) <@ box(point(%s,%s),point(%s,%s))")
    params = [value for left, right in ranges for value in (left, bottom, right, top)]
    return sql.SQL("({})").format(sql.SQL(" OR ").join([sql_box] * len(ranges))), params


def _condition(columns, condition):
    index, column = _column(columns, condition.column)
    expression = _expression(index, column)
    if condition.operator in {"is_null", "is_not_null"}:
        operator = sql.SQL("IS NULL" if condition.operator == "is_null" else "IS NOT NULL")
        return sql.SQL("{} {}").format(expression, operator), []
    values = (
        [condition.value, condition.value_max]
        if condition.operator == "between"
        else [condition.value]
    )
    if column.kind in {"integer", "number"}:
        if condition.operator == "contains":
            raise _invalid(f"字段「{column.name}」只支持数值比较。")
        try:
            values = [Decimal(str(value)) for value in values]
            if any(
                not value.is_finite() or (value and not -400 <= value.adjusted() <= 400)
                for value in values
            ):
                raise InvalidOperation
        except (InvalidOperation, ValueError) as exc:
            raise _invalid(f"字段「{column.name}」需要有效数值。") from exc
    elif column.kind == "boolean":
        values = [str(values[0]).lower()]
        if values[0] not in {"true", "false"} or condition.operator not in {"=", "!="}:
            raise _invalid(f"字段「{column.name}」只支持比较真或假。")
        expression = sql.SQL("lower({})").format(expression)
    elif not all(isinstance(value, str) and "\x00" not in value for value in values):
        raise _invalid(f"字段「{column.name}」需要文本或原始源编号。")
    if condition.operator == "between":
        if values[0] > values[1]:
            raise _invalid("区间下界须小于或等于上界。")
        return sql.SQL("{} BETWEEN %s AND %s").format(expression), values
    if condition.operator == "contains":
        return sql.SQL("strpos({},%s)>0").format(expression), values
    return sql.SQL("{} {} %s").format(expression, _COMPARISONS[condition.operator]), values


def _read_selection_core(
    db, detail, query, *, all_rows=False, row_cap=None, preview=False, random_order=False
):
    if detail.entry.asset_type != "catalog":
        raise _invalid("该资产不是星表数据，无法执行表格查询。", "catalog_not_table")
    columns = {column.name: (index, column) for index, column in enumerate(detail.data.columns)}
    if query.columns and len(set(query.columns)) != len(query.columns):
        raise _invalid("查询列不能重复。")
    selected = [_column(columns, name) for name in query.columns or columns]
    clauses = [sql.SQL("dataset_id=%s AND version=%s")]
    params = [detail.entry.id, detail.data.version]
    for condition in query.conditions:
        clause, values = _condition(columns, condition)
        clauses.append(clause)
        params.extend(values)
    if query.cone:
        if not detail.data.coordinates:
            raise _invalid("该版本没有可用坐标定义。", "catalog_coordinates_unavailable")
        cone = query.cone
        bound, values = _sky_bounds(cone)
        clauses.append(bound)
        params.extend(values)
        clauses.append(
            sql.SQL(
                "icrs_ra IS NOT NULL AND icrs_dec BETWEEN %s AND %s AND "
                "power(sin(radians(icrs_dec-%s)/2),2) + "
                "cos(radians(icrs_dec))*cos(radians(%s))*power(sin(radians(icrs_ra-%s)/2),2) "
                "<= power(sin(radians(%s)/2),2)"
            )
        )
        params.extend(
            [
                max(-90.0, cone.dec_deg - cone.radius_deg),
                min(90.0, cone.dec_deg + cone.radius_deg),
                cone.dec_deg,
                cone.dec_deg,
                cone.ra_deg,
                cone.radius_deg,
            ]
        )
    source = sql.SQL(" FROM astronomy_catalog.rows WHERE ") + sql.SQL(" AND ").join(clauses)
    order = sql.SQL("random()" if random_order else "ordinal")
    if query.order_by:
        direction = sql.SQL("DESC" if query.descending else "ASC")
        order = sql.SQL("{} {} NULLS LAST, ordinal").format(
            _expression(*_column(columns, query.order_by)),
            direction,
        )
    if preview:
        if query.offset:
            raise _invalid("预览只支持从首行开始。")
        size = min(50, query.row_limit)
        probe = min(51, query.row_limit)
        items = db.execute(
            sql.SQL("SELECT cells") + source + sql.SQL(" ORDER BY {} LIMIT %s").format(order),
            [*params, probe],
        ).fetchall()
        rows = [[item["cells"][i] for i, _ in selected] for item in items[:size]]
        return CatalogPreview(
            reference=CatalogLocator(catalog_id=detail.entry.id, version=detail.data.version),
            query=query.model_copy(update={"page_size": size}),
            columns=[column for _, column in selected],
            rows=rows,
            returned_rows=len(rows),
            total_rows=len(rows) if len(items) < probe else None,
            preview_limit=size,
            has_more=len(items) > size,
            limit_reached=len(rows) == query.row_limit,
        )
    total = db.execute(sql.SQL("SELECT count(*) AS count") + source, params).fetchone()["count"]
    limit = (
        total
        if (all_rows and "row_limit" not in query.model_fields_set)
        else min(total, query.row_limit)
    )
    if row_cap is not None and limit > row_cap:
        raise _invalid(f"每侧最多匹配 {row_cap} 行，请缩小范围或设置行数上限。")
    offset = 0 if all_rows else query.offset
    count = max(0, limit - offset) if all_rows else max(0, min(query.page_size, limit - offset))
    items = (
        db.execute(
            sql.SQL("SELECT cells")
            + source
            + sql.SQL(" ORDER BY {} LIMIT %s OFFSET %s").format(order),
            [*params, count, offset],
        ).fetchall()
        if count
        else []
    )
    return CatalogResult(
        reference=CatalogLocator(catalog_id=detail.entry.id, version=detail.data.version),
        query=query,
        columns=[column for _, column in selected],
        rows=[[item["cells"][index] for index, _ in selected] for item in items],
        total_rows=total,
        truncated=total > query.row_limit,
    )


def export_region(store, user, request):
    if len({(item.catalog_id, item.version) for item in request.catalogs}) != len(request.catalogs):
        raise _invalid("请勿重复选择同一星表版本。")
    # 先检查全部权限：任何一张表不允许下载，就整体拒绝，且不读取任何数据。
    for item in request.catalogs:
        with store.access(user, "export", item.catalog_id, item.version) as db:
            detail = store.detail(db, user, item.catalog_id, item.version)
            require_permission([detail], "allow_download")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for item in request.catalogs:
            with store.access(user, "export", item.catalog_id, item.version) as db:
                detail = store.detail(db, user, item.catalog_id, item.version)
                query = CatalogQuery(
                    cone=request.cone,
                    columns=item.columns,
                    row_limit=MAX_CATALOG_ROWS,
                    conditions=request.conditions.get(str(item.catalog_id), []),
                    search=_region_search_for(request, item),
                )
                result = read_selection(db, detail, query, all_rows=True)
                inner = export_bundle(
                    result_table(detail, result), request.format, provenance(detail, result)
                )
                folder = f"{detail.entry.key}-v{item.version}"
            with zipfile.ZipFile(io.BytesIO(inner)) as source:
                for name in source.namelist():
                    bundle.writestr(f"{folder}/{name}", source.read(name))
    return buffer.getvalue()


def region_search(store, user, request, *, model=False, preview=False):
    item_class = CatalogRegionPreview if preview else CatalogRegionItem
    items = []
    statuses = {
        "catalog_not_found": "unavailable",
        "catalog_not_table": "unavailable",
        "catalog_coordinates_unavailable": "invalid_coordinates",
        "catalog_timeout": "timeout",
    }
    if model:
        statuses["catalog_action_denied"] = "unavailable"
    if len({(item.catalog_id, item.version) for item in request.catalogs}) != len(request.catalogs):
        raise _invalid("请勿重复选择同一星表版本。")
    for reference in request.catalogs:
        try:
            with store.access(user, "region_query", reference.catalog_id, reference.version) as db:
                detail = store.detail(db, user, reference.catalog_id, reference.version)
                if model:
                    require_permission([detail], "allow_model_summary")
                query = CatalogQuery(
                    cone=request.cone,
                    row_limit=MAX_CATALOG_ROWS if preview else 50,
                    offset=50 if model and not detail.entry.policy.allow_model_rows else 0,
                    conditions=(getattr(request, "conditions", None) or {}).get(
                        str(reference.catalog_id), []
                    ),
                    search=_region_search_for(request, reference),
                )
                result = read_selection(db, detail, query, preview=preview)
                item = item_class(reference=reference, result=result, status="success")
        except ServiceError as exc:
            if exc.error.code not in statuses:
                raise
            item = item_class(reference=reference, status=statuses[exc.error.code])
        items.append(item)
    return items


def provenance(detail, result):
    return {
        "catalog_id": str(detail.entry.id),
        "version": detail.data.version,
        "institution": detail.data.institution,
        "source_table": detail.data.source_table,
        "citation": detail.data.citation,
        "source_url": str(detail.data.source_url) if detail.data.source_url else None,
        "coverage": detail.data.coverage,
        "origin_query": detail.data.origin_query,
        "collected_on": detail.data.collected_on.isoformat(),
        "source_sha256": detail.data.sha256,
        "query": result.query.model_dump(mode="json", exclude={"offset", "page_size"}),
        "total_rows": result.total_rows,
        "truncated": result.truncated,
    }


def result_table(detail, result):
    # Missing-value counts describe the selected subset when materializing a result.
    columns = [
        column.model_copy(update={"missing": sum(row[i] is None for row in result.rows)})
        for i, column in enumerate(result.columns)
    ]
    return ParsedTable(
        columns,
        result.rows,
        "ecsv",
        detail.data.coordinate_frame,
        detail.data.reference_epoch,
        warnings=detail.data.warnings,
    )


def export_bundle(table, fmt, metadata):
    if fmt in {"csv", "tsv"}:
        # Keep CSV safe when opened in a spreadsheet. ECSV retains literal text.
        dangerous = {"text", "identifier", "empty"}

        def spreadsheet_cell(value):
            return (
                "'" + value if value and value.lstrip().startswith(("=", "+", "-", "@")) else value
            )

        table = replace(
            table,
            rows=[
                [
                    spreadsheet_cell(cell) if column.kind in dangerous else cell
                    for column, cell in zip(table.columns, row, strict=True)
                ]
                for row in table.rows
            ],
            columns=[
                column.model_copy(update={"name": spreadsheet_cell(column.name)})
                for column in table.columns
            ],
        )
    data, extension = shared_export(table, fmt)
    manifest = {**metadata, "result_sha256": sha256_hex(data), "returned_rows": len(table.rows)}
    with io.BytesIO() as buffer:
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr(f"result.{extension}", data)
            bundle.writestr("provenance.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        return buffer.getvalue()


def copy_to_project(tenant, project_id, name, table, metadata, *, conversation_id=None):
    if not table.rows:
        raise _invalid("没有可保存的记录。")
    origin_metadata = dict(metadata)
    if conversation_id is not None:
        conv_id = str(conversation_id)
        proj_id = str(project_id) if project_id else None
        with tenant.projects.repository.repo.connection() as proj_db:
            if proj_id:
                tenant.projects.repository._project(proj_db, proj_id)
            conv = tenant.projects.repository.repo._conversation(proj_db, conv_id)
            if conv.get("archived_at"):
                raise ServiceError(
                    409, "conversation_archived", "所选对话已归档，请先恢复或选择其他对话。"
                )
            row = proj_db.execute(
                "SELECT project_id FROM project_conversations WHERE conversation_id=?",
                (conv_id,),
            ).fetchone()
            owner_pid = row[0] if row else None
            if owner_pid != proj_id:
                raise ServiceError(
                    409,
                    "conversation_project_mismatch",
                    "所选对话不属于该项目，请重新选择项目与对话。",
                )
        origin_metadata["conversation_id"] = conv_id
    source = sha256_hex(json.dumps(origin_metadata, ensure_ascii=False, sort_keys=True).encode())
    copy_id = uuid5(NAMESPACE_URL, f"siderfolio:catalog-copy:{project_id}:{source}")
    return tenant.tables.store.save_dataset(
        dataset_id=str(copy_id),
        project_id=str(project_id) if project_id else None,
        require_conversation_project=True,
        name=name,
        source="derived",
        source_sha256=source,
        parsed=table,
        lineage=TableLineage(
            source="derived",
            origin={
                **origin_metadata,
                "copied_at": datetime.now(UTC).isoformat(),
            },
        ),
    )


def crossmatch(db, details, request, *, bulk=False, row_cap=None):
    tables, inputs, sources = [], [], []
    for side, detail in zip((request.left, request.right), details, strict=True):
        if detail.entry.asset_type != "catalog":
            raise _invalid("交叉匹配仅支持星表数据。", "catalog_not_table")
        coords = detail.data.coordinates
        if not coords:
            raise _invalid("两张星表都需登记坐标。")
        lon, lat = side.longitude or coords.longitude, side.latitude or coords.latitude
        columns = {col.name: col for col in detail.data.columns}
        if lon == lat or any(
            name not in columns
            or columns[name].kind not in {"number", "integer"}
            or columns[name].unit != "deg"
            for name in (lon, lat)
        ):
            raise _invalid("请为每张表指定不同的、单位为度的坐标列。")
        selection = side.selection.model_copy(
            update={
                "columns": list(dict.fromkeys([detail.data.source_id_column, lon, lat])),
            }
        )
        result = read_selection(
            db,
            detail,
            selection,
            all_rows=True,
            row_cap=row_cap,
        )
        table = result_table(detail, result)
        tables.append(table)
        inputs.append((lon, lat, coords.frame))
        sources.append(provenance(detail, result))
    left, right = inputs
    options = CrossmatchOperatorRequest(
        left_dataset_id=str(details[0].entry.id),
        right_dataset_id=str(details[1].entry.id),
        left_ra_col=left[0],
        left_dec_col=left[1],
        right_ra_col=right[0],
        right_dec_col=right[1],
        left_frame=left[2],
        right_frame=right[2],
        radius_arcsec=request.radius_arcsec,
        join_type="left",
    )
    if not _MATCH_SLOTS.acquire(timeout=2):
        raise ServiceError(503, "catalog_match_busy", "正在处理其他匹配请求，请稍后再试。")
    try:
        outcome = run_crossmatch(
            *tables,
            options,
            allow_empty=True,
            max_output_rows=None,
        )
    finally:
        _MATCH_SLOTS.release()
    table = outcome.derived_table
    # The result contains coordinates in each source's original reference frame.
    table.coordinate_frame = None
    table.ref_epoch = None
    for source, detail in zip(sources, details, strict=True):
        source.update(
            coordinate_frame=detail.data.coordinate_frame,
            reference_epoch=detail.data.reference_epoch,
        )
    matched = outcome.summary["matched_left_rows"]
    page = CatalogMatchResult(
        columns=table.columns,
        rows=table.rows[request.offset : request.offset + 50],
        total_rows=len(table.rows),
        matched=matched,
        unmatched=len(table.rows) - matched,
        warnings=outcome.warnings,
    )
    return (
        table,
        page,
        {
            "inputs": sources,
            "crossmatch": options.model_dump(mode="json"),
            "warnings": outcome.warnings,
            "summary": outcome.summary,
        },
    )


def _infer_band_for_table(requested: str, name: str, facility: str, column_names: set[str]) -> str:
    if requested:
        return requested
    blob = f"{name} {facility} {' '.join(sorted(column_names))}".lower()
    if any(tok in blob for tok in ("gaia", "phot_g_mean_mag", "bp_rp", "sdss", "lamost")):
        return "optical"
    if any(tok in blob for tok in ("2mass", "jmag", "hmag", "kmag")):
        return "nir"
    if any(tok in blob for tok in ("allwise", "wise", "w1mag", "w2mag")):
        return "mir"
    return ""


def publish_project_table(store, tenant, user, payload: CatalogFromProjectTable):
    """Publish an existing project space table directly to the shared astronomy catalog archive."""
    with store.access(user, "publish_project_table_prepare", payload.group_id) as db:
        store.require_admin(db, user)
    if tenant.tables is None:
        raise ServiceError(503, "table_storage_unavailable", "星表服务暂不可用。")
    ds, parsed, _ = tenant.tables.store.get_dataset_with_data(
        (str(payload.project_id) if payload.project_id else None), str(payload.dataset_id)
    )
    # copy_to_project marks catalog selections, spectra and crossmatches alike.
    if ds.source == "derived" and ds.lineage.origin.get("copied_at"):
        raise _invalid("该表来自天文数据库，无需重复转存。", "catalog_copy_republish")
    table = ParsedTable(
        columns=list(parsed.columns),
        rows=[list(row) for row in parsed.rows],
        format=parsed.format,
        coordinate_frame=parsed.coordinate_frame,
        ref_epoch=parsed.ref_epoch,
        header_meta=dict(parsed.header_meta or {}),
        warnings=list(parsed.warnings or []),
    )
    if not table.rows:
        raise _invalid("数据表为空，无法转存为星表。")
    if len(table.rows) > MAX_CATALOG_ROWS:
        raise _invalid(f"数据表超过 {MAX_CATALOG_ROWS} 行上限，请先筛选后再转存。")

    name_index = {col.name.casefold(): (idx, col.name) for idx, col in enumerate(table.columns)}

    # Resolve non-empty source identifier column or synthesize row IDs.
    identifier: str | None = None
    if payload.source_id_column:
        match = name_index.get(payload.source_id_column.casefold())
        if match is None:
            raise _invalid(f"数据表中不存在源编号列「{payload.source_id_column}」。")
        col_idx, col_name = match
        if any(not row[col_idx] for row in table.rows):
            raise _invalid(f"源编号列「{col_name}」包含空值，请换用其他标识列或留空自动生成。")
        identifier = col_name
    else:
        for candidate in ("source_id", "objid", "designation", "hip", "id", "c_2mass", "allwise"):
            match = name_index.get(candidate)
            if match is not None:
                col_idx, col_name = match
                if all(row[col_idx] for row in table.rows):
                    identifier = col_name
                    break
    if identifier is None:
        if len(table.columns) >= MAX_TABLE_COLUMNS:
            raise ServiceError(422, "catalog_source_id_required", "请在查询结果中指定源编号字段。")
        identifier = "import_row_id"
        existing_fold = {c.name.casefold() for c in table.columns}
        while identifier.casefold() in existing_fold:
            identifier = "_" + identifier
        table.columns.append(TableColumnMeta(name=identifier, kind="identifier"))
        for number, row in enumerate(table.rows, 1):
            row.append(str(number))
        table.warnings = [*(table.warnings or []), "原表缺少非空源编号列，已附加导入行号。"]
        name_index[identifier.casefold()] = (len(table.columns) - 1, identifier)

    # Resolve sky coordinates (strict when user-specified, best-effort when auto-detected).
    coords: CatalogCoordinates | None = None
    if (payload.ra_column is None) != (payload.dec_column is None):
        raise _invalid("请成对指定赤经、赤纬字段。")
    frame_raw = (table.coordinate_frame or "icrs").strip().lower()
    if payload.ra_column and payload.dec_column:
        ra_match = name_index.get(payload.ra_column.casefold())
        dec_match = name_index.get(payload.dec_column.casefold())
        if ra_match is None or dec_match is None:
            raise _invalid("指定的赤经或赤纬列不存在。")
        frame = frame_raw if frame_raw in {"icrs", "fk5", "galactic"} else "icrs"
        coords = CatalogCoordinates(
            longitude=ra_match[1],
            latitude=dec_match[1],
            frame=frame,
            reference_epoch=table.ref_epoch,
        )
    elif frame_raw in {"icrs", "fk5", "galactic"}:
        ra_match = next(
            (
                name_index[k]
                for k in ("ra", "raj2000", "_raj2000", "ra_icrs", "ra_deg")
                if k in name_index
            ),
            None,
        )
        dec_match = next(
            (
                name_index[k]
                for k in ("dec", "dej2000", "_dej2000", "de_icrs", "dec_icrs", "dec_deg")
                if k in name_index
            ),
            None,
        )
        if ra_match and dec_match and ra_match[1] != dec_match[1]:
            ra_meta = table.columns[ra_match[0]]
            dec_meta = table.columns[dec_match[0]]
            units_ok = all(
                (m.unit or "").lower() in {"", "deg", "degree", "degrees"}
                and m.kind in {"integer", "number"}
                for m in (ra_meta, dec_meta)
            )
            if units_ok:
                try:
                    sky, _ = _build_skycoord(table, ra_match[1], dec_match[1], frame_raw, "deg")
                    if sky is not None:
                        coords = CatalogCoordinates(
                            longitude=ra_match[1],
                            latitude=dec_match[1],
                            frame=frame_raw,
                            reference_epoch=table.ref_epoch,
                        )
                except Exception:
                    coords = None

    origin = (ds.lineage.origin if ds.lineage else {}) or {}
    origin_filename = str(origin.get("filename") or "").strip()
    clean_name = (payload.name or ds.name).strip()[:128] or "上传星表"
    if payload.key is not None:
        key = payload.key
    else:
        stem = origin_filename.rsplit(".", 1)[0] if origin_filename else clean_name
        normalized = re.sub(r"[^a-z0-9_]+", "_", stem.lower()).strip("_")
        normalized = re.sub(r"^[^a-z]+", "", normalized)[:48].strip("_")
        key = normalized if len(normalized) >= 2 else f"table_{str(ds.id).replace('-', '')[:8]}"

    header_meta = table.header_meta or {}
    target_name = (payload.target_name or str(header_meta.get("OBJECT") or "")).strip()[:128]
    facility = (payload.facility or str(header_meta.get("TELESCOP") or "")).strip()[:128]
    obs_mjd: float | None = None
    raw_mjd = header_meta.get("MJD-OBS")
    if raw_mjd is not None:
        try:
            mjd_val = float(raw_mjd)
            if math.isfinite(mjd_val):
                obs_mjd = mjd_val
        except (TypeError, ValueError):
            obs_mjd = None

    collected_on = datetime.now(UTC).date()
    raw_date = str(header_meta.get("DATE-OBS") or "").strip()[:10]
    if raw_date:
        try:
            collected_on = date.fromisoformat(raw_date)
        except ValueError:
            pass

    band = _infer_band_for_table(
        payload.band, f"{clean_name} {origin_filename}", facility, set(name_index.keys())
    )
    export_fmt = "fits" if ds.format == "fits" else "ecsv"
    raw, _, ext = export_table_bytes(table, export_fmt)
    if len(raw) > MAX_CATALOG_UPLOAD_BYTES:
        raise ServiceError(413, "catalog_file_size", "导出星表超过 25 MiB 上限，请先筛选列或行数。")
    filename = f"{key}.{ext}"

    citation_default = f"来自空间数据表：{ds.name}" + (
        f" ({origin_filename})" if origin_filename else ""
    )
    publish_payload = CatalogPublish(
        group_id=payload.group_id,
        asset_type="catalog",
        band=band,
        facility=facility,
        target_name=target_name,
        obs_mjd=obs_mjd,
        key=key,
        name=clean_name,
        description=(
            payload.description
            or f"由空间数据表「{ds.name}」一键转存（{ds.row_count} 行 × {ds.column_count} 列）"
        )[:2000],
        tags=[],
        institution=(facility or "用户导入")[:128],
        source_table=(origin_filename or ds.name)[:128],
        citation=(payload.citation or citation_default)[:1000],
        source_url=None,
        collected_on=collected_on,
        coverage=f"空间数据表 {ds.name}（{ds.row_count} 行 × {ds.column_count} 列）",
        source_id_column=identifier,
        expected_sha256=sha256_hex(raw),
        coordinates=coords,
        policy=CatalogPolicy(
            allow_download=True,
            allow_copy=True,
            allow_model_summary=True,
            allow_model_rows=True,
        ),
    )
    metadata, prepared_table, prepared_coords = prepare_version(
        publish_payload, filename, raw, table=table
    )
    metadata["origin_project_dataset"] = {
        "project_id": (str(payload.project_id) if payload.project_id else None),
        "dataset_id": str(payload.dataset_id),
        "source": ds.source,
    }
    with store.access(user, "publish_project_table_commit", payload.group_id, timeout="180s") as db:
        return store.publish(
            db,
            user,
            publish_payload,
            metadata,
            table=prepared_table,
            coordinates=prepared_coords,
            raw=raw,
        )


# ===== multi-catalog crossmatch (primary-based) =====
_MULTI_DIAG = ("match_sep_arcsec", "match_candidate_count", "match_next_sep_arcsec")


def _multi_filter_table(table, filters):
    if not filters:
        return table
    index = {col.name: i for i, col in enumerate(table.columns)}
    specs = []
    for spec in filters:
        if spec.column not in index:
            raise _invalid(f"筛选列不存在：{spec.column}")
        specs.append((index[spec.column], spec))

    def passes(row):
        for idx, spec in specs:
            raw = row[idx] if idx < len(row) else None
            if raw is None or raw == "":
                return False
            if spec.min_value is not None or spec.max_value is not None:
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    return False
                if value != value:
                    return False
                if spec.min_value is not None and value < spec.min_value:
                    return False
                if spec.max_value is not None and value > spec.max_value:
                    return False
            if spec.text_contains and spec.text_contains.lower() not in str(raw).lower():
                return False
        return True

    table.rows = [row for row in table.rows if passes(row)]
    return table


def _multi_prepare_side(db, detail, side, *, row_cap=None):
    if detail.entry.asset_type != "catalog":
        raise _invalid("交叉匹配仅支持星表数据。", "catalog_not_table")
    label = getattr(detail.entry, "name", None) or str(detail.entry.id)
    coords = detail.data.coordinates
    if not coords:
        raise _invalid(f"星表「{label}」没有登记坐标，无法参与匹配。")
    lon = side.longitude or coords.longitude
    lat = side.latitude or coords.latitude
    columns = {col.name: col for col in detail.data.columns}
    if lon == lat or any(
        name not in columns
        or columns[name].kind not in {"number", "integer"}
        or columns[name].unit != "deg"
        for name in (lon, lat)
    ):
        raise _invalid(f"请为星表「{label}」指定不同的、单位为度的坐标列。")
    extra = [*side.extra_columns, *(f.column for f in side.column_filters)]
    for name in extra:
        if name not in columns:
            raise _invalid(f"星表「{label}」中不存在列：{name}")
    selection = side.selection.model_copy(
        update={"columns": list(dict.fromkeys([detail.data.source_id_column, lon, lat, *extra]))}
    )
    result = read_selection(
        db,
        detail,
        selection,
        all_rows=True,
        row_cap=row_cap,
    )
    table = _multi_filter_table(result_table(detail, result), side.column_filters)
    return table, (lon, lat, coords.frame), provenance(detail, result), label


def crossmatch_multi(db, details, request, *, bulk=False, row_cap=None):
    from astroagent.catalog_schemas import CatalogMultiMatchResult

    sides = [request.primary, *request.secondaries]
    if len(details) != len(sides):
        raise _invalid("星表数量与请求不一致。")
    prepared = [
        _multi_prepare_side(db, detail, side, row_cap=row_cap)
        for detail, side in zip(details, sides, strict=True)
    ]
    current, (p_lon, p_lat, p_frame), _, p_label = prepared[0]
    sources = [item[2] for item in prepared]
    option_dumps, summaries, warnings, sep_columns = [], [], [], []
    per_table = [{"index": 1, "role": "primary", "catalog": p_label, "rows": len(current.rows)}]
    if not _MATCH_SLOTS.acquire(timeout=2):
        raise ServiceError(503, "catalog_match_busy", "正在处理其他匹配请求，请稍后再试。")
    try:
        for k, (side, detail, item) in enumerate(
            zip(request.secondaries, details[1:], prepared[1:], strict=True), start=2
        ):
            right_table, (r_lon, r_lat, r_frame), _, label = item
            radius = side.radius_arcsec if side.radius_arcsec is not None else request.radius_arcsec
            options = CrossmatchOperatorRequest(
                left_dataset_id=str(details[0].entry.id),
                right_dataset_id=str(detail.entry.id),
                left_ra_col=p_lon,
                left_dec_col=p_lat,
                right_ra_col=r_lon,
                right_dec_col=r_lat,
                left_frame=p_frame,
                right_frame=r_frame,
                radius_arcsec=radius,
                join_type="left",
                mode="nearest",
                right_prefix=f"t{k}_",
            )
            outcome = run_crossmatch(
                current, right_table, options, allow_empty=True, max_output_rows=None
            )
            if outcome.derived_table is None:
                raise _invalid(f"与星表「{label}」匹配失败：没有生成结果表。")
            current = outcome.derived_table
            renamed = []
            for col in current.columns:
                if col.name in _MULTI_DIAG:
                    col = col.model_copy(
                        update={"name": f"t{k}_" + col.name.removeprefix("match_")}
                    )
                renamed.append(col)
            current.columns = renamed
            sep_columns.append(f"t{k}_sep_arcsec")
            matched_k = int((outcome.summary or {}).get("matched_left_rows", 0))
            per_table.append(
                {
                    "index": k,
                    "role": "secondary",
                    "catalog": label,
                    "radius_arcsec": float(radius),
                    "matched": matched_k,
                    "rows": len(right_table.rows),
                }
            )
            warnings.extend(f"[t{k} {label}] {w}" for w in outcome.warnings)
            option_dumps.append(options.model_dump(mode="json"))
            summaries.append(outcome.summary)
    finally:
        _MATCH_SLOTS.release()
    current.coordinate_frame = None
    current.ref_epoch = None
    for source, detail in zip(sources, details, strict=True):
        source.update(
            coordinate_frame=detail.data.coordinate_frame,
            reference_epoch=detail.data.reference_epoch,
        )
    names = [c.name for c in current.columns]
    sep_idx = [names.index(n) for n in sep_columns if n in names]
    matched_all = sum(1 for row in current.rows if all(row[i] not in (None, "") for i in sep_idx))
    page = CatalogMultiMatchResult(
        columns=current.columns,
        rows=current.rows[request.offset : request.offset + 50],
        total_rows=len(current.rows),
        matched=matched_all,
        unmatched=len(current.rows) - matched_all,
        warnings=warnings,
        per_table=per_table,
    )
    return (
        current,
        page,
        {
            "inputs": sources,
            "crossmatch_mode": "primary_based_multi",
            "crossmatch": option_dumps,
            "warnings": warnings,
            "summary": summaries,
            "per_table": per_table,
        },
    )


# ===== region filters: column lookup =====
def catalog_columns(store, user, reference):
    with store.access(user, "region_query", reference.catalog_id, reference.version) as db:
        detail = store.detail(db, user, reference.catalog_id, reference.version)
        coords = getattr(detail.data, "coordinates", None)
        return {
            "catalog_id": str(reference.catalog_id),
            "version": reference.version,
            "columns": [
                c.model_dump(mode="json") for c in (getattr(detail.data, "columns", None) or [])
            ],
            "longitude": getattr(coords, "longitude", None),
            "latitude": getattr(coords, "latitude", None),
        }


# ===== unified search (v74) =====

_EQUATORIAL = ("icrs", "fk5", "fk4")
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_COMPUTED_META = {
    "_r": ("arcmin", "到检索中心的角距"),
    "_Glon": ("deg", "银经 l"),
    "_Glat": ("deg", "银纬 b"),
    "_ELON": ("deg", "黄经 λ (J2000)"),
    "_ELAT": ("deg", "黄纬 β (J2000)"),
}


def _frame_key(raw):
    s = str(raw or "icrs").lower()
    if "fk4" in s or "b1950" in s:
        return "fk4"
    if "fk5" in s or "j2000" in s:
        return "fk5"
    if "super" in s:
        return "supergalactic"
    if "gal" in s:
        return "galactic"
    if "ecl" in s:
        return "ecliptic"
    return "icrs"


def _frame_obj(key):
    from astropy.coordinates import FK4, FK5, ICRS, BarycentricMeanEcliptic, Galactic, Supergalactic

    return {
        "icrs": ICRS(),
        "fk5": FK5(equinox="J2000"),
        "fk4": FK4(equinox="B1950"),
        "galactic": Galactic(),
        "supergalactic": Supergalactic(),
        "ecliptic": BarycentricMeanEcliptic(equinox="J2000"),
    }[key]


def _parse_angle(value, frame, is_lon):
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    import astropy.units as u
    from astropy.coordinates import Angle

    degree_marked = any(ch in text for ch in "dD°")
    hours = (
        is_lon
        and frame in _EQUATORIAL
        and not degree_marked
        and (re.search(r"[hH:]", text) is not None or len(text.split()) >= 2)
    )
    try:
        return float(Angle(text, unit=u.hourangle if hours else u.deg).deg)
    except Exception:
        raise _invalid(f"无法识别坐标「{text}」，请填写度数，或时分秒 / 度分秒格式。") from None


def _to_frame(lon, lat, src, dst):
    if src == dst:
        return lon % 360.0, lat
    import astropy.units as u
    from astropy.coordinates import SkyCoord

    c = SkyCoord(lon * u.deg, lat * u.deg, frame=_frame_obj(src)).transform_to(_frame_obj(dst))
    sph = c.spherical
    return float(sph.lon.wrap_at(360 * u.deg).deg) % 360.0, float(sph.lat.deg)


def _parse_constraint(column, text):
    from astroagent.catalog_schemas import CatalogCondition

    out = []
    for part in [p.strip() for p in str(text or "").split("&") if p.strip()]:
        flat = part.replace(" ", "").upper()
        if flat in ("NULL", "=NULL"):
            out.append(CatalogCondition(column=column, operator="is_null"))
            continue
        if flat in ("!NULL", "!=NULL", "NOTNULL", "<>NULL"):
            out.append(CatalogCondition(column=column, operator="is_not_null"))
            continue
        m = re.fullmatch(rf"({_NUM})\s*\.\.\s*({_NUM})", part)
        if m:
            a, b = m.group(1), m.group(2)
            if float(a) > float(b):
                a, b = b, a
            out.append(CatalogCondition(column=column, operator="between", value=a, value_max=b))
            continue
        op, val = "=", part
        for token in ("<=", ">=", "!=", "<>", "<", ">", "="):
            if part.startswith(token):
                op = "!=" if token in ("!=", "<>") else token
                val = part[len(token) :].strip()
                break
        if not val:
            raise _invalid(f"列 {column} 的条件「{part}」缺少数值。")
        if op == "=" and re.fullmatch(rf"{_NUM}(?:\s*,\s*{_NUM})+", val):
            raise _invalid(f"列 {column}：暂不支持逗号列表「{val}」（多个值取或），请分开查询。")
        if "*" in val:
            core = val.strip("*")
            if op != "=" or not core or "*" in core:
                raise _invalid(f"列 {column}：通配符只支持 *文本* 的写法（表示包含该文本）。")
            out.append(CatalogCondition(column=column, operator="contains", value=core))
            continue
        out.append(CatalogCondition(column=column, operator=op, value=val))
    return out


def _apply_search(detail, query, search):
    from astroagent.catalog_schemas import CatalogCondition, CatalogCone

    data = detail.data
    coords = getattr(data, "coordinates", None)
    lon_col = getattr(coords, "longitude", None)
    lat_col = getattr(coords, "latitude", None)
    cat_frame = _frame_key(
        getattr(coords, "frame", None) or getattr(data, "coordinate_frame", None)
    )
    conditions = list(query.conditions or [])
    update = {}
    ctx = {
        "lon": lon_col,
        "lat": lat_col,
        "frame": cat_frame,
        "center": None,
        "computed": list(search.computed or []),
    }
    pos = search.position
    if pos is not None:
        if not lon_col or not lat_col:
            raise _invalid("该星表没有登记坐标列，无法按位置检索。")
        lon = _parse_angle(pos.lon, pos.frame, True)
        lat = _parse_angle(pos.lat, pos.frame, False)
        if not -90.0 <= lat <= 90.0:
            raise _invalid("纬度方向的坐标必须在 -90° 到 90° 之间。")
        clon, clat = _to_frame(lon, lat, pos.frame, cat_frame)
        ctx["center"] = (clon, clat)
        if pos.shape == "cone":
            update["cone"] = CatalogCone(
                ra_deg=clon, dec_deg=clat, radius_deg=min(float(pos.radius_arcmin) / 60.0, 180.0)
            )
        else:
            same = pos.frame == cat_frame or {pos.frame, cat_frame} <= {"icrs", "fk5"}
            if not same:
                raise _invalid(
                    "矩形区域目前只支持与星表相同的赤道坐标系（ICRS / FK5），其他坐标系请使用圆锥。"
                )
            width = float(pos.width_arcmin or pos.radius_arcmin)
            height = float(pos.height_arcmin or width)
            lat_lo = max(-90.0, clat - height / 120.0)
            lat_hi = min(90.0, clat + height / 120.0)
            conditions.append(
                CatalogCondition(
                    column=lat_col,
                    operator="between",
                    value=f"{lat_lo:.8f}",
                    value_max=f"{lat_hi:.8f}",
                )
            )
            edge = max(abs(lat_lo), abs(lat_hi))
            if edge < 89.999:
                half = (width / 120.0) / math.cos(math.radians(edge))
                if half < 180.0:
                    lo, hi = clon - half, clon + half
                    if lo < 0.0 or hi >= 360.0:
                        raise _invalid("矩形跨越了 0° 经线，请改用圆锥检索。")
                    conditions.append(
                        CatalogCondition(
                            column=lon_col,
                            operator="between",
                            value=f"{lo:.8f}",
                            value_max=f"{hi:.8f}",
                        )
                    )
            update["cone"] = None
    elif query.cone is not None:
        ctx["center"] = (float(query.cone.ra_deg), float(query.cone.dec_deg))
    for column, text in (search.constraints or {}).items():
        conditions.extend(_parse_constraint(column, text))
    if len(conditions) > 12:
        raise _invalid(f"筛选条件合计 {len(conditions)} 条，超过上限 12 条，请精简。")
    update["conditions"] = conditions
    if ctx["center"] is None and "_r" in ctx["computed"]:
        ctx["computed"].remove("_r")
    if ctx["computed"] and query.columns:
        cols = list(query.columns)
        for name in (lon_col, lat_col):
            if name and name not in cols:
                cols.append(name)
        update["columns"] = cols[:64]
    return query.model_copy(update=update), ctx


def _add_computed(result, ctx, query):
    wanted = [n for n in (ctx.get("computed") or []) if n in _COMPUTED_META]
    columns = list(getattr(result, "columns", None) or [])
    rows = [list(r) for r in (getattr(result, "rows", None) or [])]
    names = [getattr(c, "name", None) for c in columns]
    lon, lat = ctx.get("lon"), ctx.get("lat")
    if wanted and lon in names and lat in names:
        import astropy.units as u
        import numpy as np
        from astropy.coordinates import BarycentricMeanEcliptic, SkyCoord

        i, j = names.index(lon), names.index(lat)
        good, lons, lats = [], [], []
        for k, row in enumerate(rows):
            try:
                a, b = float(row[i]), float(row[j])
            except (TypeError, ValueError, IndexError):
                continue
            if a == a and b == b:
                good.append(k)
                lons.append(a)
                lats.append(b)
        values = {name: [None] * len(rows) for name in wanted}
        if good:
            frame = _frame_obj(ctx.get("frame") or "icrs")
            sc = SkyCoord(np.array(lons) * u.deg, np.array(lats) * u.deg, frame=frame)
            series = {}
            if "_r" in wanted and ctx.get("center"):
                center = SkyCoord(ctx["center"][0] * u.deg, ctx["center"][1] * u.deg, frame=frame)
                series["_r"] = (sc.separation(center).arcmin, 4)
            if "_Glon" in wanted or "_Glat" in wanted:
                g = sc.galactic
                series["_Glon"] = (g.l.deg, 6)
                series["_Glat"] = (g.b.deg, 6)
            if "_ELON" in wanted or "_ELAT" in wanted:
                e = sc.transform_to(BarycentricMeanEcliptic(equinox="J2000"))
                series["_ELON"] = (e.lon.deg, 6)
                series["_ELAT"] = (e.lat.deg, 6)
            for name in wanted:
                if name in series:
                    arr, digits = series[name]
                    for k, v in zip(good, arr, strict=True):
                        values[name][k] = f"{float(v):.{digits}f}"
        if columns:
            meta_cls = type(columns[0])
        else:
            from astroagent.table_schemas import TableColumnMeta as meta_cls
        for name in wanted:
            unit, desc = _COMPUTED_META[name]
            columns.append(
                meta_cls(
                    name=name,
                    kind="number",
                    dtype="float64",
                    unit=unit,
                    description=desc + "（检索时计算）",
                )
            )
            for k, row in enumerate(rows):
                row.append(values[name][k])
    update = {"columns": columns, "rows": rows, "query": query}
    if hasattr(result, "model_copy"):
        fields = getattr(type(result), "model_fields", {})
        return result.model_copy(update={k: v for k, v in update.items() if k in fields})
    for k, v in update.items():
        if hasattr(result, k):
            setattr(result, k, v)
    return result


def read_selection(*args, **kwargs):
    args = list(args)
    key = None
    if len(args) >= 3:
        query = args[2]
    else:
        key = next((k for k in ("query", "selection") if k in kwargs), None)
        query = kwargs.get(key) if key else None
    search = getattr(query, "search", None)
    if search is None:
        return _read_selection_core(*args, **kwargs)
    detail = args[1] if len(args) >= 2 else kwargs.get("detail")
    effective, ctx = _apply_search(detail, query, search)
    if key:
        kwargs[key] = effective
    else:
        args[2] = effective
    return _add_computed(_read_selection_core(*args, **kwargs), ctx, query)


def _region_search_for(request, reference):
    from astroagent.catalog_schemas import CatalogSearch

    base = (getattr(request, "searches", None) or {}).get(str(reference.catalog_id))
    position = getattr(request, "position", None)
    if base is None and position is None:
        return None
    data = base.model_dump() if base is not None else {}
    if position is not None:
        data["position"] = position.model_dump()
    return CatalogSearch.model_validate(data)


def _sql_literal(value, numeric):
    text = str(value)
    if numeric:
        try:
            float(text)
            return text
        except ValueError:
            pass
    return "'" + text.replace("'", "''") + "'"


def _search_sql(detail, query, search):
    data = detail.data
    coords = getattr(data, "coordinates", None)
    kinds = {
        getattr(c, "name", ""): str(getattr(c, "kind", ""))
        for c in (getattr(data, "columns", None) or [])
    }
    key = getattr(detail.entry, "key", None) or "catalog"
    where, notes = [], []
    if query.cone is not None and coords is not None:
        where.append(
            f"1 = CONTAINS(POINT('ICRS', {coords.longitude}, {coords.latitude}), "
            f"CIRCLE('ICRS', {query.cone.ra_deg:.8f}, {query.cone.dec_deg:.8f}, "
            f"{query.cone.radius_deg:.8f}))"
        )
    for cond in query.conditions or []:
        col, op = cond.column, cond.operator
        num = kinds.get(col) in ("number", "integer")
        if op == "is_null":
            where.append(f"{col} IS NULL")
        elif op == "is_not_null":
            where.append(f"{col} IS NOT NULL")
        elif op == "between":
            where.append(
                f"{col} BETWEEN {_sql_literal(cond.value, num)} "
                f"AND {_sql_literal(cond.value_max, num)}"
            )
        elif op == "contains":
            where.append(f"{col} LIKE {_sql_literal('%' + str(cond.value) + '%', False)}")
        elif op == "!=":
            where.append(f"{col} <> {_sql_literal(cond.value, num)}")
        else:
            where.append(f"{col} {op} {_sql_literal(cond.value, num)}")
    sql = f"SELECT {', '.join(query.columns) if query.columns else '*'} FROM cat.{key}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if query.order_by:
        sql += f" ORDER BY {query.order_by}" + (" DESC" if query.descending else "")
    sql += f" LIMIT {int(query.row_limit)}"
    if search is not None and search.position is not None and search.position.frame != "icrs":
        notes.append(f"中心坐标已从 {search.position.frame} 换算到星表坐标系后写入 CIRCLE")
    if search is not None and search.position is not None and search.position.shape == "box":
        notes.append("矩形区域已写成坐标列的 BETWEEN 条件")
    if search is not None and search.computed:
        notes.append("计算列（_r、_Glon 等）只在筛选查询和跨库查询中提供，SQL 中不可用")
    return sql, notes


def compile_search_sql(store, user, payload):
    with store.access(user, "region_query", payload.catalog_id, payload.version) as db:
        detail = store.detail(db, user, payload.catalog_id, payload.version)
        query = payload.query
        effective = (
            _apply_search(detail, query, query.search)[0] if query.search is not None else query
        )
        sql, notes = _search_sql(detail, effective, query.search)
    return {"sql": sql, "notes": notes}
