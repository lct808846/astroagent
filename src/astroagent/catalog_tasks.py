"""Persist catalog jobs and process them through the single catalog worker."""

import logging
import threading
from uuid import uuid4

from psycopg.types.json import Jsonb

from astroagent.catalog_advanced import MAX_QUERY_ROWS, execute_advanced
from astroagent.catalog_remote import lookup_category, publish_remote
from astroagent.catalog_schemas import CatalogTask, CatalogTaskRequest
from astroagent.catalog_service import (
    crossmatch,
    export_bundle,
    provenance,
    read_selection,
    require_permission,
    resolve_query,
    result_table,
)
from astroagent.errors import ServiceError

LOGGER = logging.getLogger(__name__)


class CatalogTasks(threading.Thread):
    def __init__(self, store):
        super().__init__(name="catalog-tasks", daemon=True)
        self.store = store
        self.result_dir = store.original_dir.parent / "task-results"
        self.stopping = threading.Event()
        self.wake = threading.Event()

    def close(self):
        self.stopping.set()
        self.wake.set()
        self.join(timeout=0.5)

    def public_task(self, row):
        payload = row["payload"] or {}
        result = row["result"] or {}
        kind = row["kind"]
        imported = result.get("imported", [])
        fmt = str(payload.get("format") or "ecsv").upper()
        title = ""
        detail = ""
        progress_done = None
        progress_total = None
        import_keys: list[str] = []
        if kind == "import":
            imports = payload.get("imports") or []
            import_keys = [
                str(item.get("key") or "").strip() for item in imports if item.get("key")
            ]
            names = [str(item.get("name") or "").strip() for item in imports if item.get("name")]
            sources = list(
                dict.fromkeys(
                    str(item.get("source") or "").upper() for item in imports if item.get("source")
                )
            )
            if len(names) > 1:
                title = f"{names[0]} 等 {len(names)} 张星表"
            elif names:
                title = names[0]
            else:
                title = f"外部星表导入（{len(imports)} 项）"
            detail = " · ".join(
                filter(
                    None, [" / ".join(sources), f"共 {len(imports)} 项" if len(imports) > 1 else ""]
                )
            )
            progress_total = len(imports) or None
            progress_done = len(imported) if progress_total else None
        elif kind == "match":
            match = payload.get("match") or {}
            radius = match.get("radius_arcsec")
            title = "整表交叉匹配"
            detail = f"匹配半径 {radius}″ · 导出 {fmt}" if radius is not None else f"导出 {fmt}"
        elif kind == "sql":
            title = "SQL 查询导出"
            detail = f"导出格式 {fmt}"
        elif kind == "query":
            title = "星表查询导出"
            detail = f"导出格式 {fmt}"
        return CatalogTask(
            id=row["id"],
            kind=kind,
            state=row["state"],
            created=row["created"],
            finished=row.get("finished"),
            message=row["message"],
            title=title,
            detail=detail,
            progress_done=progress_done,
            progress_total=progress_total,
            has_download=bool(result.get("download")),
            imported=imported,
            import_keys=import_keys,
        )

    def submit(self, user, request):
        with self.store.access(user, "catalog_queue") as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 3854))", (user["id"],))
            pending = db.execute(
                "SELECT count(*) AS n FROM astronomy_catalog.tasks WHERE owner=%s "
                "AND state IN ('queued','running')",
                (user["id"],),
            ).fetchone()["n"]
            if pending >= 8:
                raise ServiceError(429, "catalog_task_limit", "待处理任务已达上限。")
            if request.kind == "import":
                self.store.require_admin(db, user)
                for item in request.imports:
                    lookup_category(db, item.category)
            else:
                self._authorized_sources(db, user, request)
            row = db.execute(
                "INSERT INTO astronomy_catalog.tasks(id,owner,generation,kind,payload) "
                "VALUES (%s,%s,%s,%s,%s) RETURNING *",
                (
                    uuid4(),
                    user["id"],
                    user["generation"],
                    request.kind,
                    Jsonb(request.model_dump(mode="json")),
                ),
            ).fetchone()
        self.wake.set()
        return self.public_task(row)

    def _authorized_sources(self, db, user, request):
        refs = {
            "query": [request.reference],
            "match": [request.match.left, request.match.right] if request.match else [],
        }.get(request.kind, [])
        details = [self.store.detail(db, user, ref.catalog_id, ref.version) for ref in refs]
        require_permission(details, "allow_download")
        return details

    def list(self, user, *, include_completed: bool = False):
        with self.store.access(user, "catalog_task_list") as db:
            if include_completed:
                records = db.execute(
                    "SELECT * FROM astronomy_catalog.tasks WHERE owner=%s AND generation=%s "
                    "ORDER BY created DESC LIMIT 100",
                    (user["id"], user["generation"]),
                ).fetchall()
            else:
                records = db.execute(
                    "SELECT * FROM astronomy_catalog.tasks WHERE owner=%s AND generation=%s "
                    "AND state <> 'succeeded' "
                    "ORDER BY CASE state WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END, "
                    "created DESC LIMIT 100",
                    (user["id"], user["generation"]),
                ).fetchall()
        return [self.public_task(row) for row in records]

    def get(self, user, identifier):
        with self.store.access(user, "catalog_task_read", identifier) as db:
            row = db.execute(
                "SELECT * FROM astronomy_catalog.tasks WHERE id=%s AND owner=%s AND generation=%s",
                (identifier, user["id"], user["generation"]),
            ).fetchone()
            if not row:
                raise ServiceError(404, "catalog_task_missing", "任务不存在。")
            return self.public_task(row)

    def delete(self, user, identifier):
        with self.store.access(user, "catalog_task_delete", identifier) as db:
            row = db.execute(
                "SELECT state FROM astronomy_catalog.tasks "
                "WHERE id=%s AND owner=%s AND generation=%s FOR UPDATE",
                (identifier, user["id"], user["generation"]),
            ).fetchone()
            if not row:
                raise ServiceError(404, "catalog_task_missing", "任务不存在。")
            if row["state"] == "running":
                raise ServiceError(409, "catalog_task_running", "正在执行的任务无法直接移除。")
            db.execute("DELETE FROM astronomy_catalog.tasks WHERE id=%s", (identifier,))
        path = self.result_dir / f"{identifier}.zip"
        if path.is_file():
            path.unlink(missing_ok=True)

    def download(self, user, identifier):
        with self.store.access(user, "catalog_task_download", identifier) as db:
            row = db.execute(
                "SELECT result FROM astronomy_catalog.tasks WHERE id=%s AND owner=%s "
                "AND generation=%s AND state='succeeded'",
                (identifier, user["id"], user["generation"]),
            ).fetchone()
            path = self.result_dir / f"{identifier}.zip"
            if not row or not row["result"].get("download") or not path.is_file():
                raise ServiceError(404, "catalog_task_output", "没有可下载的任务结果。")
            for ref in row["result"].get("sources", []):
                detail = self.store.detail(db, user, ref["catalog_id"], ref["version"])
                require_permission([detail], "allow_download")
            return path

    def claim(self):
        with self.store.auth.connect() as db:
            if not db.execute(
                "SELECT to_regclass('astronomy_catalog.tasks') AS installed"
            ).fetchone()["installed"]:
                return None
            return db.execute(
                "UPDATE astronomy_catalog.tasks SET state='running',message='正在处理' "
                "WHERE id=(SELECT id FROM astronomy_catalog.tasks WHERE state='queued' "
                "ORDER BY created FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *"
            ).fetchone()

    def run(self):
        try:
            with self.store.auth.connect() as db:
                if db.execute(
                    "SELECT to_regclass('astronomy_catalog.tasks') AS installed"
                ).fetchone()["installed"]:
                    db.execute(
                        "UPDATE astronomy_catalog.tasks "
                        "SET state='failed',finished=clock_timestamp(),"
                        "message='服务在任务执行期间重启，请重新提交。' WHERE state='running'"
                    )
        except Exception:
            LOGGER.exception("Could not recover interrupted catalog jobs")
        while not self.stopping.is_set():
            try:
                row = self.claim()
                if row:
                    self.execute(row)
                    continue
            except Exception:
                LOGGER.exception("Catalog worker cycle failed")
            self.wake.wait(4)
            self.wake.clear()

    def execute(self, row):
        request = CatalogTaskRequest.model_validate(row["payload"])
        user = {"id": row["owner"], "generation": row["generation"]}
        result = {}
        state, message = "succeeded", "已完成"
        try:
            if request.kind == "import":
                result["imported"] = []
                for index, item in enumerate(request.imports, 1):
                    detail = publish_remote(self.store, user, item)
                    result["imported"].append(
                        {"catalog_id": str(detail.entry.id), "version": detail.data.version}
                    )
                    with self.store.auth.connect() as db:
                        db.execute(
                            "UPDATE astronomy_catalog.tasks SET message=%s,result=%s WHERE id=%s",
                            (
                                f"已导入 {index}/{len(request.imports)} 张星表",
                                Jsonb(result),
                                row["id"],
                            ),
                        )
            else:
                result = self.process_query(user, request, row["id"])
        except ServiceError as exc:
            state, message = "failed", exc.error.message
        except Exception:
            state, message = "failed", "任务未完成，请检查数据范围和查询参数。"
            LOGGER.exception("Catalog job failed")
        with self.store.auth.connect() as db:
            db.execute(
                "UPDATE astronomy_catalog.tasks "
                "SET state=%s,message=%s,result=%s,finished=clock_timestamp() "
                "WHERE id=%s",
                (state, message, Jsonb(result), row["id"]),
            )

    def process_query(self, user, request, identifier):
        with self.store.access(user, "catalog_task_execute", identifier, timeout="180s") as db:
            details = self._authorized_sources(db, user, request)
            refs = [{"catalog_id": str(d.entry.id), "version": d.data.version} for d in details]
            if request.kind == "query":
                detail = details[0]
                selection = resolve_query(detail, request.query)
                result = read_selection(db, detail, selection, all_rows=True)
                table, meta = result_table(detail, result), provenance(detail, result)
            elif request.kind == "match":
                table, _, meta = crossmatch(db, details, request.match, bulk=True)
            else:
                table, truncated, refs = execute_advanced(
                    db,
                    self.store,
                    user,
                    request.sql,
                    limit=MAX_QUERY_ROWS,
                    export=True,
                )
                meta = {"sources": refs, "statement": request.sql, "truncated": truncated}
        raw = export_bundle(table, request.format, meta)
        self.result_dir.mkdir(parents=True, exist_ok=True)
        (self.result_dir / f"{identifier}.zip").write_bytes(raw)
        return {"download": True, "sources": refs}
