"""Real-time Yjs CRDT collaboration hub with permission enforcement and instant revocation."""

from __future__ import annotations

import asyncio
import base64
import difflib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from weakref import WeakValueDictionary

from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool

from astroagent.errors import ServiceError
from astroagent.paper_schemas import (
    PaperCommentItem,
    PaperCompileJobSummary,
    PaperFileEntry,
    PaperSummary,
)
from astroagent.paper_store import PaperStore

LOGGER = logging.getLogger(__name__)

COLLAB_COLORS = (
    "#266450",
    "#2d62a3",
    "#8a5a19",
    "#783380",
    "#b0405a",
    "#1f7a8c",
    "#5c6b2d",
    "#a84a2a",
)
COMPACT_THRESHOLD = 40
MAX_YJS_UPDATE_BYTES = 2 * 1024 * 1024


def _load_pycrdt():
    try:
        import pycrdt

        return pycrdt
    except ImportError as exc:
        raise RuntimeError("pycrdt is required for server-side Yjs collaboration") from exc


def _pick_color(user_id: str) -> str:
    idx = sum(ord(ch) for ch in user_id) % len(COLLAB_COLORS)
    return COLLAB_COLORS[idx]


@dataclass(eq=False)
class ClientConnection:
    ws: WebSocket
    user_id: str
    username: str
    email: str
    avatar_url: str
    role: str
    can_download: bool
    color: str
    active_file_id: UUID | None = None
    cursor_line: int | None = None
    cursor_col: int | None = None
    selection_from: int | None = None
    selection_to: int | None = None
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send_json_safe(self, payload: dict[str, Any]) -> bool:
        try:
            async with self.send_lock:
                await self.ws.send_json(payload)
            return True
        except Exception:
            return False

    def presence_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "username": self.username,
            "email": self.email,
            "avatar_url": self.avatar_url,
            "role": self.role,
            "color": self.color,
            "active_file_id": str(self.active_file_id) if self.active_file_id else None,
            "cursor_line": self.cursor_line,
            "cursor_col": self.cursor_col,
            "selection_from": self.selection_from,
            "selection_to": self.selection_to,
        }


