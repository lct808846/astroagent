"""V2.7 AgentRunService: durable runs, planning, policy approvals, steering, and legacy mapping."""

from __future__ import annotations

import asyncio
import threading
import time
from contextvars import copy_context
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from astroagent.agent_delta_buffer import AgentDeltaBuffer
from astroagent.agent_planner import (
    LivePlan,
    freeze_effective_settings,
    wants_plan_mode,
    wants_plan_only,
)
from astroagent.agent_policy import PolicyDecision, extract_constraints
from astroagent.agent_run_store import AgentRunStore, map_legacy_trace_to_timeline
from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
from astroagent.agent_schema import control_plane_ready
from astroagent.agent_schemas import (
    AgentApprovalDecisionResponse,
    AgentPlanSnapshot,
    AgentPlanStepSpec,
    AgentRunControlRequest,
    AgentRunControlResponse,
    AgentRunCreateRequest,
    AgentRunSnapshot,
    AgentRunState,
    AgentRunSummary,
    ConversationTimelineResponse,
    DiffStats,
)
from astroagent.agent_supplement import FALLBACK_REPLY, supplement_reply
from astroagent.api.chat import get_agent, get_agent_for_model
from astroagent.chat_paper_execution import apply_paper_command, paper_request_runner
from astroagent.conversation_schemas import TurnRequest
from astroagent.deployment_gate import tracked_activity
from astroagent.errors import ServiceError
from astroagent.tool_catalog import build_turn_tool_catalog

APPROVAL_WAIT_TIMEOUT_SECONDS = 900.0


_QUEUE_STATE_MAP = {
    "queued": "queued",
    "planning": "running",
    "running": "running",
    "verifying": "running",
    "waiting_input": "waiting_input",
    "waiting_approval": "waiting_approval",
    "waiting_job": "waiting_job",
    "pausing": "pausing",
    "paused": "paused",
    "cancelling": "cancelling",
    "succeeded": "done",
    "partial": "done",
    "failed": "done",
    "cancelled": "done",
    "done": "done",
}


def _queue_state(state: str) -> str:
    return _QUEUE_STATE_MAP.get(state, "done")


def _enqueue_public_pointer(
    auth_store,
    *,
    run_id: str,
    user: dict | None,
    conversation_id: str,
    project_id: str | None,
    state: str,
    clear_lease: bool = False,
) -> None:
    if auth_store is None or not user:
        return
    qstate = _queue_state(state)
    try:
        with auth_store.connect() as db:
            if not control_plane_ready(db):
                return
            if clear_lease:
                db.execute(
                    "\n                    INSERT INTO"
                    " public.agent_run_queue (\n      "
                    "                  run_id, user_i"
                    "d, user_namespace, conversation_"
                    "id, project_id,\n                "
                    "        state, priority, lease_g"
                    "eneration, lease_until,\n        "
                    "                heartbeat_at, up"
                    "dated_at\n                    ) V"
                    "ALUES (%s, %s, %s, %s, %s, %s, 0"
                    ", 0, NULL, clock_timestamp(), cl"
                    "ock_timestamp())\n               "
                    "     ON CONFLICT (run_id) DO UPD"
                    "ATE SET\n                        "
                    "state = EXCLUDED.state,\n        "
                    "lease_generation = public.agent_run_queue.lease_generation + 1, "
                    "                lease_until = NU"
                    "LL,\n                        hear"
                    "tbeat_at = clock_timestamp(),\n  "
                    "                      updated_at"
                    " = clock_timestamp()\n           "
                    "         ",
                    (run_id, user["id"], user["namespace"], conversation_id, project_id, qstate),
                )
            else:
                db.execute(
                    """
                    INSERT INTO public.agent_run_queue (
                        run_id, user_id, user_namespace, conversation_id, project_id,
                        state, priority, lease_generation, heartbeat_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, 0, 1, clock_timestamp(), clock_timestamp())
                    ON CONFLICT (run_id) DO UPDATE SET
                        state = EXCLUDED.state,
                        heartbeat_at = clock_timestamp(),
                        updated_at = clock_timestamp()
                    """,
                    (run_id, user["id"], user["namespace"], conversation_id, project_id, qstate),
                )
    except Exception:
        pass


def _update_public_pointer(
    auth_store,
    run_id: str,
    state: str,
    *,
    lease_generation: int | None = None,
    release_lease: bool = False,
) -> None:
    if auth_store is None:
        return
    qstate = _queue_state(state)
    try:
        with auth_store.connect() as db:
            if not control_plane_ready(db):
                return
            lease_sql = ", lease_until=NULL" if release_lease else ""
            if lease_generation is not None:
                db.execute(
                    f"UPDATE public.agent_run_queue SET state=%s{lease_sql}, "
                    "heartbeat_at=clock_timestamp(), updated_at=clock_timestamp() "
                    "WHERE run_id=%s AND lease_generation=%s",
                    (qstate, run_id, lease_generation),
                )
            else:
                db.execute(
                    f"UPDATE public.agent_run_queue SET state=%s{lease_sql}, "
                    "heartbeat_at=clock_timestamp(), updated_at=clock_timestamp() "
                    "WHERE run_id=%s",
                    (qstate, run_id),
                )
    except Exception:
        pass


def _agent_factory_for_model(model: str | None, reasoning_effort=None):
    if not model and reasoning_effort is None:
        return get_agent
    selected = (
        get_agent_for_model(model)
        if reasoning_effort is None
        else get_agent_for_model(model, reasoning_effort=reasoning_effort)
    )
    return lambda: selected


