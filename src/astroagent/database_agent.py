"""Run authorized database reads for the workbench conversation."""

from collections import Counter
from urllib.parse import urlencode

from astroagent.catalog_advanced import execute_advanced
from astroagent.catalog_analysis import catalog_plot, match_positions
from astroagent.catalog_domain import store_for_key
from astroagent.catalog_schemas import CatalogLocator
from astroagent.catalog_service import (
    crossmatch,
    crossmatch_multi,
    read_selection,
    region_search,
    require_permission,
)
from astroagent.database_schemas import (
    CatalogDescriptionTool,
    CatalogDiscoveryTool,
    CatalogMatchTool,
    CatalogMultiMatchTool,
    CatalogPositionTool,
    CatalogRegionTool,
    CatalogResourcesTool,
    CatalogSelectionTool,
    CatalogSqlTool,
    CatalogStatisticsTool,
    CatalogTasksTool,
    ImageCutoutTool,
    ImageDetailTool,
)
from astroagent.domains import enabled_domains, get
from astroagent.errors import ServiceError
from astroagent.image_service import (
    ImageSearch,
    get_model_image,
    image_facets,
    require_image_library,
    search_images,
)

ROW_PREVIEW = 12
COLUMN_PREVIEW = 20
ANALYSIS_ROW_LIMIT = 20_000
IMAGE_MODEL_FIELDS = (
    "id",
    "filename",
    "target_name",
    "obs_collection",
    "obs_id",
    "facility_name",
    "instrument_name",
    "dataproduct_type",
    "calib_level",
    "s_ra",
    "s_dec",
    "s_pixel_scale",
    "corners",
    "obs_date",
    "t_min",
    "t_max",
    "t_exptime",
    "em_band",
    "em_filter",
    "airmass",
    "seeing",
    "sky_background",
    "file_size",
    "data_rights",
    "release_date",
    "distance_deg",
    "has_thumb",
    "has_preview",
    "can_download",
)


def preview_rows(columns, rows):
    return {
        "columns": [column.name for column in columns[:COLUMN_PREVIEW]],
        "rows": [
            [cell[:160] if cell is not None else None for cell in row[:COLUMN_PREVIEW]]
            for row in rows[:ROW_PREVIEW]
        ],
        "returned_columns_truncated": len(columns) > COLUMN_PREVIEW,
    }


def catalog_source(domain, entry, version):
    return {
        "catalog_id": str(entry.id),
        "version": version,
        "name": entry.name,
        "key": f"cat.{entry.key}" if domain == "astronomy" else entry.key,
        "path": f"{get(domain).route}/{entry.id}"
        + ("" if version == entry.latest_version else f"?version={version}"),
    }


def image_metadata(item):
    result = {name: item[name] for name in IMAGE_MODEL_FIELDS if name in item}
    result["fov_diameter_deg"] = item.get("s_fov")
    # Links open the authenticated image page, where the original can be previewed,
    # downloaded or cut out under the same rules as a manual search.
    result["path"] = f"/images/{item['id']}"
    if item.get("has_preview") or item.get("has_thumb"):
        kind = "preview" if item.get("has_preview") else "thumb"
        result["preview_path"] = f"/api/v1/images/{item['id']}/{kind}"
    if item.get("can_download") and item["store_mode"] in {"local", "external"}:
        result["download_path"] = f"/api/v1/images/{item['id']}/download"
    return result


def applied_image_position(query: ImageSearch):
    if not query.has_position:
        return None
    kinds = {"covers": "covers_point", "overlaps": "overlaps_circle", "center": "center_in_circle"}
    position = {"mode": kinds[query.match], "icrs_ra_deg": query.ra, "icrs_dec_deg": query.dec}
    if query.match != "covers":
        position["radius_deg"] = query.radius
    return position


