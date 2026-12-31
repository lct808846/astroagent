"Context-local runtime hooks connecting AstroAgent._run to V2.7 policy, approvals, and steering."

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from astroagent.agent_policy import (
    ParsedConstraint,
    PolicyDecision,
    evaluate_tool_policy,
    extract_constraints,
)
from astroagent.agent_schemas import AgentBudgetSummary, AgentMode

if TYPE_CHECKING:
    from astroagent.system_capabilities import Context


@dataclass
class AgentRunHooks:
    run_id: str
    conversation_id: str
    project_id: str | None
    mode: AgentMode
    goal: str
    turn_attachments: tuple = ()
    lease_generation: int | None = None
    budget: AgentBudgetSummary = field(default_factory=AgentBudgetSummary)
    constraints: list[ParsedConstraint] = field(default_factory=list)
    stop_event: threading.Event = field(default_factory=threading.Event)
    lease_lost_event: threading.Event = field(default_factory=threading.Event)
    request_approval_fn: Callable[[str, str, str, PolicyDecision], str] | None = None
    consume_approval_fn: Callable[[str, str, str, str, str], bool] | None = None
    prepare_plan: Callable[..., str] | None = None
    explicit_plan_mode: bool = False
    plan_executor: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    on_budget_fn: Callable[[int, int, int], None] | None = None
    on_checkpoint_fn: Callable[[dict[str, Any]], None] | None = None
    initial_resume_state: dict[str, Any] | None = None
    last_resume_state: dict[str, Any] | None = None
    system_context: Context | None = None
    workspace_executor: Callable[[str, dict[str, Any], str], dict[str, Any]] | None = None
    artifact_exists_fn: Callable[[str], bool] | None = None
    sandbox_executor: Callable[[str, dict[str, Any], str], dict[str, Any]] | None = None
    schedule_executor: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None
    stage_dataset_fn: Callable[[str, str, str], dict[str, Any] | None] | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _pending_instructions: list[str] = field(default_factory=list)
    _pending_instruction_replies: list[threading.Event] = field(default_factory=list)
    _consecutive_errors: dict[tuple[str, str], int] = field(default_factory=dict)
    max_retries_per_step: int = 2
    retries_used: int = 0

    _reply_spans: list[dict] = field(default_factory=list)

    def add_reply_span(self, span: dict):
        with self._lock:
            self._reply_spans.append(span)

    def drain_reply_spans(self) -> list[dict]:
        with self._lock:
            spans, self._reply_spans = self._reply_spans, []
            return spans

    def add_instruction(self, text: str, reply_ready: threading.Event | None = None) -> None:
        clean = text.strip()
        if not clean:
            return
        with self._lock:
            self._pending_instructions.append(clean)
            if reply_ready is not None:
                self._pending_instruction_replies.append(reply_ready)
            merged = [c.text for c in self.constraints] + [clean]
            self.constraints = extract_constraints(self.goal, merged)

    def has_pending_instructions(self) -> bool:
        with self._lock:
            return bool(self._pending_instructions)

    def drain_instructions(self) -> list[str]:
        # Wait for the independent, bounded user-facing reply before starting
        # the next inference. Do not hold the lock while the reply worker runs.
        deadline = time.monotonic() + 12.0
        while not self.stop_event.is_set():
            with self._lock:
                waiting = [
                    event for event in self._pending_instruction_replies if not event.is_set()
                ]
                if not waiting or time.monotonic() >= deadline:
                    # Fail open to the substantive task even if a reply worker
                    # cannot be scheduled. The persisted receipt remains visible.
                    for event in waiting:
                        event.set()
                    items = list(self._pending_instructions)
                    self._pending_instructions.clear()
                    self._pending_instruction_replies.clear()
                    return items
            waiting[0].wait(0.05)
        return []

    def active_constraints_prompt(self) -> str:
        with self._lock:
            items = list(self.constraints)
        if not items:
            return ""
        lines = ["当前任务有效约束（必须严格遵守，不可绕过）："]
        for c in items:
            lines.append(f"- {c.text}")
        return "\n".join(lines)

    def check_tool_allowed(
        self,
        *,
        step_id: str,
        tool_name: str,
        tool_source: str,
        tool_version: str,
        arguments: dict[str, Any],
        target_version: str = "",
    ) -> tuple[bool, str | None]:
        with self._lock:
            constraints = list(self.constraints)
        decision = evaluate_tool_policy(
            mode=self.mode,
            tool_name=tool_name,
            tool_source=tool_source,
            tool_version=tool_version,
            arguments=arguments,
            constraints=constraints,
            project_id=self.project_id,
            target_version=target_version,
        )
        if decision.outcome == "allow":
            return True, None
        if decision.outcome == "deny":
            return False, decision.reason

        # Require explicit bound user approval.
        if self.request_approval_fn is None or self.consume_approval_fn is None:
            return False, decision.reason
        approval_id = self.request_approval_fn(step_id, tool_name, tool_version, decision)
        if not approval_id:
            return False, "用户已拒绝此操作或授权已过期；请调整计划或直接说明现状，禁止绕过拒绝。"
        ok = self.consume_approval_fn(
            approval_id,
            tool_name,
            tool_version,
            decision.arguments_sha256,
            target_version,
        )
        if not ok:
            return False, "授权核验未通过（已过期、参数已变化或已被使用），未执行该操作。"
        return True, None

    def record_tool_outcome(self, tool_name: str, error_code: str | None) -> bool:
        """Track consecutive identical errors. Returns True if loop-breaker trips."""
        with self._lock:
            if not error_code:
                for key in list(self._consecutive_errors):
                    if key[0] == tool_name:
                        self._consecutive_errors.pop(key, None)
                return False
            key = (tool_name, error_code)
            count = self._consecutive_errors.get(key, 0) + 1
            self._consecutive_errors[key] = count
            return count >= 2


active_run_hooks: ContextVar[AgentRunHooks | None] = ContextVar("active_run_hooks", default=None)
