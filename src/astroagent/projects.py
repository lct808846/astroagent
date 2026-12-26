"""项目、不可变响应副本与短事务；不在数据库事务内访问外部服务。"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
from uuid import NAMESPACE_URL, uuid4, uuid5

from astroagent import __version__
from astroagent.conversation_schemas import Turn
from astroagent.conversations import encode, utc_now
from astroagent.errors import ServiceError
from astroagent.project_schemas import Project, Rerun, Snapshot
from astroagent.schemas import ErrorInfo


def normalize_project_record(raw: dict, *, keep_internal: bool = False) -> dict:
    """Normalize legacy project records for P13 (description vs instructions) &
    P20 (archived_at)."""
    value = dict(raw)
    if "instructions" not in value:
        legacy_desc = str(value.get("description") or "")
        value["instructions"] = legacy_desc
        value["instructions_needs_review"] = bool(legacy_desc.strip())
    else:
        value.setdefault("instructions_needs_review", False)
    value["memory_scope"] = value.get("memory_scope") or "project_and_global"
    value.setdefault("archived_at", None)
    if not keep_internal:
        return {k: v for k, v in value.items() if k in Project.model_fields}
    return value


def software_versions():
    values = {"astroagent": __version__}
    for name in ("astroquery", "astropy", "numpy", "matplotlib"):
        try:
            values[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            values[name] = "unavailable"
    return values


def conflict(text="项目已更新，请刷新后重试。"):
    return ServiceError(409, "project_revision_conflict", text)


class ProjectRepository:
    def __init__(self, repository):
        self.repo = repository
        self.settings = repository.settings

    @staticmethod
    def _get(db, table, identifier, project_id=None):
        row = db.execute(f"SELECT record FROM {table} WHERE id=?", (identifier,)).fetchone()
        value = json.loads(row[0]) if row else None
        if value is None or (project_id is not None and value["project_id"] != project_id):
            raise ServiceError(404, "project_record_not_found", "项目或该项目中的记录不存在。")
        return value

    @staticmethod
    def _put(db, table, value):
        db.execute(f"UPDATE {table} SET record=? WHERE id=?", (encode(value), value["id"]))

    def _project(self, db, identifier, revision=None):
        value = self._get(db, "projects", identifier)
        if revision is not None and value["revision"] != revision:
            raise conflict()
        return value

    def _touch(self, db, identifier):
        value = self._project(db, identifier)
        value["revision"] += 1
        value["updated_at"] = utc_now()
        self._put(db, "projects", value)
        return value

    def _budget(self, db):
        if self.repo._used(db) > self.settings.storage_bytes:
            raise ServiceError(
                409, "project_storage_limit", "完整项目超出本地存储预算，未裁剪或覆盖历史。"
            )

    @staticmethod
    def _idle(db, project_id):
        from astroagent.agent_schema import assert_project_agent_idle
        from astroagent.plot_store import assert_idle

        assert_idle(db, project_id)
        assert_project_agent_idle(db, project_id)
        if getattr(db, "dialect", None) == "postgresql":
            if db.execute(
                (
                    "SELECT 1 FROM rag_answers WHERE project_"
                    "id=? AND state='running' UNION ALL SELEC"
                    "T 1 FROM rag_indexes WHERE project_id=? "
                    "AND state='running'"
                ),
                (project_id, project_id),
            ).fetchone():
                raise ServiceError(
                    409, "project_busy", "项目正在构建索引或生成文献问答，请先核对保存状态。"
                )
        if db.execute(
            "SELECT 1 FROM knowledge_operations WHERE project_id=? AND state='parsing'",
            (project_id,),
        ).fetchone():
            raise ServiceError(409, "project_busy", "项目正在解析文档，请先核对状态。")
        if db.execute(
            "SELECT 1 FROM workflows WHERE project_id=? AND state='running'", (project_id,)
        ).fetchone():
            raise ServiceError(409, "project_busy", "项目中有运行中的科研流程，请先读取其状态。")
        if db.execute(
            "SELECT 1 FROM reruns WHERE project_id=? AND state='running'", (project_id,)
        ).fetchone():
            raise ServiceError(409, "project_busy", "项目正在重跑查询，请等待完成或恢复状态。")
        if db.execute(
            """SELECT 1 FROM turns t JOIN project_conversations m
            ON t.conversation_id=m.conversation_id WHERE m.project_id=? AND t.state='running'""",
            (project_id,),
        ).fetchone():
            raise ServiceError(409, "project_busy", "项目中有运行中的会话，请稍后重试。")

    def list(self, *, include_archived: bool = False):
        with self.repo.connection() as db:
            values = [
                normalize_project_record(json.loads(r[0]))
                for r in db.execute("SELECT record FROM projects")
            ]
            if not include_archived:
                values = [item for item in values if not item.get("archived_at")]
            return sorted(values, key=lambda x: (x["updated_at"], x["id"]), reverse=True)

    def list_archived(self):
        with self.repo.connection() as db:
            values = [
                normalize_project_record(json.loads(r[0]))
                for r in db.execute("SELECT record FROM projects")
            ]
            archived = [item for item in values if item.get("archived_at")]
            return sorted(
                archived, key=lambda x: (x.get("archived_at") or "", x["id"]), reverse=True
            )

    def create(self, request):
        with self.repo.connection() as db, self.repo.transaction(db):
            count = db.execute("SELECT count(*) FROM projects").fetchone()[0]
            if count >= 20:
                raise ServiceError(409, "project_limit", "最多保存20个项目。")
            payload = request.model_dump()
            instructions = payload.get("instructions")
            if instructions is None:
                instructions = ""
            payload["instructions"] = instructions
            value = Project(
                id=str(uuid4()),
                **payload,
                instructions_needs_review=False,
                archived_at=None,
                revision=0,
                created_at=utc_now(),
                updated_at=utc_now(),
            ).model_dump()
            db.execute("INSERT INTO projects VALUES (?,?)", (value["id"], encode(value)))
            self._budget(db)
            return value

    def detail(self, identifier):
        with self.repo.connection() as db:
            # One read transaction across all related rows; batch counts in a single SQL query.
            db.execute("BEGIN")
            raw = self._project(db, identifier)
            value = normalize_project_record(raw)
            value["conversation_ids"] = [
                r[0]
                for r in db.execute(
                    "SELECT conversation_id FROM project_conversations "
                    "WHERE project_id=? ORDER BY conversation_id",
                    (identifier,),
                )
            ]
            value["snapshots"] = [
                self.summary(json.loads(r[0]))
                for r in db.execute(
                    "SELECT record FROM snapshots WHERE project_id=? ORDER BY rowid", (identifier,)
                )
            ]
            value["reruns"] = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT record FROM reruns WHERE project_id=? ORDER BY rowid", (identifier,)
                )
            ]
            is_pg = getattr(db, "dialect", None) == "postgresql"
            if is_pg:
                counts = db.execute(
                    "SELECT "
                    "(SELECT count(*) FROM rag_answers WHERE project_id=?) AS rag_answer_count, "
                    "(SELECT count(*) FROM rag_answer_requests WHERE project_id=?) AS"
                    " rag_request_count, "
                    "(SELECT count(*) FROM project_links WHERE project_id=?) AS link_count, "
                    "(SELECT count(*) FROM project_link_requests WHERE project_id=?) "
                    "AS link_request_count, "
                    "(SELECT count(*) FROM workflows WHERE project_id=?) AS workflow_count, "
                    "(SELECT count(*) FROM knowledge_documents WHERE project_id=?) AS"
                    " document_count, "
                    "(SELECT count(*) FROM knowledge_versions WHERE project_id=?) AS "
                    "document_version_count, "
                    "(SELECT coalesce(sum(length(content)),0) FROM knowledge_versions"
                    " WHERE project_id=?) AS document_bytes, "
                    "(SELECT count(*) FROM knowledge_evidence WHERE project_id=?) AS "
                    "knowledge_evidence_count, "
                    "(SELECT count(*) FROM workflows WHERE project_id=? AND state='running') AS running_workflow_count",  # noqa: E501
                    (identifier,) * 10,
                ).fetchone()
                value["rag_answer_count"] = int(counts[0])
                value["rag_request_count"] = int(counts[1])
                value["link_count"] = int(counts[2])
                value["link_request_count"] = int(counts[3])
                value["workflow_count"] = int(counts[4])
                value["document_count"] = int(counts[5])
                value["document_version_count"] = int(counts[6])
                value["document_bytes"] = int(counts[7])
                value["knowledge_evidence_count"] = int(counts[8])
                value["running_workflow_count"] = int(counts[9])
            else:
                counts = db.execute(
                    "SELECT "
                    "(SELECT count(*) FROM project_links WHERE project_id=?) AS link_count, "
                    "(SELECT count(*) FROM project_link_requests WHERE project_id=?) "
                    "AS link_request_count, "
                    "(SELECT count(*) FROM workflows WHERE project_id=?) AS workflow_count, "
                    "(SELECT count(*) FROM knowledge_documents WHERE project_id=?) AS"
                    " document_count, "
                    "(SELECT count(*) FROM knowledge_versions WHERE project_id=?) AS "
                    "document_version_count, "
                    "(SELECT coalesce(sum(length(content)),0) FROM knowledge_versions"
                    " WHERE project_id=?) AS document_bytes, "
                    "(SELECT count(*) FROM knowledge_evidence WHERE project_id=?) AS "
                    "knowledge_evidence_count, "
                    "(SELECT count(*) FROM workflows WHERE project_id=? AND state='running') AS running_workflow_count",  # noqa: E501
                    (identifier,) * 8,
                ).fetchone()
                value["link_count"] = int(counts[0])
                value["link_request_count"] = int(counts[1])
                value["workflow_count"] = int(counts[2])
                value["document_count"] = int(counts[3])
                value["document_version_count"] = int(counts[4])
                value["document_bytes"] = int(counts[5])
                value["knowledge_evidence_count"] = int(counts[6])
                value["running_workflow_count"] = int(counts[7])
            db.commit()
            return value

    def list_snapshots(self, identifier: str, *, limit: int | None = None, offset: int = 0):
        with self.repo.connection() as db:
            self._project(db, identifier)
            sql_text = "SELECT record FROM snapshots WHERE project_id=? ORDER BY rowid DESC"
            params: list[object] = [identifier]
            if limit is not None:
                bounded = max(1, min(int(limit), 100))
                sql_text += " LIMIT ? OFFSET ?"
                params.extend([bounded, max(0, int(offset))])
            return [self.summary(json.loads(r[0])) for r in db.execute(sql_text, params)]

    def list_reruns(self, identifier: str, *, limit: int | None = None, offset: int = 0):
        with self.repo.connection() as db:
            self._project(db, identifier)
            sql_text = "SELECT record FROM reruns WHERE project_id=? ORDER BY rowid DESC"
            params: list[object] = [identifier]
            if limit is not None:
                bounded = max(1, min(int(limit), 100))
                sql_text += " LIMIT ? OFFSET ?"
                params.extend([bounded, max(0, int(offset))])
            return [json.loads(r[0]) for r in db.execute(sql_text, params)]

    def summary_view(self, identifier: str) -> dict:
        """Lightweight homepage summary (F16 + P07 + P17): constant SQL count,
        bounded recent rows."""
        with self.repo.connection() as db:
            db.execute("BEGIN")
            raw_project = self._project(db, identifier)
            project = normalize_project_record(raw_project)
            is_pg = getattr(db, "dialect", None) == "postgresql"
            base_counts = db.execute(
                "SELECT "
                "(SELECT count(*) FROM project_conversations WHERE project_id=?) "
                "AS conversations_count, "
                "(SELECT count(*) FROM snapshots WHERE project_id=?) AS snapshots_count, "
                "(SELECT count(*) FROM reruns WHERE project_id=?) AS reruns_count, "
                "(SELECT count(*) FROM knowledge_documents WHERE project_id=?) AS documents_count, "
                "(SELECT count(*) FROM workflows WHERE project_id=? AND state='running') AS running_workflows_count",  # noqa: E501
                (identifier,) * 5,
            ).fetchone()
            counts = {
                "conversations": int(base_counts[0]),
                "snapshots": int(base_counts[1]),
                "reruns": int(base_counts[2]),
                "documents": int(base_counts[3]),
                "running_workflows": int(base_counts[4]),
                "tables": 0,
                "saved_tables": 0,
                "images": len(raw_project.get("image_refs", {})),
                "plots": 0,
                "compute_tasks": 0,
            }
            recent_outputs: list[dict] = []
            # Latest 5 snapshots (no full-table scan).
            for row in db.execute(
                "SELECT record FROM snapshots WHERE project_id=? ORDER BY rowid DESC LIMIT 5",
                (identifier,),
            ).fetchall():
                snap = self.summary(json.loads(row[0]))
                recent_outputs.append(
                    {
                        "kind": "snapshot",
                        "id": snap["id"],
                        "title": snap["name"],
                        "status": snap["status"],
                        "created_at": snap["created_at"],
                        "sha256": snap["sha256"],
                    }
                )
            # Latest 8 conversations in project.
            recent_conversations = [
                {
                    "id": row[0],
                    "title": row[1],
                    "updated_at": row[2],
                    "revision": int(row[3]),
                }
                for row in db.execute(
                    "SELECT c.id, c.title, c.updated_at, c.revision "
                    "FROM conversations c JOIN project_conversations pc ON pc.conversation_id=c.id "
                    "WHERE pc.project_id=? ORDER BY c.updated_at DESC, c.id DESC LIMIT 8",
                    (identifier,),
                ).fetchall()
            ]
            pending_candidates = 0
            last_progress = None
            next_step = None
            if is_pg:
                from astroagent.plot_store import ready as plot_ready
                from astroagent.table_store import _CLEANUP_CID_EXPR, _IS_SAVED_EXPR
                from astroagent.table_store import ready as table_ready

                if table_ready(db):
                    trow = db.execute(
                        f"SELECT count(*) AS total_tables, "
                        f"coalesce(sum(CASE WHEN {_IS_SAVED_EXPR} OR {_CLEANUP_CID_EXPR}='' THEN 1 ELSE 0 END), 0) AS saved_tables "  # noqa: E501
                        "FROM analysis_datasets WHERE project_id=?",
                        (identifier,),
                    ).fetchone()
                    counts["tables"] = int(trow[0])
                    counts["saved_tables"] = int(trow[1])
                    for row in db.execute(
                        "SELECT record FROM analysis_datasets WHERE project_id=? "
                        f"ORDER BY CASE WHEN {_IS_SAVED_EXPR} THEN 0 ELSE 1 END, created_at DESC LIMIT 5",  # noqa: E501
                        (identifier,),
                    ).fetchall():
                        ds = json.loads(row[0])
                        recent_outputs.append(
                            {
                                "kind": "table",
                                "id": ds["id"],
                                "title": ds["name"],
                                "status": ds.get("lifecycle", "ephemeral"),
                                "version_label": ds.get("version_label"),
                                "row_count": ds.get("row_count"),
                                "source": ds.get("source"),
                                "source_deleted": bool(ds.get("source_deleted")),
                                "data_sha256": ds.get("data_sha256"),
                                "created_at": ds["created_at"],
                            }
                        )
                if db.execute("SELECT to_regclass('workspace_files')").fetchone()[0]:
                    counts["workspace_files"] = int(
                        db.execute(
                            "SELECT count(*) FROM workspace_files "
                            "WHERE scope_kind='project' AND scope_id=? AND NOT deleted",
                            (identifier,),
                        ).fetchone()[0]
                    )
                if (
                    getattr(self.repo, "identity", None)
                    and db.execute("SELECT to_regclass('paper_collab.papers')").fetchone()[0]
                ):
                    counts["papers"] = int(
                        db.execute(
                            "SELECT count(*) FROM paper_collab.papers "
                            "WHERE owner_project_id=? AND owner_id=? AND NOT archived",
                            (identifier, self.repo.identity[0]),
                        ).fetchone()[0]
                    )
                if db.execute("SELECT to_regclass('agent_schedules')").fetchone()[0]:
                    counts["schedules"] = int(
                        db.execute(
                            "SELECT count(*) FROM agent_schedules WHERE project_id=?",
                            (identifier,),
                        ).fetchone()[0]
                    )
                if plot_ready(db):
                    counts["plots"] = int(
                        db.execute(
                            (
                                "SELECT count(*) FROM plot_operations WHERE project_id=? AND "
                                "kind='run'"
                            ),
                            (identifier,),
                        ).fetchone()[0]
                    )
                    for row in db.execute(
                        "SELECT record FROM plot_operations WHERE project_id=? AND kind='run' "
                        "ORDER BY record::jsonb->>'created_at' DESC LIMIT 5",
                        (identifier,),
                    ).fetchall():
                        op = json.loads(row[0])
                        recent_outputs.append(
                            {
                                "kind": "plot",
                                "id": op["id"],
                                "title": op.get("title") or f"绘图运行 {op['id'][:8]}",
                                "status": op.get("state", "completed"),
                                "files": op.get("files", []),
                                "created_at": op.get("created_at", ""),
                            }
                        )
                if db.execute("SELECT to_regclass('public.compute_tasks')").fetchone()[0]:
                    ns = getattr(self.repo, "namespace", None)
                    if ns:
                        counts["compute_tasks"] = int(
                            db.execute(
                                "SELECT count(*) FROM public.compute_tasks "
                                "WHERE namespace=? AND project_id=?",
                                (ns, identifier),
                            ).fetchone()[0]
                        )
                        for row in db.execute(
                            "SELECT id, name, state, created_at FROM public.compute_tasks "
                            "WHERE namespace=? AND project_id=? ORDER BY created_at DESC LIMIT 5",
                            (ns, identifier),
                        ).fetchall():
                            recent_outputs.append(
                                {
                                    "kind": "compute",
                                    "id": str(row[0]),
                                    "title": str(row[1]),
                                    "status": str(row[2]),
                                    "created_at": row[3].isoformat()
                                    if hasattr(row[3], "isoformat")
                                    else str(row[3]),
                                }
                            )
                if db.execute("SELECT to_regclass('memory_candidates')").fetchone()[0]:
                    pending_candidates = int(
                        db.execute(
                            "SELECT count(*) FROM memory_candidates "
                            "WHERE status='pending' AND project_id=?",
                            (identifier,),
                        ).fetchone()[0]
                    )
                if db.execute("SELECT to_regclass('memories')").fetchone()[0]:
                    for row in db.execute(
                        "SELECT category, record FROM memories "
                        "WHERE scope='project' AND project_id=? AND status='active' "
                        "AND category IN ('progress', 'next_step') "
                        "ORDER BY updated_at DESC LIMIT 10",
                        (identifier,),
                    ).fetchall():
                        cat = str(row[0])
                        rec = json.loads(row[1])
                        summary_text = str(rec.get("summary") or rec.get("content") or "").strip()
                        if not summary_text:
                            continue
                        if cat == "progress" and last_progress is None:
                            last_progress = summary_text
                        elif cat == "next_step" and next_step is None:
                            next_step = summary_text
            db.commit()
            recent_outputs.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
            return {
                "project": project,
                "counts": counts,
                "recent_outputs": recent_outputs[:10],
                "recent_conversations": recent_conversations,
                "last_progress": last_progress,
                "next_step": next_step,
                "pending_memory_candidates": pending_candidates,
            }

    def image_refs(self, identifier: str, changes=None):
        with self.repo.connection() as db, self.repo.transaction(db):
            project = self._project(db, identifier)
            refs = project.setdefault("image_refs", {})
            if changes is None:
                return refs
            if project.get("archived_at"):
                raise ServiceError(409, "project_archived", "请先恢复已归档的项目。")
            for key, value in changes.items():
                if value is None:
                    refs.pop(key, None)
                else:
                    if key in refs and "note" in value:
                        refs[key]["note"] = value["note"]
                    else:
                        refs[key] = {**refs.get(key, {}), **value}
            if len(refs) > 2000:
                raise ServiceError(409, "image_limit", "每个项目最多收藏 2000 张图像。")
            self._put(db, "projects", project)
            self._touch(db, identifier)
            self._budget(db)
            return refs

    def update(self, identifier, request):
        with self.repo.connection() as db, self.repo.transaction(db):
            value = normalize_project_record(
                self._project(db, identifier, request.expected_revision), keep_internal=True
            )
            value["name"] = request.name
            value["description"] = request.description
            if request.instructions is not None:
                value["instructions"] = request.instructions
                value["instructions_needs_review"] = False
            elif getattr(request, "clear_instructions_review", False):
                value["instructions_needs_review"] = False
            value["memory_scope"] = request.memory_scope
            self._put(db, "projects", value)
            result = self._touch(db, identifier)
            self._budget(db)
            return normalize_project_record(result)

    def set_archived(self, identifier: str, revision: int, *, archived: bool):
        with self.repo.connection() as db, self.repo.transaction(db):
            value = normalize_project_record(
                self._project(db, identifier, revision), keep_internal=True
            )
            if archived:
                self._idle(db, identifier)
            value["archived_at"] = utc_now() if archived else None
            self._put(db, "projects", value)
            result = self._touch(db, identifier)
            self._budget(db)
            return normalize_project_record(result)

    def _compute_delete_preview(self, db, identifier: str) -> dict:
        value = normalize_project_record(self._project(db, identifier))
        conv_count = int(
            db.execute(
                "SELECT count(*) FROM project_conversations WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        snap_count = int(
            db.execute(
                "SELECT count(*) FROM snapshots WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        rerun_count = int(
            db.execute("SELECT count(*) FROM reruns WHERE project_id=?", (identifier,)).fetchone()[
                0
            ]
        )
        wf_count = int(
            db.execute(
                "SELECT count(*) FROM workflows WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        doc_count = int(
            db.execute(
                "SELECT count(*) FROM knowledge_documents WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        doc_ver_count = int(
            db.execute(
                "SELECT count(*) FROM knowledge_versions WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        doc_bytes = int(
            db.execute(
                (
                    "SELECT coalesce(sum(length(content)),0) FROM knowledge_versions "
                    "WHERE project_id=?"
                ),
                (identifier,),
            ).fetchone()[0]
        )
        link_count = int(
            db.execute(
                "SELECT count(*) FROM project_links WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        rag_count = 0
        ds_count = 0
        run_count = 0
        plot_ds_count = 0
        plot_op_count = 0
        compute_count = 0
        mem_count = 0
        cand_count = 0
        blocking: list[str] = []
        if db.execute(
            "SELECT 1 FROM turns t JOIN project_conversations m "
            "ON t.conversation_id=m.conversation_id WHERE m.project_id=? AND t.state='running'",
            (identifier,),
        ).fetchone():
            blocking.append("项目内存在运行中的对话轮次")
        if db.execute(
            "SELECT 1 FROM reruns WHERE project_id=? AND state='running'", (identifier,)
        ).fetchone():
            blocking.append("项目正在重跑外部查询")
        if db.execute(
            "SELECT 1 FROM workflows WHERE project_id=? AND state='running'", (identifier,)
        ).fetchone():
            blocking.append("项目存在运行中的流程")
        if db.execute(
            "SELECT 1 FROM knowledge_operations WHERE project_id=? AND state='parsing'",
            (identifier,),
        ).fetchone():
            blocking.append("项目正在解析文献文档")
        if getattr(db, "dialect", None) == "postgresql":
            rag_count = int(
                db.execute(
                    "SELECT count(*) FROM rag_answers WHERE project_id=?", (identifier,)
                ).fetchone()[0]
            )
            if db.execute(
                "SELECT 1 FROM rag_answers WHERE project_id=? AND state='running' "
                "UNION ALL SELECT 1 FROM rag_indexes WHERE project_id=? AND state='running'",
                (identifier, identifier),
            ).fetchone():
                blocking.append("项目正在构建向量索引或生成问答")
            from astroagent.plot_store import ready as plot_ready
            from astroagent.table_store import ready as table_ready

            if table_ready(db):
                ds_count = int(
                    db.execute(
                        "SELECT count(*) FROM analysis_datasets WHERE project_id=?", (identifier,)
                    ).fetchone()[0]
                )
                run_count = int(
                    db.execute(
                        "SELECT count(*) FROM analysis_runs WHERE project_id=?", (identifier,)
                    ).fetchone()[0]
                )
            if plot_ready(db):
                plot_ds_count = int(
                    db.execute(
                        "SELECT count(*) FROM plot_datasets WHERE project_id=?", (identifier,)
                    ).fetchone()[0]
                )
                plot_op_count = int(
                    db.execute(
                        "SELECT count(*) FROM plot_operations WHERE project_id=?", (identifier,)
                    ).fetchone()[0]
                )
                if db.execute(
                    "SELECT 1 FROM plot_operations WHERE project_id=? AND state='running'",
                    (identifier,),
                ).fetchone():
                    blocking.append("项目存在运行中的科研绘图任务")
            if db.execute("SELECT to_regclass('public.compute_tasks')").fetchone()[0]:
                ns = getattr(self.repo, "namespace", None)
                if ns:
                    compute_count = int(
                        db.execute(
                            "SELECT count(*) FROM public.compute_tasks "
                            "WHERE namespace=? AND project_id=?",
                            (ns, identifier),
                        ).fetchone()[0]
                    )
                    if db.execute(
                        "SELECT 1 FROM public.compute_tasks "
                        "WHERE namespace=? AND project_id=? AND state IN ('queued','running','cancelling')",  # noqa: E501
                        (ns, identifier),
                    ).fetchone():
                        blocking.append("项目存在排队或运行中的 N 体模拟任务")
            if db.execute("SELECT to_regclass('memories')").fetchone()[0]:
                mem_count = int(
                    db.execute(
                        "SELECT count(*) FROM memories WHERE scope='project' AND project_id=?",
                        (identifier,),
                    ).fetchone()[0]
                )
            if db.execute("SELECT to_regclass('memory_candidates')").fetchone()[0]:
                cand_count = int(
                    db.execute(
                        "SELECT count(*) FROM memory_candidates WHERE project_id=?",
                        (identifier,),
                    ).fetchone()[0]
                )
        preserved = {"conversations_detached": conv_count}
        deleted = {
            "snapshots": snap_count,
            "reruns": rerun_count,
            "analysis_datasets": ds_count,
            "analysis_runs": run_count,
            "plot_datasets": plot_ds_count,
            "plot_operations": plot_op_count,
            "compute_tasks": compute_count,
            "documents": doc_count,
            "document_versions": doc_ver_count,
            "memories": mem_count,
            "memory_candidates": cand_count,
            "workflows": wf_count,
            "links": link_count,
            "rag_answers": rag_count,
        }
        export_separately = {
            "analysis_datasets": ds_count,
            "compute_tasks": compute_count,
            "documents": doc_count,
            "document_bytes": doc_bytes,
        }
        digest_payload = {
            "project_id": identifier,
            "revision": value["revision"],
            "preserved": preserved,
            "deleted": deleted,
            "blocking_active_tasks": sorted(blocking),
        }
        preview_digest = hashlib.sha256(encode(digest_payload).encode("utf-8")).hexdigest()
        return {
            "project_id": identifier,
            "project_name": value["name"],
            "revision": value["revision"],
            "preview_digest": preview_digest,
            "preserved": preserved,
            "deleted": deleted,
            "export_separately": export_separately,
            "blocking_active_tasks": blocking,
        }

    def delete_preview(self, identifier: str) -> dict:
        with self.repo.connection() as db:
            db.execute("BEGIN")
            return self._compute_delete_preview(db, identifier)

    def delete(self, identifier, revision, *, expected_preview_digest: str | None = None):
        with self.repo.connection() as db, self.repo.transaction(db):
            self._project(db, identifier, revision)
            if expected_preview_digest is not None:
                preview = self._compute_delete_preview(db, identifier)
                if preview["blocking_active_tasks"]:
                    raise ServiceError(
                        409,
                        "project_busy",
                        "存在未完成的活动任务，请等待完成后重新核对删除影响："
                        + "；".join(preview["blocking_active_tasks"]),
                    )
                if preview["preview_digest"] != expected_preview_digest:
                    raise ServiceError(
                        409,
                        "project_delete_preview_stale",
                        "预览后项目内容或任务已发生变化，请重新核对删除影响后再确认。",
                    )
            self._idle(db, identifier)
            if getattr(db, "dialect", None) == "postgresql":
                from astroagent.compute_tasks import remove_project
                from astroagent.memory_store import MemoryStore

                remove_project(db, identifier)
                MemoryStore(self.repo).on_project_deleted_with_db(db, identifier)
            for row in db.execute(
                "SELECT conversation_id FROM project_conversations WHERE project_id=?",
                (identifier,),
            ):
                db.execute(
                    "UPDATE conversations SET metadata_revision=metadata_revision+1 WHERE id=?",
                    (row[0],),
                )
            db.execute("DELETE FROM workflows WHERE project_id=?", (identifier,))
            from astroagent.knowledge import clear_index

            clear_index(db, project_id=identifier)
            db.execute("DELETE FROM projects WHERE id=?", (identifier,))
            # Clean up stale default_workspace_project_id if this was a legacy default project.
            if (
                getattr(db, "dialect", None) == "postgresql"
                and db.execute("SELECT to_regclass('astroagent_meta')").fetchone()[0]
            ):
                db.execute(
                    (
                        "DELETE FROM astroagent_meta WHERE "
                        "key='default_workspace_project_id' AND value=?"
                    ),
                    (identifier,),
                )

    def _compute_move_preview(
        self, db, identifier: str, conversation_id: str, *, remove: bool = False
    ) -> dict:
        target_proj = normalize_project_record(self._project(db, identifier))
        conversation = self.repo._conversation(db, conversation_id)
        row = db.execute(
            "SELECT project_id FROM project_conversations WHERE conversation_id=?",
            (conversation_id,),
        ).fetchone()
        source_id = row[0] if row else None
        source_proj = normalize_project_record(self._project(db, source_id)) if source_id else None
        if remove and source_id != identifier:
            raise conflict("会话已不在该项目中，请刷新后重试。")
        ephemeral_tables = 0
        saved_tables = 0
        ephemeral_runs = 0
        links_to_invalidate = 0
        memories_to_pause = 0
        candidates_to_remove = 0
        summary_to_remove = False
        blocking: list[str] = ["会话所属项目在创建时确定，无法更改。"]
        if db.execute(
            "SELECT 1 FROM turns WHERE conversation_id=? AND state='running'", (conversation_id,)
        ).fetchone():
            blocking.append("当前对话存在正在生成的回答")
        from astroagent.table_store import count_conversation_tables

        table_counts = count_conversation_tables(db, conversation_id, source_id)
        ephemeral_tables = table_counts["ephemeral_tables"]
        saved_tables = table_counts["saved_tables"]
        ephemeral_runs = table_counts["ephemeral_runs"]
        if source_id and (remove or source_id != identifier):
            links_to_invalidate = int(
                db.execute(
                    "SELECT count(*) FROM project_links WHERE project_id=? AND record LIKE ?",
                    (source_id, f"%{conversation_id}%"),
                ).fetchone()[0]
            )
            if getattr(db, "dialect", None) == "postgresql":
                if db.execute("SELECT to_regclass('memories')").fetchone()[0]:
                    memories_to_pause = int(
                        db.execute(
                            "SELECT count(*) FROM memories "
                            "WHERE scope='project' AND project_id=? AND status='active' "
                            "AND source_conversation_id=?",
                            (source_id, conversation_id),
                        ).fetchone()[0]
                    )
                if db.execute("SELECT to_regclass('memory_candidates')").fetchone()[0]:
                    candidates_to_remove = int(
                        db.execute(
                            "SELECT count(*) FROM memory_candidates "
                            "WHERE project_id=? AND status='pending' AND source_conversation_id=?",
                            (source_id, conversation_id),
                        ).fetchone()[0]
                    )
                if db.execute("SELECT to_regclass('conversation_summaries')").fetchone()[0]:
                    summary_to_remove = (
                        db.execute(
                            "SELECT 1 FROM conversation_summaries WHERE conversation_id=?",
                            (conversation_id,),
                        ).fetchone()
                        is not None
                    )
        target_id = None if remove else identifier
        target_name = None if remove else target_proj["name"]
        digest_input = {
            "conversation_id": conversation_id,
            "source_project_id": source_id,
            "target_project_id": target_id,
            "expected_revision": target_proj["revision"],
            "expected_source_revision": source_proj["revision"] if source_proj else None,
            "expected_conversation_revision": conversation["revision"],
            "expected_metadata_revision": conversation["metadata_revision"],
            "ephemeral_tables_to_move": ephemeral_tables,
            "saved_tables_staying": saved_tables,
            "links_to_invalidate": links_to_invalidate,
            "memories_to_pause": memories_to_pause,
            "blocking_reasons": sorted(blocking),
        }
        preview_digest = hashlib.sha256(encode(digest_input).encode("utf-8")).hexdigest()
        return {
            "conversation_id": conversation_id,
            "conversation_title": conversation["title"],
            "source_project_id": source_id,
            "source_project_name": source_proj["name"] if source_proj else None,
            "target_project_id": target_id,
            "target_project_name": target_name,
            "remove": remove,
            "ephemeral_tables_to_move": ephemeral_tables,
            "saved_tables_staying": saved_tables,
            "ephemeral_runs_to_move": ephemeral_runs,
            "links_to_invalidate": links_to_invalidate,
            "memories_to_pause": memories_to_pause,
            "candidates_to_remove": candidates_to_remove,
            "summary_to_remove": summary_to_remove,
            "blocking_reasons": blocking,
            "expected_revision": target_proj["revision"],
            "expected_source_revision": source_proj["revision"] if source_proj else None,
            "expected_conversation_revision": conversation["revision"],
            "expected_metadata_revision": conversation["metadata_revision"],
            "preview_digest": preview_digest,
        }

    def move_preview(self, identifier: str, conversation_id: str, *, remove: bool = False) -> dict:
        with self.repo.connection() as db:
            db.execute("BEGIN")
            return self._compute_move_preview(db, identifier, conversation_id, remove=remove)

    def membership(self, identifier, conversation_id, request, *, remove=False):
        # Keep legacy PUT/DELETE clients from changing a chat's original scope.
        with self.repo.connection() as db:
            self._project(db, identifier)
            self.repo._conversation(db, conversation_id)
        raise conflict("会话所属项目在创建时确定，无法更改。")

    def experiments(self, identifier: str) -> list[dict]:
        items: list[dict] = []
        with self.repo.connection() as db:
            db.execute("BEGIN")
            self._project(db, identifier)
            for row in db.execute(
                "SELECT record FROM snapshots WHERE project_id=? ORDER BY rowid DESC LIMIT 40",
                (identifier,),
            ).fetchall():
                snap = json.loads(row[0])
                status = (snap.get("response") or {}).get("status", "unknown")
                items.append(
                    {
                        "kind": "snapshot",
                        "id": snap["id"],
                        "title": snap["name"],
                        "state": status,
                        "is_deliverable": status in ("success", "partial"),
                        "created_at": snap["created_at"],
                        "summary": {"sha256": snap["sha256"], "software": snap.get("software", {})},
                    }
                )
            for row in db.execute(
                "SELECT record FROM reruns WHERE project_id=? ORDER BY rowid DESC LIMIT 40",
                (identifier,),
            ).fetchall():
                rr = json.loads(row[0])
                items.append(
                    {
                        "kind": "rerun",
                        "id": rr["id"],
                        "title": f"重跑 · {rr.get('family', '')}",
                        "state": rr["state"],
                        "is_deliverable": rr["state"] == "completed"
                        and bool(rr.get("snapshot_id")),
                        "created_at": rr["created_at"],
                        "summary": {
                            "family": rr.get("family"),
                            "parameters": rr.get("parameters"),
                            "snapshot_id": rr.get("snapshot_id"),
                            "error": rr.get("error"),
                        },
                    }
                )
            if getattr(db, "dialect", None) == "postgresql":
                from astroagent.plot_store import ready as plot_ready
                from astroagent.table_store import ready as table_ready

                if table_ready(db):
                    for row in db.execute(
                        "SELECT record FROM analysis_runs WHERE project_id=? "
                        "ORDER BY created_at DESC LIMIT 40",
                        (identifier,),
                    ).fetchall():
                        run = json.loads(row[0])
                        items.append(
                            {
                                "kind": "table_run",
                                "id": run["id"],
                                "title": f"星表算子 · {run['operator']}",
                                "state": run["state"],
                                "is_deliverable": run["state"] == "completed",
                                "created_at": run["created_at"],
                                "summary": {
                                    "operator": run["operator"],
                                    "input_dataset_ids": run.get("input_dataset_ids", []),
                                    "output_dataset_id": run.get("output_dataset_id"),
                                    "software": run.get("software", {}),
                                },
                            }
                        )
                if plot_ready(db):
                    for row in db.execute(
                        "SELECT record FROM plot_operations WHERE project_id=? AND kind='run' "
                        "ORDER BY record::jsonb->>'created_at' DESC LIMIT 40",
                        (identifier,),
                    ).fetchall():
                        op = json.loads(row[0])
                        items.append(
                            {
                                "kind": "plot_run",
                                "id": op["id"],
                                "title": op.get("title") or f"科研绘图 · {op['id'][:8]}",
                                "state": op["state"],
                                "is_deliverable": op["state"] == "completed"
                                and bool(op.get("files")),
                                "created_at": op.get("created_at", ""),
                                "summary": {
                                    "dataset_id": op.get("dataset_id"),
                                    "files": op.get("files", []),
                                    "error": op.get("error"),
                                },
                            }
                        )
                if db.execute("SELECT to_regclass('public.compute_tasks')").fetchone()[0]:
                    ns = getattr(self.repo, "namespace", None)
                    if ns:
                        for row in db.execute(
                            "SELECT id, name, state, parameter_sha256, created_at, error "
                            "FROM public.compute_tasks WHERE namespace=? AND project_id=? "
                            "ORDER BY created_at DESC LIMIT 40",
                            (ns, identifier),
                        ).fetchall():
                            items.append(
                                {
                                    "kind": "compute",
                                    "id": str(row[0]),
                                    "title": str(row[1]),
                                    "state": str(row[2]),
                                    "is_deliverable": str(row[2]) == "succeeded",
                                    "created_at": row[4].isoformat()
                                    if hasattr(row[4], "isoformat")
                                    else str(row[4]),
                                    "summary": {
                                        "parameter_sha256": row[3],
                                        "error": row[5],
                                    },
                                }
                            )
                if (
                    getattr(self.repo, "identity", None)
                    and db.execute("SELECT to_regclass('paper_collab.papers')").fetchone()[0]
                ):
                    for row in db.execute(
                        "SELECT id, title, created_at, main_file, template_key "
                        "FROM paper_collab.papers WHERE owner_project_id=? AND owner_id=? "
                        "AND NOT archived ORDER BY created_at DESC LIMIT 40",
                        (identifier, self.repo.identity[0]),
                    ).fetchall():
                        items.append(
                            {
                                "kind": "paper",
                                "id": str(row[0]),
                                "title": str(row[1]),
                                "state": "completed",
                                "is_deliverable": True,
                                "created_at": row[2].isoformat()
                                if hasattr(row[2], "isoformat")
                                else str(row[2]),
                                "summary": {
                                    "main_file": row[3],
                                    "template_key": row[4],
                                },
                            }
                        )
            db.commit()
        items.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
        return items

    @staticmethod
    def summary(value):
        return {
            **{
                k: value[k]
                for k in ("id", "project_id", "name", "created_at", "sha256", "provenance")
            },
            "status": value["response"]["status"],
        }

    def snapshot(self, project_id, identifier):
        with self.repo.connection() as db:
            self._project(db, project_id)
            return self._get(db, "snapshots", identifier, project_id)

    @staticmethod
    def make_snapshot(project_id, name, turn, *, rerun_of=None):
        response = turn.response.model_dump(mode="json")
        value = Snapshot(
            id=str(uuid4()),
            project_id=project_id,
            name=name,
            conversation_id=turn.conversation_id,
            turn_id=turn.turn_id,
            origin={"conversation_id": turn.conversation_id, "turn_id": turn.turn_id},
            response=response,
            sha256=hashlib.sha256(encode(response).encode()).hexdigest(),
            created_at=utc_now(),
            software=software_versions(),
            provenance="local",
            rerun_of=rerun_of,
            rerun_origin_id=rerun_of,
        )
        return value.verify_digest().model_dump(mode="json")

    def _insert_snapshot(self, db, value):
        if (
            db.execute(
                "SELECT count(*) FROM snapshots WHERE project_id=?", (value["project_id"],)
            ).fetchone()[0]
            >= 100
        ):
            raise ServiceError(409, "snapshot_limit", "每个项目最多100个命名快照。")
        db.execute(
            "INSERT INTO snapshots VALUES (?,?,?)",
            (value["id"], value["project_id"], encode(value)),
        )

    def save_snapshot(self, identifier, request):
        with self.repo.connection() as db, self.repo.transaction(db):
            self._project(db, identifier, request.expected_revision)
            self._idle(db, identifier)
            row = db.execute(
                "SELECT project_id FROM project_conversations WHERE conversation_id=?",
                (request.conversation_id,),
            ).fetchone()
            # Allow saving from this project OR from an independent (unassigned) chat without
            # moving it (P10).
            if row is not None and row[0] != identifier:
                raise ServiceError(
                    404,
                    "project_conversation_not_found",
                    "该会话属于其他项目，请先确认跨项目复用。",
                )
            turn_row = db.execute(
                "SELECT record FROM turns WHERE id=? AND conversation_id=?",
                (request.turn_id, request.conversation_id),
            ).fetchone()
            turn = Turn.model_validate_json(turn_row[0]) if turn_row else None
            if turn is None or turn.response is None:
                raise ServiceError(422, "snapshot_unavailable", "此记录没有可保存的完整结果。")
            idem_key = getattr(request, "idempotency_key", None)
            snap_id = (
                str(
                    uuid5(
                        NAMESPACE_URL,
                        f"siderfolio:snapshot:{identifier}:{request.conversation_id}:{request.turn_id}:{idem_key}",
                    )
                )
                if idem_key
                else None
            )
            if snap_id:
                existing = db.execute(
                    "SELECT record FROM snapshots WHERE id=? AND project_id=?",
                    (snap_id, identifier),
                ).fetchone()
                if existing is not None:
                    return json.loads(existing[0])
            value = self.make_snapshot(identifier, request.name, turn)
            if snap_id:
                value["id"] = snap_id
            if row is None:
                # Independent chat remains independent; detach active link while keeping immutable
                # origin.
                value["conversation_id"] = None
                value["turn_id"] = None
            imported = db.execute(
                "SELECT record FROM imported_turn_origins WHERE turn_id=?", (turn.turn_id,)
            ).fetchone()
            if imported:
                value["provenance"] = "imported_unverified"
                value["origin"] = json.loads(imported[0])
            self._insert_snapshot(db, value)
            self._touch(db, identifier)
            self._budget(db)
            return value

    def change_snapshot(self, project_id, identifier, revision, name=None):
        with self.repo.connection() as db, self.repo.transaction(db):
            self._project(db, project_id, revision)
            self._idle(db, project_id)
            value = self._get(db, "snapshots", identifier, project_id)
            if name is not None:
                value["name"] = name
                self._put(db, "snapshots", value)
            else:
                if db.execute(
                    "SELECT 1 FROM workflow_snapshot_refs WHERE snapshot_id=?", (identifier,)
                ).fetchone():
                    raise ServiceError(
                        409,
                        "snapshot_used_by_workflow",
                        "快照被科研流程引用；请先明确删除相关流程。",
                    )
                from astroagent.project_links import invalidate

                invalidate(
                    db,
                    project_id,
                    target_type="snapshot",
                    target_ids=[identifier],
                    reason="snapshot_deleted",
                )
                db.execute("DELETE FROM snapshots WHERE id=?", (identifier,))
                for row in db.execute(
                    "SELECT record FROM snapshots WHERE project_id=?", (project_id,)
                ).fetchall():
                    child = json.loads(row[0])
                    if child["rerun_of"] == identifier:
                        child["rerun_of"] = None
                        self._put(db, "snapshots", child)
                for row in db.execute(
                    "SELECT record FROM reruns WHERE project_id=?", (project_id,)
                ).fetchall():
                    r = json.loads(row[0])
                    for key in ("source_snapshot_id", "snapshot_id"):
                        if r[key] == identifier:
                            r[key] = None
                    self._put(db, "reruns", r)
            self._touch(db, project_id)
            self._budget(db)
            return value

    @staticmethod
    def detach_conversation(db, identifier):
        rows = db.execute(
            "SELECT project_id FROM project_conversations WHERE conversation_id=?", (identifier,)
        ).fetchall()
        from astroagent.project_links import invalidate_conversation

        for owner in rows:
            invalidate_conversation(db, owner[0], identifier, "conversation_deleted")
        for table in ("snapshots", "reruns"):
            for row in db.execute(f"SELECT record FROM {table}").fetchall():
                value = json.loads(row[0])
                if value["conversation_id"] == identifier:
                    value["conversation_id"] = value["turn_id"] = None
                    ProjectRepository._put(db, table, value)
        for row in rows:
            value = ProjectRepository._get(db, "projects", row[0])
            value["revision"] += 1
            value["updated_at"] = utc_now()
            ProjectRepository._put(db, "projects", value)

    def rerun(self, project_id, identifier):
        with self.repo.connection() as db:
            self._project(db, project_id)
            return self._get(db, "reruns", identifier, project_id)

    def existing_rerun(self, project_id, snapshot_id, request):
        digest = hashlib.sha256(
            encode({"snapshot_id": snapshot_id, **request.model_dump()}).encode()
        ).hexdigest()
        with self.repo.connection() as db:
            self._project(db, project_id)
            row = db.execute(
                "SELECT request_hash,record FROM reruns WHERE project_id=? AND request_id=?",
                (project_id, request.client_request_id),
            ).fetchone()
            if row and row[0] != digest:
                raise ServiceError(409, "request_id_conflict", "此请求编号已用于不同重跑条件。")
            return (json.loads(row[1]) if row else None), digest

    def reserve_rerun(self, project_id, snapshot_id, request, parameters, digest):
        with self.repo.connection() as db, self.repo.transaction(db):
            self._project(db, project_id, request.expected_revision)
            self._get(db, "snapshots", snapshot_id, project_id)
            self._idle(db, project_id)
            if (
                db.execute(
                    "SELECT count(*) FROM reruns WHERE project_id=?", (project_id,)
                ).fetchone()[0]
                >= 100
            ):
                raise ServiceError(409, "rerun_limit", "每项目最多100条重跑记录，请新建项目。")
            if (
                db.execute(
                    "SELECT count(*) FROM snapshots WHERE project_id=?", (project_id,)
                ).fetchone()[0]
                >= 100
            ):
                raise ServiceError(409, "snapshot_limit", "快照已满，无法保存重跑结果。")
            conv_id, turn_id, rerun_id = str(uuid4()), str(uuid4()), str(uuid4())
            now = utc_now()
            db.execute(
                "INSERT INTO conversations VALUES (?,?,?,?,?,?)",
                (conv_id, "直接重跑 · " + request.family, now, now, 1, 0),
            )
            db.execute("INSERT INTO project_conversations VALUES (?,?)", (conv_id, project_id))
            turn = Turn(
                conversation_id=conv_id,
                turn_id=turn_id,
                revision=1,
                client_request_id=request.client_request_id,
                message="程序直接重跑（无模型调用）：" + encode(parameters),
                execution_status="running",
                received_at=now,
            )
            text = turn.model_dump_json()
            db.execute(
                "INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    turn_id,
                    conv_id,
                    1,
                    request.client_request_id,
                    digest,
                    "running",
                    text,
                    len(text.encode()),
                    self.settings.turn_bytes + 32768,
                ),
            )
            record = Rerun(
                id=rerun_id,
                project_id=project_id,
                source_snapshot_id=snapshot_id,
                source_origin_id=snapshot_id,
                client_request_id=request.client_request_id,
                family=request.family,
                result_index=request.result_index,
                parameters=parameters,
                state="running",
                created_at=now,
                conversation_id=conv_id,
                turn_id=turn_id,
                software=software_versions(),
            ).model_dump()
            db.execute(
                "INSERT INTO reruns VALUES (?,?,?,?,?,?,?)",
                (
                    rerun_id,
                    project_id,
                    request.client_request_id,
                    digest,
                    "running",
                    encode(record),
                    self.settings.turn_bytes + 65536,
                ),
            )
            self._touch(db, project_id)
            self._budget(db)
            return record, turn

    def finish_rerun(self, record, turn):
        with self.repo.connection() as db, self.repo.transaction(db):
            value = None
            if len(turn.model_dump_json().encode()) > self.settings.turn_bytes:
                turn.response = None
                turn.execution_status = "failed"
                turn.error = ErrorInfo(
                    code="turn_result_too_large", message="完整重跑结果超出上限，未裁剪保存。"
                )
            if turn.response is not None:
                value = self.make_snapshot(
                    record["project_id"],
                    "重跑 · " + record["family"],
                    turn,
                    rerun_of=record["source_origin_id"],
                )
                self._insert_snapshot(db, value)
            self.repo._save(db, turn)
            record.update(
                state=turn.execution_status,
                response_status=turn.response.status if turn.response else None,
                completed_at=turn.completed_at,
                snapshot_id=value["id"] if value else None,
                error={"code": turn.error.code, "message": turn.error.message}
                if turn.error
                else None,
            )
            self._put(db, "reruns", record)
            db.execute(
                "UPDATE reruns SET state=?,reserved_bytes=0 WHERE id=?",
                (record["state"], record["id"]),
            )
            self._budget(db)
            return record

    @staticmethod
    def recover(db):
        for row in db.execute("SELECT record FROM reruns WHERE state='running'").fetchall():
            value = json.loads(row[0])
            value.update(
                state="interrupted",
                completed_at=utc_now(),
                error={"code": "rerun_interrupted", "message": "服务重启中断了重跑，未自动重放。"},
            )
            ProjectRepository._put(db, "reruns", value)
            db.execute(
                "UPDATE reruns SET state='interrupted',reserved_bytes=0 WHERE id=?", (value["id"],)
            )
