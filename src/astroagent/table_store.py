"""租户隔离（aa_<32-hex>）的 V2.3 项目数据表与确定性分析运行持久化存储。"""

from __future__ import annotations

import json
from uuid import NAMESPACE_URL, uuid5

from astroagent.conversations import encode, utc_now
from astroagent.errors import ServiceError
from astroagent.projects import ProjectRepository
from astroagent.table_io import ParsedTable, decode_canonical_ecsv_gz, encode_canonical_ecsv_gz
from astroagent.table_schemas import (
    MAX_PROJECT_RUNS,
    MAX_PROJECT_TABLES,
    TABLE_SCHEMA_VERSION,
    AnalysisDataset,
    AnalysisRunRecord,
)
from astroagent.usage import require_storage

DDL = (
    "CREATE TABLE IF NOT EXISTS table_meta (version INTEGER PRIMARY KEY CHECK (version = 1))",
    (
        "CREATE TABLE IF NOT EXISTS analysis_datasets ("
        "id TEXT PRIMARY KEY, "
        "project_id TEXT REFERENCES projects(id) ON DELETE CASCADE, "
        "name TEXT NOT NULL, "
        "source TEXT NOT NULL, "
        "source_sha256 TEXT NOT NULL, "
        "data_sha256 TEXT NOT NULL, "
        "row_count INTEGER NOT NULL, "
        "column_count INTEGER NOT NULL, "
        "record TEXT NOT NULL, "
        "data_gz BYTEA NOT NULL, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL)"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_analysis_datasets_proj "
        "ON analysis_datasets (project_id, created_at DESC)"
    ),
    (
        "CREATE TABLE IF NOT EXISTS analysis_runs ("
        "id TEXT PRIMARY KEY, "
        "project_id TEXT REFERENCES projects(id) ON DELETE CASCADE, "
        "operator TEXT NOT NULL, "
        "state TEXT NOT NULL, "
        "request_sha256 TEXT NOT NULL, "
        "output_dataset_id TEXT REFERENCES analysis_datasets(id) ON DELETE SET NULL, "
        "record TEXT NOT NULL, "
        "created_at TEXT NOT NULL)"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_analysis_runs_proj "
        "ON analysis_runs (project_id, created_at DESC)"
    ),
    f"INSERT INTO table_meta(version) VALUES({TABLE_SCHEMA_VERSION}) "
    "ON CONFLICT (version) DO NOTHING",
)


def ready(db) -> bool:
    if getattr(db, "dialect", None) != "postgresql":
        return False
    if not db.execute("SELECT to_regclass('table_meta')").fetchone()[0]:
        return False
    row = db.execute("SELECT version FROM table_meta").fetchone()
    return bool(row and row[0] == TABLE_SCHEMA_VERSION)


def used(db) -> int:
    if not ready(db):
        return 0
    ds_bytes = int(
        db.execute(
            "SELECT COALESCE(SUM(octet_length(record) + octet_length(data_gz)), 0) "
            "FROM analysis_datasets"
        ).fetchone()[0]
    )
    run_bytes = int(
        db.execute("SELECT COALESCE(SUM(octet_length(record)), 0) FROM analysis_runs").fetchone()[0]
    )
    return ds_bytes + run_bytes


_CLEANUP_CID_EXPR = (
    "COALESCE("
    "NULLIF(record::jsonb->>'cleanup_conversation_id', ''), "
    "NULLIF(record::jsonb #>> '{lineage,origin,conversation_id}', ''), "
    "''"
    ")"
)
_IS_SAVED_EXPR = (
    "("
    "COALESCE(record::jsonb->>'lifecycle', '') = 'saved' "
    "OR COALESCE(record::jsonb #>> '{lineage,origin,retained}', 'false') = 'true'"
    ")"
)


def _not_found_message(project_id: str | None, noun: str) -> str:
    return (
        f"该项目中不存在此{noun}。" if project_id is not None else f"当前账号空间中不存在此{noun}。"
    )


