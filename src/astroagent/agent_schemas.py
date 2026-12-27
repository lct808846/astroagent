"""Pydantic contracts for V2.7 persistent agent runs, timeline events, artifacts, and logs."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from astroagent.attachment_schemas import ChatAttachment
from astroagent.conversation_schemas import ResourceRef
from astroagent.model_schemas import ReasoningEffort
from astroagent.trace_schemas import ModelUsageSummary

AgentMode = Literal["chat", "research", "agent", "plan"]
AgentRunState = Literal[
    "queued",
    "planning",
    "running",
    "verifying",
    "waiting_input",
    "waiting_approval",
    "waiting_job",
    "pausing",
    "paused",
    "cancelling",
    "cancelled",
    "succeeded",
    "partial",
    "failed",
]
AgentStepKind = Literal[
    "plan",
    "tool",
    "model",
    "file",
    "sandbox",
    "compute",
    "approval",
    "verify",
    "report",
]
AgentStepStatus = Literal[
    "pending",
    "running",
    "waiting_approval",
    "waiting_job",
    "completed",
    "failed",
    "skipped",
    "cancelled",
    "stale",
]
AgentEventType = Literal[
    "browser.request",
    "plan.updated",
    "step.started",
    "step.progress",
    "step.completed",
    "step.failed",
    "approval.requested",
    "approval.resolved",
    "artifact.created",
    "artifact.changed",
    "message.note",
    "message.delta",
    "message.reset",
    "run.state",
    "run.finished",
]
AgentArtifactKind = Literal[
    "file",
    "diff",
    "table",
    "figure",
    "report",
    "log",
    "snapshot",
    "provenance",
    "notebook",
]
AgentControlAction = Literal[
    "supplement",
    "revise",
    "resume",
    "cancel",
    "retry",
    "mark_read",
    "approve_plan",
]
AgentApprovalStatus = Literal["pending", "approved", "rejected", "expired", "superseded"]


class DiffStats(BaseModel):
    added: int = Field(default=0, ge=0)
    removed: int = Field(default=0, ge=0)


class AgentRunArtifact(BaseModel):
    id: str
    run_id: str
    step_id: str | None = None
    attempt: int | None = Field(default=None, ge=1)
    kind: AgentArtifactKind
    path: str = ""
    title: str
    version: int = Field(default=1, ge=1)
    sha256: str = ""
    size_bytes: int = Field(default=0, ge=0)
    mime_type: str = "text/plain"
    added_lines: int = Field(default=0, ge=0)
    removed_lines: int = Field(default=0, ge=0)
    diff_text: str | None = None
    before_content: str | None = None
    after_content: str | None = None
    preview_url: str | None = None
    source_ref: dict[str, str] | None = None
    binary: bool = False
    created_at: str


class AgentStepAttempt(BaseModel):
    id: str
    step_id: str
    attempt: int = Field(ge=1)
    status: Literal["running", "waiting_job", "completed", "failed", "cancelled"]
    tool_name: str = ""
    tool_version: str = ""
    external_job_id: str | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    arguments_summary: dict[str, Any] = Field(default_factory=dict)
    query_text: str | None = None
    code_text: str | None = None
    stdout_excerpt: str | None = None
    stderr_excerpt: str | None = None
    diff_text: str | None = None
    diff_stats: DiffStats | None = None
    sources: list[dict[str, str]] = Field(default_factory=list)
    retry_reason: str | None = None
    result_summary: str | None = None
    result_count: int | None = Field(default=None, ge=0)
    truncated: bool | None = None
    result_ref: dict[str, str] | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: str
    ended_at: str | None = None


class AgentStep(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    id: str
    ordinal: int = Field(ge=0)
    plan_version: int = Field(default=1, ge=0)
    kind: AgentStepKind
    action: str
    title: str
    target: str = ""
    status: AgentStepStatus
    current_attempt: int = Field(default=0, ge=0)
    depends_on: list[str] = Field(default_factory=list)
    expected_output: str | None = None
    result_summary: str | None = None
    result_count: int | None = Field(default=None, ge=0)
    truncated: bool | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    diff_stats: DiffStats | None = None
    artifact_ids: list[str] = Field(default_factory=list)
    trace_span_id: str | None = None
    result_ref: dict[str, str] | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    attempts: list[AgentStepAttempt] = Field(default_factory=list)


class AgentEvent(BaseModel):
    run_id: str
    seq: int = Field(ge=1)
    type: AgentEventType
    step_id: str | None = None
    attempt: int | None = Field(default=None, ge=1)
    summary: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class AgentApprovalRecord(BaseModel):
    id: str
    run_id: str
    step_id: str
    tool_name: str
    tool_version: str = ""
    arguments_sha256: str
    target_version: str = ""
    status: AgentApprovalStatus = "pending"
    summary: str = ""
    target: str = ""
    data_scope: str = ""
    estimated_cost: str = ""
    consequences: str = ""
    sanitized_arguments: dict[str, Any] = Field(default_factory=dict)
    expires_at: str
    created_at: str
    decided_at: str | None = None


class AgentPlanStepSpec(BaseModel):
    id: str
    title: str
    action: str = ""
    depends_on: list[str] = Field(default_factory=list)
    expected_output: str = ""
    status: AgentStepStatus = "pending"


class AgentPlanSnapshot(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    version: int = Field(default=0, ge=0)
    summary: str = ""
    constraints: list[str] = Field(default_factory=list)
    deliverables: list[str] = Field(default_factory=list)
    steps: list[AgentPlanStepSpec] = Field(default_factory=list)


class AgentRunSummary(BaseModel):
    id: str
    conversation_id: str
    project_id: str | None = None
    turn_id: str | None = None
    parent_run_id: str | None = None
    client_request_id: str
    mode: AgentMode = "chat"
    state: AgentRunState
    goal: str
    constraint_version: int = Field(default=1, ge=1)
    plan_version: int = Field(default=0, ge=0)
    last_seq: int = Field(default=0, ge=0)
    unread: bool = False
    step_count: int = Field(default=0, ge=0)
    completed_step_count: int = Field(default=0, ge=0)
    pending_approvals: int = Field(default=0, ge=0)
    error_code: str | None = None
    error_message: str | None = None
    created_at: str
    updated_at: str
    started_at: str | None = None
    finished_at: str | None = None


class FrozenSettingEntry(BaseModel):
    key: str
    requested: str
    actual: str
    diff_reason: str = ""


class AgentBudgetSummary(BaseModel):
    max_rounds: int = Field(default=0, ge=0)
    max_tool_calls: int = Field(default=0, ge=0)
    max_retries_per_step: int = Field(default=2, ge=0)
    rounds_used: int = Field(default=0, ge=0)
    tool_calls_used: int = Field(default=0, ge=0)
    retries_used: int = Field(default=0, ge=0)


class AgentApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    reason: str | None = Field(default=None, max_length=600)


class AgentApprovalDecisionResponse(BaseModel):
    approval: AgentApprovalRecord
    run_state: AgentRunState


class AgentRunSnapshot(AgentRunSummary):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    model: str | None = None
    skill_id: str | None = None
    constraints: list[str] = Field(default_factory=list)
    plan: AgentPlanSnapshot | None = None
    plan_revisions: list[dict[str, Any]] = Field(default_factory=list)
    frozen_settings: list[FrozenSettingEntry] = Field(default_factory=list)
    budget: AgentBudgetSummary | None = None
    steps: list[AgentStep] = Field(default_factory=list)
    events: list[AgentEvent] = Field(default_factory=list)
    artifacts: list[AgentRunArtifact] = Field(default_factory=list)
    approvals: list[AgentApprovalRecord] = Field(default_factory=list)
    answer_text: str = ""
    usage: ModelUsageSummary | None = None
    trace_id: str | None = None


class AgentRunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=4000)
    client_request_id: UUID
    expected_revision: int | None = Field(default=None, ge=0)
    mode: AgentMode = "chat"
    parent_run_id: UUID | None = None
    constraints: list[str] = Field(default_factory=list, max_length=20)
    attachments: list[ChatAttachment] = Field(default_factory=list, max_length=10)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    reasoning_effort: ReasoningEffort | None = None
    tool_mode: Literal["auto", "plot", "compute"] | None = None
    skill_id: str | None = Field(default=None, min_length=1, max_length=64)
    skill_ids: list[str] = Field(default_factory=list, max_length=8)
    knowledge_scope: Literal["none", "auto", "selected"] = "auto"
    knowledge_document_ids: list[str] = Field(default_factory=list, max_length=20)
    knowledge_version_ids: list[str] = Field(default_factory=list, max_length=20)
    memory_scope: Literal["default", "project_only"] | None = None
    resource_refs: list[ResourceRef] = Field(default_factory=list, max_length=12)
    response_preferences: str = Field(default="", max_length=2000)

    @field_validator("message")
    @classmethod
    def check_message(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("消息不能为空。")
        return text

    @field_validator("constraints")
    @classmethod
    def check_constraints(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in values:
            text = str(item).strip()
            if text:
                cleaned.append(text[:300])
        return cleaned


class AgentRunControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    control_request_id: UUID
    action: AgentControlAction
    message: str | None = Field(default=None, max_length=4000)
    expected_version: int | None = Field(default=None, ge=0)
    step_id: str | None = Field(default=None, max_length=120)


class AgentRunControlResponse(BaseModel):
    id: str
    run_id: str
    control_request_id: str
    action: AgentControlAction
    status: Literal["pending", "applied", "rejected", "superseded"]
    constraint_version: int = Field(ge=1)
    run_state: AgentRunState
    created_at: str
    applied_at: str | None = None


class LegacyTurnTimeline(BaseModel):
    """Read-only projection of historical pre-V2.7 turn traces (never fabricates steps)."""

    turn_id: str
    ordinal: int = Field(ge=1)
    trace_id: str | None = None
    status: str
    duration_ms: int | None = Field(default=None, ge=0)
    started_at: str | None = None
    ended_at: str | None = None
    steps: list[AgentStep] = Field(default_factory=list)


class ConversationTimelineResponse(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    conversation_id: str
    runs: list[AgentRunSnapshot] = Field(default_factory=list)
    legacy_turns: list[LegacyTurnTimeline] = Field(default_factory=list)
