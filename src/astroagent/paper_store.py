"""PostgreSQL storage and filesystem artifacts for collaborative LaTeX papers."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from bisect import bisect_left
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from astroagent.errors import ServiceError
from astroagent.latex_diagnostics import heartbeat_fresh
from astroagent.paper_archive import (
    MAX_PAPER_FILE_COUNT,
    PreparedPaperFile,
    build_paper_source_zip,
    classify_and_validate_file,
    extract_latex_archive,
    list_builtin_templates,
    load_builtin_template,
    normalize_paper_path,
    sha256_bytes,
)
from astroagent.paper_latex import (
    bibtex_entries,
    latex_commands,
    manuscript_prose,
    mask_latex_comments,
)
from astroagent.paper_schemas import (
    PaperAiMessage,
    PaperAiThreadResponse,
    PaperAnchorState,
    PaperCommentHistoryAnchor,
    PaperCommentItem,
    PaperCommentReply,
    PaperCompileDiagnostic,
    PaperCompileJobDetail,
    PaperCompileJobSummary,
    PaperDetail,
    PaperFileContent,
    PaperFileEntry,
    PaperInvitationSummary,
    PaperListResponse,
    PaperMemberSummary,
    PaperSummary,
    PaperVersionDiffResponse,
    PaperVersionFileDiff,
    PaperVersionSummary,
)

SCHEMA_STATEMENTS = (
    "CREATE SCHEMA IF NOT EXISTS paper_collab",
    "REVOKE ALL ON SCHEMA paper_collab FROM PUBLIC",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.metadata (
        revision integer PRIMARY KEY CHECK (revision = 1)
    )
    """,
    "INSERT INTO paper_collab.metadata VALUES (1) ON CONFLICT DO NOTHING",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.papers (
        id uuid PRIMARY KEY,
        owner_id text NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        owner_project_id uuid,
        title text NOT NULL,
        description text NOT NULL DEFAULT '',
        template_key text NOT NULL DEFAULT '',
        main_file text NOT NULL,
        compiler text NOT NULL DEFAULT 'xelatex' CHECK (compiler IN ('xelatex')),
        tree_version integer NOT NULL DEFAULT 1 CHECK (tree_version >= 1),
        current_version_id uuid,
        last_successful_compile_id uuid,
        archived boolean NOT NULL DEFAULT false,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_papers_owner ON paper_collab.papers(owner_id, "
    "updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS paper_collab_papers_project ON paper_collab.papers(owner_id, "
    "owner_project_id) WHERE owner_project_id IS NOT NULL",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.members (
        paper_id uuid NOT NULL REFERENCES paper_collab.papers(id) ON DELETE CASCADE,
        user_id text NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        role text NOT NULL CHECK (role IN ('owner', 'editor', 'reviewer')),
        can_download boolean NOT NULL DEFAULT false,
        invited_by text REFERENCES public.auth_users(id) ON DELETE SET NULL,
        joined_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (paper_id, user_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_members_user ON paper_collab.members(user_id, "
    "paper_id)",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.invitations (
        id uuid PRIMARY KEY,
        paper_id uuid NOT NULL REFERENCES paper_collab.papers(id) ON DELETE CASCADE,
        inviter_id text NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        invitee_id text NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        role text NOT NULL CHECK (role IN ('editor', 'reviewer')),
        can_download boolean NOT NULL DEFAULT false,
        status text NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'accepted', 'declined', 'revoked')),
        message text NOT NULL DEFAULT '',
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        responded_at timestamptz
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_invitations_invitee ON "
    "paper_collab.invitations(invitee_id, status, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS paper_collab_invitations_paper ON "
    "paper_collab.invitations(paper_id, status, created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.files (
        id uuid PRIMARY KEY,
        paper_id uuid NOT NULL REFERENCES paper_collab.papers(id) ON DELETE CASCADE,
        path text NOT NULL,
        kind text NOT NULL CHECK (kind IN ('text', 'binary')),
        mime_type text NOT NULL,
        size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
        sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
        text_content text,
        storage_key text,
        yjs_state bytea,
        yjs_seq bigint NOT NULL DEFAULT 0 CHECK (yjs_seq >= 0),
        updated_by text REFERENCES public.auth_users(id) ON DELETE SET NULL,
        updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        UNIQUE (paper_id, path)
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_files_paper ON paper_collab.files(paper_id, path)",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.yjs_updates (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        paper_id uuid NOT NULL REFERENCES paper_collab.papers(id) ON DELETE CASCADE,
        file_id uuid NOT NULL REFERENCES paper_collab.files(id) ON DELETE CASCADE,
        seq bigint NOT NULL,
        actor_id text REFERENCES public.auth_users(id) ON DELETE SET NULL,
        update_blob bytea NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_yjs_file_seq ON paper_collab.yjs_updates(file_id, "
    "seq)",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.versions (
        id uuid PRIMARY KEY,
        paper_id uuid NOT NULL REFERENCES paper_collab.papers(id) ON DELETE CASCADE,
        version_number integer NOT NULL CHECK (version_number >= 1),
        parent_version_id uuid REFERENCES paper_collab.versions(id) ON DELETE SET NULL,
        label text NOT NULL DEFAULT '',
        reason text NOT NULL CHECK (
            reason IN ('init', 'import', 'manual', 'compile', 'restore', 'suggestion')
        ),
        tree_version integer NOT NULL CHECK (tree_version >= 1),
        tree_sha256 text NOT NULL CHECK (tree_sha256 ~ '^[0-9a-f]{64}$'),
        main_file text NOT NULL,
        created_by text NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        UNIQUE (paper_id, version_number)
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_versions_paper ON paper_collab.versions(paper_id, "
    "version_number DESC)",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.version_files (
        version_id uuid NOT NULL REFERENCES paper_collab.versions(id) ON DELETE CASCADE,
        path text NOT NULL,
        file_id uuid,
        kind text NOT NULL CHECK (kind IN ('text', 'binary')),
        mime_type text NOT NULL,
        size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
        sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
        text_content text,
        storage_key text,
        PRIMARY KEY (version_id, path)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS paper_collab.comments (
        id uuid PRIMARY KEY,
        paper_id uuid NOT NULL REFERENCES paper_collab.papers(id) ON DELETE CASCADE,
        file_id uuid REFERENCES paper_collab.files(id) ON DELETE SET NULL,
        file_path text NOT NULL,
        kind text NOT NULL CHECK (kind IN ('comment', 'suggestion')),
        status text NOT NULL DEFAULT 'open'
            CHECK (status IN ('open', 'resolved', 'accepted', 'rejected')),
        author_id text NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        base_version_id uuid NOT NULL REFERENCES paper_collab.versions(id) ON DELETE CASCADE,
        base_version_number integer NOT NULL CHECK (base_version_number >= 1),
        start_offset integer NOT NULL CHECK (start_offset >= 0),
        end_offset integer NOT NULL CHECK (end_offset >= start_offset),
        start_line integer NOT NULL CHECK (start_line >= 1),
        end_line integer NOT NULL CHECK (end_line >= start_line),
        quote_text text NOT NULL,
        prefix_context text NOT NULL DEFAULT '',
        suffix_context text NOT NULL DEFAULT '',
        body text NOT NULL DEFAULT '',
        suggested_text text,
        resolved_by text REFERENCES public.auth_users(id) ON DELETE SET NULL,
        resolved_at timestamptz,
        applied_version_id uuid REFERENCES paper_collab.versions(id) ON DELETE SET NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_comments_paper ON paper_collab.comments(paper_id, "
    "created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.comment_replies (
        id uuid PRIMARY KEY,
        comment_id uuid NOT NULL REFERENCES paper_collab.comments(id) ON DELETE CASCADE,
        paper_id uuid NOT NULL REFERENCES paper_collab.papers(id) ON DELETE CASCADE,
        author_id text NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        body text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_replies_comment ON "
    "paper_collab.comment_replies(comment_id, created_at ASC)",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.compile_jobs (
        id uuid PRIMARY KEY,
        paper_id uuid NOT NULL REFERENCES paper_collab.papers(id) ON DELETE CASCADE,
        version_id uuid NOT NULL REFERENCES paper_collab.versions(id) ON DELETE CASCADE,
        version_number integer NOT NULL CHECK (version_number >= 1),
        main_file text NOT NULL,
        engine text NOT NULL DEFAULT 'xelatex' CHECK (engine IN ('xelatex')),
        status text NOT NULL DEFAULT 'queued'
            CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'timeout')),
        triggered_by text NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        pdf_storage_key text,
        pdf_size_bytes bigint,
        pdf_sha256 text,
        log_text text NOT NULL DEFAULT '',
        diagnostics jsonb NOT NULL DEFAULT '[]'::jsonb,
        error_summary text NOT NULL DEFAULT '',
        duration_ms integer,
        compiler_meta jsonb NOT NULL DEFAULT '{}'::jsonb,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        started_at timestamptz,
        finished_at timestamptz
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_compiles_paper ON "
    "paper_collab.compile_jobs(paper_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS paper_collab_compiles_queue ON paper_collab.compile_jobs(status, "
    "created_at ASC)",
    """
    CREATE TABLE IF NOT EXISTS paper_collab.user_state (
        paper_id uuid NOT NULL REFERENCES paper_collab.papers(id) ON DELETE CASCADE,
        user_id text NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        last_file_path text,
        updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (paper_id, user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS paper_collab.audit (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        paper_id uuid,
        actor_id text,
        action text NOT NULL,
        detail jsonb NOT NULL DEFAULT '{}'::jsonb,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )
    """,
    "CREATE INDEX IF NOT EXISTS paper_collab_audit_paper ON paper_collab.audit(paper_id, "
    "created_at DESC)",
    """
    ALTER TABLE paper_collab.compile_jobs
        ADD COLUMN IF NOT EXISTS synctex_storage_key TEXT,
        ADD COLUMN IF NOT EXISTS synctex_size_bytes BIGINT,
        ADD COLUMN IF NOT EXISTS synctex_sha256 TEXT
    """,
)


def install_paper_schema(db) -> bool:
    """Explicitly install the paper_collab schema and tables."""
    existed = bool(
        db.execute("SELECT to_regclass('paper_collab.metadata') AS installed").fetchone()[
            "installed"
        ]
    )
    for stmt in SCHEMA_STATEMENTS:
        db.execute(stmt)
    return not existed


def ensure_paper_schema(db) -> None:
    """Idempotently verify/extend paper_collab tables once installed."""
    if not db.execute("SELECT to_regclass('paper_collab.metadata') AS installed").fetchone()[
        "installed"
    ]:
        return
    for stmt in SCHEMA_STATEMENTS:
        db.execute(stmt)


def _display_name(username: str | None, email: str | None) -> str:
    clean = (username or "").strip()
    if clean:
        return clean
    if email and "@" in email:
        return email.split("@", 1)[0]
    return email or "用户"


def _avatar_url(avatar_updated_at) -> str:
    if not avatar_updated_at:
        return ""
    return f"/api/v1/auth/avatar?v={int(avatar_updated_at.timestamp() * 1_000_000)}"


def compute_tree_sha256(entries: list[tuple[str, str]]) -> str:
    h = hashlib.sha256()
    for path, digest in sorted(entries, key=lambda item: item[0]):
        h.update(path.encode("utf-8"))
        h.update(b"\x00")
        h.update(digest.encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()


def offset_to_line(text: str, offset: int) -> int:
    clamped = max(0, min(len(text), offset))
    return text.count("\n", 0, clamped) + 1


def resolve_comment_anchor(
    current_text: str | None,
    quote_text: str,
    start_offset: int,
    end_offset: int,
    prefix_context: str = "",
    suffix_context: str = "",
) -> tuple[PaperAnchorState, int | None, int | None, int | None, int | None]:
    """Locate a historical comment/suggestion anchor inside the current text."""
    if current_text is None or not quote_text:
        return "detached", None, None, None, None
    if 0 <= start_offset <= end_offset <= len(current_text):
        if current_text[start_offset:end_offset] == quote_text:
            return (
                "exact",
                start_offset,
                end_offset,
                offset_to_line(current_text, start_offset),
                offset_to_line(current_text, max(start_offset, end_offset - 1)),
            )
    # Search for shifted occurrences scored by prefix/suffix context and distance
    positions: list[int] = []
    pos = 0
    while True:
        idx = current_text.find(quote_text, pos)
        if idx == -1:
            break
        positions.append(idx)
        pos = idx + 1
        if len(positions) >= 40:
            break
    if not positions:
        return "detached", None, None, None, None

    best_idx: int | None = None
    best_score = -1
    for idx in positions:
        score = 0
        if prefix_context:
            before = current_text[max(0, idx - len(prefix_context)) : idx]
            if before == prefix_context:
                score += 100
            elif before and prefix_context.endswith(before[-min(len(before), 24) :]):
                score += 40
        if suffix_context:
            after = current_text[
                idx + len(quote_text) : idx + len(quote_text) + len(suffix_context)
            ]
            if after == suffix_context:
                score += 100
            elif after and suffix_context.startswith(after[: min(len(after), 24)]):
                score += 40
        if score > best_score or (
            score == best_score
            and best_idx is not None
            and abs(idx - start_offset) < abs(best_idx - start_offset)
        ):
            best_score = score
            best_idx = idx
    if best_idx is None:
        return "detached", None, None, None, None
    # Require either unique match or context agreement when multiple matches exist
    if len(positions) > 1 and best_score < 40:
        return "detached", None, None, None, None
    new_end = best_idx + len(quote_text)
    return (
        "shifted",
        best_idx,
        new_end,
        offset_to_line(current_text, best_idx),
        offset_to_line(current_text, max(best_idx, new_end - 1)),
    )


def _conflict_error(code: str, message: str, conflict: dict[str, Any]) -> ServiceError:
    err = ServiceError(409, code, message)
    err.conflict = conflict  # type: ignore[attr-defined]
    return err


class PaperStore:
    """Data access layer for collaborative LaTeX papers."""

    def __init__(self, auth_store, data_dir: Path):
        self.auth = auth_store
        self.root = Path(data_dir) / "papers"
        self.blobs_dir = self.root / "blobs"
        self.compiles_dir = self.root / "compiles"

    def _ensure_installed(self, db) -> None:
        installed = db.execute(
            "SELECT to_regclass('paper_collab.metadata') AS installed"
        ).fetchone()["installed"]
        if not installed:
            raise ServiceError(
                503,
                "papers_not_initialized",
                "论文协作数据表尚未初始化，请由运维执行 papers 架构初始化。",
            )

    def _write_blob(self, sha256: str, raw: bytes) -> str:
        rel = f"blobs/{sha256[:2]}/{sha256}"
        target = self.root / rel
        if target.is_file():
            return rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False, prefix=".blob-") as tmp:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp_path = Path(tmp.name)
        os.replace(tmp_path, target)
        return rel

    def read_blob(self, storage_key: str) -> bytes:
        if not storage_key or ".." in storage_key or storage_key.startswith("/"):
            raise ServiceError(404, "paper_blob_not_found", "文件资源不存在。")
        target = (self.root / storage_key).resolve()
        root_resolved = self.root.resolve()
        if root_resolved not in target.parents or not target.is_file():
            raise ServiceError(404, "paper_blob_not_found", "文件资源不存在。")
        return target.read_bytes()

    def write_compile_pdf(
        self, paper_id: UUID, version_id: UUID, compile_id: UUID, raw: bytes
    ) -> tuple[str, int, str]:
        rel = f"compiles/{paper_id}/{version_id}/{compile_id}.pdf"
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False, prefix=".pdf-") as tmp:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp_path = Path(tmp.name)
        os.replace(tmp_path, target)
        return rel, len(raw), sha256_bytes(raw)

    def write_compile_synctex(
        self, paper_id: UUID, version_id: UUID, compile_id: UUID, raw: bytes
    ) -> tuple[str, int, str]:
        rel = f"compiles/{paper_id}/{version_id}/{compile_id}.synctex.gz"
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False, prefix=".synctex-") as tmp:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp_path = Path(tmp.name)
        os.replace(tmp_path, target)
        return rel, len(raw), sha256_bytes(raw)

    def _audit(
        self,
        db,
        paper_id: UUID | None,
        actor_id: str | None,
        action: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        db.execute(
            "INSERT INTO paper_collab.audit(paper_id, actor_id, action, detail) VALUES (%s, %s, "
            "%s, %s)",
            (paper_id, actor_id, action, Jsonb(detail or {})),
        )

    def require_access(
        self,
        db,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        write: bool = False,
        owner_only: bool = False,
        compile_allowed: bool = False,
        download_allowed: bool = False,
        lock_paper: bool = False,
    ) -> dict[str, Any]:
        self._ensure_installed(db)
        row = db.execute(
            (
                "SELECT p.*, m.role, m.can_download, "
                "u.username AS owner_username, u.email_display AS owner_email "
                "FROM paper_collab.papers p "
                "JOIN paper_collab.members m ON m.paper_id = p.id AND m.user_id = %s "
                "JOIN public.auth_users u ON u.id = p.owner_id "
                "WHERE p.id = %s AND NOT p.archived" + (" FOR UPDATE OF p" if lock_paper else "")
            ),
            (user["id"], paper_id),
        ).fetchone()
        if not row:
            raise ServiceError(404, "paper_not_found", "论文不存在或您无权访问。")
        role = row["role"]
        can_dl = role == "owner" or (role == "editor" and bool(row["can_download"]))
        if owner_only and role != "owner":
            raise ServiceError(403, "paper_owner_required", "仅论文所有者可执行此操作。")
        if write and role not in {"owner", "editor"}:
            raise ServiceError(
                403,
                "paper_read_only",
                "审阅者仅可阅读、批注与提交修改建议，无权直接修改论文内容或目录。",
            )
        if compile_allowed and role not in {"owner", "editor"}:
            raise ServiceError(403, "paper_compile_forbidden", "审阅者无权触发论文编译。")
        if download_allowed and not can_dl:
            raise ServiceError(
                403,
                "paper_download_forbidden",
                "论文所有者尚未授予您下载 PDF 或源码 ZIP 的权限。",
            )
        return row

    def check_member_role(self, paper_id: UUID, user_id: str) -> tuple[str, bool] | None:
        """Lightweight permission check for WebSocket handshake & periodic verification."""
        with self.auth.connect() as db:
            if not db.execute("SELECT to_regclass('paper_collab.metadata') AS i").fetchone()["i"]:
                return None
            row = db.execute(
                (
                    "SELECT m.role, m.can_download "
                    "FROM paper_collab.members m "
                    "JOIN paper_collab.papers p ON p.id = m.paper_id "
                    "WHERE m.paper_id = %s AND m.user_id = %s AND NOT p.archived"
                ),
                (paper_id, user_id),
            ).fetchone()
            if not row:
                return None
            return row["role"], bool(row["role"] == "owner" or row["can_download"])

    def _build_paper_summary(self, db, row: dict[str, Any], viewer_id: str) -> PaperSummary:
        counts = db.execute(
            (
                "SELECT "
                "(SELECT count(*) FROM paper_collab.members WHERE paper_id = %s) AS member_count, "
                "(SELECT count(*) FROM paper_collab.comments WHERE paper_id = %s AND status = "
                "'open') AS open_comment_count, "
                "(SELECT version_number FROM paper_collab.versions WHERE id = %s) AS "
                "current_version_number, "
                "(SELECT version_number FROM paper_collab.compile_jobs WHERE id = %s) AS "
                "last_success_ver"
            ),
            (
                row["id"],
                row["id"],
                row["current_version_id"],
                row["last_successful_compile_id"],
            ),
        ).fetchone()
        role = row["role"]
        return PaperSummary(
            id=row["id"],
            title=row["title"],
            description=row["description"],
            owner_id=row["owner_id"],
            owner_name=_display_name(row.get("owner_username"), row.get("owner_email")),
            # Never leak owner's private research project id to external collaborators
            owner_project_id=row["owner_project_id"] if row["owner_id"] == viewer_id else None,
            template_key=row["template_key"],
            main_file=row["main_file"],
            compiler=row["compiler"],
            tree_version=row["tree_version"],
            role=role,
            can_download=role == "owner" or (role == "editor" and bool(row["can_download"])),
            current_version_number=counts["current_version_number"] or 1,
            last_successful_compile_id=row["last_successful_compile_id"],
            last_successful_version_number=counts["last_success_ver"],
            member_count=counts["member_count"] or 1,
            open_comment_count=counts["open_comment_count"] or 0,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _list_file_entries(self, db, paper_id: UUID, main_file: str) -> list[PaperFileEntry]:
        rows = db.execute(
            (
                "SELECT id, path, kind, mime_type, size_bytes, sha256, updated_at, updated_by "
                "FROM paper_collab.files WHERE paper_id = %s ORDER BY path ASC"
            ),
            (paper_id,),
        ).fetchall()
        return [
            PaperFileEntry(
                id=r["id"],
                path=r["path"],
                kind=r["kind"],
                mime_type=r["mime_type"],
                size_bytes=r["size_bytes"],
                sha256=r["sha256"],
                is_main=(r["path"] == main_file),
                updated_at=r["updated_at"],
                updated_by=r["updated_by"],
            )
            for r in rows
        ]

    def _list_members(self, db, paper_id: UUID) -> list[PaperMemberSummary]:
        rows = db.execute(
            (
                "SELECT m.user_id, m.role, m.can_download, m.joined_at, "
                "u.email_display, u.username, u.avatar_updated_at "
                "FROM paper_collab.members m "
                "JOIN public.auth_users u ON u.id = m.user_id "
                "WHERE m.paper_id = %s "
                "ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'editor' THEN 1 ELSE 2 END, "
                "m.joined_at ASC"
            ),
            (paper_id,),
        ).fetchall()
        return [
            PaperMemberSummary(
                user_id=r["user_id"],
                email=r["email_display"],
                username=_display_name(r["username"], r["email_display"]),
                avatar_url=_avatar_url(r["avatar_updated_at"]),
                role=r["role"],
                can_download=r["role"] == "owner"
                or (r["role"] == "editor" and bool(r["can_download"])),
                joined_at=r["joined_at"],
            )
            for r in rows
        ]

    def list_directory_users(self, viewer: dict[str, Any], *, q: str = "") -> list[dict[str, Any]]:
        """List active, approved accounts for the share-member picker (excludes viewer)."""
        term = q.strip().lower()
        sql = (
            "SELECT id, email_display, username FROM public.auth_users "
            "WHERE active AND NOT disabled AND approval_status = 'approved' AND id <> %s "
            "ORDER BY lower(coalesce(nullif(username, ''), email_display)) ASC LIMIT 200"
        )
        params: list[Any] = [viewer["id"]]
        if term:
            sql = (
                "SELECT id, email_display, username FROM public.auth_users "
                "WHERE active AND NOT disabled AND approval_status = 'approved' AND id <> %s "
                "AND (lower(email_display) LIKE %s OR lower(username) LIKE %s) "
                "ORDER BY lower(coalesce(nullif(username, ''), email_display)) ASC LIMIT 200"
            )
            like = f"%{term}%"
            params.extend([like, like])
        with self.auth.connect() as db:
            rows = db.execute(sql, tuple(params)).fetchall()
        return [
            {
                "user_id": r["id"],
                "username": _display_name(r["username"], r["email_display"]),
                "email": r["email_display"],
            }
            for r in rows
        ]

    def _build_invitation(self, r: dict[str, Any]) -> PaperInvitationSummary:
        return PaperInvitationSummary(
            id=r["id"],
            paper_id=r["paper_id"],
            paper_title=r["paper_title"],
            inviter_id=r["inviter_id"],
            inviter_name=_display_name(r["inviter_username"], r["inviter_email"]),
            inviter_email=r["inviter_email"],
            invitee_id=r["invitee_id"],
            invitee_name=_display_name(r["invitee_username"], r["invitee_email"]),
            invitee_email=r["invitee_email"],
            role=r["role"],
            can_download=bool(r["can_download"]) if r["role"] == "editor" else False,
            status=r["status"],
            message=r["message"],
            created_at=r["created_at"],
            responded_at=r["responded_at"],
        )

    def _list_paper_invitations(self, db, paper_id: UUID) -> list[PaperInvitationSummary]:
        rows = db.execute(
            (
                "SELECT i.*, p.title AS paper_title, "
                "u1.username AS inviter_username, u1.email_display AS inviter_email, "
                "u2.username AS invitee_username, u2.email_display AS invitee_email "
                "FROM paper_collab.invitations i "
                "JOIN paper_collab.papers p ON p.id = i.paper_id "
                "JOIN public.auth_users u1 ON u1.id = i.inviter_id "
                "JOIN public.auth_users u2 ON u2.id = i.invitee_id "
                "WHERE i.paper_id = %s AND i.status = 'pending' "
                "ORDER BY i.created_at DESC"
            ),
            (paper_id,),
        ).fetchall()
        return [self._build_invitation(r) for r in rows]

    def _build_compile_summary(self, r: dict[str, Any]) -> PaperCompileJobSummary:
        raw_diags = r.get("diagnostics") or []
        diags = [PaperCompileDiagnostic(**d) for d in raw_diags if isinstance(d, dict)]
        return PaperCompileJobSummary(
            id=r["id"],
            paper_id=r["paper_id"],
            version_id=r["version_id"],
            version_number=r["version_number"],
            main_file=r["main_file"],
            engine=r["engine"],
            status=r["status"],
            triggered_by=r["triggered_by"],
            triggered_by_name=_display_name(r.get("actor_username"), r.get("actor_email")),
            has_pdf=bool(r.get("pdf_storage_key")),
            has_synctex=bool(r.get("synctex_storage_key")),
            pdf_size_bytes=r.get("pdf_size_bytes"),
            pdf_sha256=r.get("pdf_sha256"),
            error_summary=r.get("error_summary") or "",
            diagnostics=diags,
            duration_ms=r.get("duration_ms"),
            compiler_meta=r.get("compiler_meta") or {},
            created_at=r["created_at"],
            started_at=r.get("started_at"),
            finished_at=r.get("finished_at"),
        )

    def _build_version_summary(self, r: dict[str, Any]) -> PaperVersionSummary:
        return PaperVersionSummary(
            id=r["id"],
            paper_id=r["paper_id"],
            version_number=r["version_number"],
            parent_version_id=r.get("parent_version_id"),
            label=r.get("label") or "",
            reason=r["reason"],
            tree_version=r["tree_version"],
            tree_sha256=r["tree_sha256"],
            main_file=r["main_file"],
            created_by=r["created_by"],
            created_by_name=_display_name(r.get("actor_username"), r.get("actor_email")),
            file_count=int(r.get("file_count") or 0),
            created_at=r["created_at"],
        )

    def _create_version_tx(
        self,
        db,
        paper_id: UUID,
        actor_id: str,
        reason: str,
        label: str = "",
        *,
        reuse_if_unchanged: bool = False,
    ) -> PaperVersionSummary:
        paper = db.execute(
            "SELECT * FROM paper_collab.papers WHERE id = %s FOR UPDATE", (paper_id,)
        ).fetchone()
        file_rows = db.execute(
            (
                "SELECT id, path, kind, mime_type, size_bytes, sha256, text_content, storage_key "
                "FROM paper_collab.files WHERE paper_id = %s ORDER BY path ASC"
            ),
            (paper_id,),
        ).fetchall()
        tree_sha = compute_tree_sha256([(r["path"], r["sha256"]) for r in file_rows])

        latest = db.execute(
            (
                "SELECT v.*, u.username AS actor_username, u.email_display AS actor_email, "
                "(SELECT count(*) FROM paper_collab.version_files vf WHERE vf.version_id = v.id) "
                "AS file_count "
                "FROM paper_collab.versions v "
                "JOIN public.auth_users u ON u.id = v.created_by "
                "WHERE v.paper_id = %s ORDER BY v.version_number DESC LIMIT 1"
            ),
            (paper_id,),
        ).fetchone()

        if (
            reuse_if_unchanged
            and latest
            and latest["tree_sha256"] == tree_sha
            and latest["main_file"] == paper["main_file"]
        ):
            return self._build_version_summary(latest)

        next_num = (latest["version_number"] + 1) if latest else 1
        version_id = uuid4()
        parent_id = latest["id"] if latest else None
        db.execute(
            (
                "INSERT INTO paper_collab.versions("
                "id, paper_id, version_number, parent_version_id, label, reason, "
                "tree_version, tree_sha256, main_file, created_by"
                ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            ),
            (
                version_id,
                paper_id,
                next_num,
                parent_id,
                label.strip()[:120],
                reason,
                paper["tree_version"],
                tree_sha,
                paper["main_file"],
                actor_id,
            ),
        )
        for r in file_rows:
            db.execute(
                (
                    "INSERT INTO paper_collab.version_files("
                    "version_id, path, file_id, kind, mime_type, size_bytes, sha256, "
                    "text_content, storage_key"
                    ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
                ),
                (
                    version_id,
                    r["path"],
                    r["id"],
                    r["kind"],
                    r["mime_type"],
                    r["size_bytes"],
                    r["sha256"],
                    r["text_content"],
                    r["storage_key"],
                ),
            )
        db.execute(
            "UPDATE paper_collab.papers SET current_version_id = %s, updated_at = "
            "clock_timestamp() WHERE id = %s",
            (version_id, paper_id),
        )
        created = db.execute(
            (
                "SELECT v.*, u.username AS actor_username, u.email_display AS actor_email, "
                "(SELECT count(*) FROM paper_collab.version_files vf WHERE vf.version_id = v.id) "
                "AS file_count "
                "FROM paper_collab.versions v "
                "JOIN public.auth_users u ON u.id = v.created_by "
                "WHERE v.id = %s"
            ),
            (version_id,),
        ).fetchone()
        return self._build_version_summary(created)

    def list_papers(
        self,
        user: dict[str, Any],
        *,
        project_id: UUID | None = None,
        scope: str = "all",
    ) -> PaperListResponse:
        with self.auth.connect() as db:
            self._ensure_installed(db)
            clauses = ["m.user_id = %s", "NOT p.archived"]
            params: list[Any] = [user["id"]]
            if scope == "owned":
                clauses.append("m.role = 'owner'")
            elif scope == "shared":
                clauses.append("m.role <> 'owner'")
            if project_id is not None:
                clauses.append("p.owner_id = %s AND p.owner_project_id = %s")
                params.extend([user["id"], project_id])
            where_sql = " AND ".join(clauses)
            rows = db.execute(
                (
                    "SELECT p.*, m.role, m.can_download, "
                    "u.username AS owner_username, u.email_display AS owner_email "
                    "FROM paper_collab.papers p "
                    "JOIN paper_collab.members m ON m.paper_id = p.id "
                    "JOIN public.auth_users u ON u.id = p.owner_id "
                    f"WHERE {where_sql} ORDER BY p.updated_at DESC"
                ),
                params,
            ).fetchall()
            papers = [self._build_paper_summary(db, r, user["id"]) for r in rows]

            inv_rows = db.execute(
                (
                    "SELECT i.*, p.title AS paper_title, "
                    "u1.username AS inviter_username, u1.email_display AS inviter_email, "
                    "u2.username AS invitee_username, u2.email_display AS invitee_email "
                    "FROM paper_collab.invitations i "
                    "JOIN paper_collab.papers p ON p.id = i.paper_id AND NOT p.archived "
                    "JOIN public.auth_users u1 ON u1.id = i.inviter_id "
                    "JOIN public.auth_users u2 ON u2.id = i.invitee_id "
                    "WHERE i.invitee_id = %s AND i.status = 'pending' "
                    "ORDER BY i.created_at DESC"
                ),
                (user["id"],),
            ).fetchall()
            invitations = [self._build_invitation(r) for r in inv_rows]

        return PaperListResponse(
            papers=papers,
            pending_invitations=invitations,
            templates=list_builtin_templates(),
            compiler_ready=heartbeat_fresh(),
        )

    def _insert_prepared_paper(
        self,
        user: dict[str, Any],
        *,
        title: str,
        description: str,
        template_key: str,
        main_file: str,
        project_id: UUID | None,
        prepared_files: list[PreparedPaperFile],
        reason: str,
        version_label: str,
    ) -> PaperDetail:
        norm_main = normalize_paper_path(main_file)
        paths = {f.path for f in prepared_files}
        if norm_main not in paths:
            raise ServiceError(
                422, "main_file_missing", f"指定的主编译文件「{norm_main}」不在导入列表中。"
            )
        if not norm_main.lower().endswith((".tex", ".ltx")):
            raise ServiceError(422, "invalid_main_file", "主编译入口必须为 .tex 文件。")

        # Persist binary blobs before transaction
        blob_keys: dict[str, str] = {}
        for item in prepared_files:
            if item.kind == "binary":
                assert item.binary_content is not None
                blob_keys[item.path] = self._write_blob(item.sha256, item.binary_content)

        resolved_title = title.strip()[:160] or "未命名论文"
        paper_id = uuid4()
        with self.auth.connect() as db:
            self._ensure_installed(db)
            db.execute(
                (
                    "INSERT INTO paper_collab.papers("
                    "id, owner_id, owner_project_id, title, description, template_key, main_file"
                    ") VALUES (%s, %s, %s, %s, %s, %s, %s)"
                ),
                (
                    paper_id,
                    user["id"],
                    project_id,
                    resolved_title,
                    description.strip()[:1000],
                    template_key,
                    norm_main,
                ),
            )
            db.execute(
                (
                    "INSERT INTO paper_collab.members(paper_id, user_id, role, can_download, "
                    "invited_by) "
                    "VALUES (%s, %s, 'owner', true, %s)"
                ),
                (paper_id, user["id"], user["id"]),
            )
            for item in prepared_files:
                db.execute(
                    (
                        "INSERT INTO paper_collab.files("
                        "id, paper_id, path, kind, mime_type, size_bytes, sha256, "
                        "text_content, storage_key, updated_by"
                        ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                    ),
                    (
                        uuid4(),
                        paper_id,
                        item.path,
                        item.kind,
                        item.mime_type,
                        item.size_bytes,
                        item.sha256,
                        item.text_content,
                        blob_keys.get(item.path),
                        user["id"],
                    ),
                )
            db.execute(
                (
                    "INSERT INTO paper_collab.user_state(paper_id, user_id, last_file_path) "
                    "VALUES (%s, %s, %s)"
                ),
                (paper_id, user["id"], norm_main),
            )
            self._create_version_tx(db, paper_id, user["id"], reason, version_label)
            self._audit(
                db,
                paper_id,
                user["id"],
                f"paper_created_{reason}",
                {
                    "template_key": template_key,
                    "main_file": norm_main,
                    "file_count": len(prepared_files),
                },
            )
        return self.get_paper_detail(paper_id, user)

    def create_from_template(
        self,
        user: dict[str, Any],
        *,
        title: str,
        description: str,
        template_key: str,
        project_id: UUID | None,
    ) -> PaperDetail:
        info, prepared = load_builtin_template(template_key)
        clean_title = title.strip()
        if not clean_title:
            stamp = datetime.now(UTC).strftime("%Y-%m-%d")
            if info.key == "aa":
                clean_title = f"A&A 未命名论文 ({stamp})"
            elif info.key == "zh_astro":
                clean_title = f"未命名中文天文论文 ({stamp})"
            elif info.key == "demo":
                clean_title = "演示样例论文"
            else:
                clean_title = f"{info.name} ({stamp})"
        return self._insert_prepared_paper(
            user,
            title=clean_title,
            description=description,
            template_key=info.key,
            main_file=info.main_file,
            project_id=project_id,
            prepared_files=prepared,
            reason="init",
            version_label=f"基于 {info.name} 初始化",
        )

    def create_from_zip(
        self,
        user: dict[str, Any],
        *,
        raw_zip: bytes,
        filename: str,
        title: str,
        description: str,
        main_file: str,
        project_id: UUID | None,
    ) -> PaperDetail:
        prepared, _, suggested = extract_latex_archive(raw_zip, filename=filename)
        stamp = datetime.now(UTC).strftime("%Y-%m-%d")
        final_title = title.strip() or suggested or f"未命名导入论文 ({stamp})"
        return self._insert_prepared_paper(
            user,
            title=final_title,
            description=description,
            template_key="zip-import",
            main_file=main_file,
            project_id=project_id,
            prepared_files=prepared,
            reason="import",
            version_label=f"导入压缩包模板（{filename[:60]}）",
        )

    def get_paper_detail(self, paper_id: UUID, user: dict[str, Any]) -> PaperDetail:
        with self.auth.connect() as db:
            row = self.require_access(db, paper_id, user)
            summary = self._build_paper_summary(db, row, user["id"])
            files = self._list_file_entries(db, paper_id, row["main_file"])
            members = self._list_members(db, paper_id)
            invitations = (
                self._list_paper_invitations(db, paper_id) if row["role"] == "owner" else []
            )

            state_row = db.execute(
                "SELECT last_file_path FROM paper_collab.user_state WHERE paper_id = %s AND "
                "user_id = %s",
                (paper_id, user["id"]),
            ).fetchone()
            existing_paths = {f.path for f in files}
            last_path = (
                state_row["last_file_path"]
                if state_row and state_row["last_file_path"] in existing_paths
                else row["main_file"]
            )

            latest_compile_row = db.execute(
                (
                    "SELECT c.*, u.username AS actor_username, u.email_display AS actor_email "
                    "FROM paper_collab.compile_jobs c "
                    "JOIN public.auth_users u ON u.id = c.triggered_by "
                    "WHERE c.paper_id = %s ORDER BY c.created_at DESC LIMIT 1"
                ),
                (paper_id,),
            ).fetchone()
            last_ok_row = None
            if row["last_successful_compile_id"]:
                last_ok_row = db.execute(
                    (
                        "SELECT c.*, u.username AS actor_username, u.email_display AS actor_email "
                        "FROM paper_collab.compile_jobs c "
                        "JOIN public.auth_users u ON u.id = c.triggered_by "
                        "WHERE c.id = %s"
                    ),
                    (row["last_successful_compile_id"],),
                ).fetchone()
            cur_ver_row = None
            if row["current_version_id"]:
                cur_ver_row = db.execute(
                    (
                        "SELECT v.*, u.username AS actor_username, u.email_display AS actor_email, "
                        "(SELECT count(*) FROM paper_collab.version_files vf WHERE vf.version_id "
                        "= v.id) AS file_count "
                        "FROM paper_collab.versions v "
                        "JOIN public.auth_users u ON u.id = v.created_by "
                        "WHERE v.id = %s"
                    ),
                    (row["current_version_id"],),
                ).fetchone()

        return PaperDetail(
            paper=summary,
            files=files,
            members=members,
            invitations=invitations,
            last_opened_file_path=last_path,
            latest_compile=self._build_compile_summary(latest_compile_row)
            if latest_compile_row
            else None,
            last_successful_compile=self._build_compile_summary(last_ok_row)
            if last_ok_row
            else None,
            compiler_ready=heartbeat_fresh(),
            current_version=self._build_version_summary(cur_ver_row) if cur_ver_row else None,
        )

    def update_paper(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        title: str | None = None,
        description: str | None = None,
        main_file: str | None = None,
        expected_tree_version: int | None = None,
    ) -> PaperSummary:
        with self.auth.connect() as db:
            row = self.require_access(db, paper_id, user, write=True, lock_paper=True)
            if (title is not None or description is not None) and row["role"] != "owner":
                raise ServiceError(
                    403, "paper_owner_required", "仅论文所有者可修改论文标题或简介。"
                )
            next_title = title.strip()[:160] if title is not None else row["title"]
            next_desc = (
                description.strip()[:1000] if description is not None else row["description"]
            )
            next_main = row["main_file"]
            next_tree_version = row["tree_version"]

            if main_file is not None:
                if (
                    expected_tree_version is not None
                    and row["tree_version"] != expected_tree_version
                ):
                    files = self._list_file_entries(db, paper_id, row["main_file"])
                    raise _conflict_error(
                        "tree_version_conflict",
                        "论文目录已被其他协作者修改，请核对最新目录后重试。",
                        {
                            "kind": "tree_version_conflict",
                            "expected_tree_version": expected_tree_version,
                            "current_tree_version": row["tree_version"],
                            "files": [f.model_dump(mode="json") for f in files],
                        },
                    )
                norm_main = normalize_paper_path(main_file)
                exists = db.execute(
                    "SELECT kind FROM paper_collab.files WHERE paper_id = %s AND path = %s",
                    (paper_id, norm_main),
                ).fetchone()
                if (
                    not exists
                    or exists["kind"] != "text"
                    or not norm_main.lower().endswith((".tex", ".ltx"))
                ):
                    raise ServiceError(
                        422, "invalid_main_file", "主编译入口必须指向论文内存在的 .tex 文件。"
                    )
                next_main = norm_main
                next_tree_version += 1

            db.execute(
                (
                    "UPDATE paper_collab.papers "
                    "SET title = %s, description = %s, main_file = %s, tree_version = %s, "
                    "updated_at = clock_timestamp() "
                    "WHERE id = %s"
                ),
                (next_title, next_desc, next_main, next_tree_version, paper_id),
            )
            refreshed = self.require_access(db, paper_id, user)
            return self._build_paper_summary(db, refreshed, user["id"])

    def delete_paper(self, paper_id: UUID, user: dict[str, Any]) -> list[str]:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user, owner_only=True, lock_paper=True)
            member_ids = [
                r["user_id"]
                for r in db.execute(
                    "SELECT user_id FROM paper_collab.members WHERE paper_id = %s", (paper_id,)
                ).fetchall()
            ]
            db.execute(
                "UPDATE paper_collab.papers SET archived = true, updated_at = clock_timestamp() "
                "WHERE id = %s",
                (paper_id,),
            )
            self._audit(db, paper_id, user["id"], "paper_deleted", {})
            return member_ids

    def update_user_state(self, paper_id: UUID, user: dict[str, Any], last_file_path: str) -> None:
        norm = normalize_paper_path(last_file_path)
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
            exists = db.execute(
                "SELECT 1 FROM paper_collab.files WHERE paper_id = %s AND path = %s",
                (paper_id, norm),
            ).fetchone()
            if not exists:
                return
            db.execute(
                (
                    "INSERT INTO paper_collab.user_state(paper_id, user_id, last_file_path, "
                    "updated_at) "
                    "VALUES (%s, %s, %s, clock_timestamp()) "
                    "ON CONFLICT (paper_id, user_id) DO UPDATE "
                    "SET last_file_path = EXCLUDED.last_file_path, updated_at = clock_timestamp()"
                ),
                (paper_id, user["id"], norm),
            )

    # ------------------------------------------------------------------
    # Files (optimistic tree_version locking for structural mutations)
    # ------------------------------------------------------------------

    def get_file_content(
        self, paper_id: UUID, file_id: UUID, user: dict[str, Any]
    ) -> PaperFileContent:
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user)
            row = db.execute(
                "SELECT * FROM paper_collab.files WHERE id = %s AND paper_id = %s",
                (file_id, paper_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "paper_file_not_found", "论文文件不存在。")
            return PaperFileContent(
                id=row["id"],
                paper_id=row["paper_id"],
                path=row["path"],
                kind=row["kind"],
                mime_type=row["mime_type"],
                size_bytes=row["size_bytes"],
                sha256=row["sha256"],
                text_content=row["text_content"] if row["kind"] == "text" else None,
                yjs_seq=int(row["yjs_seq"] or 0),
                tree_version=paper["tree_version"],
                updated_at=row["updated_at"],
                updated_by=row["updated_by"],
            )

    def get_file_raw(
        self, paper_id: UUID, file_id: UUID, user: dict[str, Any]
    ) -> tuple[str, str, bytes]:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
            row = db.execute(
                "SELECT path, kind, mime_type, text_content, storage_key FROM paper_collab.files "
                "WHERE id = %s AND paper_id = %s",
                (file_id, paper_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "paper_file_not_found", "论文文件不存在。")
            if row["kind"] == "text":
                return row["path"], row["mime_type"], (row["text_content"] or "").encode("utf-8")
            assert row["storage_key"]
            return row["path"], row["mime_type"], self.read_blob(row["storage_key"])

    def _assert_tree_version(
        self, db, paper_row: dict[str, Any], expected_tree_version: int
    ) -> None:
        if paper_row["tree_version"] != expected_tree_version:
            files = self._list_file_entries(db, paper_row["id"], paper_row["main_file"])
            raise _conflict_error(
                "tree_version_conflict",
                "目录已由其他协作者更新，当前操作已暂存。请对比最新目录后决定是否重试。",
                {
                    "kind": "tree_version_conflict",
                    "expected_tree_version": expected_tree_version,
                    "current_tree_version": paper_row["tree_version"],
                    "files": [f.model_dump(mode="json") for f in files],
                },
            )

    def create_text_file(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        path: str,
        content: str,
        expected_tree_version: int,
    ) -> tuple[PaperSummary, list[PaperFileEntry], PaperFileEntry]:
        prepared = classify_and_validate_file(path, content.encode("utf-8"))
        if prepared.kind != "text":
            raise ServiceError(
                422, "text_file_required", "在线新建仅支持文本源码文件，插图请使用上传文件。"
            )
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user, write=True, lock_paper=True)
            self._assert_tree_version(db, paper, expected_tree_version)
            count = db.execute(
                "SELECT count(*) AS n FROM paper_collab.files WHERE paper_id = %s", (paper_id,)
            ).fetchone()["n"]
            if count >= MAX_PAPER_FILE_COUNT:
                raise ServiceError(
                    422, "paper_file_limit", f"单篇论文最多包含 {MAX_PAPER_FILE_COUNT} 个文件。"
                )
            clash = db.execute(
                "SELECT path FROM paper_collab.files WHERE paper_id = %s AND lower(path) = "
                "lower(%s)",
                (paper_id, prepared.path),
            ).fetchone()
            if clash:
                raise ServiceError(409, "paper_file_exists", f"文件「{clash['path']}」已存在。")
            file_id = uuid4()
            db.execute(
                (
                    "INSERT INTO paper_collab.files("
                    "id, paper_id, path, kind, mime_type, size_bytes, sha256, text_content, "
                    "updated_by"
                    ") VALUES (%s, %s, %s, 'text', %s, %s, %s, %s, %s)"
                ),
                (
                    file_id,
                    paper_id,
                    prepared.path,
                    prepared.mime_type,
                    prepared.size_bytes,
                    prepared.sha256,
                    prepared.text_content,
                    user["id"],
                ),
            )
            db.execute(
                "UPDATE paper_collab.papers SET tree_version = tree_version + 1, updated_at = "
                "clock_timestamp() WHERE id = %s",
                (paper_id,),
            )
            refreshed = self.require_access(db, paper_id, user)
            summary = self._build_paper_summary(db, refreshed, user["id"])
            files = self._list_file_entries(db, paper_id, refreshed["main_file"])
            created = next(item for item in files if item.id == file_id)
            return summary, files, created

    def upload_file(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        path: str,
        raw: bytes,
        expected_tree_version: int,
    ) -> tuple[PaperSummary, list[PaperFileEntry], PaperFileEntry]:
        prepared = classify_and_validate_file(path, raw)
        storage_key = (
            self._write_blob(prepared.sha256, prepared.binary_content)
            if prepared.kind == "binary" and prepared.binary_content is not None
            else None
        )
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user, write=True, lock_paper=True)
            self._assert_tree_version(db, paper, expected_tree_version)
            existing = db.execute(
                "SELECT id, path, kind FROM paper_collab.files WHERE paper_id = %s AND "
                "lower(path) = lower(%s)",
                (paper_id, prepared.path),
            ).fetchone()
            if existing:
                file_id = existing["id"]
                keep_yjs = existing["kind"] == "text" and prepared.kind == "text"
                db.execute(
                    (
                        "UPDATE paper_collab.files "
                        "SET path = %s, kind = %s, mime_type = %s, size_bytes = %s, sha256 = %s, "
                        "text_content = %s, storage_key = %s, "
                        "yjs_state = CASE WHEN %s THEN yjs_state ELSE NULL END, "
                        "yjs_seq = yjs_seq + 1, "
                        "updated_by = %s, updated_at = clock_timestamp() WHERE id = %s"
                    ),
                    (
                        prepared.path,
                        prepared.kind,
                        prepared.mime_type,
                        prepared.size_bytes,
                        prepared.sha256,
                        prepared.text_content,
                        storage_key,
                        keep_yjs,
                        user["id"],
                        file_id,
                    ),
                )
                if not keep_yjs:
                    db.execute(
                        "DELETE FROM paper_collab.yjs_updates WHERE file_id = %s", (file_id,)
                    )
            else:
                count = db.execute(
                    "SELECT count(*) AS n FROM paper_collab.files WHERE paper_id = %s", (paper_id,)
                ).fetchone()["n"]
                if count >= MAX_PAPER_FILE_COUNT:
                    raise ServiceError(
                        422, "paper_file_limit", f"单篇论文最多包含 {MAX_PAPER_FILE_COUNT} 个文件。"
                    )
                file_id = uuid4()
                db.execute(
                    (
                        "INSERT INTO paper_collab.files("
                        "id, paper_id, path, kind, mime_type, size_bytes, sha256, text_content, "
                        "storage_key, updated_by"
                        ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                    ),
                    (
                        file_id,
                        paper_id,
                        prepared.path,
                        prepared.kind,
                        prepared.mime_type,
                        prepared.size_bytes,
                        prepared.sha256,
                        prepared.text_content,
                        storage_key,
                        user["id"],
                    ),
                )
            db.execute(
                "UPDATE paper_collab.papers SET tree_version = tree_version + 1, updated_at = "
                "clock_timestamp() WHERE id = %s",
                (paper_id,),
            )
            refreshed = self.require_access(db, paper_id, user)
            summary = self._build_paper_summary(db, refreshed, user["id"])
            files = self._list_file_entries(db, paper_id, refreshed["main_file"])
            affected = next(item for item in files if item.id == file_id)
            return summary, files, affected

    def save_text_file(
        self,
        paper_id: UUID,
        file_id: UUID,
        user: dict[str, Any],
        *,
        content: str,
        yjs_state: bytes | None = None,
    ) -> PaperFileContent:
        norm_text = content.replace("\r\n", "\n").replace("\r", "\n")
        encoded = norm_text.encode("utf-8")
        if len(encoded) > 2 * 1024 * 1024:
            raise ServiceError(413, "paper_file_too_large", "文本文件超过 2 MiB 上限。")
        if "\x00" in norm_text:
            raise ServiceError(422, "invalid_text_file", "文本包含非法空字符。")
        digest = sha256_bytes(encoded)
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user, write=True, lock_paper=True)
            row = db.execute(
                "SELECT id, kind FROM paper_collab.files WHERE id = %s AND paper_id = %s FOR "
                "UPDATE",
                (file_id, paper_id),
            ).fetchone()
            if not row or row["kind"] != "text":
                raise ServiceError(404, "paper_file_not_found", "可编辑文本文件不存在。")
            db.execute(
                (
                    "UPDATE paper_collab.files "
                    "SET text_content = %s, size_bytes = %s, sha256 = %s, "
                    "yjs_state = COALESCE(%s, yjs_state), yjs_seq = yjs_seq + 1, "
                    "updated_by = %s, updated_at = clock_timestamp() WHERE id = %s"
                ),
                (norm_text, len(encoded), digest, yjs_state, user["id"], file_id),
            )
            db.execute(
                "UPDATE paper_collab.papers SET updated_at = clock_timestamp() WHERE id = %s",
                (paper_id,),
            )
            updated = db.execute(
                "SELECT * FROM paper_collab.files WHERE id = %s", (file_id,)
            ).fetchone()
            return PaperFileContent(
                id=updated["id"],
                paper_id=updated["paper_id"],
                path=updated["path"],
                kind=updated["kind"],
                mime_type=updated["mime_type"],
                size_bytes=updated["size_bytes"],
                sha256=updated["sha256"],
                text_content=updated["text_content"],
                yjs_seq=int(updated["yjs_seq"] or 0),
                tree_version=paper["tree_version"],
                updated_at=updated["updated_at"],
                updated_by=updated["updated_by"],
            )

    def rename_file(
        self,
        paper_id: UUID,
        file_id: UUID,
        user: dict[str, Any],
        *,
        new_path: str,
        expected_tree_version: int,
    ) -> tuple[PaperSummary, list[PaperFileEntry], PaperFileEntry, str]:
        norm_new = normalize_paper_path(new_path)
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user, write=True, lock_paper=True)
            self._assert_tree_version(db, paper, expected_tree_version)
            target = db.execute(
                "SELECT * FROM paper_collab.files WHERE id = %s AND paper_id = %s",
                (file_id, paper_id),
            ).fetchone()
            if not target:
                raise ServiceError(
                    404, "paper_file_not_found", "目标文件不存在或已被其他协作者删除。"
                )
            old_path = target["path"]
            # Validate extension compatibility
            if target["kind"] == "text":
                classify_and_validate_file(norm_new, (target["text_content"] or "").encode("utf-8"))
            else:
                ext_old = Path(old_path).suffix.lower()
                ext_new = Path(norm_new).suffix.lower()
                if ext_old != ext_new:
                    raise ServiceError(
                        422, "invalid_paper_path", "二进制插图移动或重命名时须保持原扩展名。"
                    )
            clash = db.execute(
                "SELECT path FROM paper_collab.files WHERE paper_id = %s AND lower(path) = "
                "lower(%s) AND id <> %s",
                (paper_id, norm_new, file_id),
            ).fetchone()
            if clash:
                raise ServiceError(409, "paper_file_exists", f"目标路径「{clash['path']}」已存在。")

            db.execute(
                "UPDATE paper_collab.files SET path = %s, updated_by = %s, updated_at = "
                "clock_timestamp() WHERE id = %s",
                (norm_new, user["id"], file_id),
            )
            next_main = norm_new if paper["main_file"] == old_path else paper["main_file"]
            db.execute(
                "UPDATE paper_collab.papers SET main_file = %s, tree_version = tree_version + 1, "
                "updated_at = clock_timestamp() WHERE id = %s",
                (next_main, paper_id),
            )
            db.execute(
                "UPDATE paper_collab.comments SET file_path = %s WHERE paper_id = %s AND file_id "
                "= %s",
                (norm_new, paper_id, file_id),
            )
            db.execute(
                "UPDATE paper_collab.user_state SET last_file_path = %s WHERE paper_id = %s AND "
                "last_file_path = %s",
                (norm_new, paper_id, old_path),
            )
            refreshed = self.require_access(db, paper_id, user)
            summary = self._build_paper_summary(db, refreshed, user["id"])
            files = self._list_file_entries(db, paper_id, refreshed["main_file"])
            affected = next(item for item in files if item.id == file_id)
            return summary, files, affected, old_path

    def delete_file(
        self,
        paper_id: UUID,
        file_id: UUID,
        user: dict[str, Any],
        *,
        expected_tree_version: int,
    ) -> tuple[PaperSummary, list[PaperFileEntry], str]:
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user, write=True, lock_paper=True)
            self._assert_tree_version(db, paper, expected_tree_version)
            target = db.execute(
                "SELECT id, path FROM paper_collab.files WHERE id = %s AND paper_id = %s",
                (file_id, paper_id),
            ).fetchone()
            if not target:
                raise ServiceError(404, "paper_file_not_found", "文件不存在或已被删除。")
            if target["path"] == paper["main_file"]:
                raise ServiceError(
                    409,
                    "cannot_delete_main_file",
                    "无法删除当前编译入口主文件，请先切换其他 .tex 文件为主编译入口。",
                )
            db.execute("DELETE FROM paper_collab.files WHERE id = %s", (file_id,))
            db.execute(
                "UPDATE paper_collab.papers SET tree_version = tree_version + 1, updated_at = "
                "clock_timestamp() WHERE id = %s",
                (paper_id,),
            )
            refreshed = self.require_access(db, paper_id, user)
            summary = self._build_paper_summary(db, refreshed, user["id"])
            files = self._list_file_entries(db, paper_id, refreshed["main_file"])
            return summary, files, target["path"]

    # ------------------------------------------------------------------
    # Yjs Persistence Helpers (called by PaperCollabHub)
    # ------------------------------------------------------------------

    def load_file_yjs_state(self, paper_id: UUID, file_id: UUID) -> dict[str, Any] | None:
        with self.auth.connect() as db:
            row = db.execute(
                "SELECT id, path, kind, text_content, yjs_state, yjs_seq FROM paper_collab.files "
                "WHERE id = %s AND paper_id = %s",
                (file_id, paper_id),
            ).fetchone()
            if not row or row["kind"] != "text":
                return None
            updates = db.execute(
                "SELECT seq, update_blob FROM paper_collab.yjs_updates WHERE file_id = %s ORDER "
                "BY seq ASC",
                (file_id,),
            ).fetchall()
            return {
                "id": row["id"],
                "path": row["path"],
                "text_content": row["text_content"] or "",
                "yjs_state": bytes(row["yjs_state"]) if row["yjs_state"] is not None else None,
                "yjs_seq": int(row["yjs_seq"] or 0),
                "updates": [(int(u["seq"]), bytes(u["update_blob"])) for u in updates],
            }

    def persist_yjs_update(
        self,
        paper_id: UUID,
        file_id: UUID,
        actor_id: str | None,
        *,
        update_blob: bytes,
        full_state: bytes,
        text_content: str,
        compact: bool = False,
        expected_seq: int | None = None,
        write_user: dict[str, Any] | None = None,
    ) -> tuple[int, str]:
        norm_text = text_content.replace("\r\n", "\n").replace("\r", "\n")
        encoded = norm_text.encode("utf-8")
        if write_user is not None:
            if len(encoded) > 2 * 1024 * 1024:
                raise ServiceError(413, "paper_file_too_large", "文本文件超过 2 MiB 上限。")
            if "\x00" in norm_text:
                raise ServiceError(422, "invalid_text_file", "文本包含非法空字符。")
        digest = sha256_bytes(encoded)
        with self.auth.connect() as db:
            db.execute("SELECT id FROM paper_collab.papers WHERE id = %s FOR UPDATE", (paper_id,))
            if write_user is not None:
                # Read the role after acquiring the paper lock shared with role mutations.
                self.require_access(db, paper_id, write_user, write=True)
            row = db.execute(
                "SELECT yjs_seq FROM paper_collab.files WHERE id = %s AND paper_id = %s FOR UPDATE",
                (file_id, paper_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "paper_file_not_found", "文件已不存在。")
            current_seq = int(row["yjs_seq"] or 0)
            if expected_seq is not None and expected_seq != current_seq:
                raise ServiceError(
                    409, "paper_text_conflict", "论文文件已更新，请核对最新内容后重试。"
                )
            next_seq = current_seq + 1
            db.execute(
                (
                    "UPDATE paper_collab.files "
                    "SET text_content = %s, size_bytes = %s, sha256 = %s, "
                    "yjs_state = %s, yjs_seq = %s, updated_by = %s, updated_at = clock_timestamp() "
                    "WHERE id = %s"
                ),
                (norm_text, len(encoded), digest, full_state, next_seq, actor_id, file_id),
            )
            if compact:
                db.execute("DELETE FROM paper_collab.yjs_updates WHERE file_id = %s", (file_id,))
            else:
                db.execute(
                    (
                        "INSERT INTO paper_collab.yjs_updates(paper_id, file_id, seq, actor_id, "
                        "update_blob) "
                        "VALUES (%s, %s, %s, %s, %s)"
                    ),
                    (paper_id, file_id, next_seq, actor_id, update_blob),
                )
            db.execute(
                "UPDATE paper_collab.papers SET updated_at = clock_timestamp() WHERE id = %s",
                (paper_id,),
            )
            return next_seq, digest

    # ------------------------------------------------------------------
    # Private Invitations & Roles
    # ------------------------------------------------------------------

    def _resolve_target_account(self, db, account_input: str) -> dict[str, Any]:
        cleaned = account_input.strip()
        if not cleaned:
            raise ServiceError(
                422, "invalid_account", "请输入受邀成员的 Firmament 账号邮箱或用户名。"
            )
        row = db.execute(
            (
                "SELECT id, email_display, username, active, disabled, approval_status "
                "FROM public.auth_users "
                "WHERE lower(email_key) = lower(%s) OR lower(email_display) = lower(%s) "
                "OR (username <> '' AND lower(username) = lower(%s)) "
                "LIMIT 2"
            ),
            (cleaned, cleaned, cleaned),
        ).fetchall()
        if len(row) == 0:
            raise ServiceError(
                404,
                "invitee_not_found",
                "未找到匹配的已启用 Firmament 账号，请核对对方注册邮箱或用户名。",
            )
        if len(row) > 1:
            raise ServiceError(
                409,
                "invitee_ambiguous",
                "存在多个相同用户名，请改用对方完整的 Firmament 登录邮箱发送邀请。",
            )
        target = row[0]
        if not target["active"] or target["disabled"] or target["approval_status"] != "approved":
            raise ServiceError(
                404,
                "invitee_not_found",
                "未找到匹配的已启用 Firmament 账号，请核对对方注册邮箱或用户名。",
            )
        return target

    def create_invitation(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        account: str,
        role: str,
        can_download: bool,
        message: str,
    ) -> PaperInvitationSummary:
        effective_dl = bool(can_download) if role == "editor" else False
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user, owner_only=True, lock_paper=True)
            target = self._resolve_target_account(db, account)
            if target["id"] == user["id"]:
                raise ServiceError(422, "cannot_invite_self", "您已是论文所有者，无需邀请自己。")
            existing_member = db.execute(
                "SELECT role FROM paper_collab.members WHERE paper_id = %s AND user_id = %s",
                (paper_id, target["id"]),
            ).fetchone()
            if existing_member:
                raise ServiceError(
                    409, "already_paper_member", "该账号已在论文协作成员列表中，可直接调整其角色。"
                )
            existing_inv = db.execute(
                "SELECT id FROM paper_collab.invitations WHERE paper_id = %s AND invitee_id = %s "
                "AND status = 'pending'",
                (paper_id, target["id"]),
            ).fetchone()
            if existing_inv:
                raise ServiceError(
                    409,
                    "invitation_already_pending",
                    "已向该账号发送待接受邀请，请等待对方确认或先撤销旧邀请。",
                )
            inv_id = uuid4()
            db.execute(
                (
                    "INSERT INTO paper_collab.invitations("
                    "id, paper_id, inviter_id, invitee_id, role, can_download, message"
                    ") VALUES (%s, %s, %s, %s, %s, %s, %s)"
                ),
                (
                    inv_id,
                    paper_id,
                    user["id"],
                    target["id"],
                    role,
                    effective_dl,
                    message.strip()[:500],
                ),
            )
            self._audit(
                db,
                paper_id,
                user["id"],
                "invitation_created",
                {"invitee_id": target["id"], "role": role, "can_download": effective_dl},
            )
            row = db.execute(
                (
                    "SELECT i.*, p.title AS paper_title, "
                    "u1.username AS inviter_username, u1.email_display AS inviter_email, "
                    "u2.username AS invitee_username, u2.email_display AS invitee_email "
                    "FROM paper_collab.invitations i "
                    "JOIN paper_collab.papers p ON p.id = i.paper_id "
                    "JOIN public.auth_users u1 ON u1.id = i.inviter_id "
                    "JOIN public.auth_users u2 ON u2.id = i.invitee_id "
                    "WHERE i.id = %s"
                ),
                (inv_id,),
            ).fetchone()
            return self._build_invitation(row)

    def respond_invitation(
        self,
        invitation_id: UUID,
        user: dict[str, Any],
        *,
        accept: bool,
    ) -> PaperInvitationSummary:
        with self.auth.connect() as db:
            self._ensure_installed(db)
            inv = db.execute(
                (
                    "SELECT i.*, p.archived AS paper_archived "
                    "FROM paper_collab.invitations i "
                    "JOIN paper_collab.papers p ON p.id = i.paper_id "
                    "WHERE i.id = %s FOR UPDATE OF i"
                ),
                (invitation_id,),
            ).fetchone()
            if not inv or inv["invitee_id"] != user["id"] or inv["paper_archived"]:
                raise ServiceError(404, "invitation_not_found", "邀请不存在或无权操作。")
            if inv["status"] != "pending":
                raise ServiceError(409, "invitation_already_handled", "该邀请已被处理或已撤销。")
            new_status = "accepted" if accept else "declined"
            db.execute(
                "UPDATE paper_collab.invitations SET status = %s, responded_at = "
                "clock_timestamp() WHERE id = %s",
                (new_status, invitation_id),
            )
            if accept:
                db.execute(
                    (
                        "INSERT INTO paper_collab.members(paper_id, user_id, role, can_download, "
                        "invited_by) "
                        "VALUES (%s, %s, %s, %s, %s) "
                        "ON CONFLICT (paper_id, user_id) DO UPDATE "
                        "SET role = EXCLUDED.role, can_download = EXCLUDED.can_download, "
                        "updated_at = clock_timestamp()"
                    ),
                    (
                        inv["paper_id"],
                        user["id"],
                        inv["role"],
                        bool(inv["can_download"]) if inv["role"] == "editor" else False,
                        inv["inviter_id"],
                    ),
                )
            self._audit(
                db,
                inv["paper_id"],
                user["id"],
                f"invitation_{new_status}",
                {"invitation_id": str(invitation_id)},
            )
            row = db.execute(
                (
                    "SELECT i.*, p.title AS paper_title, "
                    "u1.username AS inviter_username, u1.email_display AS inviter_email, "
                    "u2.username AS invitee_username, u2.email_display AS invitee_email "
                    "FROM paper_collab.invitations i "
                    "JOIN paper_collab.papers p ON p.id = i.paper_id "
                    "JOIN public.auth_users u1 ON u1.id = i.inviter_id "
                    "JOIN public.auth_users u2 ON u2.id = i.invitee_id "
                    "WHERE i.id = %s"
                ),
                (invitation_id,),
            ).fetchone()
            return self._build_invitation(row)

    def revoke_invitation(self, paper_id: UUID, invitation_id: UUID, user: dict[str, Any]) -> None:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user, owner_only=True)
            row = db.execute(
                "SELECT id, status FROM paper_collab.invitations WHERE id = %s AND paper_id = %s "
                "FOR UPDATE",
                (invitation_id, paper_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "invitation_not_found", "邀请记录不存在。")
            if row["status"] == "pending":
                db.execute(
                    "UPDATE paper_collab.invitations SET status = 'revoked', responded_at = "
                    "clock_timestamp() WHERE id = %s",
                    (invitation_id,),
                )
                self._audit(
                    db,
                    paper_id,
                    user["id"],
                    "invitation_revoked",
                    {"invitation_id": str(invitation_id)},
                )

    def update_member(
        self,
        paper_id: UUID,
        target_user_id: str,
        user: dict[str, Any],
        *,
        role: str | None = None,
        can_download: bool | None = None,
    ) -> PaperMemberSummary:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user, owner_only=True, lock_paper=True)
            member = db.execute(
                "SELECT * FROM paper_collab.members WHERE paper_id = %s AND user_id = %s FOR "
                "UPDATE",
                (paper_id, target_user_id),
            ).fetchone()
            if not member:
                raise ServiceError(404, "member_not_found", "该成员不在论文协作名单中。")
            if member["role"] == "owner":
                raise ServiceError(409, "cannot_modify_owner", "不能修改论文所有者的角色。")
            next_role = role or member["role"]
            next_dl = (
                (can_download if can_download is not None else bool(member["can_download"]))
                if next_role == "editor"
                else False
            )
            db.execute(
                (
                    "UPDATE paper_collab.members "
                    "SET role = %s, can_download = %s, updated_at = clock_timestamp() "
                    "WHERE paper_id = %s AND user_id = %s"
                ),
                (next_role, next_dl, paper_id, target_user_id),
            )
            self._audit(
                db,
                paper_id,
                user["id"],
                "member_updated",
                {"target_user_id": target_user_id, "role": next_role, "can_download": next_dl},
            )
            members = self._list_members(db, paper_id)
            return next(m for m in members if m.user_id == target_user_id)

    def revoke_member(self, paper_id: UUID, target_user_id: str, user: dict[str, Any]) -> None:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user, owner_only=True, lock_paper=True)
            member = db.execute(
                "SELECT role FROM paper_collab.members WHERE paper_id = %s AND user_id = %s FOR "
                "UPDATE",
                (paper_id, target_user_id),
            ).fetchone()
            if not member:
                raise ServiceError(404, "member_not_found", "该成员不在论文协作名单中。")
            if member["role"] == "owner":
                raise ServiceError(409, "cannot_revoke_owner", "不能撤销论文所有者权限。")
            db.execute(
                "DELETE FROM paper_collab.members WHERE paper_id = %s AND user_id = %s",
                (paper_id, target_user_id),
            )
            db.execute(
                "DELETE FROM paper_collab.user_state WHERE paper_id = %s AND user_id = %s",
                (paper_id, target_user_id),
            )
            db.execute(
                (
                    "UPDATE paper_collab.invitations SET status = 'revoked', responded_at = "
                    "clock_timestamp() "
                    "WHERE paper_id = %s AND invitee_id = %s AND status = 'pending'"
                ),
                (paper_id, target_user_id),
            )
            self._audit(
                db,
                paper_id,
                user["id"],
                "member_revoked",
                {"target_user_id": target_user_id},
            )

    # ------------------------------------------------------------------
    # Versions, Diff & Non-Destructive Restore
    # ------------------------------------------------------------------

    def list_versions(self, paper_id: UUID, user: dict[str, Any]) -> list[PaperVersionSummary]:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
            rows = db.execute(
                (
                    "SELECT v.*, u.username AS actor_username, u.email_display AS actor_email, "
                    "(SELECT count(*) FROM paper_collab.version_files vf WHERE vf.version_id = "
                    "v.id) AS file_count "
                    "FROM paper_collab.versions v "
                    "JOIN public.auth_users u ON u.id = v.created_by "
                    "WHERE v.paper_id = %s ORDER BY v.version_number DESC LIMIT 100"
                ),
                (paper_id,),
            ).fetchall()
            return [self._build_version_summary(r) for r in rows]

    def create_manual_version(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        label: str = "",
        reason: str = "manual",
        reuse_if_unchanged: bool = False,
    ) -> PaperVersionSummary:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user, write=True, lock_paper=True)
            ver = self._create_version_tx(
                db, paper_id, user["id"], reason, label=label, reuse_if_unchanged=reuse_if_unchanged
            )
            self._audit(
                db,
                paper_id,
                user["id"],
                f"version_{reason}",
                {"version_id": str(ver.id), "version_number": ver.version_number},
            )
            return ver

    def diff_versions(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        from_version_id: UUID,
        to_version_id: UUID | None = None,
    ) -> PaperVersionDiffResponse:
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user)
            v_from = db.execute(
                (
                    "SELECT v.*, u.username AS actor_username, u.email_display AS actor_email, "
                    "(SELECT count(*) FROM paper_collab.version_files vf WHERE vf.version_id = "
                    "v.id) AS file_count "
                    "FROM paper_collab.versions v "
                    "JOIN public.auth_users u ON u.id = v.created_by "
                    "WHERE v.id = %s AND v.paper_id = %s"
                ),
                (from_version_id, paper_id),
            ).fetchone()
            if not v_from:
                raise ServiceError(404, "version_not_found", "起始历史版本不存在。")

            from_files = {
                r["path"]: r
                for r in db.execute(
                    "SELECT * FROM paper_collab.version_files WHERE version_id = %s",
                    (from_version_id,),
                ).fetchall()
            }

            if to_version_id is not None:
                v_to = db.execute(
                    (
                        "SELECT v.*, u.username AS actor_username, u.email_display AS actor_email, "
                        "(SELECT count(*) FROM paper_collab.version_files vf WHERE vf.version_id "
                        "= v.id) AS file_count "
                        "FROM paper_collab.versions v "
                        "JOIN public.auth_users u ON u.id = v.created_by "
                        "WHERE v.id = %s AND v.paper_id = %s"
                    ),
                    (to_version_id, paper_id),
                ).fetchone()
                if not v_to:
                    raise ServiceError(404, "version_not_found", "目标历史版本不存在。")
                to_files = {
                    r["path"]: r
                    for r in db.execute(
                        "SELECT * FROM paper_collab.version_files WHERE version_id = %s",
                        (to_version_id,),
                    ).fetchall()
                }
                to_summary = self._build_version_summary(v_to)
            else:
                # Compare against live working tree
                live_rows = db.execute(
                    "SELECT * FROM paper_collab.files WHERE paper_id = %s", (paper_id,)
                ).fetchall()
                to_files = {r["path"]: r for r in live_rows}
                to_summary = PaperVersionSummary(
                    id=paper["current_version_id"] or v_from["id"],
                    paper_id=paper_id,
                    version_number=int(v_from["version_number"]),
                    label="当前工作区",
                    reason="manual",
                    tree_version=paper["tree_version"],
                    tree_sha256=compute_tree_sha256([(r["path"], r["sha256"]) for r in live_rows]),
                    main_file=paper["main_file"],
                    created_by=user["id"],
                    created_by_name=_display_name(user.get("username"), user.get("email_display")),
                    file_count=len(live_rows),
                    created_at=paper["updated_at"],
                )

            diffs: list[PaperVersionFileDiff] = []
            for path in sorted(set(from_files) | set(to_files)):
                old = from_files.get(path)
                new = to_files.get(path)
                if old and not new:
                    old_text = old["text_content"] if old["kind"] == "text" else None
                    udiff = ""
                    if old_text is not None:
                        udiff = "".join(
                            difflib.unified_diff(
                                old_text.splitlines(keepends=True),
                                [],
                                fromfile=f"a/{path}",
                                tofile=f"b/{path}",
                            )
                        )
                    diffs.append(
                        PaperVersionFileDiff(
                            path=path,
                            status="removed",
                            kind=old["kind"],
                            old_size_bytes=old["size_bytes"],
                            new_size_bytes=None,
                            unified_diff=udiff[:120_000],
                            old_text=old_text,
                            new_text="",
                        )
                    )
                elif new and not old:
                    new_text = new["text_content"] if new["kind"] == "text" else None
                    udiff = ""
                    if new_text is not None:
                        udiff = "".join(
                            difflib.unified_diff(
                                [],
                                new_text.splitlines(keepends=True),
                                fromfile=f"a/{path}",
                                tofile=f"b/{path}",
                            )
                        )
                    diffs.append(
                        PaperVersionFileDiff(
                            path=path,
                            status="added",
                            kind=new["kind"],
                            old_size_bytes=None,
                            new_size_bytes=new["size_bytes"],
                            unified_diff=udiff[:120_000],
                            old_text="",
                            new_text=new_text,
                        )
                    )
                else:
                    assert old is not None and new is not None
                    changed = old["sha256"] != new["sha256"] or old["kind"] != new["kind"]
                    old_text = old["text_content"] if old["kind"] == "text" else None
                    new_text = new["text_content"] if new["kind"] == "text" else None
                    udiff = ""
                    if changed and old_text is not None and new_text is not None:
                        udiff = "".join(
                            difflib.unified_diff(
                                old_text.splitlines(keepends=True),
                                new_text.splitlines(keepends=True),
                                fromfile=f"a/{path}",
                                tofile=f"b/{path}",
                            )
                        )
                    diffs.append(
                        PaperVersionFileDiff(
                            path=path,
                            status="modified" if changed else "unchanged",
                            kind=new["kind"],
                            old_size_bytes=old["size_bytes"],
                            new_size_bytes=new["size_bytes"],
                            unified_diff=udiff[:120_000],
                            old_text=old_text if changed else None,
                            new_text=new_text if changed else None,
                        )
                    )

            return PaperVersionDiffResponse(
                from_version=self._build_version_summary(v_from),
                to_version=to_summary,
                files=diffs,
            )

    def restore_version(
        self,
        paper_id: UUID,
        target_version_id: UUID,
        user: dict[str, Any],
        *,
        label: str = "",
        expected_tree_version: int | None = None,
    ) -> tuple[PaperVersionSummary, PaperSummary, list[PaperFileEntry], list[tuple[UUID, str]]]:
        """Restore a historical snapshot by generating a brand-new version (non-destructive)."""
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user, write=True, lock_paper=True)
            if expected_tree_version is not None:
                self._assert_tree_version(db, paper, expected_tree_version)
            target = db.execute(
                "SELECT * FROM paper_collab.versions WHERE id = %s AND paper_id = %s",
                (target_version_id, paper_id),
            ).fetchone()
            if not target:
                raise ServiceError(404, "version_not_found", "要恢复的历史版本不存在。")
            snap_files = db.execute(
                "SELECT * FROM paper_collab.version_files WHERE version_id = %s ORDER BY path ASC",
                (target_version_id,),
            ).fetchall()
            if not snap_files:
                raise ServiceError(409, "version_empty", "该版本不含可恢复文件。")

            existing_by_path = {
                r["path"]: r
                for r in db.execute(
                    "SELECT id, path, kind FROM paper_collab.files WHERE paper_id = %s", (paper_id,)
                ).fetchall()
            }
            snap_paths = {sf["path"] for sf in snap_files}

            # Remove files absent from snapshot
            for old_path, old_row in existing_by_path.items():
                if old_path not in snap_paths:
                    db.execute("DELETE FROM paper_collab.files WHERE id = %s", (old_row["id"],))

            restored_texts: list[tuple[UUID, str]] = []
            for sf in snap_files:
                existing = existing_by_path.get(sf["path"])
                if existing:
                    file_id = existing["id"]
                    keep_yjs = existing["kind"] == "text" and sf["kind"] == "text"
                    db.execute(
                        (
                            "UPDATE paper_collab.files "
                            "SET kind = %s, mime_type = %s, size_bytes = %s, sha256 = %s, "
                            "text_content = %s, storage_key = %s, "
                            "yjs_state = CASE WHEN %s THEN yjs_state ELSE NULL END, "
                            "yjs_seq = yjs_seq + 1, "
                            "updated_by = %s, updated_at = clock_timestamp() WHERE id = %s"
                        ),
                        (
                            sf["kind"],
                            sf["mime_type"],
                            sf["size_bytes"],
                            sf["sha256"],
                            sf["text_content"],
                            sf["storage_key"],
                            keep_yjs,
                            user["id"],
                            file_id,
                        ),
                    )
                    if not keep_yjs:
                        db.execute(
                            "DELETE FROM paper_collab.yjs_updates WHERE file_id = %s", (file_id,)
                        )
                else:
                    file_id = uuid4()
                    db.execute(
                        (
                            "INSERT INTO paper_collab.files("
                            "id, paper_id, path, kind, mime_type, size_bytes, sha256, "
                            "text_content, storage_key, updated_by"
                            ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                        ),
                        (
                            file_id,
                            paper_id,
                            sf["path"],
                            sf["kind"],
                            sf["mime_type"],
                            sf["size_bytes"],
                            sf["sha256"],
                            sf["text_content"],
                            sf["storage_key"],
                            user["id"],
                        ),
                    )
                if sf["kind"] == "text":
                    restored_texts.append((file_id, sf["text_content"] or ""))

            db.execute(
                (
                    "UPDATE paper_collab.papers "
                    "SET main_file = %s, tree_version = tree_version + 1, updated_at = "
                    "clock_timestamp() "
                    "WHERE id = %s"
                ),
                (target["main_file"], paper_id),
            )
            restore_label = label.strip() or f"恢复自 v{target['version_number']}"
            new_ver = self._create_version_tx(
                db, paper_id, user["id"], "restore", label=restore_label
            )
            self._audit(
                db,
                paper_id,
                user["id"],
                "version_restored",
                {
                    "from_version_number": target["version_number"],
                    "new_version_number": new_ver.version_number,
                },
            )
            refreshed = self.require_access(db, paper_id, user)
            summary = self._build_paper_summary(db, refreshed, user["id"])
            files = self._list_file_entries(db, paper_id, refreshed["main_file"])
            return new_ver, summary, files, restored_texts

    # ------------------------------------------------------------------
    # Review Comments, Replies, Suggestions & History Anchor Lookup
    # ------------------------------------------------------------------

    def _hydrate_comments(
        self,
        db,
        paper_id: UUID,
        comment_rows: list[dict[str, Any]],
    ) -> list[PaperCommentItem]:
        if not comment_rows:
            return []
        ids = [r["id"] for r in comment_rows]
        reply_rows = db.execute(
            (
                "SELECT r.*, u.username AS author_username, u.email_display AS author_email, "
                "u.avatar_updated_at AS author_avatar_at "
                "FROM paper_collab.comment_replies r "
                "JOIN public.auth_users u ON u.id = r.author_id "
                "WHERE r.comment_id = ANY(%s) ORDER BY r.created_at ASC"
            ),
            (ids,),
        ).fetchall()
        replies_by_comment: dict[UUID, list[PaperCommentReply]] = {}
        for rr in reply_rows:
            replies_by_comment.setdefault(rr["comment_id"], []).append(
                PaperCommentReply(
                    id=rr["id"],
                    comment_id=rr["comment_id"],
                    author_id=rr["author_id"],
                    author_name=_display_name(rr["author_username"], rr["author_email"]),
                    author_email=rr["author_email"],
                    author_avatar_url=_avatar_url(rr["author_avatar_at"]),
                    body=rr["body"],
                    created_at=rr["created_at"],
                )
            )

        file_texts = {
            r["path"]: r["text_content"]
            for r in db.execute(
                "SELECT path, text_content FROM paper_collab.files WHERE paper_id = %s AND kind "
                "= 'text'",
                (paper_id,),
            ).fetchall()
        }
        file_texts_by_id = {
            r["id"]: (r["path"], r["text_content"])
            for r in db.execute(
                "SELECT id, path, text_content FROM paper_collab.files WHERE paper_id = %s AND "
                "kind = 'text'",
                (paper_id,),
            ).fetchall()
        }

        items: list[PaperCommentItem] = []
        for r in comment_rows:
            current_path = r["file_path"]
            current_text = None
            if r["file_id"] and r["file_id"] in file_texts_by_id:
                current_path, current_text = file_texts_by_id[r["file_id"]]
            elif current_path in file_texts:
                current_text = file_texts[current_path]

            anchor_state, r_start, r_end, r_sline, r_eline = resolve_comment_anchor(
                current_text,
                r["quote_text"],
                int(r["start_offset"]),
                int(r["end_offset"]),
                r["prefix_context"] or "",
                r["suffix_context"] or "",
            )
            items.append(
                PaperCommentItem(
                    id=r["id"],
                    paper_id=r["paper_id"],
                    file_id=r["file_id"],
                    file_path=current_path,
                    kind=r["kind"],
                    status=r["status"],
                    author_id=r["author_id"],
                    author_name=_display_name(r["author_username"], r["author_email"]),
                    author_email=r["author_email"],
                    author_avatar_url=_avatar_url(r["author_avatar_at"]),
                    base_version_id=r["base_version_id"],
                    base_version_number=int(r["base_version_number"]),
                    start_offset=int(r["start_offset"]),
                    end_offset=int(r["end_offset"]),
                    start_line=int(r["start_line"]),
                    end_line=int(r["end_line"]),
                    quote_text=r["quote_text"],
                    prefix_context=r["prefix_context"] or "",
                    suffix_context=r["suffix_context"] or "",
                    anchor_state=anchor_state,
                    resolved_start_offset=r_start,
                    resolved_end_offset=r_end,
                    resolved_start_line=r_sline,
                    resolved_end_line=r_eline,
                    body=r["body"] or "",
                    suggested_text=r["suggested_text"],
                    resolved_by=r["resolved_by"],
                    resolved_by_name=(
                        _display_name(r.get("resolver_username"), r.get("resolver_email"))
                        if r["resolved_by"]
                        else None
                    ),
                    resolved_at=r["resolved_at"],
                    applied_version_id=r["applied_version_id"],
                    applied_version_number=r.get("applied_version_number"),
                    replies=replies_by_comment.get(r["id"], []),
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                )
            )
        return items

    def list_comments(self, paper_id: UUID, user: dict[str, Any]) -> list[PaperCommentItem]:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
            rows = db.execute(
                (
                    "SELECT c.*, "
                    "u.username AS author_username, u.email_display AS author_email, "
                    "u.avatar_updated_at AS author_avatar_at, "
                    "ru.username AS resolver_username, ru.email_display AS resolver_email, "
                    "av.version_number AS applied_version_number "
                    "FROM paper_collab.comments c "
                    "JOIN public.auth_users u ON u.id = c.author_id "
                    "LEFT JOIN public.auth_users ru ON ru.id = c.resolved_by "
                    "LEFT JOIN paper_collab.versions av ON av.id = c.applied_version_id "
                    "WHERE c.paper_id = %s ORDER BY c.created_at DESC"
                ),
                (paper_id,),
            ).fetchall()
            return self._hydrate_comments(db, paper_id, rows)

    def create_comment(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        file_path: str,
        kind: str,
        start_offset: int,
        end_offset: int,
        start_line: int,
        end_line: int,
        quote_text: str,
        prefix_context: str,
        suffix_context: str,
        body: str,
        suggested_text: str | None,
        expected_file: tuple[UUID, str] | None = None,
    ) -> PaperCommentItem:
        norm_path = normalize_paper_path(file_path)
        if kind == "suggestion":
            if suggested_text is None:
                raise ServiceError(
                    422, "suggestion_text_required", "修改建议必须提供建议改写内容。"
                )
        else:
            if not body.strip():
                raise ServiceError(422, "comment_body_required", "批注内容不能为空。")
            suggested_text = None
        if end_offset < start_offset or end_line < start_line:
            raise ServiceError(422, "invalid_anchor_range", "选区范围无效。")

        with self.auth.connect() as db:
            self.require_access(db, paper_id, user, lock_paper=True)
            file_row = db.execute(
                "SELECT id, path, kind, sha256 FROM paper_collab.files WHERE paper_id = %s AND "
                "path = %s" + (" FOR UPDATE" if expected_file is not None else ""),
                (paper_id, norm_path),
            ).fetchone()
            if not file_row or file_row["kind"] != "text":
                raise ServiceError(404, "paper_file_not_found", "目标文本文件不存在。")
            if expected_file is not None and expected_file != (file_row["id"], file_row["sha256"]):
                raise ServiceError(409, "paper_text_conflict", "论文选区已更新，请重新选择后重试。")
            # Snapshot current state if needed so historical paragraph is ALWAYS recoverable!
            ver = self._create_version_tx(
                db,
                paper_id,
                user["id"],
                "manual",
                label="审阅批注基准快照",
                reuse_if_unchanged=True,
            )
            comment_id = uuid4()
            db.execute(
                (
                    "INSERT INTO paper_collab.comments("
                    "id, paper_id, file_id, file_path, kind, author_id, base_version_id, "
                    "base_version_number, "
                    "start_offset, end_offset, start_line, end_line, quote_text, prefix_context, "
                    "suffix_context, "
                    "body, suggested_text"
                    ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                ),
                (
                    comment_id,
                    paper_id,
                    file_row["id"],
                    file_row["path"],
                    kind,
                    user["id"],
                    ver.id,
                    ver.version_number,
                    start_offset,
                    end_offset,
                    start_line,
                    end_line,
                    quote_text,
                    prefix_context[:400],
                    suffix_context[:400],
                    body.strip(),
                    suggested_text,
                ),
            )
            row = db.execute(
                (
                    "SELECT c.*, "
                    "u.username AS author_username, u.email_display AS author_email, "
                    "u.avatar_updated_at AS author_avatar_at, "
                    "ru.username AS resolver_username, ru.email_display AS resolver_email, "
                    "av.version_number AS applied_version_number "
                    "FROM paper_collab.comments c "
                    "JOIN public.auth_users u ON u.id = c.author_id "
                    "LEFT JOIN public.auth_users ru ON ru.id = c.resolved_by "
                    "LEFT JOIN paper_collab.versions av ON av.id = c.applied_version_id "
                    "WHERE c.id = %s"
                ),
                (comment_id,),
            ).fetchone()
            return self._hydrate_comments(db, paper_id, [row])[0]

    def add_comment_reply(
        self,
        paper_id: UUID,
        comment_id: UUID,
        user: dict[str, Any],
        *,
        body: str,
    ) -> PaperCommentItem:
        clean_body = body.strip()
        if not clean_body:
            raise ServiceError(422, "reply_body_required", "回复内容不能为空。")
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
            exists = db.execute(
                "SELECT id FROM paper_collab.comments WHERE id = %s AND paper_id = %s",
                (comment_id, paper_id),
            ).fetchone()
            if not exists:
                raise ServiceError(404, "comment_not_found", "批注不存在。")
            db.execute(
                (
                    "INSERT INTO paper_collab.comment_replies(id, comment_id, paper_id, "
                    "author_id, body) "
                    "VALUES (%s, %s, %s, %s, %s)"
                ),
                (uuid4(), comment_id, paper_id, user["id"], clean_body),
            )
            db.execute(
                "UPDATE paper_collab.comments SET updated_at = clock_timestamp() WHERE id = %s",
                (comment_id,),
            )
            row = db.execute(
                (
                    "SELECT c.*, "
                    "u.username AS author_username, u.email_display AS author_email, "
                    "u.avatar_updated_at AS author_avatar_at, "
                    "ru.username AS resolver_username, ru.email_display AS resolver_email, "
                    "av.version_number AS applied_version_number "
                    "FROM paper_collab.comments c "
                    "JOIN public.auth_users u ON u.id = c.author_id "
                    "LEFT JOIN public.auth_users ru ON ru.id = c.resolved_by "
                    "LEFT JOIN paper_collab.versions av ON av.id = c.applied_version_id "
                    "WHERE c.id = %s"
                ),
                (comment_id,),
            ).fetchone()
            return self._hydrate_comments(db, paper_id, [row])[0]

    def resolve_comment(
        self,
        paper_id: UUID,
        comment_id: UUID,
        user: dict[str, Any],
        *,
        resolved: bool,
    ) -> PaperCommentItem:
        with self.auth.connect() as db:
            access = self.require_access(db, paper_id, user)
            row = db.execute(
                "SELECT * FROM paper_collab.comments WHERE id = %s AND paper_id = %s FOR UPDATE",
                (comment_id, paper_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "comment_not_found", "批注不存在。")
            if row["kind"] == "suggestion":
                raise ServiceError(
                    409, "use_suggestion_decision", "修改建议请由所有者选择接受或拒绝。"
                )
            if access["role"] != "owner" and row["author_id"] != user["id"]:
                raise ServiceError(
                    403, "comment_resolve_forbidden", "仅论文所有者或批注作者可标记解决状态。"
                )
            next_status = "resolved" if resolved else "open"
            db.execute(
                (
                    "UPDATE paper_collab.comments "
                    "SET status = %s, resolved_by = %s, resolved_at = CASE WHEN %s THEN "
                    "clock_timestamp() ELSE NULL END, "
                    "updated_at = clock_timestamp() WHERE id = %s"
                ),
                (next_status, user["id"] if resolved else None, resolved, comment_id),
            )
            refreshed = db.execute(
                (
                    "SELECT c.*, "
                    "u.username AS author_username, u.email_display AS author_email, "
                    "u.avatar_updated_at AS author_avatar_at, "
                    "ru.username AS resolver_username, ru.email_display AS resolver_email, "
                    "av.version_number AS applied_version_number "
                    "FROM paper_collab.comments c "
                    "JOIN public.auth_users u ON u.id = c.author_id "
                    "LEFT JOIN public.auth_users ru ON ru.id = c.resolved_by "
                    "LEFT JOIN paper_collab.versions av ON av.id = c.applied_version_id "
                    "WHERE c.id = %s"
                ),
                (comment_id,),
            ).fetchone()
            return self._hydrate_comments(db, paper_id, [refreshed])[0]

    def get_comment_history_anchor(
        self,
        paper_id: UUID,
        comment_id: UUID,
        user: dict[str, Any],
    ) -> PaperCommentHistoryAnchor:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
            row = db.execute(
                "SELECT * FROM paper_collab.comments WHERE id = %s AND paper_id = %s",
                (comment_id, paper_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "comment_not_found", "批注不存在。")
            vf = db.execute(
                "SELECT text_content FROM paper_collab.version_files WHERE version_id = %s AND "
                "path = %s",
                (row["base_version_id"], row["file_path"]),
            ).fetchone()
            if not vf and row["file_id"]:
                vf = db.execute(
                    "SELECT text_content FROM paper_collab.version_files WHERE version_id = %s "
                    "AND file_id = %s",
                    (row["base_version_id"], row["file_id"]),
                ).fetchone()
            hist_text = (vf["text_content"] or "") if vf else row["quote_text"]
            lines = hist_text.splitlines()
            start_l = max(1, int(row["start_line"]))
            end_l = max(start_l, int(row["end_line"]))
            ctx_start = max(1, start_l - 3)
            ctx_end = min(max(1, len(lines)), end_l + 3)
            excerpt = "\n".join(lines[ctx_start - 1 : ctx_end]) if lines else row["quote_text"]
            return PaperCommentHistoryAnchor(
                comment_id=row["id"],
                file_path=row["file_path"],
                base_version_id=row["base_version_id"],
                base_version_number=int(row["base_version_number"]),
                start_line=start_l,
                end_line=end_l,
                quote_text=row["quote_text"],
                surrounding_excerpt=excerpt,
                excerpt_start_line=ctx_start,
                excerpt_end_line=ctx_end,
            )

    def decide_suggestion(
        self,
        paper_id: UUID,
        comment_id: UUID,
        user: dict[str, Any],
        *,
        decision: str,
        force_replace: bool = False,
        manual_start_offset: int | None = None,
        manual_end_offset: int | None = None,
    ) -> tuple[PaperCommentItem, UUID | None, str | None, int | None, int | None, str | None]:
        """Owner accepts or rejects a suggestion.

        Returns the comment, changed file ID, full text, replacement range and replacement.
        so the caller can broadcast a live Yjs delta transaction!
        """
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user, owner_only=True, lock_paper=True)
            row = db.execute(
                "SELECT * FROM paper_collab.comments WHERE id = %s AND paper_id = %s FOR UPDATE",
                (comment_id, paper_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "comment_not_found", "修改建议不存在。")
            if row["kind"] != "suggestion":
                raise ServiceError(409, "not_a_suggestion", "该记录不是修改建议。")
            if row["status"] != "open":
                raise ServiceError(
                    409, "suggestion_already_decided", "该修改建议已处理，不能重复操作。"
                )

            if decision == "reject":
                db.execute(
                    (
                        "UPDATE paper_collab.comments "
                        "SET status = 'rejected', resolved_by = %s, resolved_at = "
                        "clock_timestamp(), updated_at = clock_timestamp() "
                        "WHERE id = %s"
                    ),
                    (user["id"], comment_id),
                )
                self._audit(
                    db, paper_id, user["id"], "suggestion_rejected", {"comment_id": str(comment_id)}
                )
                refreshed = db.execute(
                    (
                        "SELECT c.*, "
                        "u.username AS author_username, u.email_display AS author_email, "
                        "u.avatar_updated_at AS author_avatar_at, "
                        "ru.username AS resolver_username, ru.email_display AS resolver_email, "
                        "av.version_number AS applied_version_number "
                        "FROM paper_collab.comments c "
                        "JOIN public.auth_users u ON u.id = c.author_id "
                        "LEFT JOIN public.auth_users ru ON ru.id = c.resolved_by "
                        "LEFT JOIN paper_collab.versions av ON av.id = c.applied_version_id "
                        "WHERE c.id = %s"
                    ),
                    (comment_id,),
                ).fetchone()
                return (
                    self._hydrate_comments(db, paper_id, [refreshed])[0],
                    None,
                    None,
                    None,
                    None,
                    None,
                )

            # Accept suggestion
            file_row = None
            if row["file_id"]:
                file_row = db.execute(
                    "SELECT * FROM paper_collab.files WHERE id = %s AND paper_id = %s FOR UPDATE",
                    (row["file_id"], paper_id),
                ).fetchone()
            if not file_row:
                file_row = db.execute(
                    "SELECT * FROM paper_collab.files WHERE paper_id = %s AND path = %s FOR UPDATE",
                    (paper_id, row["file_path"]),
                ).fetchone()
            if not file_row or file_row["kind"] != "text":
                raise _conflict_error(
                    "suggestion_anchor_conflict",
                    "原文件已被删除或移动，无法自动写入修改建议。",
                    {
                        "kind": "suggestion_anchor_conflict",
                        "comment_id": str(comment_id),
                        "file_path": row["file_path"],
                        "base_version_number": int(row["base_version_number"]),
                        "quote_text": row["quote_text"],
                        "suggested_text": row["suggested_text"] or "",
                        "current_excerpt": "",
                        "reason": "file_missing",
                    },
                )

            current_text = file_row["text_content"] or ""
            anchor_state, r_start, r_end, _, _ = resolve_comment_anchor(
                current_text,
                row["quote_text"],
                int(row["start_offset"]),
                int(row["end_offset"]),
                row["prefix_context"] or "",
                row["suffix_context"] or "",
            )

            apply_start: int | None = r_start
            apply_end: int | None = r_end

            if anchor_state == "detached":
                if (
                    force_replace
                    and manual_start_offset is not None
                    and manual_end_offset is not None
                    and 0 <= manual_start_offset <= manual_end_offset <= len(current_text)
                ):
                    apply_start = manual_start_offset
                    apply_end = manual_end_offset
                else:
                    # Extract current text near the original line range for side-by-side comparison
                    lines = current_text.splitlines()
                    s_line = max(1, min(len(lines), int(row["start_line"]))) if lines else 1
                    e_line = max(s_line, min(len(lines), int(row["end_line"]))) if lines else 1
                    ctx_a = max(1, s_line - 2)
                    ctx_b = min(len(lines), e_line + 2) if lines else 1
                    current_excerpt = "\n".join(lines[ctx_a - 1 : ctx_b]) if lines else ""
                    raise _conflict_error(
                        "suggestion_anchor_conflict",
                        "该修改建议基于旧版正文，目标段落已发生变化。请对比历史原句与当前正文后再决定处理方式。",
                        {
                            "kind": "suggestion_anchor_conflict",
                            "comment_id": str(comment_id),
                            "file_path": file_row["path"],
                            "base_version_number": int(row["base_version_number"]),
                            "quote_text": row["quote_text"],
                            "suggested_text": row["suggested_text"] or "",
                            "current_excerpt": current_excerpt,
                            "current_start_line": ctx_a,
                            "current_end_line": ctx_b,
                            "reason": "anchor_detached",
                        },
                    )

            assert apply_start is not None and apply_end is not None
            replacement = row["suggested_text"] or ""
            new_text = current_text[:apply_start] + replacement + current_text[apply_end:]
            encoded = new_text.encode("utf-8")
            db.execute(
                (
                    "UPDATE paper_collab.files "
                    "SET text_content = %s, size_bytes = %s, sha256 = %s, "
                    "yjs_seq = yjs_seq + 1, updated_by = %s, updated_at = clock_timestamp() "
                    "WHERE id = %s"
                ),
                (new_text, len(encoded), sha256_bytes(encoded), user["id"], file_row["id"]),
            )
            ver = self._create_version_tx(
                db, paper_id, user["id"], "suggestion", label=f"接受修改建议（{file_row['path']}）"
            )
            db.execute(
                (
                    "UPDATE paper_collab.comments "
                    "SET status = 'accepted', resolved_by = %s, resolved_at = clock_timestamp(), "
                    "applied_version_id = %s, updated_at = clock_timestamp() WHERE id = %s"
                ),
                (user["id"], ver.id, comment_id),
            )
            self._audit(
                db,
                paper_id,
                user["id"],
                "suggestion_accepted",
                {"comment_id": str(comment_id), "version_number": ver.version_number},
            )
            refreshed = db.execute(
                (
                    "SELECT c.*, "
                    "u.username AS author_username, u.email_display AS author_email, "
                    "u.avatar_updated_at AS author_avatar_at, "
                    "ru.username AS resolver_username, ru.email_display AS resolver_email, "
                    "av.version_number AS applied_version_number "
                    "FROM paper_collab.comments c "
                    "JOIN public.auth_users u ON u.id = c.author_id "
                    "LEFT JOIN public.auth_users ru ON ru.id = c.resolved_by "
                    "LEFT JOIN paper_collab.versions av ON av.id = c.applied_version_id "
                    "WHERE c.id = %s"
                ),
                (comment_id,),
            ).fetchone()
            return (
                self._hydrate_comments(db, paper_id, [refreshed])[0],
                file_row["id"],
                new_text,
                apply_start,
                apply_end,
                replacement,
            )

    # ------------------------------------------------------------------
    # Compile Jobs & Downloads
    # ------------------------------------------------------------------

    def create_compile_job(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        main_file: str | None = None,
    ) -> tuple[PaperCompileJobSummary, list[tuple[str, bytes]]]:
        """Freeze an immutable source version and enqueue a compile job."""
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user, compile_allowed=True, lock_paper=True)
            active_job = db.execute(
                "SELECT id FROM paper_collab.compile_jobs WHERE paper_id = %s AND status IN "
                "('queued', 'running') LIMIT 1",
                (paper_id,),
            ).fetchone()
            if active_job:
                raise ServiceError(
                    409, "paper_compile_busy", "该论文已有编译任务正在进行，请等待当前编译完成。"
                )
            target_main = normalize_paper_path(main_file) if main_file else paper["main_file"]
            main_exists = db.execute(
                "SELECT kind FROM paper_collab.files WHERE paper_id = %s AND path = %s",
                (paper_id, target_main),
            ).fetchone()
            if not main_exists or main_exists["kind"] != "text":
                raise ServiceError(422, "invalid_main_file", f"编译主文件「{target_main}」不存在。")

            ver = self._create_version_tx(
                db,
                paper_id,
                user["id"],
                "compile",
                label="编译快照",
                reuse_if_unchanged=True,
            )
            vf_rows = db.execute(
                "SELECT path, kind, text_content, storage_key FROM paper_collab.version_files "
                "WHERE version_id = %s ORDER BY path ASC",
                (ver.id,),
            ).fetchall()
            frozen_files: list[tuple[str, bytes]] = []
            for r in vf_rows:
                if r["kind"] == "text":
                    frozen_files.append((r["path"], (r["text_content"] or "").encode("utf-8")))
                else:
                    assert r["storage_key"]
                    frozen_files.append((r["path"], self.read_blob(r["storage_key"])))

            job_id = uuid4()
            db.execute(
                (
                    "INSERT INTO paper_collab.compile_jobs("
                    "id, paper_id, version_id, version_number, main_file, engine, status, "
                    "triggered_by"
                    ") VALUES (%s, %s, %s, %s, %s, 'xelatex', 'queued', %s)"
                ),
                (job_id, paper_id, ver.id, ver.version_number, target_main, user["id"]),
            )
            self._audit(
                db,
                paper_id,
                user["id"],
                "compile_triggered",
                {
                    "job_id": str(job_id),
                    "version_number": ver.version_number,
                    "main_file": target_main,
                },
            )
            row = db.execute(
                (
                    "SELECT c.*, u.username AS actor_username, u.email_display AS actor_email "
                    "FROM paper_collab.compile_jobs c "
                    "JOIN public.auth_users u ON u.id = c.triggered_by "
                    "WHERE c.id = %s"
                ),
                (job_id,),
            ).fetchone()
            return self._build_compile_summary(row), frozen_files

    def mark_compile_running(self, job_id: UUID) -> None:
        with self.auth.connect() as db:
            db.execute(
                "UPDATE paper_collab.compile_jobs SET status = 'running', started_at = "
                "clock_timestamp() WHERE id = %s",
                (job_id,),
            )

    def complete_compile_job(
        self,
        job_id: UUID,
        paper_id: UUID,
        version_id: UUID,
        *,
        status: str,
        pdf_bytes: bytes | None,
        synctex_bytes: bytes | None = None,
        log_text: str,
        diagnostics: list[dict[str, Any]],
        error_summary: str,
        duration_ms: int,
        compiler_meta: dict[str, Any],
    ) -> PaperCompileJobSummary:
        pdf_key = None
        pdf_size = None
        pdf_sha = None
        synctex_key = None
        synctex_size = None
        synctex_sha = None
        if status == "succeeded" and pdf_bytes:
            pdf_key, pdf_size, pdf_sha = self.write_compile_pdf(
                paper_id, version_id, job_id, pdf_bytes
            )
            if synctex_bytes:
                synctex_key, synctex_size, synctex_sha = self.write_compile_synctex(
                    paper_id, version_id, job_id, synctex_bytes
                )

        with self.auth.connect() as db:
            db.execute(
                (
                    "UPDATE paper_collab.compile_jobs "
                    "SET status = %s, pdf_storage_key = %s, pdf_size_bytes = %s, pdf_sha256 = %s, "
                    "synctex_storage_key = %s, synctex_size_bytes = %s, synctex_sha256 = %s, "
                    "log_text = %s, diagnostics = %s, error_summary = %s, duration_ms = %s, "
                    "compiler_meta = %s, finished_at = clock_timestamp() WHERE id = %s"
                ),
                (
                    status,
                    pdf_key,
                    pdf_size,
                    pdf_sha,
                    synctex_key,
                    synctex_size,
                    synctex_sha,
                    log_text,
                    Jsonb(diagnostics),
                    error_summary[:1000],
                    duration_ms,
                    Jsonb(compiler_meta),
                    job_id,
                ),
            )
            if status == "succeeded" and pdf_key:
                db.execute(
                    "UPDATE paper_collab.papers SET last_successful_compile_id = %s, updated_at "
                    "= clock_timestamp() WHERE id = %s",
                    (job_id, paper_id),
                )
            row = db.execute(
                (
                    "SELECT c.*, u.username AS actor_username, u.email_display AS actor_email "
                    "FROM paper_collab.compile_jobs c "
                    "JOIN public.auth_users u ON u.id = c.triggered_by "
                    "WHERE c.id = %s"
                ),
                (job_id,),
            ).fetchone()
            return self._build_compile_summary(row)

    def list_compile_jobs(
        self, paper_id: UUID, user: dict[str, Any]
    ) -> list[PaperCompileJobSummary]:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
            rows = db.execute(
                (
                    "SELECT c.*, u.username AS actor_username, u.email_display AS actor_email "
                    "FROM paper_collab.compile_jobs c "
                    "JOIN public.auth_users u ON u.id = c.triggered_by "
                    "WHERE c.paper_id = %s ORDER BY c.created_at DESC LIMIT 30"
                ),
                (paper_id,),
            ).fetchall()
            return [self._build_compile_summary(r) for r in rows]

    def get_compile_job_detail(
        self, paper_id: UUID, job_id: UUID, user: dict[str, Any]
    ) -> PaperCompileJobDetail:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
            row = db.execute(
                (
                    "SELECT c.*, u.username AS actor_username, u.email_display AS actor_email "
                    "FROM paper_collab.compile_jobs c "
                    "JOIN public.auth_users u ON u.id = c.triggered_by "
                    "WHERE c.id = %s AND c.paper_id = %s"
                ),
                (job_id, paper_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "compile_job_not_found", "编译记录不存在。")
            base = self._build_compile_summary(row)
            return PaperCompileJobDetail(**base.model_dump(), log_text=row["log_text"] or "")

    def read_compile_pdf(
        self,
        paper_id: UUID,
        job_id: UUID,
        user: dict[str, Any],
        *,
        for_download: bool = False,
    ) -> tuple[bytes, str, int]:
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user, download_allowed=for_download)
            row = db.execute(
                "SELECT version_number, pdf_storage_key FROM paper_collab.compile_jobs WHERE id "
                "= %s AND paper_id = %s",
                (job_id, paper_id),
            ).fetchone()
            if not row or not row["pdf_storage_key"]:
                raise ServiceError(404, "compile_pdf_not_found", "该编译任务未生成可读取的 PDF。")
            pdf_bytes = self.read_blob(row["pdf_storage_key"])
            safe_title = (
                re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", paper["title"]).strip("_")[:64] or "paper"
            )
            filename = f"{safe_title}_v{row['version_number']}.pdf"
            if for_download:
                self._audit(
                    db,
                    paper_id,
                    user["id"],
                    "download_pdf",
                    {"job_id": str(job_id), "version_number": int(row["version_number"])},
                )
            return pdf_bytes, filename, int(row["version_number"])

    def read_compile_synctex_context(
        self,
        paper_id: UUID,
        job_id: UUID,
        user: dict[str, Any],
    ) -> tuple[bytes, str, bytes | None, set[str]]:
        """Read SyncTeX gz, sha256, PDF bytes (for page sizes), and frozen version file paths."""
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user, download_allowed=False)
            row = db.execute(
                "SELECT version_id, pdf_storage_key, synctex_storage_key, synctex_sha256 "
                "FROM paper_collab.compile_jobs WHERE id = %s AND paper_id = %s",
                (job_id, paper_id),
            ).fetchone()
            if not row or not row["synctex_storage_key"]:
                raise ServiceError(
                    404,
                    "compile_synctex_not_found",
                    "该次编译未生成 SyncTeX 双向定位索引，请重新编译后使用。",
                )
            file_rows = db.execute(
                "SELECT path FROM paper_collab.version_files WHERE version_id = %s",
                (row["version_id"],),
            ).fetchall()
            known_files = {str(fr["path"]) for fr in file_rows if fr["path"]}
            synctex_bytes = self.read_blob(row["synctex_storage_key"])
            pdf_bytes = self.read_blob(row["pdf_storage_key"]) if row["pdf_storage_key"] else None
            synctex_sha = str(row["synctex_sha256"] or sha256_bytes(synctex_bytes))
            return synctex_bytes, synctex_sha, pdf_bytes, known_files

    def export_source_zip(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        version_id: UUID | None = None,
    ) -> tuple[bytes, str]:
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user, download_allowed=True)
            ver_tag = "latest"
            if version_id is not None:
                vrow = db.execute(
                    "SELECT id, version_number FROM paper_collab.versions WHERE id = %s AND "
                    "paper_id = %s",
                    (version_id, paper_id),
                ).fetchone()
                if not vrow:
                    raise ServiceError(404, "version_not_found", "指定版本不存在。")
                ver_tag = f"v{vrow['version_number']}"
                rows = db.execute(
                    "SELECT path, kind, text_content, storage_key FROM "
                    "paper_collab.version_files WHERE version_id = %s ORDER BY path ASC",
                    (version_id,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT path, kind, text_content, storage_key FROM paper_collab.files WHERE "
                    "paper_id = %s ORDER BY path ASC",
                    (paper_id,),
                ).fetchall()
            items: list[tuple[str, bytes]] = []
            for r in rows:
                if r["kind"] == "text":
                    items.append((r["path"], (r["text_content"] or "").encode("utf-8")))
                else:
                    assert r["storage_key"]
                    items.append((r["path"], self.read_blob(r["storage_key"])))
            archive_bytes = build_paper_source_zip(items)
            safe_title = (
                re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", paper["title"]).strip("_")[:64] or "paper"
            )
            filename = f"{safe_title}_{ver_tag}_source.zip"
            self._audit(db, paper_id, user["id"], "download_source_zip", {"version": ver_tag})
            return archive_bytes, filename

    # ------------------------------------------------------------------
    # Paper Intelligence: Activity Timeline, Deterministic Audit & AI Threads
    # ------------------------------------------------------------------

    def get_file_by_path(
        self,
        paper_id: UUID,
        path: str,
        user: dict[str, Any],
    ) -> PaperFileContent:
        norm = normalize_paper_path(path)
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user)
            row = db.execute(
                "SELECT * FROM paper_collab.files WHERE paper_id = %s AND path = %s",
                (paper_id, norm),
            ).fetchone()
            if not row:
                raise ServiceError(404, "paper_file_not_found", f"论文中不存在文件「{norm}」。")
            return PaperFileContent(
                id=row["id"],
                paper_id=row["paper_id"],
                path=row["path"],
                kind=row["kind"],
                mime_type=row["mime_type"],
                size_bytes=int(row["size_bytes"]),
                sha256=row["sha256"],
                text_content=row["text_content"],
                yjs_seq=int(row["yjs_seq"] or 0),
                tree_version=int(paper["tree_version"]),
                updated_at=row["updated_at"],
                updated_by=row["updated_by"],
            )

    def list_all_text_files(
        self,
        paper_id: UUID,
        user: dict[str, Any],
    ) -> list[dict[str, Any]]:
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user)
            rows = db.execute(
                """
                SELECT f.id, f.path, f.kind, f.size_bytes, f.text_content,
                       f.updated_by, f.updated_at,
                       u.username AS updated_by_username, u.email_display AS updated_by_email
                FROM paper_collab.files f
                LEFT JOIN public.auth_users u ON u.id = f.updated_by
                WHERE f.paper_id = %s
                ORDER BY (f.path = %s) DESC, f.path ASC
                """,
                (paper_id, paper["main_file"]),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                out.append(
                    {
                        "id": str(r["id"]),
                        "path": r["path"],
                        "kind": r["kind"],
                        "is_main": r["path"] == paper["main_file"],
                        "size_bytes": int(r["size_bytes"] or 0),
                        "text_content": r["text_content"] if r["kind"] == "text" else None,
                        "updated_by": r["updated_by"],
                        "updated_by_name": _display_name(
                            r["updated_by_username"], r["updated_by_email"]
                        )
                        if r["updated_by"]
                        else "",
                        "updated_at": r["updated_at"].isoformat() if r["updated_at"] else "",
                    }
                )
            return out

    def diff_versions_by_number(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        from_version_number: int | None = None,
        to_version_number: int | None = None,
    ) -> PaperVersionDiffResponse:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
            versions = db.execute(
                """
                SELECT id, version_number
                FROM paper_collab.versions
                WHERE paper_id = %s
                ORDER BY version_number ASC
                """,
                (paper_id,),
            ).fetchall()
            if not versions:
                raise ServiceError(404, "version_not_found", "当前论文尚无历史版本记录。")
            by_num = {int(v["version_number"]): v["id"] for v in versions}
            if from_version_number is None:
                # Compare the latest saved version to the working tree by default.
                from_id = versions[-1]["id"]
            else:
                if from_version_number not in by_num:
                    raise ServiceError(
                        404,
                        "version_not_found",
                        f"版本 v{from_version_number} 不存在（可用范围："
                        f"v{versions[0]['version_number']}–v{versions[-1]['version_number']}）。",
                    )
                from_id = by_num[from_version_number]
            to_id: UUID | None = None
            if to_version_number is not None:
                if to_version_number not in by_num:
                    raise ServiceError(
                        404,
                        "version_not_found",
                        f"版本 v{to_version_number} 不存在。",
                    )
                to_id = by_num[to_version_number]
        return self.diff_versions(paper_id, user, from_version_id=from_id, to_version_id=to_id)

    def get_paper_activity(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Collect complete, attributed edit/version/review/compile/audit timeline for a paper."""
        cst = timezone(timedelta(hours=8))

        def fmt_ts(dt: datetime | None) -> str:
            if not dt:
                return ""
            aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
            local_dt = aware.astimezone(cst)
            return f"{local_dt.strftime('%Y-%m-%d %H:%M:%S')} (UTC+8)"

        capped_limit = max(5, min(limit, 80))
        with self.auth.connect() as db:
            paper = self.require_access(db, paper_id, user)
            members = self._list_members(db, paper_id)

            # 1. Latest edit per file
            file_rows = db.execute(
                """
                SELECT f.path, f.kind, f.size_bytes, f.yjs_seq, f.updated_by, f.updated_at,
                       u.username, u.email_display AS email
                FROM paper_collab.files f
                LEFT JOIN public.auth_users u ON u.id = f.updated_by
                WHERE f.paper_id = %s
                ORDER BY f.updated_at DESC
                """,
                (paper_id,),
            ).fetchall()
            files_last_edited = [
                {
                    "path": r["path"],
                    "kind": r["kind"],
                    "yjs_seq": int(r["yjs_seq"] or 0),
                    "updated_by_name": _display_name(r["username"], r["email"])
                    if r["updated_by"]
                    else "系统",
                    "updated_by_email": r["email"] or "",
                    "updated_at": fmt_ts(r["updated_at"]),
                    "updated_at_iso": r["updated_at"].isoformat() if r["updated_at"] else "",
                }
                for r in file_rows
            ]

            # 2. Version snapshots
            ver_rows = db.execute(
                """
                SELECT v.*, u.username AS created_by_username, u.email_display AS created_by_email
                FROM paper_collab.versions v
                JOIN public.auth_users u ON u.id = v.created_by
                WHERE v.paper_id = %s
                ORDER BY v.version_number DESC
                LIMIT 30
                """,
                (paper_id,),
            ).fetchall()
            version_events = [
                {
                    "version_number": int(v["version_number"]),
                    "reason": v["reason"],
                    "label": v["label"] or "",
                    "main_file": v["main_file"],
                    "actor_name": _display_name(v["created_by_username"], v["created_by_email"]),
                    "actor_email": v["created_by_email"] or "",
                    "timestamp": fmt_ts(v["created_at"]),
                    "timestamp_iso": v["created_at"].isoformat() if v["created_at"] else "",
                }
                for v in ver_rows
            ]

            # 3. Live Yjs collaborative edit bursts (who edited which file when)
            yjs_rows = db.execute(
                """
                SELECT y.file_id, f.path AS file_path, y.actor_id, y.seq, y.created_at,
                       u.username, u.email_display AS email
                FROM paper_collab.yjs_updates y
                LEFT JOIN paper_collab.files f ON f.id = y.file_id
                LEFT JOIN public.auth_users u ON u.id = y.actor_id
                WHERE y.paper_id = %s
                ORDER BY y.created_at DESC
                LIMIT 600
                """,
                (paper_id,),
            ).fetchall()
            # Group into editing bursts per (actor_id, file_path) with <= 10 min gap
            bursts: list[dict[str, Any]] = []
            latest_burst: dict[tuple[str, str], dict[str, Any]] = {}
            for r in reversed(yjs_rows):
                actor_name = _display_name(r["username"], r["email"]) if r["actor_id"] else "协作者"
                file_path = r["file_path"] or "(已删除文件)"
                ts = r["created_at"]
                key = (r["actor_id"] or "", file_path)
                current = latest_burst.get(key)
                if (
                    current is not None
                    and ts is not None
                    and current["_end_dt"] is not None
                    and (ts - current["_end_dt"]).total_seconds() <= 600
                ):
                    current["_end_dt"] = ts
                    current["edit_ops"] += 1
                else:
                    current = {
                        "actor_name": actor_name,
                        "actor_email": r["email"] or "",
                        "file_path": file_path,
                        "_start_dt": ts,
                        "_end_dt": ts,
                        "edit_ops": 1,
                    }
                    latest_burst[key] = current
                    bursts.append(current)
            bursts.sort(key=lambda burst: burst["_end_dt"] or datetime.min.replace(tzinfo=UTC))
            live_edit_sessions = [
                {
                    "actor_name": b["actor_name"],
                    "actor_email": b["actor_email"],
                    "file_path": b["file_path"],
                    "started_at": fmt_ts(b["_start_dt"]),
                    "ended_at": fmt_ts(b["_end_dt"]),
                    "ended_at_iso": b["_end_dt"].isoformat() if b["_end_dt"] else "",
                    "edit_ops": b["edit_ops"],
                }
                for b in reversed(bursts)
            ][:25]

            # 4. Review comments, suggestions & decisions
            comment_rows = db.execute(
                """
                SELECT c.id, c.file_path, c.kind, c.status, c.start_line, c.end_line,
                       c.body, c.created_at, c.resolved_at,
                       au.username AS author_username, au.email_display AS author_email,
                       ru.username AS resolver_username, ru.email_display AS resolver_email
                FROM paper_collab.comments c
                JOIN public.auth_users au ON au.id = c.author_id
                LEFT JOIN public.auth_users ru ON ru.id = c.resolved_by
                WHERE c.paper_id = %s
                ORDER BY c.created_at DESC
                LIMIT 25
                """,
                (paper_id,),
            ).fetchall()
            review_events = [
                {
                    "file_path": c["file_path"],
                    "kind": c["kind"],
                    "status": c["status"],
                    "lines": f"L{c['start_line']}–L{c['end_line']}",
                    "excerpt": (c["body"] or "")[:140],
                    "author_name": _display_name(c["author_username"], c["author_email"]),
                    "created_at": fmt_ts(c["created_at"]),
                    "created_at_iso": c["created_at"].isoformat() if c["created_at"] else "",
                    "resolved_by_name": _display_name(c["resolver_username"], c["resolver_email"])
                    if c["resolver_username"] or c["resolver_email"]
                    else None,
                    "resolved_at": fmt_ts(c["resolved_at"]) if c["resolved_at"] else None,
                }
                for c in comment_rows
            ]

            # 5. Audit log (exclude private per-user AI telemetry entries)
            audit_rows = db.execute(
                """
                SELECT a.action, a.detail, a.created_at, u.username, u.email_display AS email
                FROM paper_collab.audit a
                LEFT JOIN public.auth_users u ON u.id = a.actor_id
                WHERE a.paper_id = %s AND a.action <> 'paper_ai_turn'
                ORDER BY a.created_at DESC
                LIMIT 40
                """,
                (paper_id,),
            ).fetchall()
            audit_events = [
                {
                    "action": a["action"],
                    "actor_name": _display_name(a["username"], a["email"])
                    if (a["username"] or a["email"])
                    else "系统",
                    "detail": a["detail"] or {},
                    "timestamp": fmt_ts(a["created_at"]),
                    "timestamp_iso": a["created_at"].isoformat() if a["created_at"] else "",
                }
                for a in audit_rows
            ]

            # Build unified reverse-chronological timeline
            timeline: list[dict[str, Any]] = []
            for v in version_events:
                reason_zh = {
                    "init": "初始化论文项目",
                    "import": "导入 LaTeX 压缩包",
                    "manual": "手动保存版本快照",
                    "compile": "编译固化版本",
                    "restore": "恢复历史版本",
                    "suggestion": "接受审阅改写建议",
                }.get(v["reason"], v["reason"])
                timeline.append(
                    {
                        "sort_ts": v["timestamp_iso"],
                        "time": v["timestamp"],
                        "actor": v["actor_name"],
                        "type": "version",
                        "summary": f"创建版本 v{v['version_number']}（{reason_zh}）"
                        + (f"：{v['label']}" if v["label"] else ""),
                    }
                )
            for s in live_edit_sessions:
                timeline.append(
                    {
                        "sort_ts": s["ended_at_iso"],
                        "time": s["ended_at"]
                        if s["started_at"] == s["ended_at"]
                        else f"{s['started_at']} ~ {s['ended_at']}",
                        "actor": s["actor_name"],
                        "type": "live_edit",
                        "summary": f"实时协同编辑 {s['file_path']}（{s['edit_ops']} 次增量同步）",
                    }
                )
            for rv in review_events:
                kind_zh = "改写建议" if rv["kind"] == "suggestion" else "审阅批注"
                timeline.append(
                    {
                        "sort_ts": rv["created_at_iso"],
                        "time": rv["created_at"],
                        "actor": rv["author_name"],
                        "type": "review",
                        "summary": (
                            f"对 {rv['file_path']} ({rv['lines']}) 提交{kind_zh}（状态："
                            f"{rv['status']}）"
                        )
                        + (f"：{rv['excerpt']}" if rv["excerpt"] else ""),
                    }
                )
            for ae in audit_events:
                if ae["action"] in {"version_created", "paper_created"}:
                    continue
                action_zh = {
                    "invitation_created": "发出协作邀请",
                    "invitation_accepted": "接受邀请加入协作",
                    "invitation_declined": "拒绝协作邀请",
                    "member_updated": "调整协作者权限",
                    "member_revoked": "移除协作者",
                    "version_restored": "恢复历史版本",
                    "suggestion_accepted": "接受改写建议",
                    "suggestion_rejected": "拒绝改写建议",
                    "compile_triggered": "触发 XeLaTeX 编译",
                    "download_pdf": "下载编译 PDF",
                    "download_source_zip": "导出源码 ZIP",
                }.get(ae["action"], ae["action"])
                timeline.append(
                    {
                        "sort_ts": ae["timestamp_iso"],
                        "time": ae["timestamp"],
                        "actor": ae["actor_name"],
                        "type": "audit",
                        "summary": action_zh,
                        "detail": ae["detail"],
                    }
                )

            timeline.sort(key=lambda item: item["sort_ts"], reverse=True)
            for item in timeline:
                item.pop("sort_ts", None)

            return {
                "paper_id": str(paper_id),
                "paper_title": paper["title"],
                "created_at": fmt_ts(paper["created_at"]),
                "updated_at": fmt_ts(paper["updated_at"]),
                "members": [
                    {
                        "username": m.username,
                        "email": m.email,
                        "role": m.role,
                        "joined_at": fmt_ts(m.joined_at),
                    }
                    for m in members
                ],
                "files_last_edited": files_last_edited,
                "versions": version_events,
                "live_edit_sessions": live_edit_sessions,
                "review_events": review_events,
                "unified_timeline": timeline[:capped_limit],
            }

    def audit_paper_manuscript(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        live_overrides: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Deterministic pre-submission check over all LaTeX / BibTeX / asset files."""
        all_files = self.list_all_text_files(paper_id, user)
        comments = self.list_comments(paper_id, user)
        overrides = live_overrides or {}

        file_paths = {f["path"] for f in all_files}
        tex_files: list[tuple[str, str]] = []
        bib_files: list[tuple[str, str]] = []
        for f in all_files:
            if f["kind"] != "text":
                continue
            text = overrides.get(f["path"], f["text_content"] or "")
            low = f["path"].lower()
            if low.endswith((".tex", ".ltx")):
                tex_files.append((f["path"], text))
            elif low.endswith(".bib"):
                bib_files.append((f["path"], text))

        bib_keys: dict[str, str] = {}
        duplicate_bib_keys: list[str] = []
        for bpath, btext in bib_files:
            for key, _ in bibtex_entries(btext):
                if key in bib_keys:
                    duplicate_bib_keys.append(key)
                else:
                    bib_keys[key] = bpath

        cited_keys: dict[str, list[str]] = {}
        labels: dict[str, list[str]] = {}
        refs: dict[str, list[str]] = {}
        graphics_refs: list[dict[str, Any]] = []
        sections: list[dict[str, Any]] = []
        placeholders: list[dict[str, Any]] = []
        stats_per_file: list[dict[str, Any]] = []
        uses_aa_class = False
        has_abstract = False

        sections_names = {"section", "subsection", "subsubsection"}
        ref_names = {"ref", "eqref", "pageref", "autoref", "cref", "Cref"}
        structural_names = ref_names | {
            "begin",
            "end",
            "documentclass",
            "usepackage",
            "bibliography",
            "bibliographystyle",
            "addbibresource",
            "label",
            "includegraphics",
            "graphicspath",
            "input",
            "include",
            "nocite",
            "newcommand",
            "renewcommand",
            "pagestyle",
        }
        cites_all = False
        todo_re = re.compile(r"\b(?:TODO|FIXME|TBD|XXX)\b|\?\?\?")

        total_words = 0
        total_cjk = 0
        total_figures = 0
        total_tables = 0
        total_equations = 0

        for tpath, raw_text in tex_files:
            cleaned = mask_latex_comments(raw_text)
            commands = list(latex_commands(cleaned))
            breaks = [m.start() for m in re.finditer("\n", cleaned)]
            if re.search(r"\\documentclass(?:\[[^\]]*\])?\{aa\}", cleaned):
                uses_aa_class = True
            if "\\begin{abstract}" in cleaned or re.search(r"\\abstract\s*\{", cleaned):
                has_abstract = True

            plain = manuscript_prose(cleaned, commands, structural_names=structural_names)
            plain = re.sub(r"[{}~$^_\\]", " ", plain)
            en_words = len(re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*", plain))
            cjk_chars = len(re.findall(r"[\u4e00-\u9fff]", plain))
            fig_cnt = len(re.findall(r"\\begin\{figure\*?\}", cleaned))
            tab_cnt = len(re.findall(r"\\begin\{table\*?\}", cleaned))
            eq_cnt = len(
                re.findall(r"\\begin\{(?:equation|align|eqnarray|gather|multline)\*?\}", cleaned)
            )
            total_words += en_words
            total_cjk += cjk_chars
            total_figures += fig_cnt
            total_tables += tab_cnt
            total_equations += eq_cnt

            stats_per_file.append(
                {
                    "path": tpath,
                    "lines": len(raw_text.splitlines()),
                    "en_words": en_words,
                    "cjk_chars": cjk_chars,
                    "figures": fig_cnt,
                    "tables": tab_cnt,
                    "equations": eq_cnt,
                }
            )

            for command in commands:
                idx = bisect_left(breaks, command.start) + 1
                location = f"{tpath}:L{idx}"
                name, arg = command.name, command.argument.strip()
                if name in sections_names:
                    sections.append({"file": tpath, "line": idx, "level": name, "title": arg})
                elif name.startswith("cite") or name == "nocite":
                    for key in map(str.strip, arg.split(",")):
                        if key == "*" and name == "nocite":
                            cites_all = True
                        elif key:
                            cited_keys.setdefault(key, []).append(location)
                elif name == "label" and arg:
                    labels.setdefault(arg, []).append(location)
                elif name in ref_names:
                    for key in map(str.strip, arg.split(",")):
                        if key:
                            refs.setdefault(key, []).append(location)
                elif name == "includegraphics" and arg:
                    candidates = [arg]
                    if "." not in arg.rsplit("/", 1)[-1]:
                        candidates.extend(
                            f"{arg}{ext}" for ext in (".pdf", ".png", ".jpg", ".jpeg", ".eps")
                        )
                    parent_dir = tpath.rpartition("/")[0]
                    if parent_dir:
                        candidates.extend(
                            f"{parent_dir}/{candidate}" for candidate in list(candidates)
                        )
                    exists = any(
                        candidate.removeprefix("./") in file_paths for candidate in candidates
                    )
                    graphics_refs.append(
                        {"file": tpath, "line": idx, "target": arg, "exists": exists}
                    )
            for idx, line in enumerate(cleaned.splitlines(), start=1):
                if len(placeholders) < 25 and todo_re.search(line):
                    placeholders.append({"file": tpath, "line": idx, "text": line.strip()[:120]})

        undefined_citations = [
            {"key": k, "locations": locs[:5]}
            for k, locs in sorted(cited_keys.items())
            if k not in bib_keys
        ]
        unused_bib_entries = (
            [] if cites_all else [k for k in sorted(bib_keys) if k not in cited_keys]
        )
        undefined_refs = [
            {"label": rk, "locations": locs[:5]}
            for rk, locs in sorted(refs.items())
            if rk not in labels
        ]
        duplicate_labels = [
            {"label": lk, "locations": locs} for lk, locs in sorted(labels.items()) if len(locs) > 1
        ]
        missing_figures = [g for g in graphics_refs if not g["exists"]]
        open_comments = [c for c in comments if c.status == "open"]

        return {
            "summary": {
                "tex_file_count": len(tex_files),
                "bib_file_count": len(bib_files),
                "total_en_words": total_words,
                "total_cjk_chars": total_cjk,
                "total_figures": total_figures,
                "total_tables": total_tables,
                "total_equations": total_equations,
                "defined_bib_keys": len(bib_keys),
                "cited_keys_count": len(cited_keys),
                "defined_labels_count": len(labels),
                "open_review_count": len(open_comments),
                "uses_aa_class": uses_aa_class,
                "has_abstract": has_abstract,
            },
            "files": stats_per_file,
            "outline": sections[:60],
            "issues": {
                "undefined_citations": undefined_citations[:30],
                "unused_bib_entries": unused_bib_entries[:30],
                "duplicate_bib_keys": duplicate_bib_keys[:20],
                "undefined_refs": undefined_refs[:30],
                "duplicate_labels": duplicate_labels[:20],
                "missing_figures": missing_figures[:20],
                "placeholders": placeholders[:25],
            },
        }

    # ------------------------------------------------------------------
    # Persistent Per-(Paper, User) AI Conversation Threads (atomic JSON)
    # ------------------------------------------------------------------

    def _ai_thread_path(self, paper_id: UUID, user_id: str) -> Path:
        safe_uid = re.sub(r"[^A-Za-z0-9_-]", "_", str(user_id))
        return self.root / "ai_threads" / str(paper_id) / f"{safe_uid}.json"

    def _read_ai_thread(self, path: Path, paper_id: UUID) -> PaperAiThreadResponse:
        try:
            payload = json.loads(path.read_bytes())
            thread = PaperAiThreadResponse.model_validate(payload)
            if cleared_at := payload.get("_cleared_at"):
                thread._cleared_at = datetime.fromisoformat(cleared_at)
            return thread
        except (FileNotFoundError, ValueError):
            return PaperAiThreadResponse(paper_id=paper_id, messages=[])

    def _lock_ai_thread(self, db, paper_id: UUID, user: dict[str, Any]) -> Path:
        self.require_access(db, paper_id, user)
        db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 68013))",
            (f"{paper_id}:{user['id']}",),
        )
        return self._ai_thread_path(paper_id, user["id"])

    def load_ai_thread(self, paper_id: UUID, user: dict[str, Any]) -> PaperAiThreadResponse:
        with self.auth.connect() as db:
            self.require_access(db, paper_id, user)
        return self._read_ai_thread(self._ai_thread_path(paper_id, user["id"]), paper_id)

    def _write_ai_thread(
        self, target: Path, thread: PaperAiThreadResponse
    ) -> PaperAiThreadResponse:
        if len(thread.messages) > 60:
            thread = thread.model_copy(update={"messages": thread.messages[-60:]})
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = thread.model_dump(mode="json")
        if thread._cleared_at is not None:
            payload["_cleared_at"] = thread._cleared_at.isoformat()
        tmp_path = None
        try:
            with NamedTemporaryFile(dir=target.parent, delete=False, prefix=".aithread-") as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, target)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
        return thread

    def save_ai_thread(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        thread: PaperAiThreadResponse,
    ) -> PaperAiThreadResponse:
        with self.auth.connect() as db:
            target = self._lock_ai_thread(db, paper_id, user)
            return self._write_ai_thread(target, thread)

    def append_ai_turn(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        user_message: PaperAiMessage,
        assistant_message: PaperAiMessage,
        *,
        started_at: datetime,
    ) -> PaperAiThreadResponse:
        with self.auth.connect() as db:
            target = self._lock_ai_thread(db, paper_id, user)
            current = self._read_ai_thread(target, paper_id)
            if current._cleared_at is not None and current._cleared_at > started_at:
                raise ServiceError(
                    409, "paper_ai_thread_cleared", "本轮回复生成期间对话已清空，请重新发送。"
                )
            updated = PaperAiThreadResponse(
                paper_id=paper_id,
                last_model=assistant_message.model,
                updated_at=datetime.now(UTC),
                messages=[*current.messages, user_message, assistant_message],
            )
            updated._cleared_at = current._cleared_at
            return self._write_ai_thread(target, updated)

    def clear_ai_thread(self, paper_id: UUID, user: dict[str, Any]) -> PaperAiThreadResponse:
        with self.auth.connect() as db:
            target = self._lock_ai_thread(db, paper_id, user)
            cleared_at = datetime.now(UTC)
            thread = PaperAiThreadResponse(paper_id=paper_id, updated_at=cleared_at)
            thread._cleared_at = cleared_at
            return self._write_ai_thread(target, thread)

    def mark_ai_action_applied(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        action_id: str,
        applied_mode: str,
    ) -> None:
        with self.auth.connect() as db:
            target = self._lock_ai_thread(db, paper_id, user)
            thread = self._read_ai_thread(target, paper_id)
            for message in thread.messages:
                for action in message.actions:
                    if action.id == action_id:
                        action.applied = True
                        action.applied_mode = applied_mode
                        self._write_ai_thread(target, thread)
                        return

    def record_paper_ai_usage(
        self,
        paper_id: UUID,
        actor_id: str,
        *,
        model: str,
        ok: bool,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        total_tokens: int | None = None,
        simbad_queries: int = 0,
        ads_queries: int = 0,
    ) -> None:
        """Persist non-sensitive Paper AI model & token telemetry for account usage accounting."""
        detail: dict[str, Any] = {
            "model": (model or "").strip() or "未记录模型",
            "ok": bool(ok),
            "simbad_queries": max(0, int(simbad_queries)),
            "ads_queries": max(0, int(ads_queries)),
        }
        if isinstance(input_tokens, int) and input_tokens >= 0:
            detail["input_tokens"] = input_tokens
        if isinstance(output_tokens, int) and output_tokens >= 0:
            detail["output_tokens"] = output_tokens
        if isinstance(total_tokens, int) and total_tokens >= 0:
            detail["total_tokens"] = total_tokens
        with self.auth.connect() as db:
            self._ensure_installed(db)
            self._audit(db, paper_id, actor_id, "paper_ai_turn", detail)