def catalog_counts(db, entries):
    """Count the exact published versions returned by the policy-filtered directory."""
    ids = [item.id for item in entries if item.asset_type == "catalog"]
    if not ids:
        return {}
    rows = db.execute(
        "SELECT v.dataset_id,v.version,(v.metadata->>'row_count')::bigint AS n "
        "FROM astronomy_catalog.versions v JOIN astronomy_catalog.datasets d "
        "ON d.id=v.dataset_id AND d.latest_version=v.version WHERE d.id=ANY(%s::uuid[]) "
        "AND NOT d.archived AND d.policy->>'allow_model_summary'='true'",
        (ids,),
    ).fetchall()
    return {(row["dataset_id"], row["version"]): row["n"] for row in rows}


def catalog_overview(db):
    rows = db.execute(
        """
        SELECT d.asset_type, g.name AS category, g.id AS group_id, NULLIF(d.band, '') AS band,
            count(*) AS assets,
            count(*) FILTER (WHERE d.policy->>'allow_model_rows' = 'true') AS with_row_access,
            COALESCE(sum((v.metadata->>'row_count')::bigint)
                FILTER (WHERE d.asset_type = 'catalog'), 0) AS catalog_rows
        FROM astronomy_catalog.datasets d
        JOIN astronomy_catalog.groups g ON g.id = d.group_id
        JOIN astronomy_catalog.versions v ON v.dataset_id = d.id AND v.version = d.latest_version
        WHERE NOT d.archived AND d.policy->>'allow_model_summary' = 'true'
        GROUP BY d.asset_type, g.name, g.id, d.band
        """
    ).fetchall()
    categories, bands, types = Counter(), Counter(), Counter()
    for row in rows:
        categories[(row["category"], str(row["group_id"]))] += row["assets"]
        bands[row["band"] or "unspecified"] += row["assets"]
        types[row["asset_type"]] += row["assets"]
    return {
        "scope": "published_assets_with_model_summary_permission",
        "total_assets": sum(types.values()),
        "by_asset_type": dict(types),
        "category_count": len(categories),
        "by_category": [
            {"name": name, "group_id": group_id, "count": count}
            for (name, group_id), count in categories.most_common(20)
        ],
        "by_band": dict(bands.most_common()),
        "latest_version_catalog_rows": sum(int(row["catalog_rows"]) for row in rows),
        "assets_with_model_row_permission": sum(row["with_row_access"] for row in rows),
    }


