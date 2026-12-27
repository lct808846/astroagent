"""本机会话接口、持久轮次和历史引用；不改变原聊天协议。"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StrictInt, field_validator

from astroagent.attachment_schemas import ChatAttachment
from astroagent.export_schemas import PlotSpec
from astroagent.literature_schemas import LiteratureSaveReceipt
from astroagent.memory_schemas import MemoryContextTrace, MemorySaveReceipt
from astroagent.model_schemas import ReasoningEffort
from astroagent.schemas import ChatResponse, ErrorInfo
from astroagent.skill_schemas import SkillResolution
from astroagent.trace_schemas import RunTrace


class ConversationTitle(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(default="新会话", min_length=1, max_length=80)


class ConversationCreate(ConversationTitle):
    project_id: UUID | None = None


class ConversationRename(ConversationTitle):
    title: str = Field(min_length=1, max_length=80)
    expected_metadata_revision: StrictInt | None = Field(default=None, ge=0)


class ResourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["table", "snapshot", "document"]
    id: str = Field(min_length=1, max_length=128)
    version_label: str | None = Field(default=None, max_length=32)
    name: str | None = Field(default=None, max_length=160)
    sha256: str | None = Field(default=None, max_length=64)


class KnowledgeCitation(BaseModel):
    project_id: str
    document_id: str
    version_id: str
    unit_id: str
    title: str
    filename: str
    page: int | None = None
    line_start: int | None = None
    line_end: int | None = None
    locator: str = ""
    text_sha256: str = ""
    excerpt: str = ""
    stale: bool = False


class TurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=4000)
    client_request_id: str
    expected_revision: StrictInt = Field(ge=0)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    reasoning_effort: ReasoningEffort | None = None
    attachments: list[ChatAttachment] = Field(default_factory=list)
    tool_mode: Literal["auto", "plot", "compute"] | None = Field(default=None)
    skill_id: str | None = Field(default=None, min_length=1, max_length=64)
    skill_ids: list[str] = Field(default_factory=list, max_length=8)
    response_preferences: str = Field(default="", max_length=2000)
    knowledge_scope: Literal["none", "auto", "selected"] = "auto"
    knowledge_document_ids: list[str] = Field(default_factory=list, max_length=20)
    knowledge_version_ids: list[str] = Field(default_factory=list, max_length=20)
    memory_scope: Literal["default", "project_only"] | None = None
    resource_refs: list[ResourceRef] = Field(default_factory=list, max_length=12)

    @field_validator("client_request_id")
    @classmethod
    def uuid_string(cls, value):
        return str(UUID(value))


class ResultReference(BaseModel):
    turn_id: str
    family: Literal["simbad", "ads", "gaia", "vizier"]
    result_index: int


class ContextRecord(BaseModel):
    strategy_version: str = "1"
    included_turn_ids: list[str] = Field(default_factory=list)
    omitted_turn_ids: list[str] = Field(default_factory=list)
    omissions: list[dict[str, str]] = Field(default_factory=list)
    referenced_results: list[ResultReference] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    delivered_characters: int = 0
    delivered_bytes: int = 0
    memory_context: MemoryContextTrace | None = None
    knowledge_scope: str | None = None
    knowledge_retrieval_mode: str | None = None
    knowledge_candidates_count: int = 0
    knowledge_delivered_count: int = 0
    knowledge_evidence_status: str | None = None
    knowledge_citations: list[KnowledgeCitation] = Field(default_factory=list)
    resource_refs: list[ResourceRef] = Field(default_factory=list)

    @field_validator("resource_refs", mode="before")
    @classmethod
    def skip_retired_references(cls, refs):
        # Historical turns can contain references to retired project resource types.
        if isinstance(refs, list):
            return [r for r in refs if not isinstance(r, dict) or r.get("kind") != "baseline"]
        return refs


class Conversation(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    revision: int
    metadata_revision: int = 0


class ArchivedConversation(Conversation):
    archived_at: str


class Turn(BaseModel):
    _auto_title_eligible: bool = PrivateAttr(default=False)
    conversation_id: str
    turn_id: str
    revision: int
    client_request_id: str
    message: str
    model: str | None = None
    attachments: list[ChatAttachment] = Field(default_factory=list)
    execution_status: Literal["running", "completed", "failed", "interrupted"]
    received_at: str
    completed_at: str | None = None
    context: ContextRecord = Field(default_factory=ContextRecord)
    response: ChatResponse | None = None
    skill_resolution: SkillResolution | None = None
    literature_receipts: list[LiteratureSaveReceipt] = Field(default_factory=list)
    memory_receipts: list[MemorySaveReceipt] = Field(default_factory=list)
    run_trace: RunTrace | None = None
    trace_status: Literal["available", "unavailable", "not_recorded"] = "not_recorded"
    model_usage: dict[str, int | None] = Field(default_factory=dict)
    error: ErrorInfo | None = None


class TurnSummary(BaseModel):
    turn_id: str
    revision: int
    message: str
    model: str | None = None
    execution_status: str
    received_at: str
    completed_at: str | None
    response_status: str | None


class ConversationDetail(Conversation):
    turns: list[TurnSummary]


class ConversationBundle(BaseModel):
    conversation: ConversationDetail
    turns: list[Turn] = Field(default_factory=list)
    has_more_before: bool = False
    oldest_ordinal: int | None = None
    total_turns: int | None = None
    etag: str | None = None


class ArtifactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    plots: list[PlotSpec] = Field(default_factory=list, max_length=3)


class ArtifactInfo(BaseModel):
    artifact_id: str
    conversation_id: str
    turn_id: str
    snapshot_sha256: str
    exporter_version: str
    export_status: Literal["success", "partial"]
    created_at: str
    expires_at: str
    manifest_url: str
    download_url: str
    figures: list[dict[str, str]]


class TurnFailureResponse(BaseModel):
    error: ErrorInfo
    conversation_id: str | None = None
    turn_id: str | None = None
