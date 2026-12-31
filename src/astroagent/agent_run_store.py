"""Durable tenant store and in-process SSE event broker for V2.7 agent runs."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from astroagent.agent_schema import (
    TERMINAL_RUN_STATES,
    install_v27_tenant,
)
from astroagent.agent_schemas import (
    AgentApprovalDecisionResponse,
    AgentApprovalRecord,
    AgentBudgetSummary,
    AgentControlAction,
    AgentEvent,
    AgentEventType,
    AgentMode,
    AgentPlanSnapshot,
    AgentRunArtifact,
    AgentRunControlResponse,
    AgentRunSnapshot,
    AgentRunState,
    AgentRunSummary,
    AgentStep,
    AgentStepAttempt,
    AgentStepKind,
    AgentStepStatus,
    DiffStats,
    FrozenSettingEntry,
    LegacyTurnTimeline,
)
from astroagent.errors import ServiceError
from astroagent.trace_schemas import ModelUsageSummary, RunTrace

MAX_SNAPSHOT_EVENTS = 400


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


def _sanitize_summary_dict(value: Any, *, depth: int = 0) -> Any:
    if depth > 4:
        return "[...]"
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for k, v in list(value.items())[:24]:
            key = str(k)
            lower = key.lower()
            if any(secret in lower for secret in ("token", "secret", "password", "api_key", "key")):
                if lower not in ("bibkey", "bib_key", "key", "sort_key"):
                    result[key] = "***"
                    continue
            result[key] = _sanitize_summary_dict(v, depth=depth + 1)
        return result
    if isinstance(value, list):
        items = [_sanitize_summary_dict(v, depth=depth + 1) for v in value[:12]]
        if len(value) > 12:
            items.append(f"...(+{len(value) - 12})")
        return items
    if isinstance(value, str):
        return value if len(value) <= 600 else value[:600] + "…"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:300]


class RunEventBroker:
    """Thread-safe in-process pub-sub fanout from worker threads to asyncio SSE streams."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[
            tuple[str, str], list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]
        ] = {}

    def subscribe(
        self, namespace: str, run_id: str, loop: asyncio.AbstractEventLoop
    ) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=512)
        key = (namespace, run_id)
        with self._lock:
            self._subs.setdefault(key, []).append((loop, q))
        return q

    def unsubscribe(self, namespace: str, run_id: str, q: asyncio.Queue) -> None:
        key = (namespace, run_id)
        with self._lock:
            entries = self._subs.get(key)
            if not entries:
                return
            remaining = [(lp, item) for lp, item in entries if item is not q]
            if remaining:
                self._subs[key] = remaining
            else:
                self._subs.pop(key, None)

    def publish(self, namespace: str, run_id: str, event: AgentEvent) -> None:
        key = (namespace, run_id)
        with self._lock:
            entries = list(self._subs.get(key, ()))
        for loop, q in entries:
            if loop.is_closed():
                continue

            def _deliver(target_q: asyncio.Queue = q, item: AgentEvent = event) -> None:
                try:
                    target_q.put_nowait(item)
                except asyncio.QueueFull:
                    # Drop oldest and insert a resync sentinel by replacing with None.
                    try:
                        target_q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        target_q.put_nowait(None)
                    except asyncio.QueueFull:
                        pass

            try:
                loop.call_soon_threadsafe(_deliver)
            except RuntimeError:
                pass


GLOBAL_RUN_BROKER = RunEventBroker()


def _legacy_span_to_step(span, ordinal: int) -> AgentStep:
    status_map: dict[str, AgentStepStatus] = {
        "ok": "completed",
        "partial": "completed",
        "not_found": "completed",
        "error": "failed",
        "skipped": "skipped",
        "cancelled": "cancelled",
        "interrupted": "failed",
        "running": "running",
        "queued": "pending",
    }
    kind_map: dict[str, AgentStepKind] = {
        "model": "model",
        "compute_task": "compute",
        "plot_run": "tool",
        "rag_context": "tool",
        "memory_context": "tool",
        "conversation_summary": "tool",
    }
    step_kind: AgentStepKind = kind_map.get(span.kind, "tool")
    summary_parts: list[str] = []
    if span.result_count is not None and span.status in ("ok", "not_found", "partial"):
        summary_parts.append(f"返回 {span.result_count} 条")
    if span.truncated:
        summary_parts.append("已截断")
    if span.error_code:
        summary_parts.append(f"错误: {span.error_code}")
    return AgentStep(
        id=span.step_id or span.span_id,
        ordinal=ordinal,
        plan_version=0,
        kind=step_kind,
        action=span.kind,
        title=span.name,
        target=span.model or span.provider or "",
        status=status_map.get(span.status, "completed"),
        current_attempt=span.attempt or 1,
        result_summary=" · ".join(summary_parts) if summary_parts else None,
        result_count=span.result_count,
        truncated=span.truncated,
        duration_ms=span.duration_ms,
        trace_span_id=span.span_id,
        result_ref=span.result_ref,
        error_code=span.error_code,
        started_at=span.started_at,
        ended_at=span.ended_at,
        attempts=[],
    )


def map_legacy_trace_to_timeline(
    *, turn_id: str, ordinal: int, trace: RunTrace
) -> LegacyTurnTimeline:
    """Convert recorded historical RunTrace spans into read-only timeline steps."""
    # Show tool, RAG, compute, and plot spans (skip raw model round noise unless no tool spans).
    tool_spans = [s for s in trace.spans if s.kind != "model"]
    selected = tool_spans if tool_spans else trace.spans
    steps = [_legacy_span_to_step(span, idx) for idx, span in enumerate(selected)]
    return LegacyTurnTimeline(
        turn_id=turn_id,
        ordinal=ordinal,
        trace_id=trace.trace_id,
        status=trace.status,
        duration_ms=trace.duration_ms,
        started_at=trace.started_at,
        ended_at=trace.ended_at,
        steps=steps,
    )


