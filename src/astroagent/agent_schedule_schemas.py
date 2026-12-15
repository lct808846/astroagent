"""Pydantic contracts for V2.7 M5 long-term research schedules, deliveries, and reports."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ScheduleCadence = Literal["once", "daily", "weekly", "monthly"]
ScheduleOutputTemplate = Literal["literature_digest", "catalog_monitor", "research_report"]
ScheduleDeliveryStatus = Literal["succeeded", "partial", "failed", "skipped"]


class ScheduleBudget(BaseModel):
    max_steps: int = Field(default=16, ge=1, le=64)
    max_tool_calls: int = Field(default=20, ge=1, le=64)
    max_wall_seconds: int = Field(default=600, ge=30, le=3600)


class AgentSchedulePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cadence: ScheduleCadence = "weekly"
    timezone: str = Field(default="Asia/Shanghai", min_length=1, max_length=64)
    hour: int = Field(default=9, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    weekday: int | None = Field(default=0, ge=0, le=6)
    day_of_month: int | None = Field(default=1, ge=1, le=28)
    end_at: str | None = Field(default=None, max_length=64)
    sources: list[str] = Field(default_factory=lambda: ["ads"], max_length=8)
    output_template: ScheduleOutputTemplate = "literature_digest"
    constraints: list[str] = Field(default_factory=list, max_length=16)


class AgentSchedulePreviewResponse(BaseModel):
    timezone: str
    next_runs_utc: list[str] = Field(default_factory=list)
    next_runs_local: list[str] = Field(default_factory=list)
    auto_actions: list[str] = Field(default_factory=list)


class AgentScheduleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=120)
    cadence: ScheduleCadence = "weekly"
    timezone: str = Field(default="Asia/Shanghai", min_length=1, max_length=64)
    hour: int = Field(default=9, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    weekday: int | None = Field(default=0, ge=0, le=6)
    day_of_month: int | None = Field(default=1, ge=1, le=28)
    end_at: str | None = Field(default=None, max_length=64)
    sources: list[str] = Field(default_factory=lambda: ["ads"], max_length=8)
    query_spec: dict[str, Any] = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list, max_length=16)
    output_template: ScheduleOutputTemplate = "literature_digest"
    channels: list[Literal["in_app", "browser", "email"]] = Field(
        default_factory=lambda: ["in_app"], max_length=3
    )
    budget: ScheduleBudget = Field(default_factory=ScheduleBudget)
    enabled: bool = True
    conversation_id: str | None = None


class AgentScheduleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    cadence: ScheduleCadence | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    hour: int | None = Field(default=None, ge=0, le=23)
    minute: int | None = Field(default=None, ge=0, le=59)
    weekday: int | None = Field(default=None, ge=0, le=6)
    day_of_month: int | None = Field(default=None, ge=1, le=28)
    end_at: str | None = Field(default=None, max_length=64)
    sources: list[str] | None = Field(default=None, max_length=8)
    query_spec: dict[str, Any] | None = None
    constraints: list[str] | None = Field(default=None, max_length=16)
    output_template: ScheduleOutputTemplate | None = None
    channels: list[Literal["in_app", "browser", "email"]] | None = Field(default=None, max_length=3)
    budget: ScheduleBudget | None = None


class AgentScheduleItem(BaseModel):
    id: str
    project_id: str
    conversation_id: str | None = None
    name: str
    enabled: bool = False
    confirmed: bool = True
    timezone: str = "UTC"
    cadence: ScheduleCadence = "weekly"
    hour: int = 9
    minute: int = 0
    weekday: int | None = 0
    day_of_month: int | None = 1
    end_at: str | None = None
    sources: list[str] = Field(default_factory=list)
    query_spec: dict[str, Any] = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list)
    output_template: ScheduleOutputTemplate = "literature_digest"
    channels: list[str] = Field(default_factory=list)
    budget: ScheduleBudget = Field(default_factory=ScheduleBudget)
    next_run_at: str | None = None
    last_run_id: str | None = None
    last_report_version: int = 0
    consecutive_failures: int = 0
    last_error: str = ""
    proposed_by_run_id: str | None = None
    created_at: str
    updated_at: str


class AgentDeliveryItem(BaseModel):
    id: str
    schedule_id: str
    scheduled_for_utc: str
    run_id: str | None = None
    report_version: int = Field(default=1, ge=1)
    notification_key: str
    status: ScheduleDeliveryStatus = "succeeded"
    summary: str = ""
    new_items_count: int = Field(default=0, ge=0)
    verified_sources: list[str] = Field(default_factory=list)
    unavailable_sources: list[str] = Field(default_factory=list)
    report_path: str = ""
    provenance_path: str = ""
    bibtex_path: str = ""
    diff_from_version: int = Field(default=0, ge=0)
    diff_text: str = ""
    coverage_start: str = ""
    coverage_end: str = ""
    created_at: str
