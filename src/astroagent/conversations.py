"""SQLite 本机会话仓储：短事务、幂等预留、迁移与中断恢复。"""

import hashlib
import json
import multiprocessing
import os
import sqlite3
import threading
from collections import OrderedDict
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from astroagent.conversation_schemas import ContextRecord, Turn
from astroagent.conversation_titles import conversation_title
from astroagent.errors import ServiceError
from astroagent.schemas import ErrorInfo


def utc_now():
    return datetime.now(UTC).isoformat()


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


_HISTORY_CACHE_LOCK = threading.Lock()
_HISTORY_CACHE: OrderedDict[tuple[str, str, int], list[Turn]] = OrderedDict()
_MAX_HISTORY_CACHE = 64


def _history_cache_get(scope: str, conv_id: str, revision: int) -> list[Turn] | None:
    key = (scope, conv_id, revision)
    with _HISTORY_CACHE_LOCK:
        cached = _HISTORY_CACHE.get(key)
        if cached is not None:
            _HISTORY_CACHE.move_to_end(key)
            return list(cached)
    return None


def _history_cache_put(scope: str, conv_id: str, revision: int, turns: list[Turn]) -> None:
    key = (scope, conv_id, revision)
    with _HISTORY_CACHE_LOCK:
        stale = [
            k for k in _HISTORY_CACHE if k[0] == scope and k[1] == conv_id and k[2] != revision
        ]
        for k in stale:
            _HISTORY_CACHE.pop(k, None)
        _HISTORY_CACHE[key] = list(turns)
        _HISTORY_CACHE.move_to_end(key)
        while len(_HISTORY_CACHE) > _MAX_HISTORY_CACHE:
            _HISTORY_CACHE.popitem(last=False)


def _history_cache_evict(scope: str, conv_id: str) -> None:
    with _HISTORY_CACHE_LOCK:
        stale = [k for k in _HISTORY_CACHE if k[0] == scope and k[1] == conv_id]
        for k in stale:
            _HISTORY_CACHE.pop(k, None)


def storage_error():
    return ServiceError(
        503, "conversation_storage_unavailable", "本地会话存储不可用，结果未确认保存。"
    )


def request_digest(request):
    # Omitted model keeps the digest of pre-selector requests for idempotent recovery.
    payload = request.model_dump(exclude_none=True)
    if not payload.get("response_preferences"):
        payload.pop("response_preferences", None)
    if not payload.get("attachments"):
        payload.pop("attachments", None)
    return hashlib.sha256(encode(payload).encode("utf-8")).hexdigest()