def _normalize_dataset_record(raw: str) -> AnalysisDataset:
    data = json.loads(raw)
    origin = (data.get("lineage") or {}).get("origin") or {}
    if "lifecycle" not in data:
        retained = bool(origin.get("retained"))
        has_conv = bool(origin.get("conversation_id"))
        data["lifecycle"] = "saved" if (retained or not has_conv) else "ephemeral"
    if data.get("cleanup_conversation_id") is None and data["lifecycle"] == "ephemeral":
        if origin.get("conversation_id"):
            data["cleanup_conversation_id"] = origin.get("conversation_id")
    if data.get("source_conversation_id") is None:
        src_cid = origin.get("source_conversation_id") or origin.get("conversation_id")
        if src_cid:
            data["source_conversation_id"] = src_cid
    return AnalysisDataset.model_validate(data)


def delete_conversation_tables(db, conversation_id: str, *, owner_project_id: str | None) -> None:
    """Delete only ephemeral chat-owned tables/runs and tombstone saved tables' source."""
    if not ready(db):
        return
    datasets = db.execute(
        f"DELETE FROM analysis_datasets "
        f"WHERE {_CLEANUP_CID_EXPR}=? AND NOT {_IS_SAVED_EXPR} RETURNING project_id",
        (conversation_id,),
    ).fetchall()
    # Mark saved datasets derived from this conversation as source_deleted without leaking text.
    saved_rows = db.execute(
        "SELECT id, project_id, record FROM analysis_datasets "
        f"WHERE {_IS_SAVED_EXPR} AND ("
        "record::jsonb->>'source_conversation_id'=? "
        "OR record::jsonb #>> '{lineage,origin,source_conversation_id}'=?"
        ")",
        (conversation_id, conversation_id),
    ).fetchall()
    for row in saved_rows:
        ds_id, _ds_pid, rec_raw = row[0], row[1], row[2]
        rec = json.loads(rec_raw)
        rec["source_deleted"] = True
        rec["cleanup_conversation_id"] = None
        origin = (rec.get("lineage") or {}).get("origin")
        if isinstance(origin, dict):
            origin.pop("conversation_id", None)
            origin["source_deleted"] = True
        db.execute(
            "UPDATE analysis_datasets SET record=?, updated_at=? WHERE id=?",
            (encode(rec), utc_now(), ds_id),
        )
    # Delete ephemeral runs not referenced by any remaining saved dataset.
    runs = db.execute(
        "DELETE FROM analysis_runs r "
        "WHERE r.record::jsonb->>'conversation_id'=? "
        "AND NOT EXISTS ("
        "SELECT 1 FROM analysis_datasets d "
        "WHERE d.record::jsonb #>> '{lineage,run_id}' = r.id"
        ") RETURNING r.project_id",
        (conversation_id,),
    ).fetchall()
    for project_id in {row[0] for row in (*datasets, *runs)} - {owner_project_id, None}:
        # The conversation repository already touches the owning project on detach.
        value = ProjectRepository._get(db, "projects", project_id)
        value["revision"] += 1
        value["updated_at"] = utc_now()
        ProjectRepository._put(db, "projects", value)