class AgentRunService:
    """Bridges persistent V2.7 runs with ConversationService, planning, approvals, and tools."""

    def __init__(self, conversation_service) -> None:
        self.service = conversation_service
        self.store = AgentRunStore(conversation_service.repository)
        self._lock = threading.Lock()
        self._active_hooks: dict[str, AgentRunHooks] = {}
        self._deferred_supplements: dict[str, list[tuple[str, threading.Event]]] = {}
        self._saved_requests: dict[str, TurnRequest] = {}
        self._approval_waiters: dict[str, tuple[threading.Event, dict[str, Any]]] = {}

    def initialize(self) -> None:
        self.store.initialize()
        # Recovery belongs to the queue worker, never tenant read initialization.

    def _project_for_conversation(self, conversation_id: str) -> str | None:
        with self.service.repository.connection() as db:
            row = db.execute(
                "SELECT project_id FROM project_conversations WHERE conversation_id=?",
                (conversation_id,),
            ).fetchone()
            return str(row["project_id"]) if row and row["project_id"] else None

    def _assert_conversation_exists(self, conversation_id: str):
        return self.service.repository.detail(conversation_id)

    def _build_turn_request(
        self, conversation_id: str, request: AgentRunCreateRequest, expected_rev: int
    ) -> TurnRequest:
        return TurnRequest(
            message=request.message,
            client_request_id=str(request.client_request_id),
            expected_revision=expected_rev,
            attachments=request.attachments,
            model=request.model,
            reasoning_effort=request.reasoning_effort,
            tool_mode=request.tool_mode,
            skill_id=request.skill_id,
            skill_ids=request.skill_ids,
            knowledge_scope=request.knowledge_scope,
            knowledge_document_ids=request.knowledge_document_ids,
            knowledge_version_ids=request.knowledge_version_ids,
            memory_scope=request.memory_scope,
            resource_refs=request.resource_refs,
            response_preferences=request.response_preferences,
        )

    def fence_lost_lease(self, run_id: str, *, lease_generation: int | None = None) -> None:
        with self._lock:
            hooks = self._active_hooks.get(run_id)
            if hooks is not None and (
                lease_generation is None or hooks.lease_generation == lease_generation
            ):
                hooks.lease_lost_event.set()
                hooks.stop_event.set()

    def execute_claimed_run(
        self,
        run_id: str,
        *,
        lease_generation: int,
        principal: dict | None = None,
        auth_store=None,
        app=None,
    ) -> None:
        """Synchronous entry point invoked by AgentWorker after claiming a PostgreSQL lease."""
        if not self.store.record_lease_generation(run_id, lease_generation):
            return
        if not self.store.recover_claimed_interrupted(run_id, lease_generation):
            return
        snap = self.store.get_run(run_id)
        if snap.state in (
            "succeeded",
            "partial",
            "failed",
            "cancelled",
            "paused",
            "waiting_approval",
            "waiting_input",
        ):
            _update_public_pointer(
                auth_store,
                run_id,
                snap.state,
                lease_generation=lease_generation,
                release_lease=True,
            )
            return
        with self._lock:
            saved_req = self._saved_requests.get(run_id)
        if saved_req is None:
            cp = self.store.get_latest_checkpoint(run_id)
            raw_tr = (cp or {}).get("data", {}).get("turn_request")
            if isinstance(raw_tr, dict):
                saved_req = TurnRequest.model_validate(raw_tr)
            else:
                detail = self.service.repository.detail(snap.conversation_id)
                saved_req = TurnRequest(
                    message=snap.goal,
                    client_request_id=snap.client_request_id,
                    expected_revision=int(detail["revision"]),
                    model=snap.model,
                )
        # Always align expected_revision with the current conversation revision before
        # queued execution!
        try:
            detail = self.service.repository.detail(snap.conversation_id)
            curr_rev = int(detail["revision"])
            if saved_req.expected_revision != curr_rev:
                saved_req = saved_req.model_copy(update={"expected_revision": curr_rev})
        except Exception:
            pass
        event_loop = getattr(getattr(app, "state", None), "event_loop", None)
        self._execute_run_sync(
            run_id=run_id,
            snapshot=snap,
            turn_request=saved_req,
            agent_factory=_agent_factory_for_model(snap.model, saved_req.reasoning_effort),
            app=app,
            principal=principal,
            auth_store=auth_store,
            event_loop=event_loop,
            lease_generation=lease_generation,
        )

    def _launch_execution(
        self,
        *,
        run_id: str,
        snapshot: AgentRunSnapshot,
        turn_request: TurnRequest,
        agent_factory,
        app=None,
        principal: dict | None = None,
        auth_store=None,
        event_loop: asyncio.AbstractEventLoop | None = None,
    ) -> None:
        threading.Thread(
            target=copy_context().run,
            args=(
                lambda: self._execute_run_sync(
                    run_id=run_id,
                    snapshot=snapshot,
                    turn_request=turn_request,
                    agent_factory=agent_factory,
                    app=app,
                    principal=principal,
                    auth_store=auth_store,
                    event_loop=event_loop,
                    lease_generation=None,
                ),
            ),
            name=f"agent-run-{run_id[:8]}",
            daemon=True,
        ).start()

    @tracked_activity
    def _execute_run_sync(
        self,
        *,
        run_id: str,
        snapshot: AgentRunSnapshot,
        turn_request: TurnRequest,
        agent_factory,
        app=None,
        principal: dict | None = None,
        auth_store=None,
        event_loop: asyncio.AbstractEventLoop | None = None,
        lease_generation: int | None = None,
    ) -> None:
        conversation_id = snapshot.conversation_id
        project_id = snapshot.project_id
        constraints = extract_constraints(snapshot.goal, snapshot.constraints)
        stop_event = threading.Event()
        existing_cp = self.store.get_latest_checkpoint(run_id)
        existing_cp_data = (
            existing_cp.get("data")
            if isinstance(existing_cp, dict) and isinstance(existing_cp.get("data"), dict)
            else {}
        )
        initial_resume_state = (
            existing_cp_data.get("resume_state")
            if isinstance(existing_cp_data.get("resume_state"), dict)
            else None
        )

        def request_approval(
            step_id: str, tool_name: str, tool_version: str, decision: PolicyDecision
        ) -> str:
            approval, _ = self.store.create_approval(
                run_id,
                step_id=step_id,
                tool_name=tool_name,
                tool_version=tool_version,
                arguments_sha256=decision.arguments_sha256,
                summary=decision.reason,
                target=str(
                    decision.sanitized_arguments.get("path")
                    or decision.sanitized_arguments.get("name")
                    or decision.sanitized_arguments.get("title")
                    or tool_name
                )[:200],
                data_scope=decision.data_scope,
                estimated_cost=decision.estimated_cost,
                consequences=decision.consequences,
                sanitized_arguments=decision.sanitized_arguments,
                ttl_seconds=int(APPROVAL_WAIT_TIMEOUT_SECONDS),
            )
            self.store.save_checkpoint(
                run_id,
                data={
                    "reason": "waiting_approval",
                    "approval_id": approval.id,
                    "step_id": step_id,
                    "tool_name": tool_name,
                },
            )
            _update_public_pointer(auth_store, run_id, "waiting_approval")
            waiter = threading.Event()
            holder: dict[str, Any] = {"decision": None, "run_id": run_id}
            with self._lock:
                self._approval_waiters[approval.id] = (waiter, holder)
            deadline = time.monotonic() + APPROVAL_WAIT_TIMEOUT_SECONDS
            try:
                while not waiter.is_set():
                    if stop_event.is_set():
                        return ""
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return ""
                    waiter.wait(timeout=min(1.0, remaining))
                if holder.get("decision") == "approve":
                    _update_public_pointer(auth_store, run_id, "running")
                    return approval.id
                return ""
            finally:
                with self._lock:
                    self._approval_waiters.pop(approval.id, None)

        def consume_approval(
            approval_id: str,
            tool_name: str,
            tool_version: str,
            arguments_sha256: str,
            target_version: str,
        ) -> bool:
            return self.store.verify_and_consume_approval(
                run_id,
                approval_id,
                tool_name=tool_name,
                tool_version=tool_version,
                arguments_sha256=arguments_sha256,
                target_version=target_version,
            )

        def workspace_executor(
            tool_name: str, args: dict[str, Any], step_id: str
        ) -> dict[str, Any]:
            ws = getattr(self.service, "workspace", None)
            if ws is None:
                raise ServiceError(503, "workspace_unavailable", "项目文件工作区尚未就绪。")
            return ws.execute_tool(
                tool_name,
                args,
                step_id=step_id,
                project_id=project_id,
                conversation_id=conversation_id,
                run_id=run_id,
            )

        def sandbox_executor(tool_name: str, args: dict[str, Any], step_id: str) -> dict[str, Any]:
            sb = getattr(self.service, "sandbox", None)
            if sb is None:
                raise ServiceError(503, "sandbox_unavailable", "科研计算沙箱服务尚未就绪。")
            return sb.execute_tool(
                tool_name,
                args,
                step_id=step_id,
                project_id=project_id,
                conversation_id=conversation_id,
                run_id=run_id,
            )

        def schedule_executor(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
            sched = getattr(self.service, "schedules", None)
            if sched is None:
                raise ServiceError(503, "schedules_unavailable", "定时研究服务尚未就绪。")
            return sched.propose_from_agent(
                args,
                project_id=project_id,
                conversation_id=conversation_id,
                inherited_constraints=[c.text for c in hooks.constraints],
                run_id=run_id,
            )

        def stage_dataset_fn(
            rel_path: str, csv_content: str, summary: str
        ) -> dict[str, Any] | None:
            ws = getattr(self.service, "workspace", None)
            if ws is None or not csv_content:
                return None
            if any(c.code == "read_only_constraint" for c in hooks.constraints):
                return None
            scope_kind = "project" if project_id else "conversation"
            scope_id = project_id or conversation_id
            try:
                item, _ = ws.write_file(
                    scope_kind,
                    scope_id,
                    path=rel_path,
                    content=csv_content,
                    mime_type="text/csv",
                    summary=summary,
                    author_kind="agent",
                    run_id=None,
                )
                return {
                    "file_id": item.id,
                    "path": item.path,
                    "version": item.current_version,
                    "size_bytes": item.size_bytes,
                }
            except Exception:
                return None

        def artifact_exists(aid):
            try:
                return bool(self.store.get_artifact_content(run_id, aid)[0])
            except ServiceError as exc:
                if exc.status_code == 404:
                    return False
                raise

        hooks = AgentRunHooks(
            run_id=run_id,
            conversation_id=conversation_id,
            project_id=project_id,
            mode=snapshot.mode,
            goal=snapshot.goal,
            turn_attachments=tuple(turn_request.attachments),
            lease_generation=lease_generation,
            budget=snapshot.budget,
            constraints=constraints,
            stop_event=stop_event,
            request_approval_fn=request_approval,
            consume_approval_fn=consume_approval,
            explicit_plan_mode=wants_plan_mode(snapshot.goal),
            # Round budget and replay state are committed in the same transaction.
            on_checkpoint_fn=lambda data: self.store.save_checkpoint(
                run_id,
                data={
                    **data,
                    "turn_request": turn_request.model_dump(mode="json"),
                },
            ),
            initial_resume_state=initial_resume_state,
            last_resume_state=initial_resume_state,
            workspace_executor=workspace_executor,
            sandbox_executor=sandbox_executor,
            artifact_exists_fn=artifact_exists,
            schedule_executor=schedule_executor,
            stage_dataset_fn=stage_dataset_fn,
        )
        with self._lock:
            self._active_hooks[run_id] = hooks
            self._saved_requests[run_id] = turn_request
            # A steering request can arrive after the queue worker claims a
            # snapshot but before its live hooks exist. Keep both its full
            # message and the acknowledgment gate across that handoff.
            deferred = self._deferred_supplements.pop(run_id, [])
            for text, reply_ready in deferred:
                hooks.add_instruction(text, reply_ready)
            queued_texts = {text for text, _ in deferred}
            # Fresh durable constraints also cover a reply that finished before
            # the queue worker registered hooks (or after process restart).
            for text in self.store.latest_run_constraints(run_id):
                if text not in snapshot.constraints and text not in queued_texts:
                    hooks.add_instruction(text)

        detached_request = (
            SimpleNamespace(app=app, state=SimpleNamespace(principal=dict(principal)))
            if app is not None and principal is not None
            else None
        )

        if detached_request is not None:
            from astroagent.system_capabilities import Context

            hooks.system_context = Context(self.service, detached_request, hooks, event_loop)

        def _worker() -> None:
            deltas = AgentDeltaBuffer(
                lambda text: self.store.append_event(
                    run_id, event_type="message.delta", payload={"text": text}
                ),
                interval=0.12,
                batch_chars=256,
            )
            active_step_ids: dict[str, int] = {}
            step_actions: dict[str, str] = {}

            def check_control():
                if stop_event.is_set():
                    raise ServiceError(409, "generation_stopped", "已停止当前任务。")

            streaming = False

            def publish_plan(plan, previous=None):
                check_control()
                if not self.store.is_lease_current(run_id, lease_generation):
                    raise ServiceError(409, "lease_lost", "任务已由其他执行器接管。")
                revision = None
                if previous:
                    revision = {
                        "previous_version": previous.version,
                        "version": plan.version,
                        "previous_steps": [s.title for s in previous.steps],
                        "added_constraint": next(
                            (
                                c
                                for c in reversed(plan.constraints)
                                if c not in previous.constraints
                            ),
                            "",
                        ),
                    }
                self.store.save_plan(
                    run_id,
                    plan,
                    revision_diff=revision,
                    state="planning" if streaming else None,
                )

            planner = LivePlan(snapshot, publish_plan, check_control)
            model_managed_plan = bool(
                snapshot.plan
                and snapshot.plan.steps
                and all(not s.action for s in snapshot.plan.steps)
            )
            plan_lock = threading.Lock()

            def plan_executor(args: dict[str, Any]) -> dict[str, Any]:
                nonlocal model_managed_plan
                check_control()
                if not self.store.is_lease_current(run_id, lease_generation):
                    raise ServiceError(409, "lease_lost", "任务已由其他执行器接管。")
                raw_steps = args.get("steps")
                if not isinstance(raw_steps, list) or len(raw_steps) < 2:
                    raise ServiceError(422, "plan_invalid", "执行计划至少需要包含 2 个清晰步骤。")
                summary = (
                    " ".join(str(args.get("summary") or "执行计划").split())[:120] or "执行计划"
                )
                valid_statuses = {"pending", "running", "completed", "failed", "skipped"}
                steps_out: list[AgentPlanStepSpec] = []
                seen_ids: set[str] = set()
                for idx, item in enumerate(raw_steps[:12], start=1):
                    if not isinstance(item, dict):
                        continue
                    title = " ".join(str(item.get("title") or "").split())[:160]
                    if not title:
                        continue
                    sid = str(item.get("id") or f"s{idx}").strip()[:40] or f"s{idx}"
                    if sid in seen_ids:
                        sid = f"{sid}-{idx}"
                    seen_ids.add(sid)
                    raw_status = str(item.get("status") or "pending").strip().lower()
                    if raw_status == "in_progress":
                        raw_status = "running"
                    status_val = raw_status if raw_status in valid_statuses else "pending"
                    expected = str(item.get("expected_output") or "").replace("\x00", "")[:240]
                    steps_out.append(
                        AgentPlanStepSpec(
                            id=sid,
                            title=title,
                            action="",
                            expected_output=expected,
                            status=status_val,
                        )
                    )
                if len(steps_out) < 2:
                    raise ServiceError(
                        422, "plan_invalid", "有效计划步骤不足，请提供至少 2 个步骤。"
                    )
                with plan_lock:
                    previous = planner.plan
                    next_version = (
                        previous.version + 1
                        if previous is not None
                        else max(snapshot.plan_version, 0) + 1
                    )
                    next_plan = AgentPlanSnapshot(
                        version=next_version,
                        summary=summary,
                        constraints=[c.text for c in hooks.constraints],
                        deliverables=[s.expected_output for s in steps_out if s.expected_output],
                        steps=steps_out,
                    )
                    model_managed_plan = True
                    planner.plan = next_plan
                    publish_plan(next_plan, previous)
                return {
                    "status": "ok",
                    "version": next_plan.version,
                    "summary": next_plan.summary,
                    "step_count": len(next_plan.steps),
                }

            hooks.plan_executor = plan_executor

            def flush_delta(*, discard: bool = False, after_error: bool = False) -> None:
                try:
                    deltas.flush(discard=discard)
                except Exception:
                    if not after_error:
                        raise

            def on_event(ev: dict[str, Any]) -> None:
                if stop_event.is_set():
                    raise ServiceError(409, "generation_stopped", "已停止当前任务。")
                kind = ev.get("type")
                if kind == "delta":
                    text = ev.get("text")
                    if isinstance(text, str) and text:
                        deltas.append(text)
                elif kind == "message_note":
                    # Explicit commentary is independent of the final answer stream.
                    # Only legacy preambles replace a previously streamed answer draft.
                    flush_delta(discard=ev.get("kind") != "commentary")
                    note = str(ev.get("text") or "").strip()
                    if note:
                        self.store.append_event(
                            run_id,
                            event_type="message.note",
                            summary=note[:160],
                            payload={
                                "text": note,
                                **(
                                    {"kind": "commentary"} if ev.get("kind") == "commentary" else {}
                                ),
                            },
                        )
                elif kind == "reset":
                    flush_delta(discard=True)
                    self.store.append_event(
                        run_id,
                        event_type="message.reset",
                        payload={},
                    )
                elif kind == "step_started":
                    flush_delta()
                    sid = str(ev.get("step_id") or "")
                    att = int(ev.get("attempt") or 1)
                    if sid:
                        active_step_ids[sid] = att
                        act_name = str(ev.get("action") or "tool")
                        step_actions[sid] = act_name
                        if not model_managed_plan and planner.plan is not None:
                            planner.start(sid, ev)
                        self.store.start_step(
                            run_id,
                            step_id=sid,
                            kind=ev.get("kind") or "tool",
                            action=str(ev.get("action") or "tool"),
                            title=str(ev.get("title") or ev.get("action") or "执行步骤"),
                            target=str(ev.get("target") or ""),
                            attempt=att,
                            tool_version=str(ev.get("tool_version") or ""),
                            arguments=ev.get("arguments"),
                            query_text=ev.get("query_text"),
                            code_text=ev.get("code_text"),
                            retry_reason=ev.get("retry_reason"),
                        )
                elif kind == "artifact_created":
                    flush_delta()
                    self.store.record_artifact(
                        run_id,
                        kind=str(ev.get("kind") or "file"),
                        title=str(ev.get("title") or "产物"),
                        path=str(ev.get("path") or ""),
                        step_id=ev.get("step_id"),
                        attempt=ev.get("attempt"),
                        mime_type=str(ev.get("mime_type") or "text/plain"),
                        diff_text=ev.get("diff_text"),
                        before_content=ev.get("before_content"),
                        after_content=ev.get("after_content"),
                        added_lines=int(ev.get("added_lines") or 0),
                        removed_lines=int(ev.get("removed_lines") or 0),
                        preview_url=ev.get("preview_url"),
                        source_ref=ev.get("source_ref"),
                        binary=bool(ev.get("binary")),
                    )
                elif kind in ("step_completed", "step_failed"):
                    flush_delta()
                    sid = str(ev.get("step_id") or "")
                    att = int(ev.get("attempt") or active_step_ids.get(sid, 1))
                    if sid:
                        raw_diff = ev.get("diff_stats")
                        dstats = (
                            DiffStats.model_validate(raw_diff)
                            if isinstance(raw_diff, dict)
                            else None
                        )
                        is_failed = kind == "step_failed"
                        act_name = step_actions.get(sid) or str(ev.get("action") or "")
                        self.store.finish_step(
                            run_id,
                            step_id=sid,
                            attempt=att,
                            failed=is_failed,
                            duration_ms=ev.get("duration_ms"),
                            result_summary=ev.get("result_summary"),
                            result_count=ev.get("result_count"),
                            truncated=ev.get("truncated"),
                            query_text=ev.get("query_text"),
                            code_text=ev.get("code_text"),
                            stdout_excerpt=ev.get("stdout_excerpt"),
                            stderr_excerpt=ev.get("stderr_excerpt"),
                            diff_text=ev.get("diff_text"),
                            diff_stats=dstats,
                            sources=ev.get("sources"),
                            result_ref=ev.get("result_ref"),
                            trace_span_id=ev.get("trace_span_id"),
                            error_code=ev.get("error_code"),
                            error_message=ev.get("error_message"),
                        )
                        if act_name and not model_managed_plan and planner.plan is not None:
                            planner.finish(sid, {**ev, "action": act_name})
                elif kind == "status":
                    label = str(ev.get("label") or "")
                    phase = str(ev.get("phase") or "")
                    # step.started already persisted the tool and its actual target.
                    if label and phase in ("thinking", "skill"):
                        flush_delta()
                        self.store.append_event(
                            run_id,
                            event_type="step.progress",
                            summary=label,
                            payload={"phase": phase, "label": label, "tool": ev.get("tool")},
                        )

            hooks_token = active_run_hooks.set(hooks)
            paper_token = None
            if detached_request is not None and event_loop is not None:
                paper_token = paper_request_runner.set(
                    lambda paper_id, payload: asyncio.run_coroutine_threadsafe(
                        apply_paper_command(detached_request, paper_id, payload), event_loop
                    ).result()
                )
            try:
                if not self.store.is_lease_current(run_id, lease_generation):
                    return
                self.store.append_event(
                    run_id,
                    event_type="run.state",
                    state="planning" if snapshot.mode == "plan" else "running",
                    summary="正在制定计划…" if snapshot.mode == "plan" else "正在分析任务…",
                    payload={"state": "planning" if snapshot.mode == "plan" else "running"},
                )
                if snapshot.mode == "plan":
                    agent = agent_factory()
                    catalog = build_turn_tool_catalog(
                        include_agent_tools=True,
                        include_shared_catalogs=True,
                        include_paper_collab=True,
                        include_literature_save=True,
                    )
                    # A revision can be received while a queued plan is
                    # starting. Acknowledge it before the first fresh plan.
                    notes = hooks.drain_instructions()
                    planner.constraints.extend(n for n in notes if n not in planner.constraints)
                    for _ in range(3):
                        planner.stream(
                            agent.settings,
                            {
                                e.tool_id: e.title
                                for e in catalog.entries
                                if e.tool_id != "update_plan"
                            },
                            required=True,
                            context=turn_request.response_preferences,
                        )
                        notes = hooks.drain_instructions()
                        if not notes:
                            break
                        planner.constraints.extend(n for n in notes if n not in planner.constraints)
                    else:
                        raise ServiceError(409, "plan_changed", "任务要求已改变，请重新制定计划。")
                    check_control()
                    self.store.append_event(
                        run_id,
                        event_type="run.state",
                        state="waiting_approval",
                        summary="计划已生成，等待批准。",
                        payload={"state": "waiting_approval"},
                    )
                    _update_public_pointer(
                        auth_store,
                        run_id,
                        "waiting_approval",
                        lease_generation=lease_generation,
                        release_lease=True,
                    )
                    return
                turn, _status = self.service.submit(
                    conversation_id, turn_request, agent_factory, on_event=on_event
                )
                flush_delta()
                if not self.store.is_lease_current(run_id, lease_generation):
                    return
                answer_text = ""
                if turn.response is not None and isinstance(turn.response.answer, str):
                    answer_text = turn.response.answer
                turn_id_val = turn.turn_id
                trace = None
                if getattr(self.service, "traces", None) is not None:
                    try:
                        trace = self.service.traces.get(conversation_id, turn_id_val)
                    except Exception:
                        trace = None
                final_state: AgentRunState = "succeeded"
                err_code: str | None = None
                err_msg: str | None = None
                if turn.execution_status == "failed":
                    final_state = "failed"
                    if turn.error is not None:
                        err_code = turn.error.code
                        err_msg = turn.error.message
                elif turn.response is not None and turn.response.status == "partial":
                    final_state = "partial"
                elif turn.response is not None and turn.response.status == "error":
                    final_state = "failed"
                if not model_managed_plan:
                    if final_state == "succeeded" and answer_text.strip():
                        planner.answered()
                    if (
                        final_state == "succeeded"
                        and planner.plan
                        and any(
                            s.status in ("pending", "running", "failed", "stale")
                            for s in planner.plan.steps
                        )
                    ):
                        final_state = "partial"
                elif final_state == "succeeded" and answer_text.strip() and planner.plan:
                    changed = False
                    for item in planner.plan.steps:
                        if item.status == "running":
                            item.status = "completed"
                            changed = True
                    if (
                        planner.plan.steps
                        and planner.plan.steps[-1].status == "pending"
                        and all(
                            s.status in ("completed", "skipped") for s in planner.plan.steps[:-1]
                        )
                    ):
                        planner.plan.steps[-1].status = "completed"
                        changed = True
                    if changed:
                        publish_plan(planner.plan)
                self.store.save_checkpoint(
                    run_id,
                    data={"terminal": True, "state": final_state, "turn_id": turn_id_val},
                )
                self.store.append_event(
                    run_id,
                    event_type="run.finished",
                    state=final_state,
                    turn_id=turn_id_val,
                    answer_text=answer_text,
                    unread=True,
                    error_code=err_code,
                    error_message=err_msg,
                    usage=trace.usage if trace is not None else None,
                    trace_id=trace.trace_id if trace is not None else None,
                    summary="任务已完成" if final_state == "succeeded" else (err_msg or "任务结束"),
                    payload={
                        "state": final_state,
                        "turn_id": turn_id_val,
                        "answer_text": answer_text,
                        "error_code": err_code,
                        "error_message": err_msg,
                    },
                )
                _update_public_pointer(
                    auth_store,
                    run_id,
                    final_state,
                    lease_generation=lease_generation,
                    release_lease=True,
                )
            except ServiceError as exc:
                flush_delta(after_error=True)
                if not self.store.is_lease_current(run_id, lease_generation):
                    return
                turn_id_attr = getattr(exc, "turn_id", None)
                failure = exc
                lost_lease = hooks.lease_lost_event.is_set() or failure.error.code == "lease_lost"
                if lost_lease:
                    # A stale worker losing its lease is not an acknowledged
                    # user stop and must never opt into manual replay.
                    failure = ServiceError(
                        409, "lease_lost", "任务执行租约已失效，已保留现有成果。"
                    )
                is_cancelled = not lost_lease and (
                    failure.error.code == "generation_stopped" or stop_event.is_set()
                )
                final_state = "cancelled" if is_cancelled else "failed"
                if is_cancelled:
                    self.store.save_checkpoint(
                        run_id,
                        data={
                            "reason": "cancelled",
                            "resumable": True,
                            "clean_user_stop": (
                                failure.error.code == "generation_stopped" and stop_event.is_set()
                            ),
                            "stopped_turn_id": str(turn_id_attr) if turn_id_attr else None,
                            "turn_request": turn_request.model_dump(mode="json"),
                            "resume_state": hooks.last_resume_state,
                        },
                    )
                self.store.append_event(
                    run_id,
                    event_type="run.finished",
                    state=final_state,
                    turn_id=str(turn_id_attr) if turn_id_attr else None,
                    unread=not is_cancelled,
                    error_code=failure.error.code,
                    error_message=failure.error.message,
                    summary="已停止当前任务，可再次点击按钮从中断处继续。"
                    if is_cancelled
                    else failure.error.message,
                    payload={
                        "state": final_state,
                        "turn_id": str(turn_id_attr) if turn_id_attr else None,
                        "error_code": failure.error.code,
                        "error_message": failure.error.message,
                    },
                )
                _update_public_pointer(
                    auth_store,
                    run_id,
                    final_state,
                    lease_generation=lease_generation,
                    release_lease=True,
                )
            except Exception:
                flush_delta(after_error=True)
                if not self.store.is_lease_current(run_id, lease_generation):
                    return
                self.store.append_event(
                    run_id,
                    event_type="run.finished",
                    state="failed",
                    unread=True,
                    error_code="run_execution_failed",
                    error_message="任务未能完成，请查看已保存的执行记录。",
                    summary="任务未能完成，请查看已保存的执行记录。",
                    payload={
                        "state": "failed",
                        "error_code": "run_execution_failed",
                        "error_message": "任务未能完成，请查看已保存的执行记录。",
                    },
                )
                _update_public_pointer(
                    auth_store,
                    run_id,
                    "failed",
                    lease_generation=lease_generation,
                    release_lease=True,
                )
            finally:
                deltas.close()
                active_run_hooks.reset(hooks_token)
                if paper_token is not None:
                    paper_request_runner.reset(paper_token)
                with self._lock:
                    if self._active_hooks.get(run_id) is hooks:
                        self._active_hooks.pop(run_id, None)

        _worker()

    def submit_run(
        self,
        conversation_id: str,
        request: AgentRunCreateRequest,
        agent_factory,
        *,
        app=None,
        principal: dict | None = None,
        auth_store=None,
        event_loop: asyncio.AbstractEventLoop | None = None,
    ) -> tuple[AgentRunSnapshot, int]:
        """Persist the run before any model request so clients can follow planning live."""
        worker = getattr(getattr(app, "state", None), "agent_worker", None)
        if worker is not None and auth_store is not None and principal is not None:
            with auth_store.connect() as db:
                if not control_plane_ready(db):
                    raise ServiceError(
                        503,
                        "agent_control_plane_unavailable",
                        "任务调度服务尚未初始化，请联系管理员完成数据库升级。",
                        retryable=True,
                    )
        detail = self._assert_conversation_exists(conversation_id)
        project_id = self._project_for_conversation(conversation_id)
        frozen = freeze_effective_settings(self.service.repository, request.response_preferences)
        if request.reasoning_effort is not None:
            frozen.append(
                {
                    "key": "reasoning_effort",
                    "requested": request.reasoning_effort,
                    "actual": request.reasoning_effort,
                }
            )
        effective_mode = (
            "plan" if (request.mode == "plan" or wants_plan_only(request.message)) else request.mode
        )
        parsed_constraints = extract_constraints(request.message, request.constraints)
        constraint_texts = [c.text for c in parsed_constraints]

        snapshot, created = self.store.create_or_get_run(
            conversation_id=conversation_id,
            project_id=project_id,
            client_request_id=str(request.client_request_id),
            mode=effective_mode,
            goal=request.message,
            parent_run_id=str(request.parent_run_id) if request.parent_run_id else None,
            model=request.model,
            skill_id=request.skill_id,
            constraints=constraint_texts,
            frozen_settings=frozen,
        )
        if not created:
            return snapshot, 200

        run_id = snapshot.id
        expected_rev = (
            request.expected_revision
            if request.expected_revision is not None
            else int(detail["revision"])
        )
        turn_request = self._build_turn_request(conversation_id, request, expected_rev)
        with self._lock:
            self._saved_requests[run_id] = turn_request

        # Always persist initial checkpoint with turn_request so worker/recovery can execute
        # cleanly.
        self.store.save_checkpoint(
            run_id,
            data={
                "reason": "submitted",
                "plan_version": 0,
                "mode": effective_mode,
                "turn_request": turn_request.model_dump(mode="json"),
            },
        )
        snapshot = self.store.get_run(run_id)

        has_active_sibling = self.store.has_active_run_for_conversation(
            conversation_id, exclude_run_id=run_id
        )
        if worker is not None and auth_store is not None and principal is not None:
            _enqueue_public_pointer(
                auth_store,
                run_id=run_id,
                user=principal,
                conversation_id=conversation_id,
                project_id=project_id,
                state="queued",
                clear_lease=True,
            )
            if has_active_sibling:
                self.store.append_event(
                    run_id,
                    event_type="run.state",
                    state="queued",
                    summary="当前会话有运行中的任务，已排队等待顺序执行…",
                    payload={"state": "queued", "queued_behind_active": True},
                )
                snapshot = self.store.get_run(run_id)
            worker.wake()
            return snapshot, 201

        _enqueue_public_pointer(
            auth_store,
            run_id=run_id,
            user=principal,
            conversation_id=conversation_id,
            project_id=project_id,
            state="running",
        )
        self._launch_execution(
            run_id=run_id,
            snapshot=snapshot,
            turn_request=turn_request,
            agent_factory=agent_factory,
            app=app,
            principal=principal,
            auth_store=auth_store,
            event_loop=event_loop,
        )
        return snapshot, 201

    def _start_supplement_reply(
        self, run_id, snapshot, text, control_id, hooks, auth_store, principal
    ) -> None:
        """Respond independently while the original request or tool is in flight."""
        reply_ready = threading.Event()
        with self._lock:
            hooks = self._active_hooks.get(run_id) or hooks
            if hooks is not None:
                hooks.add_instruction(text, reply_ready)
            else:
                self._deferred_supplements.setdefault(run_id, []).append((text, reply_ready))

        def mark_ready():
            reply_ready.set()
            with self._lock:
                waiting = self._deferred_supplements.get(run_id)
                if waiting:
                    remaining = [
                        (message, gate) for message, gate in waiting if gate is not reply_ready
                    ]
                    if remaining:
                        self._deferred_supplements[run_id] = remaining
                    else:
                        self._deferred_supplements.pop(run_id, None)

        def respond():
            try:
                try:
                    reply_context = active_run_hooks.set(hooks)
                    try:
                        answer = supplement_reply(snapshot, text, auth_store, principal)
                    finally:
                        active_run_hooks.reset(reply_context)
                except Exception:
                    answer = FALLBACK_REPLY
                if not reply_ready.is_set() and (hooks is None or not hooks.stop_event.is_set()):
                    if hooks is None and self.store.get_run(run_id).state in (
                        "succeeded",
                        "failed",
                        "partial",
                        "cancelled",
                    ):
                        return
                    self.store.append_event(
                        run_id,
                        event_type="message.note",
                        summary=answer[:160],
                        payload={
                            "kind": "supplement_reply",
                            "text": answer,
                            "control_id": control_id,
                        },
                    )
            finally:
                mark_ready()

        ctx = copy_context()
        try:
            threading.Thread(
                target=lambda: ctx.run(respond),
                name=f"agent-supplement-{run_id[:8]}",
                daemon=True,
            ).start()
        except Exception:
            # No failed auxiliary request may leave the substantive task blocked.
            try:
                self.store.append_event(
                    run_id,
                    event_type="message.note",
                    summary=FALLBACK_REPLY[:160],
                    payload={
                        "kind": "supplement_reply",
                        "text": FALLBACK_REPLY,
                        "control_id": control_id,
                    },
                )
            finally:
                mark_ready()

    def control_run(
        self,
        run_id: str,
        request: AgentRunControlRequest,
        *,
        app=None,
        principal: dict | None = None,
        auth_store=None,
        event_loop: asyncio.AbstractEventLoop | None = None,
    ) -> AgentRunControlResponse:
        resp = self.store.record_control(
            run_id,
            control_request_id=str(request.control_request_id),
            action=request.action,
            message=request.message,
            expected_version=request.expected_version,
            step_id=request.step_id,
        )
        if request.action == "cancel":
            snap_before = self.store.get_run(run_id)
            was_running_in_process = False
            with self._lock:
                hooks = self._active_hooks.get(run_id)
                if hooks is not None:
                    was_running_in_process = True
                    hooks.stop_event.set()
                for _aid, (ev, holder) in list(self._approval_waiters.items()):
                    if holder.get("run_id") != run_id:
                        continue
                    holder["decision"] = "reject"
                    ev.set()
            # Best-effort cancel any linked external compute job and record separately.
            if auth_store is not None and principal is not None:
                try:
                    from astroagent import compute_tasks

                    ext_ids: set[str] = set()
                    cp = self.store.get_latest_checkpoint(run_id)
                    if cp and cp.get("data", {}).get("external_job_id"):
                        ext_ids.add(str(cp["data"]["external_job_id"]))
                    for st in snap_before.steps:
                        if (
                            st.result_ref
                            and st.result_ref.kind == "compute_task"
                            and st.result_ref.id
                        ):
                            ext_ids.add(str(st.result_ref.id))
                    for ext_id in ext_ids:
                        try:
                            compute_tasks.cancel(
                                auth_store,
                                principal["id"],
                                principal["namespace"],
                                snap_before.project_id,
                                ext_id,
                            )
                        except Exception:
                            pass
                except Exception:
                    pass
            if not was_running_in_process and snap_before.state in (
                "queued",
                "paused",
                "waiting_approval",
                "waiting_job",
            ):
                self.store.append_event(
                    run_id,
                    event_type="run.finished",
                    state="cancelled",
                    unread=False,
                    error_code="generation_stopped",
                    error_message="已取消当前任务。",
                    summary="已取消当前任务。",
                    payload={"state": "cancelled", "error_code": "generation_stopped"},
                )
                _update_public_pointer(auth_store, run_id, "cancelled", release_lease=True)
            else:
                _update_public_pointer(auth_store, run_id, "cancelling")
        elif request.action in ("supplement", "revise") and request.message:
            if not self.store.claim_supplement_reply(run_id, resp.id):
                return resp
            snap = self.store.get_run(run_id)
            with self._lock:
                hooks = self._active_hooks.get(run_id)
            self._start_supplement_reply(
                run_id, snap, request.message, resp.id, hooks, auth_store, principal
            )
            if snap.mode == "plan" and snap.state == "waiting_approval":
                self.store.append_event(
                    run_id,
                    event_type="run.state",
                    state="queued",
                    summary="正在重新规划…",
                    payload={"state": "queued"},
                )
                worker = getattr(getattr(app, "state", None), "agent_worker", None)
                if worker is not None and auth_store is not None and principal is not None:
                    _enqueue_public_pointer(
                        auth_store,
                        run_id=run_id,
                        user=principal,
                        conversation_id=snap.conversation_id,
                        project_id=snap.project_id,
                        state="queued",
                        clear_lease=True,
                    )
                    worker.wake()
                else:
                    cp = self.store.get_latest_checkpoint(run_id)
                    self._launch_execution(
                        run_id=run_id,
                        snapshot=self.store.get_run(run_id),
                        turn_request=TurnRequest.model_validate(cp["data"]["turn_request"]),
                        agent_factory=_agent_factory_for_model(
                            snap.model, cp["data"]["turn_request"].get("reasoning_effort")
                        ),
                        app=app,
                        principal=principal,
                        auth_store=auth_store,
                        event_loop=event_loop,
                    )
                return resp
        elif request.action in ("approve_plan", "resume"):
            snap = self.store.get_run(run_id)
            cp = self.store.get_latest_checkpoint(run_id)
            cp_data = (
                cp.get("data") if isinstance(cp, dict) and isinstance(cp.get("data"), dict) else {}
            )
            if request.action == "approve_plan":
                snap = self.store.promote_plan_to_execute(run_id, target_mode="agent")
            else:
                if snap.state not in ("cancelled", "paused"):
                    raise ServiceError(
                        409, "run_not_resumable", "当前任务未处于已停止状态，无法继续。"
                    )
                conv_runs = self.store.list_conversation_runs(snap.conversation_id, limit=100)
                if conv_runs and conv_runs[-1].id != snap.id:
                    raise ServiceError(
                        409, "run_cannot_resume", "中途已插入新的对话，无法继续该已停止的任务。"
                    )
                stopped_turn_id = cp_data.get("stopped_turn_id") or snap.turn_id
                turns = self.service.repository.history(snap.conversation_id)
                rolled_back = False
                if stopped_turn_id:
                    if turns and turns[-1].turn_id != stopped_turn_id:
                        raise ServiceError(
                            409,
                            "run_cannot_resume",
                            ("中途已插入新的对话，无法继续该已停止的任务。"),
                        )
                    rolled_back = self.service.repository.rollback_stopped_turn(
                        snap.conversation_id, str(stopped_turn_id)
                    )
                snap_before_resume = snap
                snap = self.store.reopen_for_resume(run_id)
                resp.run_state = snap.state
            with self._lock:
                saved_req = self._saved_requests.get(run_id)
            if saved_req is None:
                raw_tr = cp_data.get("turn_request")
                if isinstance(raw_tr, dict):
                    saved_req = TurnRequest.model_validate(raw_tr)
                else:
                    detail = self.service.repository.detail(snap.conversation_id)
                    saved_req = TurnRequest(
                        message=snap.goal,
                        client_request_id=snap.client_request_id,
                        expected_revision=int(detail["revision"]),
                        model=snap.model,
                    )
            if request.action == "resume":
                detail = self.service.repository.detail(snap.conversation_id)
                # Keep the original run's client_request_id whenever the stopped turn was
                # rolled back so the resumed Turn and AgentRun share one stable identity.
                next_req_id = (
                    snap.client_request_id if (rolled_back or not stopped_turn_id) else str(uuid4())
                )
                saved_req = saved_req.model_copy(
                    update={
                        "client_request_id": next_req_id,
                        "expected_revision": int(detail["revision"]),
                    }
                )
                with self._lock:
                    self._saved_requests[run_id] = saved_req
                resume_state = cp_data.get("resume_state")
                if isinstance(resume_state, dict):
                    # A cancellation can arrive after a step's start event was
                    # saved. Never reuse its identity on the next execution.
                    resume_state = dict(resume_state)
                    step_ids = [
                        int(step.id[5:])
                        for step in snap_before_resume.steps
                        if step.id.startswith("step-") and step.id[5:].isdigit()
                    ]
                    resume_state["step_counter"] = max(
                        [int(resume_state.get("step_counter") or 0), *step_ids]
                    )
                self.store.save_checkpoint(
                    run_id,
                    data={
                        "reason": "resumed",
                        "resumable": True,
                        # Only a cooperative cancel acknowledged by the
                        # previous worker may bypass crash-only recovery.
                        "clean_user_stop": (
                            cp_data.get("reason") == "cancelled"
                            and cp_data.get("resumable") is True
                            and cp_data.get("clean_user_stop", True) is True
                            and snap_before_resume.error_code == "generation_stopped"
                        ),
                        "turn_request": saved_req.model_dump(mode="json"),
                        "resume_state": resume_state,
                    },
                )
            worker = getattr(getattr(app, "state", None), "agent_worker", None)
            if worker is not None and auth_store is not None and principal is not None:
                _enqueue_public_pointer(
                    auth_store,
                    run_id=run_id,
                    user=principal,
                    conversation_id=snap.conversation_id,
                    project_id=snap.project_id,
                    state="queued",
                    clear_lease=True,
                )
                worker.wake()
            else:
                _enqueue_public_pointer(
                    auth_store,
                    run_id=run_id,
                    user=principal,
                    conversation_id=snap.conversation_id,
                    project_id=snap.project_id,
                    state="running",
                )
                self._launch_execution(
                    run_id=run_id,
                    snapshot=snap,
                    turn_request=saved_req,
                    agent_factory=_agent_factory_for_model(snap.model, saved_req.reasoning_effort),
                    app=app,
                    principal=principal,
                    auth_store=auth_store,
                    event_loop=event_loop,
                )
        return resp

    def decide_approval(
        self,
        run_id: str,
        approval_id: str,
        *,
        decision: str,
        decision_by: str,
        reason: str | None = None,
    ) -> AgentApprovalDecisionResponse:
        resp = self.store.decide_approval(
            run_id,
            approval_id,
            decision=decision,
            decision_by=decision_by,
            reason=reason,
        )
        with self._lock:
            waiter_pair = self._approval_waiters.get(approval_id)
            if waiter_pair is not None:
                ev, holder = waiter_pair
                holder["decision"] = decision
                ev.set()
        return resp

    def list_runs(
        self,
        *,
        conversation_id: str | None = None,
        project_id: str | None = None,
        state: str | None = None,
        limit: int = 50,
    ) -> list[AgentRunSummary]:
        return self.store.list_runs(
            conversation_id=conversation_id, project_id=project_id, state=state, limit=limit
        )

    def get_run(self, run_id: str) -> AgentRunSnapshot:
        return self.store.get_run(run_id)

    def conversation_timeline(self, conversation_id: str) -> ConversationTimelineResponse:
        """Return V2.7 runs plus read-only trace timeline for older pre-V2.7 turns."""
        detail = self.service.repository.detail(conversation_id)
        runs = self.store.list_conversation_runs(conversation_id)
        run_turn_ids = {r.turn_id for r in runs if r.turn_id}
        legacy_turns = []
        traces_store = getattr(self.service, "traces", None)
        if traces_store is not None:
            for idx, turn in enumerate(detail.get("turns") or []):
                tid = str(turn.get("turn_id") or "")
                if not tid or tid in run_turn_ids:
                    continue
                trace = traces_store.get(conversation_id, tid)
                if trace is not None and trace.spans:
                    legacy_turns.append(
                        map_legacy_trace_to_timeline(turn_id=tid, ordinal=idx + 1, trace=trace)
                    )
        return ConversationTimelineResponse(
            conversation_id=conversation_id,
            runs=runs,
            legacy_turns=legacy_turns,
        )