class DatabaseAgent:
    def __init__(self, store, user, tasks):
        self.store = store
        self.user = user.copy()
        self.tasks = tasks

    def overview(self, arguments):
        requested = arguments.database
        domains = [domain.key for domain in enabled_domains()]
        result = {}
        for name in [*domains, "images"] if requested == "all" else [requested]:
            try:
                if name == "images":
                    with self.store.access(self.user, "agent_image_overview", timeout="30s") as db:
                        require_image_library(db)
                        overview = image_facets(db, ImageSearch(), model=True)
                    result[name] = {
                        "status": "success",
                        "path": "/images",
                        "scope": "active_public_or_released_images",
                        "total_images": overview["total"],
                        "top_values": {
                            key: values[:12] for key, values in overview["facets"].items()
                        },
                        "ranges": {
                            ("fov_diameter_deg" if key == "s_fov" else key): bounds
                            for key, bounds in overview["ranges"].items()
                        },
                    }
                elif name in domains:
                    store = store_for_key(self.store, name)
                    with store.access(self.user, "agent_database_overview") as db:
                        overview = catalog_overview(db)
                    result[name] = {"status": "success", "path": get(name).route, **overview}
                else:
                    result[name] = {"status": "unavailable", "code": "domain_disabled"}
            except ServiceError as exc:
                if exc.error.code == "account_unavailable":
                    raise
                result[name] = {"status": "unavailable", **exc.error.model_dump()}
        return {"databases": result, "overlap_possible": True}, None

    def images(self, arguments):
        request = arguments.request
        with self.store.access(self.user, "agent_image_read", timeout="30s") as db:
            require_image_library(db)
            if isinstance(request, (ImageDetailTool, ImageCutoutTool)):
                item = get_model_image(db, request.image_id)
                if item is None:
                    raise ServiceError(404, "image_not_found", "没有找到可供模型读取的已公开图像。")
                metadata = image_metadata(item)
                if isinstance(request, ImageCutoutTool):
                    if "download_path" not in metadata:
                        raise ServiceError(
                            403, "image_cutout_unavailable", "该图像暂不可在线裁切。"
                        )
                    params = {**request.bounds.model_dump(), "format": request.format}
                    return {
                        "status": "ready_to_open",
                        "image": metadata,
                        "cutout_path": (
                            f"/api/v1/images/{request.image_id}/cutout?{urlencode(params)}"
                        ),
                        "bounds": params,
                    }, None
                return {"status": "success", "image": metadata}, None
            query = request.search.model_copy(
                update={"page_size": min(request.search.page_size, ROW_PREVIEW)}
            )
            page = search_images(db, query, model=True)
        return {
            "status": "success",
            "scope": "active_public_or_released_images",
            **page,
            "source": "site_image_library",
            "path": "/images",
            "applied_position": applied_image_position(query),
            "items": [image_metadata(item) for item in page["items"]],
        }, None

    def catalogs(self, arguments):
        domain, request = arguments.domain, arguments.request
        if not get(domain).enabled:
            raise ServiceError(503, "domain_disabled", "该数据库当前未启用。")
        if domain != "astronomy" and isinstance(
            request,
            (
                CatalogSqlTool,
                CatalogRegionTool,
                CatalogMatchTool,
                CatalogMultiMatchTool,
                CatalogPositionTool,
                CatalogTasksTool,
            ),
        ):
            raise ServiceError(422, "catalog_action_not_supported", "该操作仅适用于天文数据库。")

        store = store_for_key(self.store, domain)
        if isinstance(request, CatalogRegionTool):
            items = region_search(store, self.user, request.region, model=True)
            return {
                "status": "success",
                "cone": request.region.cone.model_dump(mode="json"),
                "catalogs": [self.region_item(item) for item in items],
            }, None
        if isinstance(request, CatalogTasksTool):
            return self.read_tasks(request), None

        with store.access(self.user, f"agent_{request.action}") as db:
            if isinstance(request, CatalogResourcesTool):
                return self.resources(db, store, domain, request.category), None
            if isinstance(request, CatalogDiscoveryTool):
                return self.find(db, store, domain, request), None
            if isinstance(request, CatalogSqlTool):
                table, more, refs = execute_advanced(
                    db,
                    store,
                    self.user,
                    request.statement,
                    offset=request.offset,
                    limit=ROW_PREVIEW,
                    model="result",
                )
                return {
                    "status": "success",
                    "statement": request.statement,
                    "has_more": more,
                    "offset": request.offset,
                    "sources": [
                        {**ref, "path": f"/catalogs/{ref['catalog_id']}?version={ref['version']}"}
                        for ref in refs
                    ],
                    **preview_rows(table.columns, table.rows),
                }, CatalogLocator.model_validate(refs[0]) if len(refs) == 1 else None
            if isinstance(request, (CatalogMatchTool, CatalogMultiMatchTool)):
                return self.match(db, store, request), None
            ref = (
                request.positions.reference
                if isinstance(request, CatalogPositionTool)
                else request.reference
            )
            data = store.detail(db, self.user, ref.catalog_id, ref.version)
            require_permission([data], "allow_model_summary")
            source = catalog_source(domain, data.entry, data.data.version)
            if data.entry.policy.allow_download:
                source["original_path"] = (
                    f"{get(domain).api_prefix}/{ref.catalog_id}/original?version={ref.version}"
                )
            store.audit(
                db, self.user, ref.catalog_id, ref.version, f"agent_{request.action}_source", "ok"
            )
            output = self.read(db, data, request)
            return {"status": "success", "source": source, **output}, ref

    def find(self, db, store, domain, request):
        cone = request.cone
        directory = store.list(
            db,
            self.user,
            request.search,
            request.page,
            group_id=request.group_id,
            asset_type=request.asset_type,
            band=request.band or None,
            tags=request.tags,
            facility=request.facility,
            target_name=request.target_name or None,
            model_only=True,
            obs_mjd_min=request.obs_mjd_min,
            obs_mjd_max=request.obs_mjd_max,
            allow_copy=request.allow_copy,
            allow_download=request.allow_download,
            allow_model_rows=request.allow_model_rows,
            page_size=20,
            ra_deg=cone.ra_deg if cone else None,
            dec_deg=cone.dec_deg if cone else None,
            radius_deg=cone.radius_deg if cone else None,
        )
        counts = catalog_counts(db, directory.items)
        result = {
            "status": "success",
            "total_assets": directory.total_items,
            "page": request.page,
            "has_more": directory.has_more,
            "catalogs": [
                {
                    **catalog_source(domain, entry, entry.latest_version),
                    "allow_model_rows": entry.policy.allow_model_rows,
                    "group": entry.group_name,
                    "row_count": counts.get((entry.id, entry.latest_version)),
                    "asset_type": entry.asset_type,
                    "target_name": entry.target_name,
                    "band": entry.band,
                    "facility": entry.facility,
                }
                for entry in directory.items
            ],
        }

        if request.random_sample:
            from astroagent.catalog_schemas import CatalogQuery

            result["sample"] = {"status": "no_authorized_catalog_on_page"}
            for entry in directory.items:
                if entry.asset_type != "catalog" or not entry.policy.allow_model_rows:
                    continue
                if counts.get((entry.id, entry.latest_version)) == 0:
                    continue
                detail = store.detail(db, self.user, entry.id, entry.latest_version)
                require_permission([detail], "allow_model_summary")
                require_permission([detail], "allow_model_rows")
                page = read_selection(
                    db,
                    detail,
                    CatalogQuery(row_limit=request.random_sample),
                    random_order=True,
                    preview=True,
                )
                store.audit(db, self.user, entry.id, entry.latest_version, "agent_query", "ok")
                result["sample"] = {
                    "status": "success",
                    "source": catalog_source(domain, entry, entry.latest_version),
                    **preview_rows(page.columns, page.rows),
                }
                break
        return result

    def read_tasks(self, request):
        if self.tasks is None:
            raise ServiceError(503, "catalog_tasks_unavailable", "任务中心暂不可用。")
        if request.task_id:
            entries = [self.tasks.get(self.user, request.task_id)]
        else:
            entries = self.tasks.list(self.user, include_completed=request.include_completed)
        items = []
        for task in entries[:20]:
            item = task.model_dump(
                mode="json",
                include={
                    "id",
                    "kind",
                    "state",
                    "created",
                    "finished",
                    "title",
                    "progress_done",
                    "progress_total",
                    "has_download",
                },
            )
            if task.has_download:
                item["download_path"] = f"/api/v1/catalogs/tasks/{task.id}/download"
            items.append(item)
        return {"status": "success", "tasks": items, "truncated": len(entries) > len(items)}

    @staticmethod
    def resources(db, store, domain, category):
        entries = store.resources(db, category=category, limit=21)
        prefix = get(domain).api_prefix
        return {
            "status": "success",
            "truncated": len(entries) > 20,
            "resources": [
                {
                    "title": row["title"],
                    "category": row["category"],
                    "version": row["version"],
                    "filename": row["filename"],
                    "size": row["size"],
                    "download_path": f"{prefix}/resources/{row['id']}/download",
                }
                for row in entries[:20]
            ],
        }

    @staticmethod
    def region_item(item):
        ref, result = item.reference, item.result
        output = {**ref.model_dump(mode="json"), "status": item.status}
        if result is not None:
            output.update(
                path=f"/catalogs/{ref.catalog_id}?version={ref.version}",
                total_rows=result.total_rows,
                **preview_rows(result.columns, result.rows),
            )
        return output

    def match(self, db, store, request):
        options = request.match
        multi = isinstance(request, CatalogMultiMatchTool)
        sides = [options.primary, *options.secondaries] if multi else [options.left, options.right]
        details = [store.detail(db, self.user, side.catalog_id, side.version) for side in sides]
        require_permission(details, "allow_model_summary")
        execute = crossmatch_multi if multi else crossmatch
        _, page, metadata = execute(db, details, options, row_cap=ANALYSIS_ROW_LIMIT)
        for detail in details:
            store.audit(
                db, self.user, detail.entry.id, detail.data.version, "agent_match_source", "ok"
            )
        output = page.model_dump(mode="json", exclude={"columns", "rows"})
        output["sources"] = [
            {
                **catalog_source("astronomy", detail.entry, detail.data.version),
                "selection_truncated": source["truncated"],
            }
            for detail, source in zip(details, metadata["inputs"], strict=True)
        ]
        if all(detail.entry.policy.allow_model_rows for detail in details):
            output.update(preview_rows(page.columns, page.rows))
        return {"status": "success", "radius_arcsec": options.radius_arcsec, **output}

    @staticmethod
    def read(db, detail, request):
        if isinstance(request, CatalogDescriptionTool):
            return {
                "asset_type": detail.entry.asset_type,
                "description": detail.entry.description,
                "source_table": detail.data.source_table,
                "institution": detail.data.institution,
                "citation": detail.data.citation,
                "source_url": detail.data.source_url and str(detail.data.source_url),
                "row_count": detail.data.row_count,
                "versions": detail.versions,
                "coordinate_frame": detail.data.coordinate_frame,
                "reference_epoch": detail.data.reference_epoch,
                "columns": [
                    column.model_dump(mode="json", include={"name", "kind", "unit"})
                    for column in detail.data.columns
                ],
                "allow_model_rows": detail.entry.policy.allow_model_rows,
            }
        if isinstance(request, CatalogSelectionTool):
            can_read = detail.entry.policy.allow_model_rows
            query = request.query.model_copy(
                update={
                    "offset": request.query.offset if can_read else request.query.row_limit,
                    "page_size": min(request.query.page_size, ROW_PREVIEW),
                }
            )
            result = read_selection(db, detail, query)
            end = query.offset + len(result.rows)
            return {
                "total_rows": result.total_rows,
                "selection_truncated": result.truncated,
                "has_more": can_read and end < min(query.row_limit, result.total_rows),
                "allow_model_rows": can_read,
                **preview_rows(result.columns, result.rows),
            }
        if isinstance(request, CatalogStatisticsTool):
            options = request.options
            if options.kind != "stats":
                require_permission([detail], "allow_model_rows")
            selection = options.selection.model_copy(
                update={
                    "row_limit": min(options.selection.row_limit, ANALYSIS_ROW_LIMIT),
                }
            )
            result = catalog_plot(db, detail, options.model_copy(update={"selection": selection}))
            return {
                **result.model_dump(mode="json", include={"samples", "total_rows", "stats"}),
                "kind": options.kind,
                "selection_truncated": result.total_rows > selection.row_limit,
                "x_preview": result.x[:ROW_PREVIEW],
                "y_preview": result.y[:ROW_PREVIEW],
            }
        require_permission([detail], "allow_model_rows")
        rows = match_positions(db, detail, request.positions)
        return {
            "has_more": rows.has_more or len(rows.rows) > ROW_PREVIEW,
            **preview_rows(rows.columns, rows.rows),
        }