def count_conversation_tables(
    db, conversation_id: str, source_project_id: str | None
) -> dict[str, int]:
    """Count ephemeral vs saved tables and runs associated with a conversation in source scope."""
    if not ready(db):
        return {"ephemeral_tables": 0, "saved_tables": 0, "ephemeral_runs": 0}
    ephemeral_tables = int(
        db.execute(
            f"SELECT count(*) FROM analysis_datasets "
            f"WHERE project_id IS NOT DISTINCT FROM ? "
            f"AND {_CLEANUP_CID_EXPR}=? AND NOT {_IS_SAVED_EXPR}",
            (source_project_id, conversation_id),
        ).fetchone()[0]
    )
    saved_tables = int(
        db.execute(
            f"SELECT count(*) FROM analysis_datasets "
            f"WHERE project_id IS NOT DISTINCT FROM ? "
            f"AND {_IS_SAVED_EXPR} AND ("
            "record::jsonb->>'source_conversation_id'=? "
            "OR record::jsonb #>> '{lineage,origin,source_conversation_id}'=?"
            ")",
            (source_project_id, conversation_id, conversation_id),
        ).fetchone()[0]
    )
    ephemeral_runs = int(
        db.execute(
            "SELECT count(*) FROM analysis_runs r "
            "WHERE r.project_id IS NOT DISTINCT FROM ? "
            "AND r.record::jsonb->>'conversation_id'=? "
            "AND NOT EXISTS ("
            "SELECT 1 FROM analysis_datasets d "
            "WHERE d.record::jsonb #>> '{lineage,run_id}' = r.id AND "
            f"{_IS_SAVED_EXPR.replace('record::', 'd.record::')}"
            ")",
            (source_project_id, conversation_id),
        ).fetchone()[0]
    )
    return {
        "ephemeral_tables": ephemeral_tables,
        "saved_tables": saved_tables,
        "ephemeral_runs": ephemeral_runs,
    }


def move_conversation_tables(
    db,
    conversation_id: str,
    source_project_id: str | None,
    target_project_id: str | None,
) -> int:
    """Move only ephemeral conversation-owned tables/runs to target scope; saved stay in source."""
    if not ready(db) or source_project_id == target_project_id:
        return 0
    ds_rows = db.execute(
        f"SELECT id, record FROM analysis_datasets "
        f"WHERE project_id IS NOT DISTINCT FROM ? "
        f"AND {_CLEANUP_CID_EXPR}=? AND NOT {_IS_SAVED_EXPR}",
        (source_project_id, conversation_id),
    ).fetchall()
    if ds_rows:
        target_count = int(
            db.execute(
                "SELECT count(*) FROM analysis_datasets WHERE project_id IS NOT DISTINCT FROM ?",
                (target_project_id,),
            ).fetchone()[0]
        )
        if target_count + len(ds_rows) > MAX_PROJECT_TABLES:
            raise ServiceError(
                409,
                "table_dataset_limit",
                f"目标范围数据表数量将超过上限（{MAX_PROJECT_TABLES}），请先清理目标范围表格后再移动会话。",
            )
        now = utc_now()
        for row in ds_rows:
            ds_id, rec_raw = row[0], row[1]
            rec = json.loads(rec_raw)
            rec["project_id"] = target_project_id
            rec["updated_at"] = now
            db.execute(
                "UPDATE analysis_datasets SET project_id=?, record=?, updated_at=? WHERE id=?",
                (target_project_id, encode(rec), now, ds_id),
            )
    run_rows = db.execute(
        "SELECT r.id, r.record FROM analysis_runs r "
        "WHERE r.project_id IS NOT DISTINCT FROM ? "
        "AND r.record::jsonb->>'conversation_id'=? "
        "AND NOT EXISTS ("
        "SELECT 1 FROM analysis_datasets d "
        "WHERE d.record::jsonb #>> '{lineage,run_id}' = r.id AND "
        f"{_IS_SAVED_EXPR.replace('record::', 'd.record::')}"
        ")",
        (source_project_id, conversation_id),
    ).fetchall()
    for row in run_rows:
        run_id, rec_raw = row[0], row[1]
        rec = json.loads(rec_raw)
        rec["project_id"] = target_project_id
        db.execute(
            "UPDATE analysis_runs SET project_id=?, record=? WHERE id=?",
            (target_project_id, encode(rec), run_id),
        )
    return len(ds_rows)


