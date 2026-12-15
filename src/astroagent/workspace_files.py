"""V2.7 M3 managed project & conversation file workspace with versioning, diff, and locking."""

from __future__ import annotations

import difflib
import hashlib
import json
import mimetypes
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from astroagent.agent_schema import install_v27_tenant
from astroagent.errors import ServiceError
from astroagent.workspace_schemas import (
    CANONICAL_WORKSPACE_FOLDERS,
    WorkspaceAuthorKind,
    WorkspaceCopyToProjectResponse,
    WorkspaceFileDetailResponse,
    WorkspaceFileDiffResponse,
    WorkspaceFileItem,
    WorkspaceFileVersionInfo,
    WorkspaceScopeKind,
    WorkspaceSearchMatch,
    WorkspaceSearchResponse,
    WorkspaceTreeResponse,
)

MAX_INLINE_TEXT_BYTES = 512 * 1024
MAX_WORKSPACE_FILE_BYTES = 16 * 1024 * 1024
_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._\-\u4e00-\u9fff ()\[\]+]+$")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def normalize_workspace_path(raw: str) -> str:
    """Strictly validate and normalize relative workspace path, rejecting traversal."""
    if not isinstance(raw, str):
        raise ServiceError(422, "workspace_invalid_path", "文件路径无效。")
    cleaned = raw.strip().replace("\\", "/")
    if not cleaned or cleaned.startswith("/") or "\x00" in cleaned:
        raise ServiceError(422, "workspace_invalid_path", "路径必须为合法相对路径。")
    if len(cleaned) > 240:
        raise ServiceError(422, "workspace_invalid_path", "文件路径过长。")
    parts = [p for p in cleaned.split("/") if p]
    if not parts:
        raise ServiceError(422, "workspace_invalid_path", "文件路径不能为空。")
    for part in parts:
        if part in (".", "..") or part.startswith("~") or not _SEGMENT_RE.fullmatch(part):
            raise ServiceError(
                422, "workspace_invalid_path", f"路径段「{part}」包含不允许的字符或越界引用。"
            )
    return "/".join(parts)


def _guess_mime(path: str, explicit: str | None = None) -> str:
    if explicit and explicit.strip():
        return explicit.strip()[:120]
    ext = Path(path).suffix.lower()
    custom = {
        ".md": "text/markdown",
        ".py": "text/x-python",
        ".r": "text/x-r",
        ".f90": "text/x-fortran",
        ".f95": "text/x-fortran",
        ".c": "text/x-c",
        ".cpp": "text/x-c++",
        ".h": "text/x-c",
        ".adql": "application/sql",
        ".sql": "application/sql",
        ".ipynb": "application/x-ipynb+json",
        ".bib": "application/x-bibtex",
        ".tex": "application/x-tex",
        ".json": "application/json",
        ".csv": "text/csv",
        ".ecsv": "text/plain",
        ".plt": "text/plain",
    }
    if ext in custom:
        return custom[ext]
    guessed, _ = mimetypes.guess_type(path)
    return guessed or "text/plain"


def _protected_info(path: str) -> tuple[bool, str]:
    lower = path.lower()
    if lower == "agents.md":
        return False, "project_policy"
    if lower.startswith("data/raw/"):
        return True, "raw_data"
    if lower.startswith("manuscript/"):
        return False, "manuscript"
    return False, ""


def _compute_diff(before: str, after: str, path: str) -> tuple[str, int, int]:
    diff_lines = list(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            n=3,
        )
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    return "".join(diff_lines), added, removed


