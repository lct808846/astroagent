"""V2.3 项目天文数据表管理、确定性分析算子编排、绘图桥接与复现导出服务。"""

from __future__ import annotations

import io
import json
from uuid import NAMESPACE_URL, uuid4, uuid5
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import BaseModel, ConfigDict

from astroagent.conversations import encode, utc_now
from astroagent.errors import ServiceError
from astroagent.gaia import GAIA_UNITS
from astroagent.plot_data import MAX_DATA as PLOT_MAX_DATA
from astroagent.plot_data import MAX_ROWS as PLOT_MAX_ROWS
from astroagent.plot_data import dataset as build_plot_dataset
from astroagent.plot_schemas import PlotDataset
from astroagent.plot_store import PlotStore
from astroagent.plot_store import ready as plot_ready
from astroagent.table_explore import build_explore_export, evaluate_table_explore
from astroagent.table_io import (
    SCIENTIFIC_BOUNDARY_WARNINGS,
    ParsedTable,
    _infer_column_meta,
    export_table_bytes,
    inspect_table_bytes,
    parse_table_bytes,
    sha256_hex,
    table_to_csv_bytes,
)
from astroagent.table_ops import (
    OperatorOutcome,
    run_coordinates,
    run_crossmatch,
    run_filter_derive,
    run_fit,
    run_stats,
)
from astroagent.table_schemas import (
    AnalysisDataset,
    AnalysisRunRecord,
    AnalysisRunResponse,
    CoordinatesOperatorRequest,
    CrossmatchOperatorRequest,
    FilterDeriveOperatorRequest,
    FitOperatorRequest,
    Identifier,
    OperatorName,
    ProjectTablesPage,
    StatsOperatorRequest,
    TableBackfillResponse,
    TableColumnMeta,
    TableExploreExportRequest,
    TableExploreRequest,
    TableExploreResponse,
    TableImportGaiaRequest,
    TableImportVizierTurnRequest,
    TableInspectResponse,
    TableLineage,
    TablePreviewResponse,
    TableRetainRequest,
    VizierPreset,
    VizierQueryHttpRequest,
    VizierQueryHttpResponse,
    VizierQueryResult,
)
from astroagent.table_store import TableStore
from astroagent.vizier import VizierService, list_presets, vizier_result_to_parsed_table


class SendToPlotResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plot_dataset: PlotDataset
    project_id: Identifier | None
    source_dataset_id: Identifier
    plot_url: str