class AgentRunStore:
    """Tenant-scoped PostgreSQL store for V2.7 agent runs, steps, attempts, events, and logs."""

    def __init__(self, repository, broker: RunEventBroker | None = None) -> None:
        self.repository = repository
        self.broker = broker or GLOBAL_RUN_BROKER
        self.blob_dir = Path(repository.settings.data_dir) / "run_artifact_blobs"
        self._ready = False
        self._init_lock = threading.Lock()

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

    def initialize(self) -> None:
        if self._ready:
            return
        with self._init_lock:
            if self._ready:
                return
            with self.repository.connection() as db, self.repository.transaction(db):
                install_v27_tenant(db)
            self._ready = True

    def recover_claimed_interrupted(self, run_id: str, lease_generation: int) -> bool:
        """Recover one leased run at a complete checkpoint, never from tenant reads."""
        from astroagent.conversation_schemas import TurnRequest

        self.initialize()
        now = _now_iso()
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT state, last_seq, record, client_request_id FROM agent_runs "
                "WHERE id=? FOR UPDATE",
                (run_id,),
            ).fetchone()
            if not row:
                return False
            rec = _loads(row["record"], {})
            if int(rec.get("lease_generation") or 0) != lease_generation:
                return False
            if row["state"] in TERMINAL_RUN_STATES or row["state"] in (
                "paused",
                "waiting_approval",
                "waiting_input",
            ):
                return True
            cp = db.execute(
                "SELECT seq, record FROM agent_checkpoints WHERE run_id=? "
                "ORDER BY seq DESC, created_at DESC, id DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            data = _loads(cp["record"], {}) if cp else {}
            request_valid = False
            if not isinstance(data, dict):
                data = {}
            if isinstance(data.get("turn_request"), dict):
                try:
                    request = TurnRequest.model_validate(data["turn_request"])
                    request_valid = request.client_request_id == row["client_request_id"]
                except ValueError:
                    pass
            # A persisted step/attempt may already have committed a change outside the
            # checkpoint transaction. If its receipt is not in the latest checkpoint,
            # never repeat the operation automatically, even when the old worker vanished.
            uncheckpointed = False
            unfinished = False
            has_steps = False
            protocol_valid = False
            real_receipt_ids = set()
            calls_by_id = {}
            if cp is not None:
                uncheckpointed = (
                    db.execute(
                        "SELECT 1 FROM agent_events WHERE run_id=? AND seq>? "
                        "AND event_type IN ('step.started','step.completed','step.failed',"
                        "'artifact.created','artifact.changed','plan.updated') LIMIT 1",
                        (run_id, int(cp["seq"])),
                    ).fetchone()
                    is not None
                )
                unfinished = (
                    db.execute(
                        "SELECT 1 FROM agent_steps WHERE run_id=? "
                        "AND status IN ('running','waiting_approval','waiting_job') LIMIT 1",
                        (run_id,),
                    ).fetchone()
                    is not None
                )
                # An initial checkpoint with no progress has no resume state. Once
                # steps exist, require the durable model/tool history to continue.
                has_steps = (
                    db.execute(
                        "SELECT 1 FROM agent_steps WHERE run_id=? LIMIT 1", (run_id,)
                    ).fetchone()
                    is not None
                )
                if has_steps:
                    resume_state = data.get("resume_state")
                    messages = (
                        resume_state.get("messages") if isinstance(resume_state, dict) else None
                    )
                    # A complete round must have an actual tool result for each
                    # serialized call. A fabricated cancellation sentinel is not
                    # sufficient evidence to automatically replay after a crash.
                    call_ids = set()
                    tool_ids = set()
                    pending_ids = set()
                    protocol_valid = isinstance(messages, list)
                    if isinstance(messages, list):
                        for message in messages:
                            if not isinstance(message, dict):
                                protocol_valid = False
                                continue
                            if message.get("type") != "tool" and pending_ids:
                                protocol_valid = False
                            if message.get("type") == "ai":
                                calls = message.get("tool_calls")
                                for call in calls if isinstance(calls, list) else []:
                                    if (
                                        isinstance(call, dict)
                                        and isinstance(call.get("id"), str)
                                        and call["id"]
                                        and call["id"] not in call_ids
                                    ):
                                        call_ids.add(call["id"])
                                        calls_by_id[call["id"]] = call
                                        pending_ids.add(call["id"])
                                    else:
                                        protocol_valid = False
                            elif message.get("type") == "tool":
                                call_id = message.get("tool_call_id")
                                if isinstance(call_id, str) and call_id in pending_ids:
                                    pending_ids.remove(call_id)
                                else:
                                    protocol_valid = False
                                raw_content = message.get("content")
                                content = (
                                    _loads(raw_content, {}) if isinstance(raw_content, str) else {}
                                )
                                if isinstance(content, dict) and (
                                    content.get("status") == "interrupted"
                                    or content.get("code") in {"generation_stopped", "lease_lost"}
                                ):
                                    continue
                                if isinstance(message.get("tool_call_id"), str):
                                    tool_ids.add(message["tool_call_id"])
                                    real_receipt_ids.add(message["tool_call_id"])
                    protocol_valid = protocol_valid and bool(call_ids) and not pending_ids
                    unfinished = unfinished or not call_ids or call_ids != tool_ids
            # A user-requested resume is not an automatic crash recovery. The
            # previous worker has acknowledged a cooperative stop and saved its
            # final checkpoint. An interrupted tool receipt is intentional in
            # that case; it must not close the newly queued run as a crash.
            manual_resume = (
                row["state"] == "queued"
                and request_valid
                and not uncheckpointed
                and data.get("reason") == "resumed"
                and data.get("clean_user_stop") is True
                and data.get("resumable") is True
                and (not has_steps or protocol_valid)
            )
            uncertain_manual_resume = False
            uncertain_write_resume = False
            if manual_resume:
                from astroagent.agent_policy import classify_tool_risk
                from astroagent.deliverable_tools import DELIVERABLE_TOOL_NAMES

                saved_state = data.get("resume_state") or {}
                dispatches = saved_state.get("write_dispatches")
                if not isinstance(dispatches, dict):
                    # Older checkpoints had only UI step-start records. If a
                    # mutating callback has no receipt and a matching active step,
                    # its invocation is unknown; do not assume it never ran.
                    active_steps = db.execute(
                        "SELECT id, action FROM agent_steps WHERE run_id=? "
                        "AND status IN ('running','waiting_approval','waiting_job')",
                        (run_id,),
                    ).fetchall()
                    dispatches = {}
                    for cid, call in calls_by_id.items():
                        name = call.get("name")
                        arguments = call.get("args")
                        if (
                            cid not in real_receipt_ids
                            and isinstance(name, str)
                            and isinstance(arguments, dict)
                            and name not in DELIVERABLE_TOOL_NAMES
                            and not name.startswith("sandbox_")
                            and classify_tool_risk(name, "builtin", arguments)
                            in {"low_risk_write", "high_risk"}
                        ):
                            for step in active_steps:
                                if step["action"] == name:
                                    dispatches[cid] = {"name": name, "step_id": step["id"]}
                                    break

                for cid, dispatch in dispatches.items():
                    if cid in real_receipt_ids:
                        continue
                    if not isinstance(dispatch, dict):
                        uncertain_write_resume = True
                        break
                    name, sid = dispatch.get("name"), dispatch.get("step_id")
                    if (
                        name
                        in {
                            "workspace_create_file",
                            "workspace_edit_file",
                            "workspace_apply_patch",
                            "workspace_restore_version",
                        }
                        and isinstance(sid, str)
                        and sid
                    ):
                        # These workspace operations commit immutable version rows
                        # transactionally, even if recording the diff artifact
                        # fails. No matching version means no durable mutation.
                        workspace_exists = db.execute(
                            "SELECT to_regclass('workspace_file_versions') AS table_name"
                        ).fetchone()["table_name"]
                        if (
                            not workspace_exists
                            or not db.execute(
                                "SELECT 1 FROM workspace_file_versions "
                                "WHERE run_id=? AND step_id=? LIMIT 1",
                                (run_id, sid),
                            ).fetchone()
                        ):
                            continue
                    # Browser, account, catalog or DB mutation actually invoked
                    # but has no authoritative completion receipt. A file's
                    # absence cannot prove these operations were never applied.
                    uncertain_write_resume = True
                    break
                # Do not replay an unacknowledged write if an artifact was
                # committed but no paired tool receipt confirms the outcome.
                # Completed-step artifacts are preserved, never deleted.
                acknowledged = set()
                workspace_receipts = set()
                for item in saved_state.get("messages", []):
                    if not isinstance(item, dict) or item.get("type") != "tool":
                        continue
                    raw_content = item.get("content")
                    content = _loads(raw_content, {}) if isinstance(raw_content, str) else {}
                    if not isinstance(content, dict):
                        continue
                    if content.get("status") not in {"success", "ok", "saved", "created"}:
                        continue
                    if (
                        item.get("name")
                        in {
                            "workspace_create_file",
                            "workspace_edit_file",
                            "workspace_apply_patch",
                            "workspace_restore_version",
                        }
                        and isinstance(content.get("file_id"), str)
                        and type(content.get("version")) is int
                    ):
                        workspace_receipts.add((content["file_id"], content["version"]))
                    for output in content.get("outputs") or []:
                        if isinstance(output, dict) and output.get("artifact_id"):
                            acknowledged.add(output["artifact_id"])
                uncertain = db.execute(
                    "SELECT a.id, a.version, a.record FROM agent_run_artifacts a "
                    "JOIN agent_steps s "
                    "ON a.run_id=s.run_id AND a.step_id=s.id WHERE a.run_id=? "
                    "AND s.status IN ('running','waiting_approval','waiting_job')",
                    (run_id,),
                ).fetchall()

                def artifact_acknowledged(artifact):
                    if artifact["id"] in acknowledged:
                        return True
                    source = _loads(artifact["record"], {}).get("source_ref") or {}
                    return (
                        source.get("type") == "workspace"
                        and (source.get("file_id"), int(artifact["version"])) in workspace_receipts
                    )

                if not uncertain_write_resume and all(artifact_acknowledged(a) for a in uncertain):
                    # A stopped worker can leave active step rows; do not
                    # resurrect those attempts or pretend skipped work succeeded.
                    for table in ("agent_steps", "agent_attempts"):
                        active_rows = db.execute(
                            f"SELECT id, record FROM {table} WHERE run_id=? "
                            "AND status IN ('running','waiting_approval','waiting_job')",
                            (run_id,),
                        ).fetchall()
                        for active in active_rows:
                            saved = _loads(active["record"], {})
                            saved.update(
                                error_code="generation_stopped",
                                error_message="上次执行已停止；保留现有成果，继续后续步骤。",
                                ended_at=now,
                            )
                            timestamp = "updated_at" if table == "agent_steps" else "ended_at"
                            db.execute(
                                f"UPDATE {table} SET status='cancelled', record=?, {timestamp}=? "
                                "WHERE run_id=? AND id=?",
                                (_dumps(saved), now, run_id, active["id"]),
                            )
                    return True
                # The incomplete write must be verified rather than blindly replayed.
                unfinished = True
                uncertain_manual_resume = not uncertain_write_resume
            elif data.get("clean_user_stop") is True and not protocol_valid and has_steps:
                unfinished = True
            interrupted = row["state"] in (
                "running",
                "planning",
                "verifying",
                "pausing",
                "cancelling",
            )
            cancelled = row["state"] == "cancelling"
            if (
                not request_valid
                or uncheckpointed
                or unfinished
                or row["state"] in ("pausing", "cancelling")
            ):
                status = "cancelled" if cancelled else "failed"
                msg = (
                    "上次停止时有写入操作已经发起但未确认结果。请先查看当前记录，避免重复写入。"
                    if uncertain_write_resume
                    else "上次停止时存在未确认完成的文件；已保留所有成果。"
                    "为避免重复生成，请先查看已保存文件，再发起只补做缺失部分的任务。"
                    if uncertain_manual_resume
                    else (
                        "服务重启时任务中断；已保留此前完成的步骤和成果。"
                        "存在尚未确认的执行进度，为避免重复操作，已停止自动恢复。"
                    )
                )
                code = (
                    "run_resume_uncertain_write"
                    if uncertain_write_resume
                    else "run_resume_uncertain_artifact"
                    if uncertain_manual_resume
                    else "run_interrupted"
                )
                rec["error_code"] = code
                rec["error_message"] = msg
                for table in ("agent_steps", "agent_attempts"):
                    rows = db.execute(
                        f"SELECT id, record FROM {table} WHERE run_id=? "
                        "AND status IN ('running','waiting_approval','waiting_job')",
                        (run_id,),
                    ).fetchall()
                    for item in rows:
                        saved = _loads(item["record"], {})
                        saved.update(error_code=code, error_message=msg, ended_at=now)
                        timestamp = "updated_at" if table == "agent_steps" else "ended_at"
                        db.execute(
                            f"UPDATE {table} SET status=?, record=?, {timestamp}=? "
                            "WHERE run_id=? AND id=?",
                            (status, _dumps(saved), now, run_id, item["id"]),
                        )
                event_type = "run.finished"
                payload = {"state": status, "error_code": code, "error_message": msg}
                seq = int(row["last_seq"]) + 1
                db.execute(
                    "UPDATE agent_runs SET state=?, last_seq=?, updated_at=?, "
                    "finished_at=?, unread=TRUE, record=? WHERE id=?",
                    (status, seq, now, now, _dumps(rec), run_id),
                )
            elif interrupted:
                msg = "服务重启后已保留先前步骤与产物，正在从完整检查点继续执行。"
                event_type = "run.state"
                payload = {"state": "queued", "recovered": True}
                seq = int(row["last_seq"]) + 1
                db.execute(
                    "UPDATE agent_runs SET state='queued', last_seq=?, updated_at=? WHERE id=?",
                    (seq, now, run_id),
                )
            else:
                return True
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, ?, NULL, NULL, ?, ?, ?)",
                (run_id, seq, event_type, msg, _dumps(payload), now),
            )
        self.broker.publish(
            self.repository.namespace,
            run_id,
            AgentEvent(
                run_id=run_id,
                seq=seq,
                type=event_type,
                summary=msg,
                payload=payload,
                created_at=now,
            ),
        )
        return True

    def close_orphaned_done_run(self, run_id: str, user_id: str) -> bool:
        """Fence and finish a tenant run whose durable worker pointer is already done."""
        identity = self.repository.identity
        if identity is None or str(identity[0]) != user_id:
            return False
        self.initialize()
        namespace = self.repository.namespace
        now = _now_iso()
        msg = (
            "后台任务已结束但原运行状态未同步，已将其标记为中断。"
            "此前完成的步骤、成果和检查点均已保留；为避免重复操作，不再自动执行。"
        )
        with self.repository.connection() as db, self.repository.transaction(db):
            # Lock the public pointer first and recheck the tenant/identity and lease.
            # Neither a read request nor a stale discovery result can change an active run.
            pointer = db.execute(
                "SELECT q.lease_generation, q.conversation_id, q.project_id "
                "FROM public.agent_run_queue q JOIN public.auth_users u ON u.id=q.user_id "
                "WHERE q.run_id=? AND q.user_id=? AND q.user_namespace=? "
                "AND q.state='done' AND (q.lease_until IS NULL OR q.lease_until<clock_timestamp()) "
                "AND u.namespace=q.user_namespace AND u.generation=? "
                "AND u.active AND NOT u.disabled AND u.approval_status='approved' "
                "FOR UPDATE OF q",
                (run_id, user_id, namespace, identity[1]),
            ).fetchone()
            if not pointer:
                return False
            row = db.execute(
                "SELECT state, last_seq, record, lease_generation FROM agent_runs "
                "WHERE id=? AND conversation_id=? AND project_id IS NOT DISTINCT FROM ? "
                "FOR UPDATE",
                (run_id, pointer["conversation_id"], pointer["project_id"]),
            ).fetchone()
            if not row or row["state"] not in (
                "queued",
                "planning",
                "running",
                "verifying",
                "pausing",
                "cancelling",
            ):
                return False
            rec = _loads(row["record"], {})
            if not isinstance(rec, dict):
                return False
            generation = (
                max(
                    int(pointer["lease_generation"]),
                    int(row["lease_generation"]),
                    int(rec.get("lease_generation") or 0),
                )
                + 1
            )
            rec.update(lease_generation=generation, error_code="run_interrupted", error_message=msg)
            status = "cancelled" if row["state"] == "cancelling" else "failed"
            # Advance both fences in the same transaction. Do not requeue, retry,
            # rewrite checkpoints, or erase already completed attempts/artifacts.
            db.execute(
                "UPDATE public.agent_run_queue SET lease_generation=?, lease_until=NULL, "
                "updated_at=clock_timestamp() WHERE run_id=?",
                (generation, run_id),
            )
            for table in ("agent_steps", "agent_attempts"):
                rows = db.execute(
                    f"SELECT id, record FROM {table} WHERE run_id=? AND status='running'",
                    (run_id,),
                ).fetchall()
                for item in rows:
                    saved = _loads(item["record"], {})
                    if not isinstance(saved, dict):
                        saved = {}
                    saved.update(error_code="run_interrupted", error_message=msg, ended_at=now)
                    timestamp = "updated_at" if table == "agent_steps" else "ended_at"
                    db.execute(
                        f"UPDATE {table} SET status=?, record=?, {timestamp}=? "
                        "WHERE run_id=? AND id=?",
                        (status, _dumps(saved), now, run_id, item["id"]),
                    )
            seq = int(row["last_seq"]) + 1
            payload = {"state": status, "error_code": "run_interrupted", "error_message": msg}
            db.execute(
                "UPDATE agent_runs SET state=?, last_seq=?, updated_at=?, finished_at=?, "
                "unread=TRUE, lease_generation=?, record=? WHERE id=?",
                (status, seq, now, now, generation, _dumps(rec), run_id),
            )
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, 'run.finished', NULL, NULL, ?, ?, ?)",
                (run_id, seq, msg, _dumps(payload), now),
            )
        self.broker.publish(
            namespace,
            run_id,
            AgentEvent(
                run_id=run_id,
                seq=seq,
                type="run.finished",
                summary=msg,
                payload=payload,
                created_at=now,
            ),
        )
        return True

    def has_active_run_for_conversation(
        self, conversation_id: str, *, exclude_run_id: str | None = None
    ) -> bool:
        self.initialize()
        with self.repository.connection() as db:
            if exclude_run_id:
                row = db.execute(
                    "SELECT 1 FROM agent_runs WHERE conversation_id=? AND id<>? "
                    "AND state IN ('running','plannin"
                    "g','verifying','waiting_job','pa"
                    "using') LIMIT 1",
                    (conversation_id, exclude_run_id),
                ).fetchone()
            else:
                row = db.execute(
                    "SELECT 1 FROM agent_runs WHERE conversation_id=? "
                    "AND state IN ('running','plannin"
                    "g','verifying','waiting_job','pa"
                    "using') LIMIT 1",
                    (conversation_id,),
                ).fetchone()
            return row is not None

    def record_lease_generation(self, run_id: str, lease_generation: int) -> bool:
        """Atomically advance the tenant lease fencing token; returns False if stale."""
        self.initialize()
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT record FROM agent_runs WHERE id=? FOR UPDATE", (run_id,)
            ).fetchone()
            if not row:
                return False
            rec = _loads(row["record"], {})
            current = int(rec.get("lease_generation") or 0)
            if lease_generation < current:
                return False
            rec["lease_generation"] = lease_generation
            db.execute(
                "UPDATE agent_runs SET lease_generation=?, record=?, updated_at=? WHERE id=?",
                (lease_generation, _dumps(rec), _now_iso(), run_id),
            )
            return True

    def is_lease_current(self, run_id: str, lease_generation: int | None) -> bool:
        if lease_generation is None:
            return True
        self.initialize()
        with self.repository.connection() as db:
            row = db.execute("SELECT record FROM agent_runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                return False
            rec = _loads(row["record"], {})
            return int(rec.get("lease_generation") or 0) <= lease_generation

    def create_or_get_run(
        self,
        *,
        conversation_id: str,
        project_id: str | None,
        client_request_id: str,
        mode: AgentMode,
        goal: str,
        parent_run_id: str | None = None,
        model: str | None = None,
        skill_id: str | None = None,
        constraints: list[str] | None = None,
        frozen_settings: list[dict[str, str]] | None = None,
        budget: dict[str, int] | None = None,
    ) -> tuple[AgentRunSnapshot, bool]:
        """Idempotently create a new run or return the existing run for (conversation, request)."""
        self.initialize()
        now = _now_iso()
        with self.repository.connection() as db, self.repository.transaction(db):
            existing = db.execute(
                "SELECT id FROM agent_runs WHERE conversation_id=? AND client_request_id=?",
                (conversation_id, client_request_id),
            ).fetchone()
            if existing:
                snap = self._read_snapshot(db, existing["id"])
                return snap, False

            run_id = str(uuid4())
            rec = {
                "model": model,
                "skill_id": skill_id,
                "constraints": list(constraints or ()),
                "plan": None,
                "plan_revisions": [],
                "frozen_settings": list(frozen_settings or ()),
                "budget": budget
                or {
                    "max_rounds": 0,
                    "max_tool_calls": 0,
                    "max_retries_per_step": 2,
                    "rounds_used": 0,
                    "tool_calls_used": 0,
                    "retries_used": 0,
                },
                "answer_text": "",
                "usage": None,
                "trace_id": None,
                "error_code": None,
                "error_message": None,
            }
            db.execute(
                "\n                INSERT INTO age"
                "nt_runs (\n                    id"
                ", conversation_id, project_id, t"
                "urn_id, parent_run_id,\n         "
                "           client_request_id, mo"
                "de, autonomy_level, state, goal,"
                "\n                    constraint_"
                "version, plan_version, lease_gen"
                "eration, last_seq,\n             "
                "       unread, record, created_a"
                "t, updated_at, started_at, finis"
                "hed_at\n                ) VALUES "
                "(?, ?, ?, NULL, ?, ?, ?, ?, 'que"
                "ued', ?, 1, 0, 1, 1, FALSE, ?, ?"
                ", ?, NULL, NULL)\n               "
                " ",
                (
                    run_id,
                    conversation_id,
                    project_id,
                    parent_run_id,
                    client_request_id,
                    mode,
                    "auto_low_risk",
                    goal,
                    _dumps(rec),
                    now,
                    now,
                ),
            )
            ev_payload = {"state": "queued", "mode": mode}
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, 1, 'run.state', NULL, NULL, ?, ?, ?)",
                (run_id, "任务已创建，正在准备执行…", _dumps(ev_payload), now),
            )
            snap = self._read_snapshot(db, run_id)
        return snap, True

    def append_event(
        self,
        run_id: str,
        *,
        event_type: AgentEventType,
        summary: str = "",
        payload: dict[str, Any] | None = None,
        step_id: str | None = None,
        attempt: int | None = None,
        state: AgentRunState | None = None,
        turn_id: str | None = None,
        answer_text: str | None = None,
        unread: bool | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        usage: ModelUsageSummary | None = None,
        trace_id: str | None = None,
        plan: AgentPlanSnapshot | None = None,
    ) -> AgentEvent:
        """Atomically persist an event and optional run state updates, then publish to broker."""
        self.initialize()
        now = _now_iso()
        clean_payload = payload or {}
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT state, last_seq, record, started_at, finished_at, turn_id, unread, "
                "plan_version FROM agent_runs WHERE id=? FOR UPDATE",
                (run_id,),
            ).fetchone()
            if not row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            seq = int(row["last_seq"]) + 1
            rec = _loads(row["record"], {})
            new_state = state or row["state"]
            started_at = row["started_at"]
            finished_at = row["finished_at"]
            if new_state in ("planning", "running") and not started_at:
                started_at = now
            if new_state in TERMINAL_RUN_STATES and not finished_at:
                finished_at = now
            if answer_text is not None:
                rec["answer_text"] = answer_text
            if error_code is not None:
                rec["error_code"] = error_code
            if error_message is not None:
                rec["error_message"] = error_message
            if usage is not None:
                rec["usage"] = usage.model_dump(mode="json")
            if trace_id is not None:
                rec["trace_id"] = trace_id
            plan_version = int(row["plan_version"])
            if plan is not None:
                plan_version = plan.version
                rec["plan"] = plan.model_dump(mode="json")
            new_turn_id = turn_id if turn_id is not None else row["turn_id"]
            new_unread = bool(row["unread"]) if unread is None else bool(unread)

            db.execute(
                """
                UPDATE agent_runs
                   SET state=?, turn_id=?, plan_version=?, last_seq=?, unread=?,
                       record=?, updated_at=?, started_at=?, finished_at=?
                 WHERE id=?
                """,
                (
                    new_state,
                    new_turn_id,
                    plan_version,
                    seq,
                    new_unread,
                    _dumps(rec),
                    now,
                    started_at,
                    finished_at,
                    run_id,
                ),
            )
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    seq,
                    event_type,
                    step_id,
                    attempt,
                    summary,
                    _dumps(clean_payload),
                    now,
                ),
            )
            event = AgentEvent(
                run_id=run_id,
                seq=seq,
                type=event_type,
                step_id=step_id,
                attempt=attempt,
                summary=summary,
                payload=clean_payload,
                created_at=now,
            )
        self.broker.publish(self.repository.namespace, run_id, event)
        return event

    def start_step(
        self,
        run_id: str,
        *,
        step_id: str,
        kind: AgentStepKind,
        action: str,
        title: str,
        target: str = "",
        attempt: int = 1,
        tool_version: str = "",
        arguments: dict[str, Any] | None = None,
        query_text: str | None = None,
        code_text: str | None = None,
        retry_reason: str | None = None,
    ) -> tuple[AgentStep, AgentEvent]:
        """Upsert step + attempt row as running and emit step.started event."""
        self.initialize()
        now = _now_iso()
        sanitized_args = _sanitize_summary_dict(arguments or {})
        idem_key = f"{step_id}:{attempt}"
        with self.repository.connection() as db, self.repository.transaction(db):
            run_row = db.execute(
                "SELECT last_seq, plan_version, state, started_at FROM agent_runs "
                "WHERE id=? FOR UPDATE",
                (run_id,),
            ).fetchone()
            if not run_row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            existing_step = db.execute(
                "SELECT ordinal, record FROM agent_steps WHERE run_id=? AND id=?",
                (run_id, step_id),
            ).fetchone()
            if existing_step:
                ordinal = int(existing_step["ordinal"])
                step_rec = _loads(existing_step["record"], {})
            else:
                cnt = db.execute(
                    "SELECT COALESCE(MAX(ordinal), -1) + 1 AS next_ord "
                    "FROM agent_steps WHERE run_id=?",
                    (run_id,),
                ).fetchone()
                ordinal = int(cnt["next_ord"]) if cnt else 0
                step_rec = {"depends_on": [], "artifact_ids": []}
            step_rec["started_at"] = step_rec.get("started_at") or now
            step_rec["error_code"] = None
            step_rec["error_message"] = None

            db.execute(
                """
                INSERT INTO agent_steps (
                    run_id, id, ordinal, plan_version, kind, action, title, target,
                    status, current_attempt, record, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?, ?, ?)
                ON CONFLICT (run_id, id) DO UPDATE SET
                    action=EXCLUDED.action,
                    title=EXCLUDED.title,
                    target=EXCLUDED.target,
                    status='running',
                    current_attempt=EXCLUDED.current_attempt,
                    record=EXCLUDED.record,
                    updated_at=EXCLUDED.updated_at
                """,
                (
                    run_id,
                    step_id,
                    ordinal,
                    int(run_row["plan_version"]),
                    kind,
                    action,
                    title,
                    target[:240],
                    attempt,
                    _dumps(step_rec),
                    now,
                    now,
                ),
            )
            attempt_id = str(uuid4())
            attempt_rec = {
                "arguments_summary": sanitized_args,
                "query_text": query_text[:4000] if query_text else None,
                "code_text": code_text[:16000] if code_text else None,
                "retry_reason": retry_reason,
                "sources": [],
            }
            db.execute(
                """
                INSERT INTO agent_attempts (
                    id, run_id, step_id, attempt, idempotency_key, status,
                    tool_name, tool_version, external_job_id, duration_ms,
                    record, started_at, ended_at
                ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?, NULL, NULL, ?, ?, NULL)
                ON CONFLICT (run_id, step_id, attempt) DO UPDATE SET
                    status='running',
                    record=EXCLUDED.record,
                    started_at=EXCLUDED.started_at,
                    ended_at=NULL
                """,
                (
                    attempt_id,
                    run_id,
                    step_id,
                    attempt,
                    idem_key,
                    action,
                    tool_version,
                    _dumps(attempt_rec),
                    now,
                ),
            )
            seq = int(run_row["last_seq"]) + 1
            started_at = run_row["started_at"] or now
            new_state = "running" if run_row["state"] == "queued" else run_row["state"]
            db.execute(
                "UPDATE agent_runs SET state=?, last_seq=?, started_at=?, updated_at=? WHERE id=?",
                (new_state, seq, started_at, now, run_id),
            )
            ev_payload = {
                "step_id": step_id,
                "ordinal": ordinal,
                "kind": kind,
                "action": action,
                "title": title,
                "target": target[:240],
                "attempt": attempt,
                "status": "running",
                "arguments_summary": sanitized_args,
                "query_text": attempt_rec["query_text"],
            }
            summary = f"{title} {target}".strip()
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, 'step.started', ?, ?, ?, ?, ?)",
                (run_id, seq, step_id, attempt, summary, _dumps(ev_payload), now),
            )
            step = self._read_single_step(db, run_id, step_id)
            event = AgentEvent(
                run_id=run_id,
                seq=seq,
                type="step.started",
                step_id=step_id,
                attempt=attempt,
                summary=summary,
                payload=ev_payload,
                created_at=now,
            )
        self.broker.publish(self.repository.namespace, run_id, event)
        return step, event

    def finish_step(
        self,
        run_id: str,
        *,
        step_id: str,
        attempt: int = 1,
        failed: bool = False,
        duration_ms: int | None = None,
        result_summary: str | None = None,
        result_count: int | None = None,
        truncated: bool | None = None,
        query_text: str | None = None,
        code_text: str | None = None,
        stdout_excerpt: str | None = None,
        stderr_excerpt: str | None = None,
        diff_text: str | None = None,
        diff_stats: DiffStats | None = None,
        sources: list[dict[str, str]] | None = None,
        result_ref: dict[str, str] | None = None,
        trace_span_id: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        artifact_ids: list[str] | None = None,
    ) -> tuple[AgentStep, AgentEvent]:
        """Complete or fail a step + attempt and emit step.completed / step.failed."""
        self.initialize()
        now = _now_iso()
        status: AgentStepStatus = "failed" if failed else "completed"
        ev_type: AgentEventType = "step.failed" if failed else "step.completed"
        with self.repository.connection() as db, self.repository.transaction(db):
            run_row = db.execute(
                "SELECT last_seq FROM agent_runs WHERE id=? FOR UPDATE", (run_id,)
            ).fetchone()
            if not run_row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            step_row = db.execute(
                "SELECT title, target, action, kind, ordinal, record "
                "FROM agent_steps WHERE run_id=? AND id=?",
                (run_id, step_id),
            ).fetchone()
            if not step_row:
                raise ServiceError(404, "step_not_found", "找不到对应的执行步骤。")
            step_rec = _loads(step_row["record"], {})
            step_rec["ended_at"] = now
            if duration_ms is not None:
                step_rec["duration_ms"] = max(0, int(duration_ms))
            if result_summary is not None:
                step_rec["result_summary"] = result_summary
            if result_count is not None:
                step_rec["result_count"] = result_count
            if truncated is not None:
                step_rec["truncated"] = truncated
            if diff_stats is not None:
                step_rec["diff_stats"] = diff_stats.model_dump(mode="json")
            if trace_span_id is not None:
                step_rec["trace_span_id"] = trace_span_id
            if result_ref is not None:
                step_rec["result_ref"] = result_ref
            if error_code is not None:
                step_rec["error_code"] = error_code
            if error_message is not None:
                step_rec["error_message"] = error_message
            existing_arts = list(step_rec.get("artifact_ids") or ())
            for aid in artifact_ids or ():
                if aid not in existing_arts:
                    existing_arts.append(aid)
            step_rec["artifact_ids"] = existing_arts

            db.execute(
                "UPDATE agent_steps SET status=?, record=?, updated_at=? WHERE run_id=? AND id=?",
                (status, _dumps(step_rec), now, run_id, step_id),
            )
            att_row = db.execute(
                "SELECT record FROM agent_attempts WHERE run_id=? AND step_id=? AND attempt=?",
                (run_id, step_id, attempt),
            ).fetchone()
            att_rec = _loads(att_row["record"], {}) if att_row else {}
            if query_text is not None:
                att_rec["query_text"] = query_text[:4000]
            if code_text is not None:
                att_rec["code_text"] = code_text[:16000]
            if stdout_excerpt is not None:
                att_rec["stdout_excerpt"] = stdout_excerpt[:8000]
            if stderr_excerpt is not None:
                att_rec["stderr_excerpt"] = stderr_excerpt[:8000]
            if diff_text is not None:
                att_rec["diff_text"] = diff_text[:24000]
            if diff_stats is not None:
                att_rec["diff_stats"] = diff_stats.model_dump(mode="json")
            if sources is not None:
                att_rec["sources"] = sources[:20]
            if result_summary is not None:
                att_rec["result_summary"] = result_summary
            if result_count is not None:
                att_rec["result_count"] = result_count
            if truncated is not None:
                att_rec["truncated"] = truncated
            if result_ref is not None:
                att_rec["result_ref"] = result_ref
            if error_code is not None:
                att_rec["error_code"] = error_code
            if error_message is not None:
                att_rec["error_message"] = error_message

            db.execute(
                "UPDATE agent_attempts SET status=?, duration_ms=?, record=?, ended_at=? "
                "WHERE run_id=? AND step_id=? AND attempt=?",
                (status, duration_ms, _dumps(att_rec), now, run_id, step_id, attempt),
            )
            seq = int(run_row["last_seq"]) + 1
            db.execute(
                "UPDATE agent_runs SET last_seq=?, updated_at=? WHERE id=?",
                (seq, now, run_id),
            )
            summary = (
                result_summary
                or error_message
                or f"{step_row['title']} {step_row['target']}".strip()
            )
            ev_payload = {
                "step_id": step_id,
                "ordinal": int(step_row["ordinal"]),
                "kind": step_row["kind"],
                "action": step_row["action"],
                "title": step_row["title"],
                "target": step_row["target"],
                "attempt": attempt,
                "status": status,
                "duration_ms": duration_ms,
                "result_summary": result_summary,
                "result_count": result_count,
                "truncated": truncated,
                "diff_stats": diff_stats.model_dump(mode="json") if diff_stats else None,
                "artifact_ids": existing_arts,
                "sources": list(sources[:8]) if sources else [],
                "trace_span_id": trace_span_id,
                "result_ref": result_ref,
                "error_code": error_code,
                "error_message": error_message,
            }
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, seq, ev_type, step_id, attempt, summary, _dumps(ev_payload), now),
            )
            step = self._read_single_step(db, run_id, step_id)
            event = AgentEvent(
                run_id=run_id,
                seq=seq,
                type=ev_type,
                step_id=step_id,
                attempt=attempt,
                summary=summary,
                payload=ev_payload,
                created_at=now,
            )
        self.broker.publish(self.repository.namespace, run_id, event)
        return step, event

    def record_artifact(
        self,
        run_id: str,
        *,
        kind: str,
        title: str,
        path: str = "",
        step_id: str | None = None,
        attempt: int | None = None,
        version: int = 1,
        mime_type: str = "text/plain",
        content_bytes: bytes | None = None,
        diff_text: str | None = None,
        before_content: str | None = None,
        after_content: str | None = None,
        added_lines: int = 0,
        removed_lines: int = 0,
        preview_url: str | None = None,
        source_ref: dict[str, str] | None = None,
        binary: bool = False,
        changed: bool = False,
    ) -> tuple[AgentRunArtifact, AgentEvent]:
        """Persist an artifact/diff before broadcasting artifact.created / artifact.changed."""
        self.initialize()
        now = _now_iso()
        artifact_id = str(uuid4())
        raw_bytes = content_bytes
        if raw_bytes is None:
            raw_text = after_content or diff_text or ""
            raw_bytes = raw_text.encode("utf-8")
        sha256 = hashlib.sha256(raw_bytes).hexdigest() if raw_bytes else ""
        size_bytes = len(raw_bytes)
        blob_key: str | None = None
        if content_bytes and len(content_bytes) <= 24 * 1024 * 1024 and sha256:
            try:
                blob_key = self._write_blob(sha256, content_bytes)
            except OSError:
                blob_key = None
        effective_preview_url = (
            preview_url
            if preview_url
            else (f"/api/v1/runs/{run_id}/artifacts/{artifact_id}/content" if blob_key else None)
        )
        rec = {
            "added_lines": added_lines,
            "removed_lines": removed_lines,
            "diff_text": diff_text[:48000] if diff_text else None,
            "before_content": before_content[:48000] if before_content else None,
            "after_content": after_content[:48000] if after_content else None,
            "preview_url": effective_preview_url,
            "blob_key": blob_key,
            "source_ref": source_ref,
            "binary": binary,
        }
        ev_type: AgentEventType = "artifact.changed" if changed else "artifact.created"
        with self.repository.connection() as db, self.repository.transaction(db):
            run_row = db.execute(
                "SELECT last_seq FROM agent_runs WHERE id=? FOR UPDATE", (run_id,)
            ).fetchone()
            if not run_row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            db.execute(
                """
                INSERT INTO agent_run_artifacts (
                    id, run_id, step_id, attempt, kind, path, title, version,
                    sha256, size_bytes, mime_type, record, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact_id,
                    run_id,
                    step_id,
                    attempt,
                    kind,
                    path[:512],
                    title[:240],
                    version,
                    sha256,
                    size_bytes,
                    mime_type,
                    _dumps(rec),
                    now,
                ),
            )
            if step_id:
                srow = db.execute(
                    "SELECT record FROM agent_steps WHERE run_id=? AND id=?", (run_id, step_id)
                ).fetchone()
                if srow:
                    srec = _loads(srow["record"], {})
                    ids = list(srec.get("artifact_ids") or ())
                    ids.append(artifact_id)
                    srec["artifact_ids"] = ids
                    if added_lines or removed_lines:
                        srec["diff_stats"] = {"added": added_lines, "removed": removed_lines}
                    db.execute(
                        "UPDATE agent_steps SET record=?, updated_at=? WHERE run_id=? AND id=?",
                        (_dumps(srec), now, run_id, step_id),
                    )
            seq = int(run_row["last_seq"]) + 1
            db.execute(
                "UPDATE agent_runs SET last_seq=?, updated_at=? WHERE id=?",
                (seq, now, run_id),
            )
            artifact = AgentRunArtifact(
                id=artifact_id,
                run_id=run_id,
                step_id=step_id,
                attempt=attempt,
                kind=kind,
                path=path[:512],
                title=title[:240],
                version=version,
                sha256=sha256,
                size_bytes=size_bytes,
                mime_type=mime_type,
                added_lines=added_lines,
                removed_lines=removed_lines,
                diff_text=rec["diff_text"],
                before_content=rec["before_content"],
                after_content=rec["after_content"],
                preview_url=effective_preview_url,
                source_ref=source_ref,
                binary=binary,
                created_at=now,
            )
            ev_payload = {
                "artifact": {
                    "id": artifact.id,
                    "kind": artifact.kind,
                    "path": artifact.path,
                    "title": artifact.title,
                    "version": artifact.version,
                    "sha256": artifact.sha256,
                    "size_bytes": artifact.size_bytes,
                    "added_lines": artifact.added_lines,
                    "removed_lines": artifact.removed_lines,
                    "preview_url": artifact.preview_url,
                    "source_ref": artifact.source_ref,
                    "binary": artifact.binary,
                    "mime_type": artifact.mime_type,
                }
            }
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, seq, ev_type, step_id, attempt, title[:240], _dumps(ev_payload), now),
            )
            event = AgentEvent(
                run_id=run_id,
                seq=seq,
                type=ev_type,
                step_id=step_id,
                attempt=attempt,
                summary=title[:240],
                payload=ev_payload,
                created_at=now,
            )
        self.broker.publish(self.repository.namespace, run_id, event)
        return artifact, event

    def record_control(
        self,
        run_id: str,
        *,
        control_request_id: str,
        action: AgentControlAction,
        message: str | None = None,
        expected_version: int | None = None,
        step_id: str | None = None,
    ) -> AgentRunControlResponse:
        self.initialize()
        now = _now_iso()
        with self.repository.connection() as db, self.repository.transaction(db):
            run_row = db.execute(
                "SELECT state, constraint_version, last_seq, record "
                "FROM agent_runs WHERE id=? FOR UPDATE",
                (run_id,),
            ).fetchone()
            if not run_row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            existing = db.execute(
                "SELECT id, action, status, created_at, applied_at "
                "FROM agent_controls WHERE run_id=? AND control_request_id=?",
                (run_id, control_request_id),
            ).fetchone()
            if existing:
                return AgentRunControlResponse(
                    id=existing["id"],
                    run_id=run_id,
                    control_request_id=control_request_id,
                    action=existing["action"],
                    status=existing["status"],
                    constraint_version=int(run_row["constraint_version"]),
                    run_state=run_row["state"],
                    created_at=existing["created_at"],
                    applied_at=existing["applied_at"],
                )

            cver = int(run_row["constraint_version"])
            if expected_version is not None and expected_version != cver:
                raise ServiceError(
                    409,
                    "control_version_conflict",
                    "任务约束版本已更新，请同步最新状态后重试。",
                )

            control_id = str(uuid4())
            status = "pending"
            applied_at: str | None = None
            new_state = run_row["state"]
            rec = _loads(run_row["record"], {})
            emitted_event: AgentEvent | None = None

            if action == "mark_read":
                db.execute(
                    "UPDATE agent_runs SET unread=FALSE, updated_at=? WHERE id=?", (now, run_id)
                )
                status = "applied"
                applied_at = now
            elif action == "cancel":
                if new_state not in TERMINAL_RUN_STATES:
                    new_state = "cancelling"
                    seq = int(run_row["last_seq"]) + 1
                    db.execute(
                        "UPDATE agent_runs SET state='cancelling', last_seq=?, updated_at=? "
                        "WHERE id=?",
                        (seq, now, run_id),
                    )
                    ev_payload = {"state": "cancelling", "action": "cancel"}
                    db.execute(
                        "INSERT INTO agent_events "
                        "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                        "VALUES (?, ?, 'run.state', NULL, NULL, ?, ?, ?)",
                        (run_id, seq, "正在停止当前任务…", _dumps(ev_payload), now),
                    )
                    emitted_event = AgentEvent(
                        run_id=run_id,
                        seq=seq,
                        type="run.state",
                        summary="正在停止当前任务…",
                        payload=ev_payload,
                        created_at=now,
                    )
                status = "applied"
                applied_at = now
            elif action in ("supplement", "revise") and message:
                if new_state in TERMINAL_RUN_STATES:
                    raise ServiceError(409, "run_not_active", "任务已结束，请发送新的对话消息。")
                cver += 1
                constraints = list(rec.get("constraints") or ())
                user_text = message.strip()[:4000]
                constraints.append(user_text)
                rec["constraints"] = constraints
                seq = int(run_row["last_seq"]) + 1
                db.execute(
                    "UPDATE agent_runs SET constraint"
                    "_version=?, last_seq=?, record=?"
                    ", updated_at=? "
                    "WHERE id=?",
                    (cver, seq, _dumps(rec), now, run_id),
                )
                ev_payload = {
                    "action": action,
                    "constraint_version": cver,
                    "message": user_text,
                }
                db.execute(
                    "INSERT INTO agent_events "
                    "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                    "VALUES (?, ?, 'message.note', NULL, NULL, ?, ?, ?)",
                    (
                        run_id,
                        seq,
                        user_text[:120],
                        _dumps(ev_payload),
                        now,
                    ),
                )
                emitted_event = AgentEvent(
                    run_id=run_id,
                    seq=seq,
                    type="message.note",
                    summary=user_text[:120],
                    payload=ev_payload,
                    created_at=now,
                )

            db.execute(
                """
                INSERT INTO agent_controls (
                    id, run_id, control_request_id, action, expected_version,
                    status, record, created_at, applied_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    control_id,
                    run_id,
                    control_request_id,
                    action,
                    expected_version,
                    status,
                    _dumps({"message": message, "step_id": step_id}),
                    now,
                    applied_at,
                ),
            )
            resp = AgentRunControlResponse(
                id=control_id,
                run_id=run_id,
                control_request_id=control_request_id,
                action=action,
                status=status,
                constraint_version=cver,
                run_state=new_state,
                created_at=now,
                applied_at=applied_at,
            )
        if emitted_event is not None:
            self.broker.publish(self.repository.namespace, run_id, emitted_event)
        return resp

    def latest_run_constraints(self, run_id: str) -> list[str]:
        self.initialize()
        with self.repository.connection() as db:
            row = db.execute("SELECT record FROM agent_runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                return []
            return list(_loads(row["record"], {}).get("constraints") or ())

    def claim_supplement_reply(self, run_id: str, control_id: str) -> bool:
        """Idempotently claim one short reply for a persisted steering request."""
        self.initialize()
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT action, record FROM agent_controls WHERE run_id=? AND id=? FOR UPDATE",
                (run_id, control_id),
            ).fetchone()
            if not row or row["action"] not in ("supplement", "revise"):
                return False
            record = _loads(row["record"], {})
            if record.get("reply_claimed"):
                return False
            record["reply_claimed"] = True
            db.execute(
                "UPDATE agent_controls SET record=? WHERE run_id=? AND id=?",
                (_dumps(record), run_id, control_id),
            )
            return True

    def save_plan(
        self,
        run_id: str,
        plan: AgentPlanSnapshot,
        *,
        revision_diff: dict[str, Any] | None = None,
        state: AgentRunState | None = None,
        stale_step_ids: list[str] | None = None,
    ) -> AgentEvent:
        "Persist a new plan revision, optionally mark affected steps stale, and emit plan.updated."
        self.initialize()
        now = _now_iso()
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT state, last_seq, record FROM agent_runs WHERE id=? FOR UPDATE", (run_id,)
            ).fetchone()
            if not row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            rec = _loads(row["record"], {})
            rec["plan"] = plan.model_dump(mode="json")
            # Controls can arrive while a plan is streaming; retain newer constraints.
            rec["plan"]["constraints"] = list(rec.get("constraints") or [])
            plan.constraints = rec["plan"]["constraints"]
            revs = list(rec.get("plan_revisions") or ())
            if revision_diff:
                revs.append({**revision_diff, "updated_at": now})
                rec["plan_revisions"] = revs[-20:]
            for sid in stale_step_ids or ():
                db.execute(
                    "UPDATE agent_steps SET status='stale', updated_at=? WHERE run_id=? AND id=?",
                    (now, run_id, sid),
                )
            seq = int(row["last_seq"]) + 1
            new_state = state or row["state"]
            db.execute(
                "UPDATE agent_runs SET state=?, plan_version=?, last_seq=?, record=?, updated_at=? "
                "WHERE id=?",
                (new_state, plan.version, seq, _dumps(rec), now, run_id),
            )
            ev_payload = {
                "plan": plan.model_dump(mode="json"),
                "revision_diff": revision_diff,
                "stale_step_ids": list(stale_step_ids or ()),
                "state": new_state,
            }
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, 'plan.updated', NULL, NULL, ?, ?, ?)",
                (run_id, seq, plan.summary, _dumps(ev_payload), now),
            )
            event = AgentEvent(
                run_id=run_id,
                seq=seq,
                type="plan.updated",
                summary=plan.summary,
                payload=ev_payload,
                created_at=now,
            )
        self.broker.publish(self.repository.namespace, run_id, event)
        return event

    def create_approval(
        self,
        run_id: str,
        *,
        step_id: str,
        tool_name: str,
        tool_version: str,
        arguments_sha256: str,
        target_version: str = "",
        summary: str = "",
        target: str = "",
        data_scope: str = "",
        estimated_cost: str = "",
        consequences: str = "",
        sanitized_arguments: dict[str, Any] | None = None,
        ttl_seconds: int = 900,
    ) -> tuple[AgentApprovalRecord, AgentEvent]:
        """Persist a bound approval request and transition run/step to waiting_approval."""
        self.initialize()
        now_dt = datetime.now(UTC)
        now = now_dt.isoformat()
        expires_at = (now_dt + timedelta(seconds=max(60, ttl_seconds))).isoformat()
        approval_id = str(uuid4())
        clean_args = _sanitize_summary_dict(sanitized_arguments or {})
        rec = {
            "summary": summary,
            "target": target,
            "data_scope": data_scope,
            "estimated_cost": estimated_cost,
            "consequences": consequences,
            "sanitized_arguments": clean_args,
            "used_at": None,
        }
        with self.repository.connection() as db, self.repository.transaction(db):
            run_row = db.execute(
                "SELECT last_seq FROM agent_runs WHERE id=? FOR UPDATE", (run_id,)
            ).fetchone()
            if not run_row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            db.execute(
                """
                INSERT INTO agent_approvals (
                    id, run_id, step_id, tool_name, tool_version, arguments_sha256,
                    target_version, status, decision_by, record, created_at, decided_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?, NULL, ?)
                """,
                (
                    approval_id,
                    run_id,
                    step_id,
                    tool_name,
                    tool_version,
                    arguments_sha256,
                    target_version,
                    _dumps(rec),
                    now,
                    expires_at,
                ),
            )
            db.execute(
                "UPDATE agent_steps SET status='waiting_approval', updated_at=? "
                "WHERE run_id=? AND id=?",
                (now, run_id, step_id),
            )
            seq = int(run_row["last_seq"]) + 1
            db.execute(
                "UPDATE agent_runs SET state='waiting_approval', last_seq=?, updated_at=? "
                "WHERE id=?",
                (seq, now, run_id),
            )
            approval = AgentApprovalRecord(
                id=approval_id,
                run_id=run_id,
                step_id=step_id,
                tool_name=tool_name,
                tool_version=tool_version,
                arguments_sha256=arguments_sha256,
                target_version=target_version,
                status="pending",
                summary=summary,
                target=target,
                data_scope=data_scope,
                estimated_cost=estimated_cost,
                consequences=consequences,
                sanitized_arguments=clean_args,
                expires_at=expires_at,
                created_at=now,
                decided_at=None,
            )
            ev_payload = {"approval": approval.model_dump(mode="json"), "state": "waiting_approval"}
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, 'approval.requested', ?, NULL, ?, ?, ?)",
                (
                    run_id,
                    seq,
                    step_id,
                    summary or f"等待确认：{tool_name}",
                    _dumps(ev_payload),
                    now,
                ),
            )
            event = AgentEvent(
                run_id=run_id,
                seq=seq,
                type="approval.requested",
                step_id=step_id,
                summary=summary or f"等待确认：{tool_name}",
                payload=ev_payload,
                created_at=now,
            )
        self.broker.publish(self.repository.namespace, run_id, event)
        return approval, event

    def decide_approval(
        self,
        run_id: str,
        approval_id: str,
        *,
        decision: str,
        decision_by: str,
        reason: str | None = None,
    ) -> AgentApprovalDecisionResponse:
        """Atomically approve or reject a pending, non-expired approval request."""
        self.initialize()
        now_dt = datetime.now(UTC)
        now = now_dt.isoformat()
        with self.repository.connection() as db, self.repository.transaction(db):
            run_row = db.execute(
                "SELECT state, last_seq FROM agent_runs WHERE id=? FOR UPDATE", (run_id,)
            ).fetchone()
            if not run_row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            row = db.execute(
                "SELECT * FROM agent_approvals WHERE id=? AND run_id=? FOR UPDATE",
                (approval_id, run_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "approval_not_found", "找不到该授权请求。")
            if row["status"] != "pending":
                raise ServiceError(
                    409, "approval_already_decided", "该授权请求已处理或已失效，不会重复触发操作。"
                )
            try:
                exp_dt = datetime.fromisoformat(row["expires_at"])
            except ValueError:
                exp_dt = now_dt - timedelta(seconds=1)
            if now_dt > exp_dt:
                db.execute(
                    "UPDATE agent_approvals SET status='expired', decided_at=? WHERE id=?",
                    (now, approval_id),
                )
                raise ServiceError(409, "approval_expired", "授权请求已过期，请重新发起确认。")

            new_status = "approved" if decision == "approve" else "rejected"
            rec = _loads(row["record"], {})
            if reason:
                rec["decision_reason"] = reason[:600]
            db.execute(
                "UPDATE agent_approvals SET status=?, decision_by=?, decided_at=?, record=? "
                "WHERE id=?",
                (new_status, decision_by, now, _dumps(rec), approval_id),
            )
            seq = int(run_row["last_seq"]) + 1
            next_run_state: AgentRunState = (
                "running" if run_row["state"] == "waiting_approval" else run_row["state"]
            )
            db.execute(
                "UPDATE agent_runs SET state=?, last_seq=?, updated_at=? WHERE id=?",
                (next_run_state, seq, now, run_id),
            )
            approval = AgentApprovalRecord(
                id=row["id"],
                run_id=row["run_id"],
                step_id=row["step_id"],
                tool_name=row["tool_name"],
                tool_version=row["tool_version"],
                arguments_sha256=row["arguments_sha256"],
                target_version=row["target_version"],
                status=new_status,
                summary=rec.get("summary") or "",
                target=rec.get("target") or "",
                data_scope=rec.get("data_scope") or "",
                estimated_cost=rec.get("estimated_cost") or "",
                consequences=rec.get("consequences") or "",
                sanitized_arguments=rec.get("sanitized_arguments") or {},
                expires_at=row["expires_at"],
                created_at=row["created_at"],
                decided_at=now,
            )
            ev_payload = {
                "approval_id": approval_id,
                "decision": decision,
                "status": new_status,
                "reason": reason,
                "state": next_run_state,
            }
            summary_text = (
                f"已批准：{approval.tool_name}"
                if decision == "approve"
                else f"已拒绝：{approval.tool_name}"
            )
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, 'approval.resolved', ?, NULL, ?, ?, ?)",
                (run_id, seq, row["step_id"], summary_text, _dumps(ev_payload), now),
            )
            event = AgentEvent(
                run_id=run_id,
                seq=seq,
                type="approval.resolved",
                step_id=row["step_id"],
                summary=summary_text,
                payload=ev_payload,
                created_at=now,
            )
        self.broker.publish(self.repository.namespace, run_id, event)
        return AgentApprovalDecisionResponse(approval=approval, run_state=next_run_state)

    def verify_and_consume_approval(
        self,
        run_id: str,
        approval_id: str,
        *,
        tool_name: str,
        tool_version: str,
        arguments_sha256: str,
        target_version: str = "",
    ) -> bool:
        """Re-check bound approval before executing side-effect; mark single-use consumed."""
        self.initialize()
        now_dt = datetime.now(UTC)
        now = now_dt.isoformat()
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT * FROM agent_approvals WHERE id=? AND run_id=? FOR UPDATE",
                (approval_id, run_id),
            ).fetchone()
            if not row or row["status"] != "approved":
                return False
            rec = _loads(row["record"], {})
            if rec.get("used_at"):
                return False
            try:
                if now_dt > datetime.fromisoformat(row["expires_at"]):
                    db.execute(
                        "UPDATE agent_approvals SET status='expired' WHERE id=?", (approval_id,)
                    )
                    return False
            except ValueError:
                return False
            if (
                row["tool_name"] != tool_name
                or row["tool_version"] != tool_version
                or row["arguments_sha256"] != arguments_sha256
                or row["target_version"] != target_version
            ):
                db.execute(
                    "UPDATE agent_approvals SET status='superseded' WHERE id=?", (approval_id,)
                )
                return False
            rec["used_at"] = now
            db.execute("UPDATE agent_approvals SET record=? WHERE id=?", (_dumps(rec), approval_id))
            return True

    def save_checkpoint(
        self,
        run_id: str,
        *,
        data: dict[str, Any],
    ) -> str:
        """Persist a sanitized checkpoint excluding secrets and private reasoning."""
        self.initialize()
        now = _now_iso()
        cp_id = str(uuid4())
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT last_seq, constraint_version, plan_version, record "
                "FROM agent_runs WHERE id=? FOR UPDATE",
                (run_id,),
            ).fetchone()
            if not row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            if "round_index" in data:
                rec = _loads(row["record"], {})
                budget = dict(rec.get("budget") or {})
                budget.update(
                    max_rounds=0,
                    max_tool_calls=0,
                    rounds_used=data["round_index"],
                    tool_calls_used=data.get("tool_calls_used", 0),
                    retries_used=data.get("retries_used", 0),
                )
                rec["budget"] = budget
                db.execute(
                    "UPDATE agent_runs SET record=?, updated_at=? WHERE id=?",
                    (_dumps(rec), now, run_id),
                )
            db.execute(
                """
                INSERT INTO agent_checkpoints (
                    id, run_id, seq, constraint_version, plan_version, record, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cp_id,
                    run_id,
                    int(row["last_seq"]),
                    int(row["constraint_version"]),
                    int(row["plan_version"]),
                    _dumps(data),
                    now,
                ),
            )
        return cp_id

    def get_latest_checkpoint(self, run_id: str) -> dict[str, Any] | None:
        self.initialize()
        with self.repository.connection() as db:
            row = db.execute(
                "SELECT id, seq, constraint_version, plan_version, record, created_at "
                "FROM agent_checkpoints WHERE run_id=? "
                "ORDER BY seq DESC, created_at DESC, id DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "seq": int(row["seq"]),
                "constraint_version": int(row["constraint_version"]),
                "plan_version": int(row["plan_version"]),
                "data": _loads(row["record"], {}),
                "created_at": row["created_at"],
            }

    def update_budget(
        self, run_id: str, *, rounds_used: int, tool_calls_used: int, retries_used: int
    ) -> None:
        self.initialize()
        now = _now_iso()
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT record FROM agent_runs WHERE id=? FOR UPDATE", (run_id,)
            ).fetchone()
            if not row:
                return
            rec = _loads(row["record"], {})
            budget = dict(rec.get("budget") or {})
            # Legacy stored budgets no longer limit active interactive runs.
            budget["max_rounds"] = 0
            budget["max_tool_calls"] = 0
            budget["rounds_used"] = rounds_used
            budget["tool_calls_used"] = tool_calls_used
            budget["retries_used"] = retries_used
            rec["budget"] = budget
            db.execute(
                "UPDATE agent_runs SET record=?, updated_at=? WHERE id=?",
                (_dumps(rec), now, run_id),
            )

    def promote_plan_to_execute(
        self, run_id: str, target_mode: AgentMode = "agent"
    ) -> AgentRunSnapshot:
        """Approve a plan-mode run and switch its mode to execute."""
        self.initialize()
        now = _now_iso()
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT state, mode, plan_version, last_seq FROM agent_runs WHERE id=? FOR UPDATE",
                (run_id,),
            ).fetchone()
            if not row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            if (
                row["mode"] != "plan"
                or row["state"] != "waiting_approval"
                or not row["plan_version"]
            ):
                raise ServiceError(409, "plan_not_ready", "计划尚未生成完毕或已经批准。")
            seq = int(row["last_seq"]) + 1
            db.execute(
                "UPDATE agent_runs SET mode=?, state='queued', last_seq=?, updated_at=? WHERE id=?",
                (target_mode, seq, now, run_id),
            )
            ev_payload = {"state": "queued", "mode": target_mode, "plan_approved": True}
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, 'run.state', NULL, NULL, ?, ?, ?)",
                (run_id, seq, "计划已批准，正在启动执行…", _dumps(ev_payload), now),
            )
            snap = self._read_snapshot(db, run_id)
            event = AgentEvent(
                run_id=run_id,
                seq=seq,
                type="run.state",
                summary="计划已批准，正在启动执行…",
                payload=ev_payload,
                created_at=now,
            )
        self.broker.publish(self.repository.namespace, run_id, event)
        return snap

    def reopen_for_resume(self, run_id: str) -> AgentRunSnapshot:
        """Reopen a manually stopped run so it resumes from its saved checkpoint."""
        self.initialize()
        now = _now_iso()
        with self.repository.connection() as db, self.repository.transaction(db):
            row = db.execute(
                "SELECT state, last_seq, record FROM agent_runs WHERE id=? FOR UPDATE", (run_id,)
            ).fetchone()
            if not row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            if row["state"] not in ("cancelled", "paused"):
                raise ServiceError(409, "run_not_resumable", "仅已停止的任务可以继续执行。")
            rec = _loads(row["record"], {})
            rec["error_code"] = None
            rec["error_message"] = None
            rec["answer_text"] = ""
            seq = int(row["last_seq"]) + 1
            db.execute(
                "UPDATE agent_runs SET state='queued', turn_id=NULL, finished_at=NULL, "
                "unread=FALSE, last_seq=?, record=?, updated_at=? WHERE id=?",
                (seq, _dumps(rec), now, run_id),
            )
            ev_payload = {"state": "queued", "resumed": True}
            db.execute(
                "INSERT INTO agent_events "
                "(run_id, seq, event_type, step_id, attempt, summary, payload, created_at) "
                "VALUES (?, ?, 'run.state', NULL, NULL, ?, ?, ?)",
                (run_id, seq, "正在从上次中断处继续执行…", _dumps(ev_payload), now),
            )
            snap = self._read_snapshot(db, run_id)
            event = AgentEvent(
                run_id=run_id,
                seq=seq,
                type="run.state",
                summary="正在从上次中断处继续执行…",
                payload=ev_payload,
                created_at=now,
            )
        self.broker.publish(self.repository.namespace, run_id, event)
        return snap

    def get_run(self, run_id: str) -> AgentRunSnapshot:
        self.initialize()
        with self.repository.connection() as db:
            return self._read_snapshot(db, run_id)

    def list_runs(
        self,
        *,
        conversation_id: str | None = None,
        project_id: str | None = None,
        state: str | None = None,
        limit: int = 50,
    ) -> list[AgentRunSummary]:
        self.initialize()
        clauses: list[str] = []
        params: list[Any] = []
        if conversation_id:
            clauses.append("conversation_id=?")
            params.append(conversation_id)
        if project_id:
            clauses.append("project_id=?")
            params.append(project_id)
        if state:
            clauses.append("state=?")
            params.append(state)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        bounded = max(1, min(200, int(limit)))
        params.append(bounded)
        with self.repository.connection() as db:
            rows = db.execute(
                f"SELECT * FROM agent_runs {where} ORDER BY created_at DESC LIMIT ?",
                tuple(params),
            ).fetchall()
            summaries: list[AgentRunSummary] = []
            for row in rows:
                counts = db.execute(
                    "SELECT COUNT(*) AS total, "
                    "SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS done "
                    "FROM agent_steps WHERE run_id=?",
                    (row["id"],),
                ).fetchone()
                pending_app = db.execute(
                    "SELECT COUNT(*) AS n FROM agent_approvals WHERE run_id=? AND status='pending'",
                    (row["id"],),
                ).fetchone()
                rec = _loads(row["record"], {})
                summaries.append(
                    AgentRunSummary(
                        id=row["id"],
                        conversation_id=row["conversation_id"],
                        project_id=row["project_id"],
                        turn_id=row["turn_id"],
                        parent_run_id=row["parent_run_id"],
                        client_request_id=row["client_request_id"],
                        mode=row["mode"],
                        state=row["state"],
                        goal=row["goal"],
                        constraint_version=int(row["constraint_version"]),
                        plan_version=int(row["plan_version"]),
                        last_seq=int(row["last_seq"]),
                        unread=bool(row["unread"]),
                        step_count=int(counts["total"] or 0) if counts else 0,
                        completed_step_count=int(counts["done"] or 0) if counts else 0,
                        pending_approvals=int(pending_app["n"] or 0) if pending_app else 0,
                        error_code=rec.get("error_code"),
                        error_message=rec.get("error_message"),
                        created_at=row["created_at"],
                        updated_at=row["updated_at"],
                        started_at=row["started_at"],
                        finished_at=row["finished_at"],
                    )
                )
            return summaries

    def list_conversation_runs(
        self, conversation_id: str, limit: int = 30
    ) -> list[AgentRunSnapshot]:
        self.initialize()
        bounded = max(1, min(100, int(limit)))
        with self.repository.connection() as db:
            rows = db.execute(
                "SELECT id FROM agent_runs WHERE conversation_id=? "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (conversation_id, bounded),
            ).fetchall()
            return [self._read_snapshot(db, row["id"]) for row in reversed(rows)]

    def list_events_after(
        self, run_id: str, after_seq: int = 0, limit: int = 500
    ) -> tuple[list[AgentEvent], str, int]:
        """Return (events, run_state, last_seq) verifying the run exists."""
        self.initialize()
        bounded = max(1, min(1000, int(limit)))
        with self.repository.connection() as db:
            run_row = db.execute(
                "SELECT state, last_seq FROM agent_runs WHERE id=?", (run_id,)
            ).fetchone()
            if not run_row:
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            rows = db.execute(
                "SELECT run_id, seq, event_type, step_id, attempt, summary, payload, created_at "
                "FROM agent_events WHERE run_id=? AND seq > ? ORDER BY seq ASC LIMIT ?",
                (run_id, int(after_seq), bounded),
            ).fetchall()
            events = [
                AgentEvent(
                    run_id=r["run_id"],
                    seq=int(r["seq"]),
                    type=r["event_type"],
                    step_id=r["step_id"],
                    attempt=r["attempt"],
                    summary=r["summary"],
                    payload=_loads(r["payload"], {}),
                    created_at=r["created_at"],
                )
                for r in rows
            ]
            return events, run_row["state"], int(run_row["last_seq"])

    def list_artifacts(self, run_id: str) -> list[AgentRunArtifact]:
        self.initialize()
        with self.repository.connection() as db:
            if not db.execute("SELECT 1 FROM agent_runs WHERE id=?", (run_id,)).fetchone():
                raise ServiceError(404, "run_not_found", "找不到该运行记录。")
            return self._read_artifacts(db, run_id)

    def get_artifact_content(self, run_id: str, artifact_id: str) -> tuple[bytes, str, str]:
        """Return (raw_bytes, mime_type, filename) for a persisted binary or text artifact."""
        self.initialize()
        with self.repository.connection() as db:
            row = db.execute(
                "SELECT path, title, mime_type, r"
                "ecord FROM agent_run_artifacts W"
                "HERE run_id=? AND id=?",
                (run_id, artifact_id),
            ).fetchone()
        if not row:
            raise ServiceError(404, "artifact_not_found", "找不到该运行产物。")
        rec = _loads(row["record"], {})
        mime_type = str(row["mime_type"] or "application/octet-stream")
        filename = Path(str(row["path"] or row["title"] or "artifact")).name or "artifact"
        blob_key = rec.get("blob_key")
        if isinstance(blob_key, str) and blob_key:
            blob_path = (self.blob_dir / blob_key).resolve()
            if blob_path.is_relative_to(self.blob_dir.resolve()) and blob_path.exists():
                return blob_path.read_bytes(), mime_type, filename
        after_content = rec.get("after_content")
        if isinstance(after_content, str):
            return after_content.encode("utf-8"), mime_type, filename
        raise ServiceError(404, "artifact_content_unavailable", "该产物的二进制内容暂不可用。")

    def _read_attempts_by_step(self, db, run_id: str) -> dict[str, list[AgentStepAttempt]]:
        rows = db.execute(
            "SELECT * FROM agent_attempts WHERE run_id=? ORDER BY step_id ASC, attempt ASC",
            (run_id,),
        ).fetchall()
        grouped: dict[str, list[AgentStepAttempt]] = {}
        for r in rows:
            rec = _loads(r["record"], {})
            dstats = rec.get("diff_stats")
            grouped.setdefault(r["step_id"], []).append(
                AgentStepAttempt(
                    id=r["id"],
                    step_id=r["step_id"],
                    attempt=int(r["attempt"]),
                    status=r["status"],
                    tool_name=r["tool_name"],
                    tool_version=r["tool_version"],
                    external_job_id=r["external_job_id"],
                    duration_ms=r["duration_ms"],
                    arguments_summary=rec.get("arguments_summary") or {},
                    query_text=rec.get("query_text"),
                    code_text=rec.get("code_text"),
                    stdout_excerpt=rec.get("stdout_excerpt"),
                    stderr_excerpt=rec.get("stderr_excerpt"),
                    diff_text=rec.get("diff_text"),
                    diff_stats=DiffStats.model_validate(dstats)
                    if isinstance(dstats, dict)
                    else None,
                    sources=rec.get("sources") or [],
                    retry_reason=rec.get("retry_reason"),
                    result_summary=rec.get("result_summary"),
                    result_count=rec.get("result_count"),
                    truncated=rec.get("truncated"),
                    result_ref=rec.get("result_ref"),
                    error_code=rec.get("error_code"),
                    error_message=rec.get("error_message"),
                    started_at=r["started_at"],
                    ended_at=r["ended_at"],
                )
            )
        return grouped

    def _row_to_step(self, row, attempts: list[AgentStepAttempt]) -> AgentStep:
        rec = _loads(row["record"], {})
        dstats = rec.get("diff_stats")
        return AgentStep(
            id=row["id"],
            ordinal=int(row["ordinal"]),
            plan_version=int(row["plan_version"]),
            kind=row["kind"],
            action=row["action"],
            title=row["title"],
            target=row["target"],
            status=row["status"],
            current_attempt=int(row["current_attempt"]),
            depends_on=rec.get("depends_on") or [],
            expected_output=rec.get("expected_output"),
            result_summary=rec.get("result_summary"),
            result_count=rec.get("result_count"),
            truncated=rec.get("truncated"),
            duration_ms=rec.get("duration_ms"),
            diff_stats=DiffStats.model_validate(dstats) if isinstance(dstats, dict) else None,
            artifact_ids=rec.get("artifact_ids") or [],
            trace_span_id=rec.get("trace_span_id"),
            result_ref=rec.get("result_ref"),
            error_code=rec.get("error_code"),
            error_message=rec.get("error_message"),
            started_at=rec.get("started_at"),
            ended_at=rec.get("ended_at"),
            attempts=attempts,
        )

    def _read_single_step(self, db, run_id: str, step_id: str) -> AgentStep:
        row = db.execute(
            "SELECT * FROM agent_steps WHERE run_id=? AND id=?", (run_id, step_id)
        ).fetchone()
        attempts = self._read_attempts_by_step(db, run_id).get(step_id, [])
        return self._row_to_step(row, attempts)

    def _read_artifacts(self, db, run_id: str) -> list[AgentRunArtifact]:
        rows = db.execute(
            "SELECT * FROM agent_run_artifacts WHERE run_id=? ORDER BY created_at ASC",
            (run_id,),
        ).fetchall()
        items: list[AgentRunArtifact] = []
        for r in rows:
            rec = _loads(r["record"], {})
            items.append(
                AgentRunArtifact(
                    id=r["id"],
                    run_id=r["run_id"],
                    step_id=r["step_id"],
                    attempt=r["attempt"],
                    kind=r["kind"],
                    path=r["path"],
                    title=r["title"],
                    version=int(r["version"]),
                    sha256=r["sha256"],
                    size_bytes=int(r["size_bytes"] or 0),
                    mime_type=r["mime_type"],
                    added_lines=int(rec.get("added_lines") or 0),
                    removed_lines=int(rec.get("removed_lines") or 0),
                    diff_text=rec.get("diff_text"),
                    before_content=rec.get("before_content"),
                    after_content=rec.get("after_content"),
                    preview_url=rec.get("preview_url"),
                    source_ref=rec.get("source_ref"),
                    binary=bool(rec.get("binary")),
                    created_at=r["created_at"],
                )
            )
        return items

    def _read_approvals(self, db, run_id: str) -> list[AgentApprovalRecord]:
        rows = db.execute(
            "SELECT * FROM agent_approvals WHERE run_id=? ORDER BY created_at ASC", (run_id,)
        ).fetchall()
        items: list[AgentApprovalRecord] = []
        for r in rows:
            rec = _loads(r["record"], {})
            items.append(
                AgentApprovalRecord(
                    id=r["id"],
                    run_id=r["run_id"],
                    step_id=r["step_id"],
                    tool_name=r["tool_name"],
                    tool_version=r["tool_version"],
                    arguments_sha256=r["arguments_sha256"],
                    target_version=r["target_version"],
                    status=r["status"],
                    summary=rec.get("summary") or "",
                    target=rec.get("target") or "",
                    data_scope=rec.get("data_scope") or "",
                    estimated_cost=rec.get("estimated_cost") or "",
                    consequences=rec.get("consequences") or "",
                    sanitized_arguments=rec.get("sanitized_arguments") or {},
                    expires_at=r["expires_at"],
                    created_at=r["created_at"],
                    decided_at=r["decided_at"],
                )
            )
        return items

    def _read_snapshot(self, db, run_id: str) -> AgentRunSnapshot:
        row = db.execute("SELECT * FROM agent_runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise ServiceError(404, "run_not_found", "找不到该运行记录。")
        rec = _loads(row["record"], {})
        attempts_by_step = self._read_attempts_by_step(db, run_id)
        step_rows = db.execute(
            "SELECT * FROM agent_steps WHERE run_id=? ORDER BY ordinal ASC", (run_id,)
        ).fetchall()
        steps = [self._row_to_step(sr, attempts_by_step.get(sr["id"], [])) for sr in step_rows]
        is_active_state = 0 if row["state"] in TERMINAL_RUN_STATES else 1
        ev_rows = db.execute(
            "SELECT run_id, seq, event_type, step_id, attempt, summary, payload, created_at "
            "FROM agent_events WHERE run_id=? "
            "AND (event_type NOT IN ('message.delta', 'message.reset') "
            "OR (? = 1 AND seq >= COALESCE("
            "(SELECT MAX(seq) FROM agent_even"
            "ts WHERE run_id=? AND event_type"
            "='message.reset'), 0))) "
            "ORDER BY seq ASC LIMIT ?",
            (run_id, is_active_state, run_id, MAX_SNAPSHOT_EVENTS),
        ).fetchall()
        # A long stream of draft tokens can fill the work log before the user
        # sends a follow-up. Keep the conversation intact on snapshot refresh.
        if len(ev_rows) == MAX_SNAPSHOT_EVENTS and (
            is_active_state or int(row["constraint_version"]) > 1
        ):
            ev_rows.extend(
                db.execute(
                    "SELECT run_id, seq, event_type, step_id, attempt, summary, "
                    "payload, created_at FROM agent_events WHERE run_id=? AND seq>? AND seq<=? "
                    "AND (event_type='browser.request' OR (event_type='message.note' "
                    "AND (payload::jsonb->>'action' IN ('supplement', 'revise') "
                    "OR payload::jsonb->>'kind'='supplement_reply'))) ORDER BY seq",
                    (run_id, ev_rows[-1]["seq"], row["last_seq"]),
                ).fetchall()
            )
        events = [
            AgentEvent(
                run_id=r["run_id"],
                seq=int(r["seq"]),
                type=r["event_type"],
                step_id=r["step_id"],
                attempt=r["attempt"],
                summary=r["summary"],
                payload=_loads(r["payload"], {}),
                created_at=r["created_at"],
            )
            for r in ev_rows
        ]
        artifacts = self._read_artifacts(db, run_id)
        approvals = self._read_approvals(db, run_id)
        plan_raw = rec.get("plan")
        plan = AgentPlanSnapshot.model_validate(plan_raw) if isinstance(plan_raw, dict) else None
        # An exception can end a run before the tool emits its closing event.
        # Reconcile historical snapshots without rewriting recorded events.
        if row["state"] in ("failed", "cancelled"):
            terminal_status: AgentStepStatus = "failed" if row["state"] == "failed" else "cancelled"
            for step in steps:
                if step.status == "running":
                    step.status = terminal_status
                for attempt in step.attempts:
                    if attempt.status == "running":
                        attempt.status = terminal_status
            if plan:
                for item in plan.steps:
                    if item.status == "running":
                        item.status = terminal_status
        usage_raw = rec.get("usage")
        budget_raw = rec.get("budget")
        frozen_raw = rec.get("frozen_settings") or []
        return AgentRunSnapshot(
            id=row["id"],
            conversation_id=row["conversation_id"],
            project_id=row["project_id"],
            turn_id=row["turn_id"],
            parent_run_id=row["parent_run_id"],
            client_request_id=row["client_request_id"],
            mode=row["mode"],
            state=row["state"],
            goal=row["goal"],
            constraint_version=int(row["constraint_version"]),
            plan_version=int(row["plan_version"]),
            last_seq=int(row["last_seq"]),
            unread=bool(row["unread"]),
            step_count=len(steps),
            completed_step_count=sum(1 for s in steps if s.status == "completed"),
            pending_approvals=sum(1 for a in approvals if a.status == "pending"),
            error_code=rec.get("error_code"),
            error_message=rec.get("error_message"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            model=rec.get("model"),
            skill_id=rec.get("skill_id"),
            constraints=rec.get("constraints") or [],
            plan=plan,
            plan_revisions=list(rec.get("plan_revisions") or ()),
            frozen_settings=[
                FrozenSettingEntry.model_validate(item)
                for item in frozen_raw
                if isinstance(item, dict)
            ],
            budget=AgentBudgetSummary.model_validate(budget_raw)
            if isinstance(budget_raw, dict)
            else None,
            steps=steps,
            events=events,
            artifacts=artifacts,
            approvals=approvals,
            answer_text=rec.get("answer_text") or "",
            usage=ModelUsageSummary.model_validate(usage_raw)
            if isinstance(usage_raw, dict)
            else None,
            trace_id=rec.get("trace_id"),
        )