class WorkspaceFileService:
    """Tenant-scoped versioned file store for projects and standalone conversations."""

    def __init__(self, conversation_service) -> None:
        self.service = conversation_service
        self.repository = conversation_service.repository
        self.blob_dir = Path(conversation_service.repository.settings.data_dir) / "workspace_blobs"

    def _ensure_ready(self, db) -> None:
        if db.execute("SELECT to_regclass('workspace_files')").fetchone()[0] is None:
            install_v27_tenant(db)

    def _assert_scope(self, scope_kind: WorkspaceScopeKind, scope_id: str) -> None:
        if scope_kind == "project":
            with self.repository.connection() as db:
                row = db.execute("SELECT id FROM projects WHERE id=?", (scope_id,)).fetchone()
                if not row:
                    raise ServiceError(404, "project_not_found", "找不到该项目。")
        else:
            self.repository.detail(scope_id)

    def _write_blob(self, sha256: str, raw: bytes) -> str:
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        key = f"{sha256[:2]}/{sha256}"
        target = self.blob_dir / sha256[:2] / sha256
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(raw)
            tmp.replace(target)
        return key

    def _read_version_text(self, row) -> tuple[str, bool]:
        if row["content_text"] is not None:
            return str(row["content_text"]), False
        blob_key = row["blob_key"]
        if blob_key:
            path = self.blob_dir / blob_key
            if path.exists():
                raw = path.read_bytes()
                try:
                    return raw.decode("utf-8"), False
                except UnicodeDecodeError:
                    return "", True
        return "", False

    def _row_to_item(self, frow, vrow) -> WorkspaceFileItem:
        ro, prot = _protected_info(frow["path"])
        return WorkspaceFileItem(
            id=frow["id"],
            scope_kind=frow["scope_kind"],
            scope_id=frow["scope_id"],
            path=frow["path"],
            current_version=int(frow["current_version"]),
            sha256=vrow["sha256"] if vrow else "",
            size_bytes=int(vrow["size_bytes"] or 0) if vrow else 0,
            mime_type=vrow["mime_type"] if vrow else "text/plain",
            read_only=ro,
            protected_kind=prot,
            author_kind=(vrow["author_kind"] if vrow else "user"),
            run_id=vrow["run_id"] if vrow else None,
            step_id=vrow["step_id"] if vrow else None,
            updated_at=frow["updated_at"],
            created_at=frow["created_at"],
        )

    def _row_to_ver(self, vrow) -> WorkspaceFileVersionInfo:
        rec = _loads(vrow["record"], {})
        return WorkspaceFileVersionInfo(
            id=vrow["id"],
            version=int(vrow["version"]),
            base_version=int(vrow["base_version"]),
            sha256=vrow["sha256"],
            size_bytes=int(vrow["size_bytes"] or 0),
            mime_type=vrow["mime_type"],
            run_id=vrow["run_id"],
            step_id=vrow["step_id"],
            author_kind=vrow["author_kind"],
            author_id=vrow["author_id"],
            added_lines=int(rec.get("added_lines") or 0),
            removed_lines=int(rec.get("removed_lines") or 0),
            summary=str(rec.get("summary") or ""),
            created_at=vrow["created_at"],
        )

    def list_tree(self, scope_kind: WorkspaceScopeKind, scope_id: str) -> WorkspaceTreeResponse:
        self._assert_scope(scope_kind, scope_id)
        with self.repository.connection() as db:
            self._ensure_ready(db)
            frows = db.execute(
                "SELECT * FROM workspace_files WHERE scope_kind=? AND scope_id=? AND NOT deleted "
                "ORDER BY path ASC",
                (scope_kind, scope_id),
            ).fetchall()
            items: list[WorkspaceFileItem] = []
            for fr in frows:
                vr = db.execute(
                    "SELECT * FROM workspace_file_versions WHERE file_id=? AND version=?",
                    (fr["id"], int(fr["current_version"])),
                ).fetchone()
                items.append(self._row_to_item(fr, vr))
        return WorkspaceTreeResponse(
            scope_kind=scope_kind,
            scope_id=scope_id,
            folders=list(CANONICAL_WORKSPACE_FOLDERS),
            files=items,
        )

    def get_file(
        self,
        scope_kind: WorkspaceScopeKind,
        scope_id: str,
        file_id: str,
        *,
        version: int | None = None,
        start_line: int | None = None,
        end_line: int | None = None,
        full_text: bool = False,
    ) -> WorkspaceFileDetailResponse:
        self._assert_scope(scope_kind, scope_id)
        with self.repository.connection() as db:
            self._ensure_ready(db)
            fr = db.execute(
                "SELECT * FROM workspace_files WHERE id=? AND scope_kind=? AND scope_id=? "
                "AND NOT deleted",
                (file_id, scope_kind, scope_id),
            ).fetchone()
            if not fr:
                raise ServiceError(404, "workspace_file_not_found", "找不到该工作区文件。")
            target_ver = version if version is not None else int(fr["current_version"])
            vrows = db.execute(
                "SELECT * FROM workspace_file_versions WHERE file_id=? ORDER BY version DESC",
                (file_id,),
            ).fetchall()
            current_vrow = next(
                (v for v in vrows if int(v["version"]) == int(fr["current_version"])), None
            )
            chosen = next((v for v in vrows if int(v["version"]) == target_ver), None)
            if not chosen:
                raise ServiceError(404, "workspace_version_not_found", "找不到指定的文件版本。")
            text, is_binary = self._read_version_text(chosen)
            lines = text.splitlines()
            total_lines = len(lines)
            s_line = max(1, int(start_line or 1))
            e_line = min(total_lines, int(end_line)) if end_line else total_lines
            truncated = False
            if full_text:
                if (
                    is_binary
                    or hashlib.sha256(text.encode("utf-8")).hexdigest() != chosen["sha256"]
                ):
                    raise ServiceError(409, "workspace_version_invalid", "无法完整读取该版本。")
                rendered = text
            elif not is_binary and total_lines > 0:
                sliced = lines[s_line - 1 : e_line]
                if len(sliced) > 1000 and end_line is None:
                    sliced = sliced[:1000]
                    e_line = s_line + len(sliced) - 1
                    truncated = True
                rendered = "\n".join(sliced)
            else:
                rendered = text
                e_line = total_lines
            return WorkspaceFileDetailResponse(
                file=self._row_to_item(fr, current_vrow),
                version=target_ver,
                content=rendered,
                binary=is_binary,
                total_lines=total_lines,
                start_line=s_line,
                end_line=e_line,
                truncated=truncated,
                versions=[self._row_to_ver(v) for v in vrows],
            )

    def write_file(
        self,
        scope_kind: WorkspaceScopeKind,
        scope_id: str,
        *,
        path: str,
        content: str,
        expected_version: int | None = None,
        mime_type: str | None = None,
        summary: str = "",
        author_kind: WorkspaceAuthorKind = "user",
        author_id: str | None = None,
        run_id: str | None = None,
        step_id: str | None = None,
    ) -> tuple[WorkspaceFileItem, WorkspaceFileDiffResponse]:
        self._assert_scope(scope_kind, scope_id)
        norm_path = normalize_workspace_path(path)
        ro, prot = _protected_info(norm_path)
        if prot == "project_policy" and author_kind == "agent":
            raise ServiceError(
                403,
                "workspace_protected_path",
                "AGENTS.md 项目研究规范仅可由授权用户维护，Agent 不可修改。",
            )
        raw_bytes = content.encode("utf-8")
        if len(raw_bytes) > MAX_WORKSPACE_FILE_BYTES:
            raise ServiceError(413, "workspace_file_too_large", "工作区单文件超过 16 MiB 上限。")

        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        mime = _guess_mime(norm_path, mime_type)
        now = _now_iso()
        inline_text = content if len(raw_bytes) <= MAX_INLINE_TEXT_BYTES else None
        blob_key = None if inline_text is not None else self._write_blob(sha256, raw_bytes)

        with self.repository.connection() as db, self.repository.transaction(db):
            self._ensure_ready(db)
            existing = db.execute(
                "SELECT * FROM workspace_files WH"
                "ERE scope_kind=? AND scope_id=? "
                "AND path=? FOR UPDATE",
                (scope_kind, scope_id, norm_path),
            ).fetchone()
            if existing and not existing["deleted"]:
                cur_ver = int(existing["current_version"])
                if ro and author_kind == "agent":
                    raise ServiceError(
                        403,
                        "workspace_raw_readonly",
                        "data/raw/ 下的原始数据为只读，请将派生结果写入 data/processed/。",
                    )
                if expected_version is not None and expected_version != cur_ver:
                    raise ServiceError(
                        409,
                        "workspace_version_conflict",
                        (
                            f"文件「{norm_path}」已更新至 v{cur_ver}"
                            f"（基准为 v{expected_version}），存在并发修改冲突。"
                        ),
                    )
                prev_vrow = db.execute(
                    "SELECT * FROM workspace_file_versions WHERE file_id=? AND version=?",
                    (existing["id"], cur_ver),
                ).fetchone()
                prev_text, _ = self._read_version_text(prev_vrow) if prev_vrow else ("", False)
                file_id = existing["id"]
                next_ver = cur_ver + 1
                base_ver = cur_ver
                db.execute(
                    "UPDATE workspace_files SET current_version=?, updated_at=? WHERE id=?",
                    (next_ver, now, file_id),
                )
            else:
                if expected_version not in (None, 0):
                    raise ServiceError(
                        409,
                        "workspace_version_conflict",
                        f"文件「{norm_path}」尚不存在，无法基于 v{expected_version} 提交。",
                    )
                prev_text = ""
                file_id = existing["id"] if existing else str(uuid4())
                next_ver = (int(existing["current_version"]) + 1) if existing else 1
                base_ver = int(existing["current_version"]) if existing else 0
                if existing:
                    db.execute(
                        "UPDATE workspace_files SET current_version=?, deleted=FALSE, updated_at=? "
                        "WHERE id=?",
                        (next_ver, now, file_id),
                    )
                else:
                    db.execute(
                        """
                        INSERT INTO workspace_files (
                            id, scope_kind, scope_id, path, current_version, deleted,
                            record, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, 1, FALSE, ?, ?, ?)
                        """,
                        (file_id, scope_kind, scope_id, norm_path, _dumps({}), now, now),
                    )

            diff_text, added, removed = _compute_diff(prev_text, content, norm_path)
            ver_id = str(uuid4())
            vrec = {
                "summary": summary[:240],
                "added_lines": added,
                "removed_lines": removed,
            }
            db.execute(
                "\n                INSERT INTO wor"
                "kspace_file_versions (\n         "
                "           id, file_id, version,"
                " base_version, sha256, size_byte"
                "s, mime_type,\n                  "
                "  run_id, step_id, author_kind, "
                "author_id, record, content_text,"
                " blob_key, created_at\n          "
                "      ) VALUES (?, ?, ?, ?, ?, ?"
                ", ?, ?, ?, ?, ?, ?, ?, ?, ?)\n   "
                "             ",
                (
                    ver_id,
                    file_id,
                    next_ver,
                    base_ver,
                    sha256,
                    len(raw_bytes),
                    mime,
                    run_id,
                    step_id,
                    author_kind,
                    author_id,
                    _dumps(vrec),
                    inline_text,
                    blob_key,
                    now,
                ),
            )
            frow = db.execute("SELECT * FROM workspace_files WHERE id=?", (file_id,)).fetchone()
            vrow = db.execute(
                "SELECT * FROM workspace_file_versions WHERE id=?", (ver_id,)
            ).fetchone()
            item = self._row_to_item(frow, vrow)
            diff_resp = WorkspaceFileDiffResponse(
                file_id=file_id,
                path=norm_path,
                from_version=base_ver,
                to_version=next_ver,
                added_lines=added,
                removed_lines=removed,
                diff_text=diff_text,
            )
        if run_id and getattr(self.service, "runs", None) is not None:
            try:
                self.service.runs.store.record_artifact(
                    run_id,
                    kind="diff",
                    title=f"{norm_path} (v{next_ver})",
                    path=norm_path,
                    step_id=step_id,
                    version=next_ver,
                    mime_type=mime,
                    content_bytes=raw_bytes,
                    diff_text=diff_text,
                    before_content=prev_text,
                    after_content=content,
                    added_lines=added,
                    removed_lines=removed,
                    source_ref={"type": "workspace", "file_id": item.id},
                    changed=base_ver > 0,
                )
            except Exception:
                pass
        return item, diff_resp

    def patch_file(
        self,
        scope_kind: WorkspaceScopeKind,
        scope_id: str,
        file_id: str,
        *,
        expected_version: int,
        old_text: str,
        new_text: str,
        summary: str = "",
        author_kind: WorkspaceAuthorKind = "user",
        author_id: str | None = None,
        run_id: str | None = None,
        step_id: str | None = None,
    ) -> tuple[WorkspaceFileItem, WorkspaceFileDiffResponse]:
        detail = self.get_file(scope_kind, scope_id, file_id)
        if detail.file.current_version != expected_version:
            raise ServiceError(
                409,
                "workspace_version_conflict",
                (
                    f"文件「{detail.file.path}」已更新至 v{detail.file.current_version}"
                    "，请先合并差异。"
                ),
            )
        if old_text not in detail.content:
            raise ServiceError(409, "workspace_patch_mismatch", "待替换文本与当前版本内容不匹配。")
        updated = detail.content.replace(old_text, new_text, 1)
        return self.write_file(
            scope_kind,
            scope_id,
            path=detail.file.path,
            content=updated,
            expected_version=expected_version,
            mime_type=detail.file.mime_type,
            summary=summary or "应用差异补丁",
            author_kind=author_kind,
            author_id=author_id,
            run_id=run_id,
            step_id=step_id,
        )

    def diff_versions(
        self,
        scope_kind: WorkspaceScopeKind,
        scope_id: str,
        file_id: str,
        *,
        from_version: int,
        to_version: int,
    ) -> WorkspaceFileDiffResponse:
        self._assert_scope(scope_kind, scope_id)
        with self.repository.connection() as db:
            self._ensure_ready(db)
            fr = db.execute(
                "SELECT * FROM workspace_files WHERE id=? AND scope_kind=? AND scope_id=?",
                (file_id, scope_kind, scope_id),
            ).fetchone()
            if not fr:
                raise ServiceError(404, "workspace_file_not_found", "找不到该工作区文件。")
            v_from = (
                db.execute(
                    "SELECT * FROM workspace_file_versions WHERE file_id=? AND version=?",
                    (file_id, from_version),
                ).fetchone()
                if from_version > 0
                else None
            )
            v_to = db.execute(
                "SELECT * FROM workspace_file_versions WHERE file_id=? AND version=?",
                (file_id, to_version),
            ).fetchone()
            if not v_to:
                raise ServiceError(404, "workspace_version_not_found", "找不到目标版本。")
            text_a, _ = self._read_version_text(v_from) if v_from else ("", False)
            text_b, _ = self._read_version_text(v_to)
            dtext, added, removed = _compute_diff(text_a, text_b, fr["path"])
            return WorkspaceFileDiffResponse(
                file_id=file_id,
                path=fr["path"],
                from_version=from_version,
                to_version=to_version,
                added_lines=added,
                removed_lines=removed,
                diff_text=dtext,
            )

    def restore_version(
        self,
        scope_kind: WorkspaceScopeKind,
        scope_id: str,
        file_id: str,
        *,
        target_version: int,
        expected_version: int | None = None,
        summary: str = "",
        author_kind: WorkspaceAuthorKind = "user",
        author_id: str | None = None,
        run_id: str | None = None,
        step_id: str | None = None,
    ) -> tuple[WorkspaceFileItem, WorkspaceFileDiffResponse]:
        current = self.get_file(scope_kind, scope_id, file_id)
        # Restores must preserve line endings and content beyond the preview limit.
        old = self.get_file(scope_kind, scope_id, file_id, version=target_version, full_text=True)
        return self.write_file(
            scope_kind,
            scope_id,
            path=current.file.path,
            content=old.content,
            expected_version=(
                expected_version if expected_version is not None else current.file.current_version
            ),
            mime_type=current.file.mime_type,
            summary=summary or f"恢复自 v{target_version}",
            author_kind=author_kind,
            author_id=author_id,
            run_id=run_id,
            step_id=step_id,
        )

    def search(
        self, scope_kind: WorkspaceScopeKind, scope_id: str, query: str
    ) -> WorkspaceSearchResponse:
        self._assert_scope(scope_kind, scope_id)
        term = query.strip().lower()
        if not term:
            return WorkspaceSearchResponse(query=query, matches=[])
        matches: list[WorkspaceSearchMatch] = []
        tree = self.list_tree(scope_kind, scope_id)
        for item in tree.files:
            if term in item.path.lower():
                matches.append(
                    WorkspaceSearchMatch(
                        file_id=item.id,
                        path=item.path,
                        version=item.current_version,
                        line_number=0,
                        excerpt=item.path,
                    )
                )
            detail = self.get_file(scope_kind, scope_id, item.id)
            if detail.binary:
                continue
            for idx, line in enumerate(detail.content.splitlines(), start=1):
                if term in line.lower():
                    matches.append(
                        WorkspaceSearchMatch(
                            file_id=item.id,
                            path=item.path,
                            version=item.current_version,
                            line_number=idx,
                            excerpt=line.strip()[:220],
                        )
                    )
                    if len(matches) >= 80:
                        return WorkspaceSearchResponse(query=query, matches=matches)
        return WorkspaceSearchResponse(query=query, matches=matches)

    def copy_conversation_to_project(
        self,
        conversation_id: str,
        target_project_id: str,
        *,
        file_ids: list[str] | None = None,
        author_id: str | None = None,
    ) -> WorkspaceCopyToProjectResponse:
        """Copy standalone conversation workspace files to a project without moving conversation."""
        self._assert_scope("conversation", conversation_id)
        self._assert_scope("project", target_project_id)
        src_tree = self.list_tree("conversation", conversation_id)
        chosen = (
            [f for f in src_tree.files if f.id in set(file_ids)]
            if file_ids
            else list(src_tree.files)
        )
        copied_paths: list[str] = []
        for item in chosen:
            detail = self.get_file("conversation", conversation_id, item.id)
            self.write_file(
                "project",
                target_project_id,
                path=item.path,
                content=detail.content,
                mime_type=item.mime_type,
                summary=f"从会话临时空间复制（原 v{item.current_version}）",
                author_kind="user",
                author_id=author_id,
            )
            copied_paths.append(item.path)
        return WorkspaceCopyToProjectResponse(
            target_project_id=target_project_id,
            copied_count=len(copied_paths),
            copied_paths=copied_paths,
        )

    def execute_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        project_id: str | None,
        conversation_id: str,
        run_id: str,
        step_id: str | None = None,
    ) -> dict[str, Any]:
        scope_kind: WorkspaceScopeKind = "project" if project_id else "conversation"
        scope_id = project_id or conversation_id
        if tool_name == "workspace_list_files":
            tree = self.list_tree(scope_kind, scope_id)
            prefix = str(args.get("prefix") or "").strip().lstrip("/")
            files = [f for f in tree.files if not prefix or f.path.startswith(prefix)]
            return {
                "status": "success",
                "scope": scope_kind,
                "folders": tree.folders,
                "files": [
                    {
                        "id": f.id,
                        "path": f.path,
                        "version": f.current_version,
                        "size_bytes": f.size_bytes,
                        "sha256": f.sha256[:12],
                    }
                    for f in files
                ],
            }
        if tool_name == "workspace_read_file":
            path = args.get("path")
            fid = args.get("file_id")
            if not fid and path:
                norm = normalize_workspace_path(str(path))
                tree = self.list_tree(scope_kind, scope_id)
                match = next((f for f in tree.files if f.path == norm), None)
                if not match:
                    raise ServiceError(404, "workspace_file_not_found", f"找不到文件 {norm}。")
                fid = match.id
            detail = self.get_file(
                scope_kind,
                scope_id,
                str(fid),
                version=args.get("version"),
                start_line=args.get("start_line"),
                end_line=args.get("end_line"),
            )
            return {
                "status": "success",
                "file_id": detail.file.id,
                "path": detail.file.path,
                "version": detail.version,
                "start_line": detail.start_line,
                "end_line": detail.end_line,
                "total_lines": detail.total_lines,
                "content": detail.content[:24000],
            }
        if tool_name == "workspace_search_files":
            res = self.search(scope_kind, scope_id, str(args.get("query") or ""))
            return {
                "status": "success",
                "matches": [m.model_dump(mode="json") for m in res.matches[:30]],
            }
        if tool_name in ("workspace_create_file", "workspace_edit_file"):
            item, diff = self.write_file(
                scope_kind,
                scope_id,
                path=str(args.get("path") or ""),
                content=str(args.get("content") or ""),
                expected_version=args.get("expected_version"),
                summary=str(args.get("summary") or "Agent 写入文件"),
                author_kind="agent",
                run_id=run_id,
                step_id=step_id,
            )
            return {
                "status": "success",
                "file_id": item.id,
                "path": item.path,
                "version": item.current_version,
                "sha256": item.sha256,
                "added_lines": diff.added_lines,
                "removed_lines": diff.removed_lines,
            }
        if tool_name == "workspace_apply_patch":
            fid = args.get("file_id")
            path = args.get("path")
            if not fid and path:
                norm = normalize_workspace_path(str(path))
                tree = self.list_tree(scope_kind, scope_id)
                match = next((f for f in tree.files if f.path == norm), None)
                if not match:
                    raise ServiceError(404, "workspace_file_not_found", f"找不到文件 {norm}。")
                fid = match.id
            item, diff = self.patch_file(
                scope_kind,
                scope_id,
                str(fid or ""),
                expected_version=int(args.get("expected_version") or 1),
                old_text=str(args.get("old_text") or ""),
                new_text=str(args.get("new_text") or ""),
                summary=str(args.get("summary") or "Agent 应用补丁"),
                author_kind="agent",
                run_id=run_id,
                step_id=step_id,
            )
            return {
                "status": "success",
                "file_id": item.id,
                "path": item.path,
                "version": item.current_version,
                "added_lines": diff.added_lines,
                "removed_lines": diff.removed_lines,
            }
        if tool_name == "workspace_file_diff":
            diff = self.diff_versions(
                scope_kind,
                scope_id,
                str(args.get("file_id") or ""),
                from_version=int(args.get("from_version") or 0),
                to_version=int(args.get("to_version") or 1),
            )
            return {"status": "success", **diff.model_dump(mode="json")}
        if tool_name == "workspace_restore_version":
            item, diff = self.restore_version(
                scope_kind,
                scope_id,
                str(args.get("file_id") or ""),
                target_version=int(args.get("target_version") or 1),
                expected_version=args.get("expected_version"),
                author_kind="agent",
                run_id=run_id,
                step_id=step_id,
            )
            return {
                "status": "success",
                "file_id": item.id,
                "path": item.path,
                "version": item.current_version,
                "added_lines": diff.added_lines,
                "removed_lines": diff.removed_lines,
            }
        raise ServiceError(400, "unsupported_workspace_tool", f"不支持的工作区工具：{tool_name}")