class ConversationRepository:
    def __init__(self, settings):
        self.settings = settings
        self.path = settings.data_dir.resolve() / "astroagent.sqlite3"
        self.lock_file = None
        self.mutex = threading.RLock()

    def initialize(self):
        if multiprocessing.parent_process() is not None or any(
            os.getenv(name, "1") != "1" for name in ("WEB_CONCURRENCY", "UVICORN_WORKERS")
        ):
            raise storage_error()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.lock_file = (self.path.parent / "service.lock").open("a+b")
            if self.lock_file.seek(0, 2) == 0:
                self.lock_file.write(b"1")
                self.lock_file.flush()
            self.lock_file.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.connection() as db:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, 1, 2, 3, 4, 5):
                    raise storage_error()
                if version == 0:
                    tables = db.execute(
                        "SELECT name FROM sqlite_master "
                        "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                    if tables:
                        raise storage_error()
                    # Consistent SQLite backup, never a live copy of only the main file.
                    backup = self.path.with_name(
                        "migration-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + ".sqlite3"
                    )
                    with sqlite3.connect(backup) as target:
                        db.backup(target)
                    db.execute("BEGIN IMMEDIATE")
                    self._migrate_v1(db)
                    db.commit()
                if version < 2:
                    backup = self.path.with_name(
                        "migration-v2-"
                        + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                        + ".sqlite3"
                    )
                    with sqlite3.connect(backup) as target:
                        db.backup(target)
                    with self.transaction(db):
                        self._migrate_v2(db)
                if version < 3:
                    backup = self.path.with_name(
                        "migration-v3-"
                        + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                        + ".sqlite3"
                    )
                    with sqlite3.connect(backup) as target:
                        db.backup(target)
                    with self.transaction(db):
                        self._migrate_v3(db)
                if version < 4:
                    backup = self.path.with_name(
                        "migration-v4-"
                        + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                        + ".sqlite3"
                    )
                    with sqlite3.connect(backup) as target:
                        db.backup(target)
                    from astroagent.knowledge import migrate

                    with self.transaction(db):
                        migrate(db)
                if version < 5:
                    backup = self.path.with_name(
                        "migration-v5-"
                        + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                        + ".sqlite3"
                    )
                    with sqlite3.connect(backup) as target:
                        db.backup(target)
                    from astroagent.project_links import migrate as migrate_links

                    with self.transaction(db):
                        migrate_links(db)
                db.execute("PRAGMA journal_mode=WAL")
                with self.transaction(db):
                    for row in db.execute(
                        "SELECT record FROM turns WHERE state='running'"
                    ).fetchall():
                        turn = Turn.model_validate_json(row[0])
                        turn.execution_status = "interrupted"
                        turn.completed_at = utc_now()
                        turn.error = ErrorInfo(
                            code="turn_interrupted",
                            message="服务重启时中断了请求，请确认后重新提问。",
                        )
                        self._save(db, turn)
                    from astroagent.projects import ProjectRepository

                    ProjectRepository.recover(db)
                    from astroagent.workflows import WorkflowRepository

                    WorkflowRepository.recover(db)
                    from astroagent.knowledge import KnowledgeRepository

                    KnowledgeRepository.recover(db)
        except (OSError, sqlite3.Error) as exc:
            self.close()
            raise storage_error() from exc
        except Exception:
            self.close()
            raise

    @staticmethod
    def _migrate_v1(db):
        db.execute("""CREATE TABLE conversations (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0)""")
        db.execute("""CREATE TABLE turns (
            id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id)
            ON DELETE CASCADE, ordinal INTEGER NOT NULL, request_id TEXT NOT NULL,
            request_hash TEXT NOT NULL, state TEXT NOT NULL, record TEXT NOT NULL,
            size_bytes INTEGER NOT NULL, reserved_bytes INTEGER NOT NULL,
            UNIQUE(conversation_id, request_id), UNIQUE(conversation_id, ordinal))""")
        db.execute("CREATE INDEX turn_conversation ON turns(conversation_id, ordinal)")
        db.execute("PRAGMA user_version=1")

    def close(self):
        if self.lock_file is not None:
            self.lock_file.close()
            self.lock_file = None

    @staticmethod
    def _migrate_v2(db):
        db.execute(
            "ALTER TABLE conversations ADD COLUMN metadata_revision INTEGER NOT NULL DEFAULT 0"
        )
        db.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, record TEXT NOT NULL)")
        db.execute("""CREATE TABLE project_conversations (
            conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE)""")
        db.execute("CREATE INDEX project_membership ON project_conversations(project_id)")
        db.execute("""CREATE TABLE snapshots (id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            record TEXT NOT NULL)""")
        db.execute("CREATE INDEX snapshot_project ON snapshots(project_id)")
        db.execute("""CREATE TABLE reruns (id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            request_id TEXT NOT NULL, request_hash TEXT NOT NULL, state TEXT NOT NULL,
            record TEXT NOT NULL, reserved_bytes INTEGER NOT NULL DEFAULT 0,
            UNIQUE(project_id,request_id))""")
        db.execute("CREATE INDEX rerun_project ON reruns(project_id)")
        db.execute("""CREATE TABLE imported_turn_origins (
            turn_id TEXT PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE,
            record TEXT NOT NULL)""")
        db.execute("PRAGMA user_version=2")

    @staticmethod
    def _migrate_v3(db):
        db.execute("""CREATE TABLE workflows (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            state TEXT NOT NULL, record TEXT NOT NULL,
            reserved_bytes INTEGER NOT NULL DEFAULT 0)""")
        db.execute("CREATE INDEX workflow_project ON workflows(project_id)")
        db.execute("""CREATE TABLE workflow_operations (
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
            request_id TEXT NOT NULL, request_hash TEXT NOT NULL, state TEXT NOT NULL,
            record TEXT NOT NULL, reserved_bytes INTEGER NOT NULL DEFAULT 0,
            UNIQUE(run_id, request_id))""")
        db.execute("""CREATE TABLE workflow_outputs (
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
            record TEXT NOT NULL, content BLOB NOT NULL)""")
        db.execute("""CREATE TABLE workflow_snapshot_refs (
            run_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
            snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE RESTRICT,
            PRIMARY KEY(run_id,snapshot_id))""")
        db.execute("PRAGMA user_version=3")

    @contextmanager
    def connection(self):
        db = None
        try:
            db = sqlite3.connect(self.path, timeout=0.5, isolation_level=None)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise storage_error() from exc
        finally:
            if db is not None:
                db.close()

    @staticmethod
    @contextmanager
    def transaction(db):
        db.execute("BEGIN IMMEDIATE")
        try:
            yield
            db.commit()
        except BaseException:
            db.rollback()
            raise

    @staticmethod
    def _conversation(db, identifier):
        row = db.execute("SELECT * FROM conversations WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ServiceError(404, "conversation_not_found", "会话不存在。")
        return dict(row)

    @staticmethod
    def _idle(db, identifier):
        if db.execute(
            "SELECT 1 FROM turns WHERE conversation_id=? AND state='running'", (identifier,)
        ).fetchone():
            raise ServiceError(409, "conversation_busy", "该会话正在处理，请稍后再试。")

    @staticmethod
    def _touch_project(db, identifier):
        row = db.execute(
            "SELECT p.record FROM projects p JOIN project_conversations m "
            "ON p.id=m.project_id WHERE m.conversation_id=?",
            (identifier,),
        ).fetchone()
        if row:
            value = json.loads(row[0])
            value["revision"] += 1
            value["updated_at"] = utc_now()
            db.execute("UPDATE projects SET record=? WHERE id=?", (encode(value), value["id"]))

    @staticmethod
    def _has_archive_table(db):
        if getattr(db, "dialect", None) == "postgresql":
            return bool(db.execute("SELECT to_regclass('conversation_archives')").fetchone()[0])
        return bool(
            db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='conversation_archives'"
            ).fetchone()
        )

    @staticmethod
    def _ensure_archive_table(db):
        db.execute(
            "CREATE TABLE IF NOT EXISTS conversation_archives ("
            "conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,"
            "archived_at TEXT NOT NULL)"
        )

    @staticmethod
    def _used(db):
        from astroagent.knowledge import used_bytes

        if getattr(db, "dialect", None) == "postgresql":
            # F18: Aggregate all table byte budgets in PostgreSQL without transferring rows to
            # Python.
            has_arch = ConversationRepository._has_archive_table(db)
            arch_expr = (
                "COALESCE((SELECT sum(octet_length(convert_to(row_to_json(t)::text, 'UTF8'))) "
                "FROM conversation_archives t), 0)"
                if has_arch
                else "0"
            )
            pg_total = db.execute(
                "SELECT "
                "COALESCE((SELECT sum(size_bytes + reserved_bytes) FROM turns), 0) + "
                "COALESCE((SELECT "
                "sum(octet_length(convert_to(row_to_json(t)::text, 'UTF8'))) FROM"
                " conversations t), 0) + "
                f"{arch_expr} + "
                "COALESCE((SELECT sum(octet_length(convert_to(record, 'UTF8'))) "
                "FROM projects), 0) + "
                "COALESCE((SELECT sum(octet_length(convert_to(record, 'UTF8'))) "
                "FROM snapshots), 0) + "
                "COALESCE((SELECT sum(octet_length(convert_to(record, 'UTF8')) + "
                "reserved_bytes) FROM reruns), 0) + "
                "COALESCE((SELECT sum(octet_length(convert_to(record, 'UTF8'))) "
                "FROM imported_turn_origins), 0) + "
                "COALESCE((SELECT sum(octet_length(convert_to(record, 'UTF8')) + "
                "reserved_bytes) FROM workflows), 0) + "
                "COALESCE((SELECT sum(octet_length(convert_to(record, 'UTF8')) + "
                "reserved_bytes) FROM workflow_operations), 0) + "
                "COALESCE((SELECT sum(octet_length(convert_to(record, 'UTF8')) + "
                "COALESCE(length(content), 0)) FROM workflow_outputs), 0) + "
                "COALESCE((SELECT sum(octet_length(convert_to(record, 'UTF8'))) "
                "FROM project_links), 0) + "
                "COALESCE((SELECT sum(octet_length(convert_to(record, 'UTF8'))) "
                "FROM project_link_requests), 0) + "
                "COALESCE((SELECT "
                "sum(octet_length(convert_to(row_to_json(t)::text, 'UTF8'))) FROM"
                " workflow_snapshot_refs t), 0) + "
                "COALESCE((SELECT "
                "sum(octet_length(convert_to(row_to_json(t)::text, 'UTF8'))) FROM"
                " project_conversations t), 0)"
            ).fetchone()[0]
            return int(used_bytes(db)) + int(pg_total)

        turns = db.execute(
            "SELECT coalesce(sum(size_bytes+reserved_bytes),0) FROM turns"
        ).fetchone()[0]
        base = (
            used_bytes(db)
            + turns
            + sum(
                len(encode(dict(row)).encode()) for row in db.execute("SELECT * FROM conversations")
            )
        )
        if ConversationRepository._has_archive_table(db):
            base += sum(
                len(encode(dict(row)).encode())
                for row in db.execute("SELECT * FROM conversation_archives")
            )
        for table in (
            "projects",
            "snapshots",
            "reruns",
            "imported_turn_origins",
            "workflows",
            "workflow_operations",
            "workflow_outputs",
            "project_links",
            "project_link_requests",
        ):
            base += sum(len(row[0].encode()) for row in db.execute(f"SELECT record FROM {table}"))
        base += db.execute("SELECT coalesce(sum(reserved_bytes),0) FROM reruns").fetchone()[0]
        for table in ("workflows", "workflow_operations"):
            base += db.execute(f"SELECT coalesce(sum(reserved_bytes),0) FROM {table}").fetchone()[0]
        base += db.execute(
            "SELECT coalesce(sum(length(content)),0) FROM workflow_outputs"
        ).fetchone()[0]
        base += sum(
            len(encode(dict(row)).encode())
            for row in db.execute("SELECT * FROM workflow_snapshot_refs")
        )
        return base + sum(
            len(encode(dict(r)).encode()) for r in db.execute("SELECT * FROM project_conversations")
        )

    def create(self, title, *, project_id=None):
        from astroagent.projects import ProjectRepository

        with self.connection() as db, self.transaction(db):
            if project_id is not None:
                projects = ProjectRepository(self)
                projects._project(db, project_id)
            value = dict(
                id=str(uuid4()),
                title=title,
                created_at=utc_now(),
                updated_at=utc_now(),
                revision=0,
                metadata_revision=0,
            )
            if self._used(db) + len(encode(value).encode()) > self.settings.storage_bytes:
                raise ServiceError(
                    409, "conversation_storage_limit", "本地历史预算已满，请整理会话。"
                )
            db.execute(
                "INSERT INTO conversations "
                "(id,title,created_at,updated_at,revision,metadata_revision) "
                "VALUES (?,?,?,?,?,?)",
                (
                    value["id"],
                    value["title"],
                    value["created_at"],
                    value["updated_at"],
                    value["revision"],
                    value["metadata_revision"],
                ),
            )
            if project_id is not None:
                db.execute(
                    "INSERT INTO project_conversations VALUES (?,?)", (value["id"], project_id)
                )
                self._touch_project(db, value["id"])
                projects._budget(db)
            return value

    def list(self, *, include_archived: bool = False):
        with self.connection() as db:
            if not include_archived and self._has_archive_table(db):
                return [
                    dict(row)
                    for row in db.execute(
                        "SELECT c.* FROM conversations c "
                        "LEFT JOIN conversation_archives a ON c.id=a.conversation_id "
                        "WHERE a.conversation_id IS NULL "
                        "ORDER BY c.updated_at DESC,c.id"
                    )
                ]
            return [
                dict(row)
                for row in db.execute("SELECT * FROM conversations ORDER BY updated_at DESC,id")
            ]

    def list_archived(self):
        with self.connection() as db:
            if not self._has_archive_table(db):
                return []
            return [
                dict(row)
                for row in db.execute(
                    "SELECT c.id,c.title,c.created_at,c.updated_at,c.revision,"
                    "c.metadata_revision,a.archived_at "
                    "FROM conversations c JOIN conversation_archives a "
                    "ON c.id=a.conversation_id "
                    "ORDER BY a.archived_at DESC,c.id"
                )
            ]

    def archive(self, identifier):
        with self.connection() as db, self.transaction(db):
            conversation = self._conversation(db, identifier)
            self._idle(db, identifier)
            self._ensure_archive_table(db)
            archived_at = utc_now()
            db.execute(
                "INSERT INTO conversation_archives (conversation_id,archived_at) VALUES (?,?) "
                "ON CONFLICT (conversation_id) DO UPDATE SET archived_at=excluded.archived_at",
                (identifier, archived_at),
            )
            return {**conversation, "archived_at": archived_at}

    def unarchive(self, identifier):
        with self.connection() as db, self.transaction(db):
            conversation = self._conversation(db, identifier)
            if self._has_archive_table(db):
                db.execute(
                    "DELETE FROM conversation_archives WHERE conversation_id=?",
                    (identifier,),
                )
            return conversation

    def detail(self, identifier):
        with self.connection() as db:
            value = self._conversation(db, identifier)
            turns = [
                Turn.model_validate_json(r[0])
                for r in db.execute(
                    "SELECT record FROM turns WHERE conversation_id=? ORDER BY ordinal",
                    (identifier,),
                )
            ]
            value["turns"] = [
                {
                    **t.model_dump(
                        include={
                            "turn_id",
                            "revision",
                            "message",
                            "model",
                            "execution_status",
                            "received_at",
                            "completed_at",
                        }
                    ),
                    "response_status": t.response.status if t.response else None,
                }
                for t in turns
            ]
            return value

    def rename(self, identifier, title, expected_metadata_revision=None):
        with self.connection() as db, self.transaction(db):
            previous = self._conversation(db, identifier)
            if (
                expected_metadata_revision is not None
                and previous["metadata_revision"] != expected_metadata_revision
            ):
                raise ServiceError(409, "conversation_revision_conflict", "会话已更新，请刷新。")
            updated_at = utc_now()
            candidate = {
                **previous,
                "title": title,
                "updated_at": updated_at,
                "metadata_revision": previous["metadata_revision"] + 1,
            }
            if (
                self._used(db) - len(encode(previous).encode()) + len(encode(candidate).encode())
                > self.settings.storage_bytes
            ):
                raise ServiceError(
                    409, "conversation_storage_limit", "本地历史预算已满，请整理会话。"
                )
            db.execute(
                "UPDATE conversations SET title=?,updated_at=?,"
                "metadata_revision=metadata_revision+1 WHERE id=?",
                (title, updated_at, identifier),
            )
            from astroagent.local_model_store import invalidate_title

            invalidate_title(db, identifier)
            self._touch_project(db, identifier)
            if self._used(db) > self.settings.storage_bytes:
                raise ServiceError(
                    409, "conversation_storage_limit", "项目历史预算已满，未保存改名。"
                )
            return self._conversation(db, identifier)

    def delete(self, identifier):
        with self.connection() as db, self.transaction(db):
            self._conversation(db, identifier)
            self._idle(db, identifier)
            from astroagent.projects import ProjectRepository

            owner = db.execute(
                "SELECT project_id FROM project_conversations WHERE conversation_id=?",
                (identifier,),
            ).fetchone()
            if owner:
                ProjectRepository._idle(db, owner[0])
            from astroagent.table_store import delete_conversation_tables

            delete_conversation_tables(db, identifier, owner_project_id=owner[0] if owner else None)
            ProjectRepository.detach_conversation(db, identifier)
            db.execute("DELETE FROM conversations WHERE id=?", (identifier,))
        _history_cache_evict(self._cache_scope(), identifier)

    def _cache_scope(self) -> str:
        ns = getattr(self, "namespace", None)
        if ns:
            return str(ns)
        return str(getattr(self, "path", id(self)))

    def turn(self, identifier, turn_id):
        with self.connection() as db:
            self._conversation(db, identifier)
            row = db.execute(
                "SELECT record FROM turns WHERE id=? AND conversation_id=?", (turn_id, identifier)
            ).fetchone()
            if row is None:
                raise ServiceError(404, "turn_not_found", "该会话中没有这条记录。")
            return Turn.model_validate_json(row[0])

    def history(self, identifier, *, expected_revision: int | None = None):
        scope = self._cache_scope()
        if expected_revision is not None:
            cached = _history_cache_get(scope, identifier, expected_revision)
            if cached is not None:
                return cached
        with self.connection() as db:
            conv = self._conversation(db, identifier)
            rev = int(conv["revision"])
            cached = _history_cache_get(scope, identifier, rev)
            if cached is not None:
                return cached
            turns = [
                Turn.model_validate_json(r[0])
                for r in db.execute(
                    "SELECT record FROM turns WHERE conversation_id=? ORDER BY ordinal",
                    (identifier,),
                )
            ]
        if all(t.execution_status != "running" for t in turns):
            _history_cache_put(scope, identifier, rev, turns)
        return turns

    def existing(self, identifier, request):
        with self.connection() as db:
            self._conversation(db, identifier)
            row = db.execute(
                "SELECT request_hash,record FROM turns WHERE conversation_id=? AND request_id=?",
                (identifier, request.client_request_id),
            ).fetchone()
            if row is None:
                return None
            if row[0] != request_digest(request):
                raise ServiceError(409, "request_id_conflict", "这个请求编号已用于另一条问题。")
            return Turn.model_validate_json(row[1])

    def reserve(self, identifier, request):
        with self.connection() as db, self.transaction(db):
            conversation = self._conversation(db, identifier)
            self._idle(db, identifier)
            if conversation["revision"] != request.expected_revision:
                raise ServiceError(
                    409, "conversation_revision_conflict", "会话已更新，请刷新后再发送。"
                )
            if conversation["revision"] >= self.settings.max_turns:
                raise ServiceError(
                    409, "conversation_limit_reached", "会话已达消息上限，请新建会话。"
                )
            used = self._used(db)
            if used + self.settings.turn_bytes + 33792 > self.settings.storage_bytes:
                raise ServiceError(
                    409, "conversation_storage_limit", "本地历史预算已满，请整理会话后再提交。"
                )
            needs_title = (
                conversation["metadata_revision"] == 0 and conversation["title"] == "新会话"
            )
            title_message = request.message
            if needs_title and conversation["revision"] > 0:
                first = db.execute(
                    "SELECT record FROM turns WHERE conversation_id=? ORDER BY ordinal LIMIT 1",
                    (identifier,),
                ).fetchone()
                if first:
                    title_message = Turn.model_validate_json(first[0]).message
            turn = Turn(
                conversation_id=identifier,
                turn_id=str(uuid4()),
                revision=conversation["revision"] + 1,
                client_request_id=request.client_request_id,
                message=request.message,
                model=request.model,
                attachments=request.attachments,
                execution_status="running",
                received_at=utc_now(),
            )
            text = turn.model_dump_json()
            turn._auto_title_eligible = needs_title and conversation["revision"] == 0
            turn._title_metadata_revision = (
                conversation["metadata_revision"] + 1
                if needs_title
                else conversation["metadata_revision"]
            )
            db.execute(
                "INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    turn.turn_id,
                    identifier,
                    turn.revision,
                    request.client_request_id,
                    request_digest(request),
                    "running",
                    text,
                    len(text.encode()),
                    max(0, self.settings.turn_bytes - len(text.encode())) + 32768,
                ),
            )
            if needs_title:
                db.execute(
                    "UPDATE conversations SET revision=?,updated_at=?,title=?,"
                    "metadata_revision=metadata_revision+1 WHERE id=?",
                    (turn.revision, utc_now(), conversation_title(title_message), identifier),
                )
            else:
                db.execute(
                    "UPDATE conversations SET revision=?,updated_at=? WHERE id=?",
                    (turn.revision, utc_now(), identifier),
                )
            if self._has_archive_table(db):
                db.execute(
                    "DELETE FROM conversation_archives WHERE conversation_id=?",
                    (identifier,),
                )
            self._touch_project(db, identifier)
            return turn

    @staticmethod
    def _save(db, turn):
        text = turn.model_dump_json()
        db.execute(
            "UPDATE turns SET state=?,record=?,size_bytes=?,reserved_bytes=0 WHERE id=?",
            (turn.execution_status, text, len(text.encode()), turn.turn_id),
        )
        db.execute(
            "UPDATE conversations SET updated_at=? WHERE id=?", (utc_now(), turn.conversation_id)
        )
        ConversationRepository._touch_project(db, turn.conversation_id)

    def finish(self, turn):
        text = turn.model_dump_json()
        if len(text.encode()) > self.settings.turn_bytes:
            turn.response = None
            turn.context = ContextRecord(warnings=["完整结果超出单条记录的存储上限，未裁剪保存。"])
            turn.execution_status = "failed"
            turn.error = ErrorInfo(
                code="turn_result_too_large",
                message=("完整结果超出单条记录的存储上限，未保存数据。"),
            )
        with self.connection() as db, self.transaction(db):
            from astroagent.usage_ledger import associate_current_run

            associate_current_run(db)
            self._save(db, turn)
        _history_cache_evict(self._cache_scope(), turn.conversation_id)
        return turn

    def rollback_stopped_turn(self, identifier: str, turn_id: str) -> bool:
        "Remove the last stopped turn so resuming does not duplicate it."
        with self.connection() as db, self.transaction(db):
            conversation = self._conversation(db, identifier)
            row = db.execute(
                (
                    "SELECT id, ordinal, state, record FROM turns WHERE "
                    "conversation_id=? ORDER BY ordinal DESC LIMIT 1"
                ),
                (identifier,),
            ).fetchone()
            if row is None or str(row[0]) != str(turn_id):
                return False
            if int(row[1]) != int(conversation["revision"]):
                return False
            turn = Turn.model_validate_json(row[3])
            if turn.execution_status != "failed" or turn.error is None:
                return False
            if turn.error.code not in ("generation_stopped", "run_paused"):
                return False
            db.execute("DELETE FROM turns WHERE id=? AND conversation_id=?", (turn_id, identifier))
            next_rev = max(0, int(conversation["revision"]) - 1)
            db.execute(
                "UPDATE conversations SET revision=?, updated_at=? WHERE id=?",
                (next_rev, utc_now(), identifier),
            )
            self._touch_project(db, identifier)
        _history_cache_evict(self._cache_scope(), identifier)
        return True