class TableStore:
    def __init__(self, repo):
        self.repo = repo
        self.projects = ProjectRepository(repo)

    def _ensure_ready(self, db) -> None:
        if getattr(db, "dialect", None) != "postgresql":
            raise ServiceError(
                503,
                "table_storage_unavailable",
                "天文数据表存储仅支持已就绪的 PostgreSQL 数据库。",
            )
        if not ready(db):
            for statement in DDL:
                db.execute(statement)

    def list_datasets_page(
        self,
        project_id: str | None,
        *,
        conversation_id: str | None = None,
        saved_only: bool = False,
        include_ids: list[str] | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> tuple[list[AnalysisDataset], int, bool]:
        with self.repo.connection() as db:
            if project_id is not None:
                self.projects._project(db, project_id)
            if not ready(db):
                return [], 0, False
            where = ["project_id IS NOT DISTINCT FROM ?"]
            params: list[object] = [project_id]
            extra_ids = [item for item in (include_ids or []) if item]
            if saved_only:
                where.append(f"({_IS_SAVED_EXPR} OR {_CLEANUP_CID_EXPR} = '')")
            elif conversation_id:
                if project_id is None:
                    # Independent chat: only current conversation's temp tables + explicit refs.
                    if extra_ids:
                        placeholders = ",".join("?" for _ in extra_ids)
                        where.append(f"({_CLEANUP_CID_EXPR}=? OR id IN ({placeholders}))")
                        params.append(conversation_id)
                        params.extend(extra_ids)
                    else:
                        where.append(f"{_CLEANUP_CID_EXPR}=?")
                        params.append(conversation_id)
                else:
                    # Project chat: current conversation's temp tables + saved project tables.
                    if extra_ids:
                        placeholders = ",".join("?" for _ in extra_ids)
                        where.append(
                            f"({_CLEANUP_CID_EXPR} IN ('', ?) OR {_IS_SAVED_EXPR} OR id IN ({placeholders}))"  # noqa: E501
                        )
                        params.append(conversation_id)
                        params.extend(extra_ids)
                    else:
                        where.append(f"({_CLEANUP_CID_EXPR} IN ('', ?) OR {_IS_SAVED_EXPR})")
                        params.append(conversation_id)
            where_sql = " WHERE " + " AND ".join(where)
            total = int(
                db.execute("SELECT count(*) FROM analysis_datasets" + where_sql, params).fetchone()[
                    0
                ]
            )
            order_params: list[object] = []
            if conversation_id:
                order_sql = f" ORDER BY CASE WHEN {_CLEANUP_CID_EXPR}=? THEN 0 ELSE 1 END, created_at DESC, id DESC"  # noqa: E501
                order_params.append(conversation_id)
            else:
                order_sql = " ORDER BY created_at DESC, id DESC"
            query = "SELECT record FROM analysis_datasets" + where_sql + order_sql
            query_params: list[object] = [*params, *order_params]
            bounded_offset = max(0, int(offset))
            if limit is not None:
                bounded_limit = max(1, min(int(limit), MAX_PROJECT_TABLES))
                query += " LIMIT ? OFFSET ?"
                query_params.extend([bounded_limit + 1, bounded_offset])
                rows = db.execute(query, query_params).fetchall()
                has_more = len(rows) > bounded_limit
                rows = rows[:bounded_limit]
            else:
                rows = db.execute(query, query_params).fetchall()
                has_more = False
            return [_normalize_dataset_record(row[0]) for row in rows], total, has_more

    def list_datasets(
        self,
        project_id: str | None,
        *,
        conversation_id: str | None = None,
        saved_only: bool = False,
        include_ids: list[str] | None = None,
    ) -> list[AnalysisDataset]:
        items, _, _ = self.list_datasets_page(
            project_id,
            conversation_id=conversation_id,
            saved_only=saved_only,
            include_ids=include_ids,
        )
        return items

    def list_runs_page(
        self,
        project_id: str | None,
        *,
        conversation_id: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> tuple[list[AnalysisRunRecord], int, bool]:
        with self.repo.connection() as db:
            if project_id is not None:
                self.projects._project(db, project_id)
            if not ready(db):
                return [], 0, False
            where = ["project_id IS NOT DISTINCT FROM ?"]
            params: list[object] = [project_id]
            if conversation_id:
                where.append("COALESCE(record::jsonb->>'conversation_id', '') IN ('', ?)")
                params.append(conversation_id)
            where_sql = " WHERE " + " AND ".join(where)
            total = int(
                db.execute("SELECT count(*) FROM analysis_runs" + where_sql, params).fetchone()[0]
            )
            query = (
                "SELECT record FROM analysis_runs"
                + where_sql
                + " ORDER BY created_at DESC, id DESC"
            )
            query_params: list[object] = list(params)
            bounded_offset = max(0, int(offset))
            if limit is not None:
                bounded_limit = max(1, min(int(limit), MAX_PROJECT_RUNS))
                query += " LIMIT ? OFFSET ?"
                query_params.extend([bounded_limit + 1, bounded_offset])
                rows = db.execute(query, query_params).fetchall()
                has_more = len(rows) > bounded_limit
                rows = rows[:bounded_limit]
            else:
                rows = db.execute(query, query_params).fetchall()
                has_more = False
            return [AnalysisRunRecord.model_validate_json(row[0]) for row in rows], total, has_more

    def list_runs(
        self, project_id: str | None, *, conversation_id: str | None = None
    ) -> list[AnalysisRunRecord]:
        items, _, _ = self.list_runs_page(project_id, conversation_id=conversation_id)
        return items

    def get_dataset(self, project_id: str | None, dataset_id: str) -> AnalysisDataset:
        with self.repo.connection() as db:
            if project_id is not None:
                self.projects._project(db, project_id)
            if not ready(db):
                raise ServiceError(
                    404, "table_dataset_not_found", _not_found_message(project_id, "数据表")
                )
            row = db.execute(
                (
                    "SELECT record FROM analysis_datasets WHERE id=? AND project_id "
                    "IS NOT DISTINCT FROM ?"
                ),
                (dataset_id, project_id),
            ).fetchone()
            if row is None:
                raise ServiceError(
                    404, "table_dataset_not_found", _not_found_message(project_id, "数据表")
                )
            return _normalize_dataset_record(row[0])

    def get_dataset_with_data(
        self, project_id: str | None, dataset_id: str
    ) -> tuple[AnalysisDataset, ParsedTable, bytes]:
        with self.repo.connection() as db:
            if project_id is not None:
                self.projects._project(db, project_id)
            if not ready(db):
                raise ServiceError(
                    404, "table_dataset_not_found", _not_found_message(project_id, "数据表")
                )
            row = db.execute(
                (
                    "SELECT record, data_gz FROM analysis_datasets WHERE id=? AND "
                    "project_id IS NOT DISTINCT FROM ?"
                ),
                (dataset_id, project_id),
            ).fetchone()
            if row is None:
                raise ServiceError(
                    404, "table_dataset_not_found", _not_found_message(project_id, "数据表")
                )
            dataset = _normalize_dataset_record(row[0])
            gz_bytes = bytes(row[1])
        parsed = decode_canonical_ecsv_gz(gz_bytes)
        return dataset, parsed, gz_bytes

    def _require_conversation(self, db, conversation_id: str, project_id: str | None = None):
        self.repo._conversation(db, conversation_id)
        membership = db.execute(
            "SELECT project_id FROM project_conversations WHERE conversation_id=?",
            (conversation_id,),
        ).fetchone()
        current_project = membership[0] if membership else None
        if current_project != project_id:
            raise ServiceError(409, "conversation_project_mismatch", "所选对话不属于该项目。")

    def save_dataset(
        self,
        *,
        dataset_id: str,
        project_id: str | None,
        name: str,
        source: str,
        source_sha256: str,
        parsed: ParsedTable,
        lineage,
        warnings: list[str] | None = None,
        require_conversation_project: bool = False,
        lifecycle: str | None = None,
        cleanup_conversation_id: str | None = None,
        source_conversation_id: str | None = None,
        version_label: str | None = None,
        truncated: bool | None = None,
    ) -> AnalysisDataset:
        _, gz_bytes, data_sha256 = encode_canonical_ecsv_gz(parsed)
        now = utc_now()
        origin_cid = (
            lineage.origin.get("conversation_id") if isinstance(lineage.origin, dict) else None
        )
        effective_lifecycle = lifecycle or ("ephemeral" if origin_cid else "saved")
        effective_cleanup_cid = (
            cleanup_conversation_id
            if cleanup_conversation_id is not None
            else (origin_cid if effective_lifecycle == "ephemeral" else None)
        )
        effective_source_cid = (
            source_conversation_id
            or (
                lineage.origin.get("source_conversation_id")
                if isinstance(lineage.origin, dict)
                else None
            )
            or origin_cid
        )
        dataset = AnalysisDataset(
            id=dataset_id,
            project_id=project_id,
            name=name.strip()[:128] or "未命名数据表",
            source=source,
            format=parsed.format,
            source_sha256=source_sha256,
            data_sha256=data_sha256,
            row_count=len(parsed.rows),
            column_count=len(parsed.columns),
            columns=parsed.columns,
            coordinate_frame=parsed.coordinate_frame,
            ref_epoch=parsed.ref_epoch,
            header_meta=parsed.header_meta or {},
            lineage=lineage,
            warnings=list(dict.fromkeys([*(parsed.warnings or []), *(warnings or [])])),
            lifecycle=effective_lifecycle,
            cleanup_conversation_id=effective_cleanup_cid,
            source_conversation_id=effective_source_cid,
            source_deleted=False,
            version_label=version_label,
            truncated=truncated,
            created_at=now,
            updated_at=now,
        )
        return self._persist_dataset(dataset, gz_bytes, require_conversation_project)

    def next_version_label(self, db, target_project_id: str | None, base_name: str) -> str:
        if not ready(db):
            return "v1"
        rows = db.execute(
            f"SELECT name, record FROM analysis_datasets "
            f"WHERE project_id IS NOT DISTINCT FROM ? AND {_IS_SAVED_EXPR}",
            (target_project_id,),
        ).fetchall()
        prefix = base_name.strip().lower()
        existing_n = 0
        for row in rows:
            row_name, rec_raw = row[0], row[1]
            rec = json.loads(rec_raw)
            vlabel = rec.get("version_label") or ""
            clean_row = str(row_name or "").strip().lower()
            if (
                clean_row == prefix
                or clean_row.startswith(prefix + " v")
                or clean_row.startswith(prefix + " ·")
            ):
                if isinstance(vlabel, str) and vlabel.startswith("v") and vlabel[1:].isdigit():
                    existing_n = max(existing_n, int(vlabel[1:]))
                else:
                    existing_n = max(existing_n, 1)
        return f"v{existing_n + 1}"

    def retain_dataset(
        self,
        project_id: str | None,
        dataset_id: str,
        *,
        target_project_id: str | None = ...,
        name: str | None = None,
        idempotency_key: str | None = None,
    ) -> AnalysisDataset:
        """Make a durable, byte-identical saved version in target scope without moving the chat."""
        dest_project_id = project_id if target_project_id is ... else target_project_id
        with self.repo.connection() as db:
            self._ensure_ready(db)
            if dest_project_id is not None:
                self.projects._project(db, dest_project_id)
            row = db.execute(
                "SELECT record,data_gz FROM analysis_datasets "
                "WHERE id=? AND project_id IS NOT DISTINCT FROM ?",
                (dataset_id, project_id),
            ).fetchone()
            if row is None:
                raise ServiceError(
                    404, "table_dataset_not_found", _not_found_message(project_id, "数据表")
                )
            dataset = _normalize_dataset_record(row[0])
            data = bytes(row[1])
            base_name = (name or dataset.name).strip()[:112] or "未命名数据表"
            key_parts = (
                f"astroagent:retained:{dest_project_id}:{dataset.id}:{dataset.data_sha256}"
                + (f":{idempotency_key}" if idempotency_key else "")
            )
            retained_id = str(uuid5(NAMESPACE_URL, key_parts))
            existing = db.execute(
                "SELECT record FROM analysis_datasets WHERE id=?",
                (retained_id,),
            ).fetchone()
            if existing is not None:
                old = _normalize_dataset_record(existing[0])
                if old.project_id == dest_project_id and old.data_sha256 == dataset.data_sha256:
                    return old
            version_label = self.next_version_label(db, dest_project_id, base_name)
        origin = dict(dataset.lineage.origin)
        source_cid = (
            dataset.source_conversation_id
            or origin.pop("conversation_id", None)
            or origin.get("source_conversation_id")
        )
        if source_cid:
            origin["source_conversation_id"] = source_cid
        origin["source_dataset_id"] = dataset.id
        origin["source_project_id"] = project_id
        origin["retained"] = True
        dataset.lineage.origin = origin
        dataset.id = retained_id
        dataset.project_id = dest_project_id
        dataset.lifecycle = "saved"
        dataset.cleanup_conversation_id = None
        dataset.source_conversation_id = source_cid
        dataset.version_label = version_label
        dataset.name = f"{base_name} {version_label}"[:128]
        dataset.created_at = dataset.updated_at = utc_now()
        return self._persist_dataset(dataset, data, False)

    def _persist_dataset(
        self, dataset: AnalysisDataset, gz_bytes: bytes, require_conversation_project: bool
    ) -> AnalysisDataset:
        project_id = dataset.project_id
        dataset_id = dataset.id
        source_sha256 = dataset.source_sha256
        data_sha256 = dataset.data_sha256
        # Fast-path idempotent check BEFORE quota check or write lock.
        with self.repo.connection() as db:
            if ready(db):
                existing = db.execute(
                    "SELECT record FROM analysis_datasets WHERE id=?",
                    (dataset_id,),
                ).fetchone()
                if existing is not None:
                    old = _normalize_dataset_record(existing[0])
                    if (
                        old.project_id != project_id
                        or old.source_sha256 != source_sha256
                        or old.data_sha256 != data_sha256
                    ):
                        raise ServiceError(
                            409, "table_dataset_conflict", "同一数据表标识不能用于不同内容。"
                        )
                    return old
        record_json = encode(dataset.model_dump(mode="json"))
        require_storage(len(gz_bytes) + len(record_json.encode("utf-8")))
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            if project_id is not None:
                self.projects._project(db, project_id)
            conversation_id = dataset.cleanup_conversation_id or dataset.lineage.origin.get(
                "conversation_id"
            )
            if conversation_id:
                if require_conversation_project:
                    self._require_conversation(db, conversation_id, project_id)
                else:
                    self.repo._conversation(db, conversation_id)
            existing = db.execute(
                "SELECT record FROM analysis_datasets WHERE id=?",
                (dataset_id,),
            ).fetchone()
            if existing is not None:
                old = _normalize_dataset_record(existing[0])
                if (
                    old.project_id != project_id
                    or old.source_sha256 != source_sha256
                    or old.data_sha256 != data_sha256
                ):
                    raise ServiceError(
                        409, "table_dataset_conflict", "同一数据表标识不能用于不同内容。"
                    )
                return old
            count = db.execute(
                "SELECT count(*) FROM analysis_datasets WHERE project_id IS NOT DISTINCT FROM ?",
                (project_id,),
            ).fetchone()[0]
            if count >= MAX_PROJECT_TABLES:
                raise ServiceError(
                    409,
                    "table_dataset_limit",
                    f"当前范围最多保存 {MAX_PROJECT_TABLES} 张数据表，请先清理无用表格。",
                )
            db.execute(
                "INSERT INTO analysis_datasets("
                "id, project_id, name, source, source_sha256, data_sha256, "
                "row_count, column_count, record, data_gz, created_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    dataset.id,
                    dataset.project_id,
                    dataset.name,
                    dataset.source,
                    dataset.source_sha256,
                    dataset.data_sha256,
                    dataset.row_count,
                    dataset.column_count,
                    record_json,
                    gz_bytes,
                    dataset.created_at,
                    dataset.updated_at,
                ),
            )
            if project_id is not None:
                self.projects._touch(db, project_id)
            self.projects._budget(db)
            return dataset

    def delete_dataset(self, project_id: str | None, dataset_id: str) -> None:
        with self.repo.connection() as db, self.repo.transaction(db):
            if project_id is not None:
                self.projects._project(db, project_id)
            if not ready(db):
                raise ServiceError(
                    404, "table_dataset_not_found", _not_found_message(project_id, "数据表")
                )
            row = db.execute(
                "SELECT id FROM analysis_datasets WHERE id=? AND project_id IS NOT DISTINCT FROM ?",
                (dataset_id, project_id),
            ).fetchone()
            if row is None:
                raise ServiceError(
                    404, "table_dataset_not_found", _not_found_message(project_id, "数据表")
                )
            db.execute(
                "DELETE FROM analysis_datasets WHERE id=? AND project_id IS NOT DISTINCT FROM ?",
                (dataset_id, project_id),
            )
            if project_id is not None:
                self.projects._touch(db, project_id)

    def get_run(self, project_id: str | None, run_id: str) -> AnalysisRunRecord:
        with self.repo.connection() as db:
            if project_id is not None:
                self.projects._project(db, project_id)
            if not ready(db):
                raise ServiceError(
                    404, "table_run_not_found", _not_found_message(project_id, "分析记录")
                )
            row = db.execute(
                "SELECT record FROM analysis_runs WHERE id=? AND project_id IS NOT DISTINCT FROM ?",
                (run_id, project_id),
            ).fetchone()
            if row is None:
                raise ServiceError(
                    404, "table_run_not_found", _not_found_message(project_id, "分析记录")
                )
            return AnalysisRunRecord.model_validate_json(row[0])

    def save_run(self, run: AnalysisRunRecord) -> AnalysisRunRecord:
        record_json = encode(run.model_dump(mode="json"))
        require_storage(len(record_json.encode("utf-8")))
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            if run.project_id is not None:
                self.projects._project(db, run.project_id)
            if run.conversation_id:
                self._require_conversation(db, run.conversation_id, run.project_id)
            count = db.execute(
                "SELECT count(*) FROM analysis_runs WHERE project_id IS NOT DISTINCT FROM ?",
                (run.project_id,),
            ).fetchone()[0]
            if count >= MAX_PROJECT_RUNS:
                # 保留最近 MAX_PROJECT_RUNS 条，超出则淘汰最老记录避免阻塞科研分析
                oldest = db.execute(
                    "SELECT id FROM analysis_runs WHERE project_id IS NOT DISTINCT FROM ? "
                    "ORDER BY created_at ASC LIMIT ?",
                    (run.project_id, count - MAX_PROJECT_RUNS + 1),
                ).fetchall()
                for row in oldest:
                    db.execute("DELETE FROM analysis_runs WHERE id=?", (row[0],))
            db.execute(
                "INSERT INTO analysis_runs("
                "id, project_id, operator, state, request_sha256, "
                "output_dataset_id, record, created_at"
                ") VALUES(?,?,?,?,?,?,?,?)",
                (
                    run.id,
                    run.project_id,
                    run.operator,
                    run.state,
                    run.request_sha256,
                    run.output_dataset_id,
                    record_json,
                    run.created_at,
                ),
            )
            if run.project_id is not None:
                self.projects._touch(db, run.project_id)
            self.projects._budget(db)
            return run