class TableService:
    def __init__(self, conversations, settings):
        self.conversations = conversations
        self.settings = settings
        self.store = TableStore(conversations.repository)
        self.plot_store = PlotStore(conversations.repository)

    def vizier_presets(self) -> list[VizierPreset]:
        return list_presets()

    def query_vizier(
        self,
        request: VizierQueryHttpRequest,
        *,
        vizier_service: VizierService | None = None,
    ) -> VizierQueryHttpResponse:
        service = vizier_service or VizierService(timeout=self.settings.vizier_timeout_seconds)
        result = service.query(request)
        saved_dataset: AnalysisDataset | None = None
        if request.save_to_project and result.status == "success" and result.rows:
            parsed = vizier_result_to_parsed_table(result)
            raw_bytes = encode(result.model_dump(mode="json")).encode("utf-8")
            ds_name = (
                request.dataset_name or f"VizieR {result.catalog_id} ({result.returned_count}行)"
            )
            saved_dataset = self.store.save_dataset(
                dataset_id=str(uuid4()),
                project_id=request.project_id,
                name=ds_name,
                source="vizier",
                source_sha256=sha256_hex(raw_bytes),
                parsed=parsed,
                lineage=TableLineage(
                    source="vizier",
                    parent_dataset_ids=[],
                    origin={
                        "catalog_id": result.catalog_id,
                        "catalog_title": result.catalog_title,
                        "query": result.query,
                        "adql": result.adql,
                        "cds_url": result.cds_url,
                        "retrieved_at": result.source.retrieved_at.isoformat(),
                    },
                ),
            )
        return VizierQueryHttpResponse(result=result, saved_dataset=saved_dataset)

    def list_project(
        self,
        project_id: str | None,
        *,
        conversation_id: str | None = None,
        saved_only: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> ProjectTablesPage:
        datasets, total_datasets, has_more_datasets = self.store.list_datasets_page(
            project_id,
            conversation_id=conversation_id,
            saved_only=saved_only,
            limit=limit,
            offset=offset,
        )
        runs, total_runs, has_more_runs = self.store.list_runs_page(
            project_id,
            conversation_id=conversation_id,
            limit=limit,
            offset=offset,
        )
        return ProjectTablesPage(
            datasets=datasets,
            runs=runs,
            total_datasets=total_datasets,
            total_runs=total_runs,
            has_more_datasets=has_more_datasets,
            has_more_runs=has_more_runs,
        )

    def get_run(self, project_id: str | None, run_id: str) -> AnalysisRunRecord:
        return self.store.get_run(project_id, run_id)

    def retain_dataset(
        self,
        project_id: str | None,
        dataset_id: str,
        request: TableRetainRequest | None = None,
    ) -> AnalysisDataset:
        return self.store.retain_dataset(
            project_id,
            dataset_id,
            target_project_id=(
                request.target_project_id
                if request is not None and "target_project_id" in request.model_fields_set
                else ...
            ),
            name=request.name if request is not None else None,
            idempotency_key=request.idempotency_key if request is not None else None,
        )

    def list_tables_for_agent(
        self,
        project_id: str | None,
        *,
        conversation_id: str | None = None,
        include_ids: list[str] | None = None,
    ) -> dict:
        datasets = self.store.list_datasets(
            project_id, conversation_id=conversation_id, include_ids=include_ids
        )
        return {
            "project_id": project_id,
            "conversation_id": conversation_id,
            "count": len(datasets),
            "tables": [
                {
                    "dataset_id": ds.id,
                    "name": ds.name,
                    "source": ds.source,
                    "format": ds.format,
                    "lifecycle": ds.lifecycle,
                    "version_label": ds.version_label,
                    "data_sha256": ds.data_sha256,
                    "row_count": ds.row_count,
                    "column_count": ds.column_count,
                    "coordinate_frame": ds.coordinate_frame,
                    "ref_epoch": ds.ref_epoch,
                    "truncated": ds.truncated,
                    "source_deleted": ds.source_deleted,
                    "conversation_id": ds.cleanup_conversation_id
                    or (
                        ds.lineage.origin.get("conversation_id")
                        if ds.lineage and isinstance(ds.lineage.origin, dict)
                        else None
                    ),
                    "in_current_conversation": bool(
                        conversation_id
                        and (
                            ds.cleanup_conversation_id == conversation_id
                            or (
                                ds.lineage
                                and isinstance(ds.lineage.origin, dict)
                                and ds.lineage.origin.get("conversation_id") == conversation_id
                            )
                        )
                    ),
                    "columns": [
                        {
                            "name": col.name,
                            "kind": col.kind,
                            "unit": col.unit,
                            "missing": col.missing,
                        }
                        for col in ds.columns
                    ],
                }
                for ds in datasets
            ],
        }

    def inspect_upload(self, filename: str, raw: bytes) -> TableInspectResponse:
        return inspect_table_bytes(raw, filename)

    def upload_dataset(
        self,
        *,
        project_id: str | None,
        filename: str,
        raw: bytes,
        name: str | None = None,
        hdu_index: int | None = None,
        selected_columns: list[str] | None = None,
        conversation_id: str | None = None,
        client_request_id: str | None = None,
    ) -> AnalysisDataset:
        parsed = parse_table_bytes(
            raw,
            filename,
            hdu_index=hdu_index,
            selected_columns=selected_columns,
        )
        source_sha = sha256_hex(raw)
        clean_name = (name or filename).strip()[:128] or "上传数据表"
        dataset_id = (
            str(
                uuid5(
                    NAMESPACE_URL,
                    f"siderfolio:upload:{project_id}:{conversation_id}:{client_request_id}:{source_sha}",
                )
            )
            if client_request_id
            else str(uuid4())
        )
        return self.store.save_dataset(
            dataset_id=dataset_id,
            project_id=project_id,
            name=clean_name,
            source="upload",
            source_sha256=source_sha,
            parsed=parsed,
            lineage=TableLineage(
                source="upload",
                parent_dataset_ids=[],
                origin={
                    "filename": filename,
                    "hdu_index": hdu_index,
                    "selected_columns": selected_columns,
                    **({"conversation_id": conversation_id} if conversation_id else {}),
                    **({"client_request_id": client_request_id} if client_request_id else {}),
                },
            ),
            require_conversation_project=True,
            lifecycle="ephemeral" if conversation_id else "saved",
            cleanup_conversation_id=conversation_id,
            source_conversation_id=conversation_id,
        )

    def import_from_gaia(
        self, project_id: str | None, req: TableImportGaiaRequest
    ) -> AnalysisDataset:
        if req.source_kind == "snapshot":
            if not project_id:
                raise ServiceError(422, "snapshot_project_required", "请选择快照所属项目。")
            assert req.snapshot_id is not None
            snap = self.store.projects.snapshot(project_id, req.snapshot_id)
            results = snap["response"].get("gaia_results") or []
            origin_meta = {
                "source_kind": "snapshot",
                "snapshot_id": req.snapshot_id,
                "snapshot_name": snap["name"],
                **(
                    {"source_conversation_id": snap.get("conversation_id")}
                    if snap.get("conversation_id")
                    else {}
                ),
            }
            raw_bytes = encode(snap).encode("utf-8")
            default_name = f"Gaia · {snap['name']}"
            source_cid = snap.get("conversation_id")
            dedupe_seed = (
                f"siderfolio:gaia:snapshot:{project_id}:{req.snapshot_id}:{req.query_index}"
            )
        else:
            assert req.conversation_id is not None and req.turn_id is not None
            turn = self.conversations.repository.turn(req.conversation_id, req.turn_id)
            if turn.execution_status != "completed" or turn.response is None:
                raise ServiceError(
                    422, "table_turn_unavailable", "请等待 Gaia 查询完整完成后再导入数据表。"
                )
            results = [r.model_dump(mode="json") for r in turn.response.gaia_results]
            origin_meta = {
                "source_kind": "turn",
                "source_conversation_id": req.conversation_id,
                "turn_id": req.turn_id,
                **({} if req.save_as_durable else {"conversation_id": req.conversation_id}),
                **({"retained": True} if req.save_as_durable else {}),
            }
            raw_bytes = encode(turn.response.model_dump(mode="json")).encode("utf-8")
            default_name = "Gaia 查询表"
            source_cid = req.conversation_id
            dedupe_seed = f"siderfolio:gaia:turn:{project_id}:{req.conversation_id}:{req.turn_id}:{req.query_index}:{req.save_as_durable}"  # noqa: E501

        if (
            not 0 <= req.query_index < len(results)
            or results[req.query_index].get("status") != "success"
        ):
            raise ServiceError(
                422, "table_gaia_unavailable", "指定的 Gaia 查询批次未成功或无可用数据。"
            )
        result = results[req.query_index]
        data_rows = result.get("data") or []
        if not data_rows:
            raise ServiceError(422, "table_gaia_empty", "该 Gaia 查询结果不包含任何数据行。")

        parsed = self._parsed_table_from_gaia_rows(data_rows, result)
        is_truncated = bool(result.get("truncated") or result.get("has_more"))
        if req.idempotency_key:
            dataset_id = str(uuid5(NAMESPACE_URL, f"{dedupe_seed}:{req.idempotency_key}"))
        else:
            dataset_id = str(uuid5(NAMESPACE_URL, dedupe_seed))
        base_name = (req.name or default_name).strip()[:116]
        version_label = None
        if req.save_as_durable:
            with self.store.repo.connection() as db:
                version_label = self.store.next_version_label(db, project_id, base_name)
        display_name = (
            f"{base_name} {version_label}"[:128]
            if version_label and not base_name.lower().endswith(f" {version_label}")
            else base_name[:128]
        )
        return self.store.save_dataset(
            dataset_id=dataset_id,
            project_id=project_id,
            name=display_name,
            source="gaia_snapshot" if req.source_kind == "snapshot" else "gaia_turn",
            source_sha256=sha256_hex(raw_bytes),
            parsed=parsed,
            lineage=TableLineage(
                source="gaia_snapshot" if req.source_kind == "snapshot" else "gaia_turn",
                parent_dataset_ids=[],
                origin={
                    **origin_meta,
                    "query_index": req.query_index,
                    "query": result.get("query"),
                    "truncated": is_truncated,
                },
            ),
            lifecycle="saved" if req.save_as_durable else "ephemeral",
            cleanup_conversation_id=None if req.save_as_durable else source_cid,
            source_conversation_id=source_cid,
            version_label=version_label,
            truncated=is_truncated,
        )

    @staticmethod
    def _parsed_table_from_gaia_rows(data_rows: list[dict], result=None) -> ParsedTable:
        result = result or {}
        release = result.get("release") or (
            "Gaia DR3" if data_rows[0].get("ref_epoch") == 2016.0 else "Gaia DR4"
        )
        old = release == "Gaia DR3"
        epoch = data_rows[0].get("ref_epoch") or (2016.0 if old else 2017.5)
        table = result.get("table") or ("gaiadr3.gaia_source" if old else "gaiadr4.gaia_source")
        omit = (
            {"astrometric_params", "unreliable_astrometry"}
            if old
            else {"astrometric_params_solved", "duplicated_source"}
        )
        col_names = [
            k for k, v in data_rows[0].items() if k not in omit and not isinstance(v, (dict, list))
        ]
        str_rows = [
            ["" if row.get(k) is None else str(row[k]) for k in col_names] for row in data_rows
        ]
        norm_rows = [[cell if cell != "" else None for cell in r] for r in str_rows]
        col_metas = [
            _infer_column_meta(
                col_name,
                [r[idx] for r in norm_rows],
                unit=GAIA_UNITS.get(col_name),
            )
            for idx, col_name in enumerate(col_names)
        ]
        return ParsedTable(
            columns=col_metas,
            rows=norm_rows,
            format="ecsv",
            coordinate_frame="ICRS",
            ref_epoch=f"J{epoch}",
            header_meta={"RELEASE": release, "TABLE": table},
            warnings=list(SCIENTIFIC_BOUNDARY_WARNINGS),
        )

    def sync_conversation_catalog_results(
        self,
        project_id: str | None,
        conversation_id: str,
        turns: list,
        *,
        current_turn_id: str | None = None,
        current_results: list | None = None,
    ) -> TableBackfillResponse:
        """Idempotently materialize Gaia/VizieR turn results on result completion
        or explicit backfill."""
        from astroagent.schemas import GaiaQueryResult

        turn_batches: list[tuple[str, list, list]] = []
        if current_turn_id and current_results:
            cur_gaia = [r for r in current_results if isinstance(r, GaiaQueryResult)]
            cur_vizier = [r for r in current_results if isinstance(r, VizierQueryResult)]
            if cur_gaia or cur_vizier:
                turn_batches.append((current_turn_id, cur_gaia, cur_vizier))

        for hist_turn in reversed(turns[-12:]):
            if getattr(hist_turn, "execution_status", None) != "completed":
                continue
            resp = getattr(hist_turn, "response", None)
            if resp is None:
                continue
            gaia_items = list(getattr(resp, "gaia_results", None) or [])
            vizier_items = list(getattr(resp, "vizier_results", None) or [])
            if gaia_items or vizier_items:
                turn_batches.append((hist_turn.turn_id, gaia_items, vizier_items))

        synced_count = 0
        existing_count = 0
        failed_count = 0
        out_datasets: list[AnalysisDataset] = []
        seen_ids: set[str] = set()
        for turn_id, gaia_items, vizier_items in turn_batches:
            for idx, g in enumerate(gaia_items):
                if getattr(g, "status", None) != "success":
                    continue
                g_dict = g.model_dump(mode="json")
                data_rows = g_dict.get("data") or []
                if not data_rows:
                    continue
                query = g_dict.get("query") or {}
                if (
                    query.get("mode") == "cone"
                    and query.get("ra_deg") is not None
                    and query.get("dec_deg") is not None
                ):
                    name = (
                        f"{g.release} (RA {float(query['ra_deg']):.2f}°, "
                        f"Dec {float(query['dec_deg']):.2f}°, {len(data_rows)}行)"
                    )
                elif query.get("source_id"):
                    name = f"{g.release} {query['source_id']}"
                else:
                    name = f"{g.release} ({len(data_rows)}行)"
                # Deduplicate strictly by (conversation_id, turn_id, family, index).
                dataset_id = str(
                    uuid5(
                        NAMESPACE_URL,
                        f"siderfolio:table:{conversation_id}:{turn_id}:gaia:{idx}",
                    )
                )
                if dataset_id in seen_ids:
                    continue
                seen_ids.add(dataset_id)
                is_truncated = bool(g_dict.get("truncated") or g_dict.get("has_more"))
                try:
                    existed_before = False
                    try:
                        self.store.get_dataset(project_id, dataset_id)
                        existed_before = True
                    except ServiceError:
                        existed_before = False
                    ds = self.store.save_dataset(
                        dataset_id=dataset_id,
                        project_id=project_id,
                        name=name[:128],
                        source="gaia_turn",
                        source_sha256=sha256_hex(encode(g_dict).encode("utf-8")),
                        parsed=self._parsed_table_from_gaia_rows(data_rows, g_dict),
                        lineage=TableLineage(
                            source="gaia_turn",
                            parent_dataset_ids=[],
                            origin={
                                "source_kind": "turn",
                                "conversation_id": conversation_id,
                                "source_conversation_id": conversation_id,
                                "turn_id": turn_id,
                                "query_index": idx,
                                "query": query,
                                "truncated": is_truncated,
                                "auto_synced": True,
                            },
                        ),
                        lifecycle="ephemeral",
                        cleanup_conversation_id=conversation_id,
                        source_conversation_id=conversation_id,
                        truncated=is_truncated,
                    )
                    out_datasets.append(ds)
                    if existed_before:
                        existing_count += 1
                    else:
                        synced_count += 1
                except ServiceError:
                    failed_count += 1
                    continue

            for idx, v in enumerate(vizier_items):
                if getattr(v, "status", None) != "success" or not getattr(v, "rows", None):
                    continue
                v_dict = v.model_dump(mode="json")
                dataset_id = str(
                    uuid5(
                        NAMESPACE_URL,
                        f"siderfolio:table:{conversation_id}:{turn_id}:vizier:{idx}",
                    )
                )
                if dataset_id in seen_ids:
                    continue
                seen_ids.add(dataset_id)
                is_truncated = bool(v_dict.get("truncated") or v_dict.get("has_more"))
                try:
                    existed_before = False
                    try:
                        self.store.get_dataset(project_id, dataset_id)
                        existed_before = True
                    except ServiceError:
                        existed_before = False
                    ds = self.store.save_dataset(
                        dataset_id=dataset_id,
                        project_id=project_id,
                        name=f"VizieR {v.catalog_id} ({v.returned_count}行)"[:128],
                        source="vizier",
                        source_sha256=sha256_hex(encode(v_dict).encode("utf-8")),
                        parsed=vizier_result_to_parsed_table(v),
                        lineage=TableLineage(
                            source="vizier",
                            parent_dataset_ids=[],
                            origin={
                                "conversation_id": conversation_id,
                                "source_conversation_id": conversation_id,
                                "turn_id": turn_id,
                                "query_index": idx,
                                "catalog_id": v.catalog_id,
                                "adql": v.adql,
                                "truncated": is_truncated,
                                "auto_synced": True,
                            },
                        ),
                        lifecycle="ephemeral",
                        cleanup_conversation_id=conversation_id,
                        source_conversation_id=conversation_id,
                        truncated=is_truncated,
                    )
                    out_datasets.append(ds)
                    if existed_before:
                        existing_count += 1
                    else:
                        synced_count += 1
                except ServiceError:
                    failed_count += 1
                    continue
        return TableBackfillResponse(
            synced_count=synced_count,
            existing_count=existing_count,
            failed_count=failed_count,
            datasets=out_datasets,
        )

    def backfill_conversation(
        self, project_id: str | None, conversation_id: str
    ) -> TableBackfillResponse:
        """Explicit user-triggered backfill for historical Gaia/VizieR turns in a conversation."""
        with self.store.repo.connection() as db:
            self.store._require_conversation(db, conversation_id, project_id)
        turns = self.conversations.repository.history(conversation_id)
        return self.sync_conversation_catalog_results(project_id, conversation_id, turns)

    def import_from_vizier_turn(
        self, project_id: str | None, req: TableImportVizierTurnRequest
    ) -> AnalysisDataset:
        turn = self.conversations.repository.turn(req.conversation_id, req.turn_id)
        if turn.execution_status != "completed" or turn.response is None:
            raise ServiceError(
                422, "table_turn_unavailable", "请等待 VizieR 查询完整完成后再导入。"
            )
        results = getattr(turn.response, "vizier_results", None) or []
        if not 0 <= req.query_index < len(results):
            raise ServiceError(422, "table_vizier_unavailable", "指定的 VizieR 查询批次不存在。")
        res: VizierQueryResult = results[req.query_index]
        if res.status != "success" or not res.rows:
            raise ServiceError(422, "table_vizier_empty", "该 VizieR 查询结果为空或未成功。")
        parsed = vizier_result_to_parsed_table(res)
        res_dict = res.model_dump(mode="json")
        raw_bytes = encode(res_dict).encode("utf-8")
        is_truncated = bool(res_dict.get("truncated") or res_dict.get("has_more"))
        dedupe_seed = f"siderfolio:vizier:turn:{project_id}:{req.conversation_id}:{req.turn_id}:{req.query_index}:{req.save_as_durable}"  # noqa: E501
        dataset_id = str(
            uuid5(
                NAMESPACE_URL,
                f"{dedupe_seed}:{req.idempotency_key}" if req.idempotency_key else dedupe_seed,
            )
        )
        base_name = (req.name or f"VizieR {res.catalog_id} ({res.returned_count}行)").strip()[:116]
        version_label = None
        if req.save_as_durable:
            with self.store.repo.connection() as db:
                version_label = self.store.next_version_label(db, project_id, base_name)
        display_name = (
            f"{base_name} {version_label}"[:128]
            if version_label and not base_name.lower().endswith(f" {version_label}")
            else base_name[:128]
        )
        return self.store.save_dataset(
            dataset_id=dataset_id,
            project_id=project_id,
            name=display_name,
            source="vizier",
            source_sha256=sha256_hex(raw_bytes),
            parsed=parsed,
            lineage=TableLineage(
                source="vizier",
                parent_dataset_ids=[],
                origin={
                    "source_conversation_id": req.conversation_id,
                    **({} if req.save_as_durable else {"conversation_id": req.conversation_id}),
                    **({"retained": True} if req.save_as_durable else {}),
                    "turn_id": req.turn_id,
                    "query_index": req.query_index,
                    "catalog_id": res.catalog_id,
                    "adql": res.adql,
                    "truncated": is_truncated,
                },
            ),
            lifecycle="saved" if req.save_as_durable else "ephemeral",
            cleanup_conversation_id=None if req.save_as_durable else req.conversation_id,
            source_conversation_id=req.conversation_id,
            version_label=version_label,
            truncated=is_truncated,
        )

    def get_dataset(self, project_id: str | None, dataset_id: str) -> AnalysisDataset:
        return self.store.get_dataset(project_id, dataset_id)

    def preview_dataset(
        self, project_id: str | None, dataset_id: str, *, offset: int = 0, limit: int = 50
    ) -> TablePreviewResponse:
        bounded_limit = max(1, min(limit, 200))
        bounded_offset = max(0, offset)
        ds, parsed, _ = self.store.get_dataset_with_data(project_id, dataset_id)
        return TablePreviewResponse(
            dataset_id=ds.id,
            offset=bounded_offset,
            limit=bounded_limit,
            total_rows=ds.row_count,
            columns=ds.columns,
            rows=parsed.rows[bounded_offset : bounded_offset + bounded_limit],
        )

    def delete_dataset(self, project_id: str | None, dataset_id: str) -> None:
        self.store.delete_dataset(project_id, dataset_id)

    def explore_dataset(
        self, project_id: str | None, dataset_id: str, req: TableExploreRequest
    ) -> TableExploreResponse:
        ds, parsed, _ = self.store.get_dataset_with_data(project_id, dataset_id)
        response, _ = evaluate_table_explore(ds, parsed, req)
        return response

    def export_explore(
        self, project_id: str | None, dataset_id: str, req: TableExploreExportRequest
    ) -> tuple[bytes, str, str]:
        ds, parsed, _ = self.store.get_dataset_with_data(project_id, dataset_id)
        return build_explore_export(ds, parsed, req)

    def run_operator(
        self,
        project_id: str | None,
        operator: OperatorName,
        raw_payload: dict,
        *,
        conversation_id: str | None = None,
    ) -> AnalysisRunResponse:
        req_hash = sha256_hex(encode(raw_payload).encode("utf-8"))
        run_id = str(uuid4())
        save_derived = False
        derived_name: str | None = None
        input_ids: list[str] = []
        outcome: OperatorOutcome

        if operator == "stats":
            req = StatsOperatorRequest.model_validate(raw_payload)
            ds, parsed, _ = self.store.get_dataset_with_data(project_id, req.dataset_id)
            input_ids = [ds.id]
            other_parsed: ParsedTable | None = None
            if req.ks_other_dataset_id:
                other_ds, other_parsed, _ = self.store.get_dataset_with_data(
                    project_id, req.ks_other_dataset_id
                )
                input_ids.append(other_ds.id)
            outcome = run_stats(parsed, req, other_table=other_parsed)
        elif operator == "filter_derive":
            req = FilterDeriveOperatorRequest.model_validate(raw_payload)
            ds, parsed, _ = self.store.get_dataset_with_data(project_id, req.dataset_id)
            input_ids = [ds.id]
            save_derived = req.save_derived
            derived_name = req.derived_name or f"{ds.name} · 筛选/派生"
            outcome = run_filter_derive(parsed, req)
        elif operator == "coordinates":
            req = CoordinatesOperatorRequest.model_validate(raw_payload)
            ds, parsed, _ = self.store.get_dataset_with_data(project_id, req.dataset_id)
            input_ids = [ds.id]
            save_derived = req.save_derived
            derived_name = req.derived_name or f"{ds.name} · 坐标变换"
            outcome = run_coordinates(parsed, req)
        elif operator == "crossmatch":
            req = CrossmatchOperatorRequest.model_validate(raw_payload)
            left_ds, left_parsed, _ = self.store.get_dataset_with_data(
                project_id, req.left_dataset_id
            )
            right_ds, right_parsed, _ = self.store.get_dataset_with_data(
                project_id, req.right_dataset_id
            )
            input_ids = [left_ds.id, right_ds.id]
            save_derived = req.save_derived
            derived_name = req.derived_name or f"{left_ds.name} × {right_ds.name}"
            outcome = run_crossmatch(left_parsed, right_parsed, req)
        elif operator == "fit":
            req = FitOperatorRequest.model_validate(raw_payload)
            ds, parsed, _ = self.store.get_dataset_with_data(project_id, req.dataset_id)
            input_ids = [ds.id]
            save_derived = req.save_derived
            derived_name = req.derived_name or f"{ds.name} · {req.model}拟合"
            outcome = run_fit(parsed, req)
        else:
            raise ServiceError(422, "table_operator_unsupported", f"不支持的算子：{operator}")

        output_dataset: AnalysisDataset | None = None
        if save_derived and outcome.derived_table is not None:
            output_dataset = self.store.save_dataset(
                dataset_id=str(uuid4()),
                project_id=project_id,
                name=(derived_name or "派生数据表")[:128],
                source="derived",
                source_sha256=req_hash,
                parsed=outcome.derived_table,
                lineage=TableLineage(
                    source="derived",
                    parent_dataset_ids=input_ids,
                    operator=operator,
                    run_id=run_id,
                    origin={
                        "parameters": raw_payload,
                        **({"conversation_id": conversation_id} if conversation_id else {}),
                    },
                ),
                warnings=outcome.warnings,
                require_conversation_project=True,
            )

        run_record = AnalysisRunRecord(
            id=run_id,
            project_id=project_id,
            operator=operator,
            state="completed",
            request_sha256=req_hash,
            conversation_id=conversation_id,
            input_dataset_ids=input_ids,
            output_dataset_id=output_dataset.id if output_dataset else None,
            parameters=raw_payload,
            summary=outcome.summary,
            warnings=outcome.warnings,
            software=outcome.software or {},
            created_at=utc_now(),
        )
        saved_run = self.store.save_run(run_record)
        preview_rows = outcome.derived_table.rows[:50] if outcome.derived_table else []
        preview_cols: list[TableColumnMeta] = (
            outcome.derived_table.columns if outcome.derived_table else []
        )
        return AnalysisRunResponse(
            run=saved_run,
            output_dataset=output_dataset,
            preview_rows=preview_rows,
            preview_columns=preview_cols,
        )

    def send_to_plot(
        self,
        project_id: str | None,
        dataset_id: str,
        *,
        name: str | None = None,
    ) -> SendToPlotResponse:
        ds, parsed, _ = self.store.get_dataset_with_data(project_id, dataset_id)
        if ds.row_count > PLOT_MAX_ROWS:
            raise ServiceError(
                422,
                "table_plot_row_limit",
                f"当前表共有 {ds.row_count} 行，超过隔离绘图上限 {PLOT_MAX_ROWS} 行；"
                "请先用「筛选与坐标」算子过滤后再送去绘图。",
            )
        csv_bytes = table_to_csv_bytes(parsed)
        if len(csv_bytes) > PLOT_MAX_DATA:
            raise ServiceError(
                413,
                "plot_dataset_too_large",
                "规范化 CSV 超过隔离绘图 5 MiB 上限，请先筛选列或行数后再送去绘图。",
            )
        header = [c.name for c in parsed.columns]
        str_rows = [["" if cell is None else cell for cell in row] for row in parsed.rows]
        units = {c.name: c.unit for c in parsed.columns if c.unit}
        plot_id = str(uuid4())
        info, norm_data = build_plot_dataset(
            plot_id,
            project_id,
            (name or ds.name)[:128],
            csv_bytes,
            header,
            str_rows,
            source="upload",
            provenance={
                "origin": "project_table",
                "analysis_dataset_id": ds.id,
                "analysis_source": ds.source,
                "coordinate_frame": ds.coordinate_frame,
                "ref_epoch": ds.ref_epoch,
                "filename": f"{ds.name}.csv",
            },
            units=units,
        )
        with self.store.repo.connection() as db:
            is_ready = plot_ready(db)
        if not is_ready:
            self.plot_store.initialize()
        saved = self.plot_store.save_dataset(info, norm_data, csv_bytes)
        scope = f"&project={project_id}" if project_id else ""
        plot_url = f"/workbench?tool=plot{scope}&plot_dataset={saved['id']}"
        return SendToPlotResponse(
            plot_dataset=PlotDataset.model_validate(saved),
            project_id=project_id,
            source_dataset_id=ds.id,
            plot_url=plot_url,
        )

    def export_dataset(
        self, project_id: str | None, dataset_id: str, fmt: str
    ) -> tuple[bytes, str, str]:
        if fmt not in ("csv", "ecsv", "fits"):
            raise ServiceError(422, "table_export_format", "仅支持导出 csv、ecsv 或 fits 格式。")
        ds, parsed, _ = self.store.get_dataset_with_data(project_id, dataset_id)
        data, media, ext = export_table_bytes(parsed, fmt)
        safe_stem = (
            "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in ds.name)[:48].strip(
                "_"
            )
            or "table"
        )
        return data, media, f"{safe_stem}.{ext}"

    def export_run_bundle(self, project_id: str | None, run_id: str) -> bytes:
        run = self.store.get_run(project_id, run_id)
        files: dict[str, bytes] = {}
        files["run.json"] = encode(run.model_dump(mode="json")).encode("utf-8")
        files["result.json"] = encode(
            {
                "run_id": run.id,
                "operator": run.operator,
                "summary": run.summary,
                "warnings": run.warnings,
                "software": run.software,
            }
        ).encode("utf-8")
        if run.output_dataset_id:
            try:
                _, parsed, _ = self.store.get_dataset_with_data(project_id, run.output_dataset_id)
                ecsv_bytes, _, _ = export_table_bytes(parsed, "ecsv")
                csv_bytes, _, _ = export_table_bytes(parsed, "csv")
                files["output_table.ecsv"] = ecsv_bytes
                files["output_table.csv"] = csv_bytes
            except ServiceError:
                pass
        scope_line = f"- Project ID: {run.project_id}" if run.project_id else "- Scope: account"
        readme = (
            f"# AstroAgent 天文表分析复现包\n\n"
            f"- Run ID: {run.id}\n"
            f"{scope_line}\n"
            f"- Operator: {run.operator}\n"
            f"- Created At (UTC): {run.created_at}\n"
            f"- Input Dataset IDs: {', '.join(run.input_dataset_ids) or '—'}\n"
            f"- Output Dataset ID: {run.output_dataset_id or '—'}\n\n"
            f"## 科学警告与边界\n\n"
            + "\n".join(f"- {w}" for w in run.warnings)
            + "\n\n## 软件版本\n\n"
            + json.dumps(run.software, ensure_ascii=False, indent=2)
            + "\n"
        )
        files["README.md"] = readme.encode("utf-8")
        manifest = {
            "format": "siderfolio-table-analysis",
            "version": 1,
            "run_id": run.id,
            "project_id": run.project_id,
            "operator": run.operator,
            "request_sha256": run.request_sha256,
            "created_at": run.created_at,
            "software": run.software,
            "files": {
                fname: {"bytes": len(content), "sha256": sha256_hex(content)}
                for fname, content in files.items()
            },
        }
        files["manifest.json"] = encode(manifest).encode("utf-8")

        buf = io.BytesIO()
        with ZipFile(buf, "w", compression=ZIP_DEFLATED) as zf:
            for fname, content in files.items():
                zf.writestr(fname, content)
        return buf.getvalue()