@dataclass
class FileDocState:
    paper_id: UUID
    file_id: UUID
    doc: Any
    ytext: Any
    seq: int = 0
    updates_since_compact: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class PaperCollabHub:
    """In-memory per-paper WebSocket rooms backed by PostgreSQL Yjs persistence."""

    def __init__(self, store: PaperStore):
        self.store = store
        self._rooms: dict[UUID, set[ClientConnection]] = {}
        self._docs: dict[tuple[UUID, UUID], FileDocState] = {}
        self._doc_init_locks: WeakValueDictionary[tuple[UUID, UUID], asyncio.Lock] = (
            WeakValueDictionary()
        )
        self._loop: asyncio.AbstractEventLoop | None = None

    def capture_loop(self) -> None:
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

    def _get_init_lock(self, key: tuple[UUID, UUID]) -> asyncio.Lock:
        lock = self._doc_init_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._doc_init_locks[key] = lock
        return lock

    async def _ensure_file_doc(self, paper_id: UUID, file_id: UUID) -> FileDocState | None:
        key = (paper_id, file_id)
        existing = self._docs.get(key)
        if existing is not None:
            return existing
        async with self._get_init_lock(key):
            existing = self._docs.get(key)
            if existing is not None:
                return existing
            loaded = await run_in_threadpool(self.store.load_file_yjs_state, paper_id, file_id)
            if loaded is None:
                return None
            pycrdt = _load_pycrdt()
            doc = pycrdt.Doc()
            ytext = doc.get("content", type=pycrdt.Text)
            raw_state = loaded["yjs_state"]
            updates = loaded["updates"]
            seq = loaded["yjs_seq"]
            if raw_state:
                doc.apply_update(raw_state)
                for _, blob in updates:
                    doc.apply_update(blob)
            else:
                initial_text = loaded["text_content"] or ""
                if initial_text:
                    with doc.transaction():
                        ytext += initial_text
                initial_state = doc.get_update()
                seq, _ = await run_in_threadpool(
                    self.store.persist_yjs_update,
                    paper_id,
                    file_id,
                    None,
                    update_blob=initial_state,
                    full_state=initial_state,
                    text_content=str(ytext),
                    compact=True,
                )
            state = FileDocState(
                paper_id=paper_id,
                file_id=file_id,
                doc=doc,
                ytext=ytext,
                seq=seq,
                updates_since_compact=len(updates),
            )
            self._docs[key] = state
            return state

    async def join(
        self,
        paper_id: UUID,
        ws: WebSocket,
        user: dict[str, Any],
        role: str,
        can_download: bool,
    ) -> ClientConnection:
        self.capture_loop()
        username = (user.get("username") or "").strip() or user["email_display"].split("@", 1)[0]
        avatar_at = user.get("avatar_updated_at")
        avatar_url = (
            f"/api/v1/auth/avatar?v={int(avatar_at.timestamp() * 1_000_000)}" if avatar_at else ""
        )
        conn = ClientConnection(
            ws=ws,
            user_id=user["id"],
            username=username,
            email=user["email_display"],
            avatar_url=avatar_url,
            role=role,
            can_download=can_download,
            color=_pick_color(user["id"]),
        )
        self._rooms.setdefault(paper_id, set()).add(conn)
        await conn.send_json_safe(
            {
                "type": "welcome",
                "paper_id": str(paper_id),
                "user_id": conn.user_id,
                "role": conn.role,
                "can_download": conn.can_download,
                "color": conn.color,
            }
        )
        await self.broadcast_presence(paper_id)
        return conn

    async def leave(self, paper_id: UUID, conn: ClientConnection) -> None:
        members = self._rooms.get(paper_id)
        if members and conn in members:
            members.discard(conn)
            if not members:
                self._rooms.pop(paper_id, None)
                # Evict cached docs for idle paper to reclaim memory
                self._evict_paper(paper_id)
            else:
                await self.broadcast_presence(paper_id)

    async def broadcast_presence(self, paper_id: UUID) -> None:
        members = list(self._rooms.get(paper_id, ()))
        if not members:
            return
        # Deduplicate per-user while keeping freshest active_file/cursor info
        payload = {
            "type": "presence",
            "paper_id": str(paper_id),
            "users": [c.presence_dict() for c in members],
        }
        await self._broadcast(paper_id, payload)

    async def _broadcast(
        self,
        paper_id: UUID,
        payload: dict[str, Any],
        *,
        exclude: ClientConnection | None = None,
        file_id: UUID | None = None,
    ) -> None:
        members = list(self._rooms.get(paper_id, ()))
        if not members:
            return
        dead: list[ClientConnection] = []
        for conn in members:
            if exclude is not None and conn is exclude:
                continue
            if file_id is not None and conn.active_file_id != file_id:
                continue
            ok = await conn.send_json_safe(payload)
            if not ok:
                dead.append(conn)
        for conn in dead:
            await self.leave(paper_id, conn)

    async def handle_open_file(
        self,
        paper_id: UUID,
        conn: ClientConnection,
        file_id: UUID,
        client_sv_b64: str | None = None,
    ) -> None:
        live = await run_in_threadpool(self.store.check_member_role, paper_id, conn.user_id)
        if live is None:
            await self.revoke_user(paper_id, conn.user_id)
            return
        state = await self._ensure_file_doc(paper_id, file_id)
        if state is None:
            await conn.send_json_safe(
                {"type": "error", "code": "paper_file_not_found", "message": "目标文本文件不存在。"}
            )
            return
        conn.active_file_id = file_id
        conn.cursor_line = None
        conn.cursor_col = None
        conn.selection_from = None
        conn.selection_to = None

        async with state.lock:
            server_sv = state.doc.get_state()
            if client_sv_b64:
                try:
                    client_sv = base64.b64decode(client_sv_b64)
                    diff_update = state.doc.get_update(client_sv)
                except Exception:
                    diff_update = state.doc.get_update()
            else:
                diff_update = state.doc.get_update()
            seq = state.seq

        await conn.send_json_safe(
            {
                "type": "sync_state",
                "file_id": str(file_id),
                "seq": seq,
                "state_vector": base64.b64encode(server_sv).decode("ascii"),
                "update": base64.b64encode(diff_update).decode("ascii"),
                "saved_at": datetime.now(UTC).isoformat(),
            }
        )
        await self.broadcast_presence(paper_id)

    async def handle_yjs_update(
        self,
        paper_id: UUID,
        conn: ClientConnection,
        file_id: UUID,
        update_b64: str,
        client_ack_id: str | None = None,
    ) -> None:
        # Re-verify live role on every write!
        live = await run_in_threadpool(self.store.check_member_role, paper_id, conn.user_id)
        if live is None:
            await self.revoke_user(paper_id, conn.user_id)
            return
        live_role, live_dl = live
        conn.role = live_role
        conn.can_download = live_dl
        if live_role not in {"owner", "editor"}:
            await conn.send_json_safe(
                {
                    "type": "error",
                    "code": "paper_read_only",
                    "message": "当前角色为审阅者，无权直接修改论文正文。",
                    "client_ack_id": client_ack_id,
                }
            )
            return

        try:
            update_bytes = base64.b64decode(update_b64)
        except Exception:
            await conn.send_json_safe(
                {"type": "error", "code": "invalid_yjs_update", "message": "同步更新格式无效。"}
            )
            return
        if not update_bytes or len(update_bytes) > MAX_YJS_UPDATE_BYTES:
            await conn.send_json_safe(
                {
                    "type": "error",
                    "code": "yjs_update_too_large",
                    "message": "单次协同更新超出大小上限。",
                }
            )
            return

        state = await self._ensure_file_doc(paper_id, file_id)
        if state is None:
            await conn.send_json_safe(
                {
                    "type": "error",
                    "code": "paper_file_not_found",
                    "message": "目标文件已被删除或移动。",
                }
            )
            return

        try:
            async with state.lock:
                # Match server edits: publish the new CRDT state only after the DB commits.
                pycrdt = _load_pycrdt()
                doc = pycrdt.Doc()
                doc.apply_update(state.doc.get_update())
                try:
                    doc.apply_update(update_bytes)
                except Exception as exc:
                    raise ServiceError(422, "invalid_yjs_update", "无法合并此协同更新。") from exc
                ytext = doc.get("content", type=pycrdt.Text)
                updates = state.updates_since_compact + 1
                should_compact = updates >= COMPACT_THRESHOLD
                next_seq, _ = await run_in_threadpool(
                    self.store.persist_yjs_update,
                    paper_id,
                    file_id,
                    conn.user_id,
                    update_blob=update_bytes,
                    full_state=doc.get_update(),
                    text_content=str(ytext),
                    compact=should_compact,
                    expected_seq=state.seq,
                    write_user={"id": conn.user_id},
                )
                state.doc = doc
                state.ytext = ytext
                state.seq = next_seq
                state.updates_since_compact = 0 if should_compact else updates
        except ServiceError as exc:
            await conn.send_json_safe(
                {
                    "type": "error",
                    "code": exc.error.code,
                    "message": exc.error.message,
                    "client_ack_id": client_ack_id,
                }
            )
            return
        except Exception:
            LOGGER.exception("Could not save paper collaboration update")
            await conn.send_json_safe(
                {
                    "type": "error",
                    "code": "paper_save_failed",
                    "message": "未能保存协同修改，请保留当前编辑内容并重试。",
                    "client_ack_id": client_ack_id,
                }
            )
            return

        saved_at = datetime.now(UTC).isoformat()
        await conn.send_json_safe(
            {
                "type": "save_ack",
                "file_id": str(file_id),
                "seq": next_seq,
                "client_ack_id": client_ack_id,
                "saved_at": saved_at,
            }
        )
        await self._broadcast(
            paper_id,
            {
                "type": "yjs_update",
                "file_id": str(file_id),
                "seq": next_seq,
                "actor_id": conn.user_id,
                "update": update_b64,
                "saved_at": saved_at,
            },
            exclude=conn,
            file_id=file_id,
        )

    async def handle_awareness(
        self,
        paper_id: UUID,
        conn: ClientConnection,
        payload: dict[str, Any],
    ) -> None:
        raw_fid = payload.get("file_id")
        if raw_fid:
            try:
                conn.active_file_id = UUID(str(raw_fid))
            except ValueError:
                pass
        conn.cursor_line = (
            int(payload["cursor_line"]) if isinstance(payload.get("cursor_line"), int) else None
        )
        conn.cursor_col = (
            int(payload["cursor_col"]) if isinstance(payload.get("cursor_col"), int) else None
        )
        conn.selection_from = (
            int(payload["selection_from"])
            if isinstance(payload.get("selection_from"), int)
            else None
        )
        conn.selection_to = (
            int(payload["selection_to"]) if isinstance(payload.get("selection_to"), int) else None
        )
        await self.broadcast_presence(paper_id)

    async def apply_server_text_edit(
        self,
        paper_id: UUID,
        file_id: UUID,
        actor_id: str,
        *,
        new_text: str | None = None,
        transform: Callable[[str], str] | None = None,
        write_user: dict[str, Any] | None = None,
        replace_slice: tuple[int, int, str] | None = None,
    ) -> None:
        """Apply a server-side edit to the live Yjs document."""
        state = await self._ensure_file_doc(paper_id, file_id)
        if state is None:
            if transform is not None:
                raise ServiceError(404, "paper_file_not_found", "目标文本文件不存在。")
            return
        async with state.lock:
            old_text = str(state.ytext)
            if transform is not None:
                new_text = transform(old_text)
            if new_text is None:
                return
            new_text = new_text.replace("\r\n", "\n").replace("\r", "\n")
            if old_text == new_text:
                return

            # Stage changes separately so failed persistence cannot modify the live document.
            pycrdt = _load_pycrdt()
            doc = pycrdt.Doc()
            doc.apply_update(state.doc.get_update())
            ytext = doc.get("content", type=pycrdt.Text)
            before_sv = doc.get_state()
            with doc.transaction():
                if (
                    replace_slice is not None
                    and 0 <= replace_slice[0] <= replace_slice[1] <= len(old_text)
                    and (
                        old_text[: replace_slice[0]]
                        + replace_slice[2]
                        + old_text[replace_slice[1] :]
                    )
                    == new_text
                ):
                    s, e, rep = replace_slice
                    first = len(old_text[:s].encode("utf-8"))
                    last = first + len(old_text[s:e].encode("utf-8"))
                    if last > first:
                        del ytext[first:last]
                    if rep:
                        ytext.insert(first, rep)
                else:
                    # Minimal character-level opcodes so concurrent remote edits stay intact
                    matcher = difflib.SequenceMatcher(a=old_text, b=new_text, autojunk=False)
                    offset_delta = 0
                    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                        if tag == "equal":
                            continue
                        adj_start = len(old_text[:i1].encode("utf-8")) + offset_delta
                        adj_end = adj_start + len(old_text[i1:i2].encode("utf-8"))
                        if tag in ("delete", "replace") and adj_end > adj_start:
                            del ytext[adj_start:adj_end]
                            offset_delta -= adj_end - adj_start
                        if tag in ("insert", "replace") and j2 > j1:
                            inserted = new_text[j1:j2]
                            ytext.insert(adj_start, inserted)
                            offset_delta += len(inserted.encode("utf-8"))

            delta_update = doc.get_update(before_sv)
            full_state = doc.get_update()
            next_seq, _ = await run_in_threadpool(
                self.store.persist_yjs_update,
                paper_id,
                file_id,
                actor_id,
                update_blob=delta_update,
                full_state=full_state,
                text_content=str(ytext),
                compact=True,
                expected_seq=state.seq if transform is not None else None,
                write_user=write_user,
            )
            state.doc = doc
            state.ytext = ytext
            state.seq = next_seq
            state.updates_since_compact = 0

        await self._broadcast(
            paper_id,
            {
                "type": "yjs_update",
                "file_id": str(file_id),
                "seq": next_seq,
                "actor_id": actor_id,
                "update": base64.b64encode(delta_update).decode("ascii"),
                "saved_at": datetime.now(UTC).isoformat(),
            },
            file_id=file_id,
        )

    async def flush_paper_docs(self, paper_id: UUID) -> None:
        """Wait for any in-flight Yjs lock on this paper before snapshotting/compiling."""
        for state in [v for v in self._docs.values() if v.paper_id == paper_id]:
            async with state.lock:
                pass

    def evict_file(self, paper_id: UUID, file_id: UUID) -> None:
        self._docs.pop((paper_id, file_id), None)

    def _evict_paper(self, paper_id: UUID) -> None:
        for key in [key for key in self._docs if key[0] == paper_id]:
            self._docs.pop(key, None)

    async def revoke_user(self, paper_id: UUID, user_id: str) -> None:
        members = list(self._rooms.get(paper_id, ()))
        targets = [c for c in members if c.user_id == user_id]
        for conn in targets:
            await conn.send_json_safe(
                {
                    "type": "access_revoked",
                    "paper_id": str(paper_id),
                    "message": "您的论文协作权限已被所有者撤销，连接已关闭。",
                }
            )
            try:
                await conn.ws.close(code=4403, reason="paper_access_revoked")
            except Exception:
                pass
            await self.leave(paper_id, conn)

    async def disconnect_all(self, paper_id: UUID, reason: str = "paper_deleted") -> None:
        members = list(self._rooms.get(paper_id, ()))
        for conn in members:
            await conn.send_json_safe(
                {
                    "type": "access_revoked",
                    "paper_id": str(paper_id),
                    "message": "该论文已被所有者删除，协作连接已关闭。",
                }
            )
            try:
                await conn.ws.close(code=4404, reason=reason)
            except Exception:
                pass
        self._rooms.pop(paper_id, None)
        self._evict_paper(paper_id)

    async def notify_role_changed(
        self, paper_id: UUID, user_id: str, new_role: str, can_download: bool
    ) -> None:
        members = list(self._rooms.get(paper_id, ()))
        for conn in members:
            if conn.user_id == user_id:
                conn.role = new_role
                conn.can_download = can_download
                await conn.send_json_safe(
                    {
                        "type": "role_changed",
                        "paper_id": str(paper_id),
                        "role": new_role,
                        "can_download": can_download,
                    }
                )
        await self.broadcast_presence(paper_id)

    async def notify_tree_changed(
        self, paper_id: UUID, paper: PaperSummary, files: list[PaperFileEntry]
    ) -> None:
        await self._broadcast(
            paper_id,
            {
                "type": "tree_changed",
                "paper_id": str(paper_id),
                "tree_version": paper.tree_version,
                "main_file": paper.main_file,
                "files": [f.model_dump(mode="json") for f in files],
            },
        )

    async def notify_comment_event(
        self, paper_id: UUID, action: str, comment: PaperCommentItem
    ) -> None:
        await self._broadcast(
            paper_id,
            {
                "type": "comment_event",
                "paper_id": str(paper_id),
                "action": action,
                "comment": comment.model_dump(mode="json"),
            },
        )

    async def notify_compile(self, paper_id: UUID, compile_job: PaperCompileJobSummary) -> None:
        await self._broadcast(
            paper_id,
            {
                "type": "compile_event",
                "paper_id": str(paper_id),
                "compile": compile_job.model_dump(mode="json"),
            },
        )

    def notify_compile_sync(self, paper_id: UUID, compile_job: PaperCompileJobSummary) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(self.notify_compile(paper_id, compile_job), loop)
        except Exception:
            LOGGER.debug("Could not schedule compile broadcast", exc_info=True)

    async def notify_members_changed(self, paper_id: UUID) -> None:
        await self._broadcast(paper_id, {"type": "members_changed", "paper_id": str(paper_id)})
