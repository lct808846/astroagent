"""Pydantic schemas for Siderfolio collaborative LaTeX paper workspace."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

PaperRole = Literal["owner", "editor", "reviewer"]
PaperInviteRole = Literal["editor", "reviewer"]
PaperInvitationStatus = Literal["pending", "accepted", "declined", "revoked"]
PaperFileKind = Literal["text", "binary"]
PaperCompileStatus = Literal["queued", "running", "succeeded", "failed", "timeout"]
PaperVersionReason = Literal["init", "import", "manual", "compile", "restore", "suggestion"]
PaperCommentKind = Literal["comment", "suggestion"]
PaperCommentStatus = Literal["open", "resolved", "accepted", "rejected"]
PaperAnchorState = Literal["exact", "shifted", "detached"]


class PaperTemplateInfo(BaseModel):
    key: str
    name: str
    name_en: str
    description: str
    description_en: str
    main_file: str
    engine: Literal["xelatex"] = "xelatex"
    badge: str
    files: list[str]


class PaperMemberSummary(BaseModel):
    user_id: str
    email: str
    username: str
    avatar_url: str = ""
    role: PaperRole
    can_download: bool
    joined_at: datetime


class PaperInvitationSummary(BaseModel):
    id: UUID
    paper_id: UUID
    paper_title: str
    inviter_id: str
    inviter_name: str
    inviter_email: str
    invitee_id: str
    invitee_name: str
    invitee_email: str
    role: PaperInviteRole
    can_download: bool
    status: PaperInvitationStatus
    message: str = ""
    created_at: datetime
    responded_at: datetime | None = None


class PaperSummary(BaseModel):
    id: UUID
    title: str
    description: str = ""
    owner_id: str
    owner_name: str
    owner_project_id: UUID | None = None
    template_key: str = ""
    main_file: str
    compiler: Literal["xelatex"] = "xelatex"
    tree_version: int
    role: PaperRole
    can_download: bool
    current_version_number: int = 1
    last_successful_compile_id: UUID | None = None
    last_successful_version_number: int | None = None
    member_count: int = 1
    open_comment_count: int = 0
    created_at: datetime
    updated_at: datetime


class PaperFileEntry(BaseModel):
    id: UUID
    path: str
    kind: PaperFileKind
    mime_type: str
    size_bytes: int
    sha256: str
    is_main: bool = False
    updated_at: datetime
    updated_by: str | None = None


class PaperFileContent(BaseModel):
    id: UUID
    paper_id: UUID
    path: str
    kind: PaperFileKind
    mime_type: str
    size_bytes: int
    sha256: str
    text_content: str | None = None
    yjs_seq: int = 0
    tree_version: int
    updated_at: datetime
    updated_by: str | None = None


class PaperCompileDiagnostic(BaseModel):
    file: str
    line: int | None = None
    severity: Literal["error", "warning"]
    code: str
    message: str
    detail: str = ""


class PaperCompileJobSummary(BaseModel):
    id: UUID
    paper_id: UUID
    version_id: UUID
    version_number: int
    main_file: str
    engine: Literal["xelatex"] = "xelatex"
    status: PaperCompileStatus
    triggered_by: str
    triggered_by_name: str
    has_pdf: bool = False
    has_synctex: bool = False
    pdf_size_bytes: int | None = None
    pdf_sha256: str | None = None
    error_summary: str = ""
    diagnostics: list[PaperCompileDiagnostic] = Field(default_factory=list)
    duration_ms: int | None = None
    compiler_meta: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class PaperCompileJobDetail(PaperCompileJobSummary):
    log_text: str = ""


class PaperSynctexBox(BaseModel):
    page: int = Field(ge=1)
    x_pt: float = Field(ge=0)
    y_pt: float = Field(ge=0)
    width_pt: float = Field(ge=0)
    height_pt: float = Field(ge=0)
    x_ratio: float = Field(ge=0, le=1)
    y_ratio: float = Field(ge=0, le=1)
    w_ratio: float = Field(ge=0, le=1)
    h_ratio: float = Field(ge=0, le=1)


class PaperSynctexForwardResponse(BaseModel):
    found: bool = False
    file_path: str
    requested_line: int = Field(ge=1)
    matched_line: int | None = None
    page: int | None = None
    boxes: list[PaperSynctexBox] = Field(default_factory=list)


class PaperSynctexInverseResponse(BaseModel):
    found: bool = False
    page: int = Field(ge=1)
    x_pt: float = Field(ge=0)
    y_pt: float = Field(ge=0)
    file_path: str | None = None
    line: int | None = None
    column: int | None = None
    match_precision: Literal["exact", "nearest"] | None = None


class PaperVersionSummary(BaseModel):
    id: UUID
    paper_id: UUID
    version_number: int
    parent_version_id: UUID | None = None
    label: str = ""
    reason: PaperVersionReason
    tree_version: int
    tree_sha256: str
    main_file: str
    created_by: str
    created_by_name: str
    file_count: int = 0
    created_at: datetime


class PaperDetail(BaseModel):
    paper: PaperSummary
    files: list[PaperFileEntry]
    members: list[PaperMemberSummary]
    invitations: list[PaperInvitationSummary] = Field(default_factory=list)
    last_opened_file_path: str | None = None
    latest_compile: PaperCompileJobSummary | None = None
    last_successful_compile: PaperCompileJobSummary | None = None
    compiler_ready: bool = False
    current_version: PaperVersionSummary | None = None


class PaperListResponse(BaseModel):
    papers: list[PaperSummary]
    pending_invitations: list[PaperInvitationSummary]
    templates: list[PaperTemplateInfo]
    compiler_ready: bool


class PaperImportInspectEntry(BaseModel):
    path: str
    kind: PaperFileKind
    size_bytes: int
    mime_type: str
    has_documentclass: bool = False
    has_begin_document: bool = False
    candidate_score: int = 0


class PaperImportInspectResponse(BaseModel):
    suggested_title: str
    total_files: int
    total_bytes: int
    entries: list[PaperImportInspectEntry]
    candidate_main_files: list[str]
    recommended_main_file: str
    warnings: list[str] = Field(default_factory=list)


class PaperCreateFromTemplateRequest(BaseModel):
    title: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=1000)
    template_key: str = Field(default="aa", min_length=1, max_length=64)
    project_id: UUID | None = None


class PaperUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    main_file: str | None = Field(default=None, min_length=1, max_length=240)
    expected_tree_version: int | None = Field(default=None, ge=1)


class PaperFileCreateRequest(BaseModel):
    path: str = Field(min_length=1, max_length=240)
    content: str = Field(default="", max_length=2_000_000)
    expected_tree_version: int = Field(ge=1)


class PaperFileSaveRequest(BaseModel):
    content: str = Field(max_length=2_000_000)
    expected_sha256: str | None = None


class PaperFileRenameRequest(BaseModel):
    new_path: str = Field(min_length=1, max_length=240)
    expected_tree_version: int = Field(ge=1)


class PaperFileDeleteRequest(BaseModel):
    expected_tree_version: int = Field(ge=1)


class PaperFileMutationResponse(BaseModel):
    paper: PaperSummary
    files: list[PaperFileEntry]
    affected_file: PaperFileEntry | None = None


class PaperVersionCreateRequest(BaseModel):
    label: str = Field(default="", max_length=120)


class PaperVersionRestoreRequest(BaseModel):
    label: str = Field(default="", max_length=120)
    expected_tree_version: int | None = Field(default=None, ge=1)


class PaperVersionFileDiff(BaseModel):
    path: str
    status: Literal["added", "removed", "modified", "unchanged"]
    kind: PaperFileKind
    old_size_bytes: int | None = None
    new_size_bytes: int | None = None
    unified_diff: str = ""
    old_text: str | None = None
    new_text: str | None = None


class PaperVersionDiffResponse(BaseModel):
    from_version: PaperVersionSummary
    to_version: PaperVersionSummary
    files: list[PaperVersionFileDiff]


class PaperCommentReply(BaseModel):
    id: UUID
    comment_id: UUID
    author_id: str
    author_name: str
    author_email: str
    author_avatar_url: str = ""
    body: str
    created_at: datetime


class PaperCommentItem(BaseModel):
    id: UUID
    paper_id: UUID
    file_id: UUID | None = None
    file_path: str
    kind: PaperCommentKind
    status: PaperCommentStatus
    author_id: str
    author_name: str
    author_email: str
    author_avatar_url: str = ""
    base_version_id: UUID
    base_version_number: int
    start_offset: int
    end_offset: int
    start_line: int
    end_line: int
    quote_text: str
    prefix_context: str = ""
    suffix_context: str = ""
    anchor_state: PaperAnchorState = "exact"
    resolved_start_offset: int | None = None
    resolved_end_offset: int | None = None
    resolved_start_line: int | None = None
    resolved_end_line: int | None = None
    body: str
    suggested_text: str | None = None
    resolved_by: str | None = None
    resolved_by_name: str | None = None
    resolved_at: datetime | None = None
    applied_version_id: UUID | None = None
    applied_version_number: int | None = None
    replies: list[PaperCommentReply] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class PaperCommentHistoryAnchor(BaseModel):
    comment_id: UUID
    file_path: str
    base_version_id: UUID
    base_version_number: int
    start_line: int
    end_line: int
    quote_text: str
    surrounding_excerpt: str
    excerpt_start_line: int
    excerpt_end_line: int


class PaperCommentCreateRequest(BaseModel):
    file_path: str = Field(min_length=1, max_length=240)
    kind: PaperCommentKind = "comment"
    start_offset: int = Field(ge=0)
    end_offset: int = Field(ge=0)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    quote_text: str = Field(min_length=1, max_length=20_000)
    prefix_context: str = Field(default="", max_length=400)
    suffix_context: str = Field(default="", max_length=400)
    body: str = Field(default="", max_length=8000)
    suggested_text: str | None = Field(default=None, max_length=20_000)


class PaperCommentReplyRequest(BaseModel):
    body: str = Field(min_length=1, max_length=8000)


class PaperCommentResolveRequest(BaseModel):
    resolved: bool


class PaperSuggestionDecisionRequest(BaseModel):
    decision: Literal["accept", "reject"]
    force_replace: bool = False
    manual_start_offset: int | None = Field(default=None, ge=0)
    manual_end_offset: int | None = Field(default=None, ge=0)


class PaperInviteCreateRequest(BaseModel):
    account: str = Field(min_length=1, max_length=254)
    role: PaperInviteRole = "reviewer"
    can_download: bool = False
    message: str = Field(default="", max_length=500)


class PaperMemberUpdateRequest(BaseModel):
    role: PaperInviteRole | None = None
    can_download: bool | None = None


class PaperUserStateUpdateRequest(BaseModel):
    last_file_path: str = Field(min_length=1, max_length=240)


class PaperCompileTriggerRequest(BaseModel):
    main_file: str | None = Field(default=None, min_length=1, max_length=240)
    timeout_seconds: int | None = Field(default=None, ge=10, le=90)


# ----------------------------------------------------------------------
# Paper Studio AI Assistant & Query Workbench <-> Paper Handoff Schemas
# ----------------------------------------------------------------------

PaperAiActionKind = Literal[
    "rewrite_suggestion",
    "insert_snippet",
    "append_bibtex",
    "create_review_comment",
]
PaperAiLanguagePref = Literal["auto", "zh", "en_academic"]
PaperAiEditPref = Literal["review_first", "direct_first"]
PaperWorkbenchActionKind = Literal[
    "sync_bibtex",
    "insert_latex_draft",
    "attach_plot_figure",
    "post_review_note",
    "create_paper_from_research",
]
PAPER_TOOL_NAMES = frozenset(
    {
        "list_collaborative_papers",
        "inspect_collaborative_paper",
        "prepare_paper_handoff",
    }
)


class PaperAiSelectionContext(BaseModel):
    file_path: str = Field(min_length=1, max_length=240)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    quote_text: str = Field(min_length=1, max_length=16_000)
    prefix_context: str = Field(default="", max_length=400)
    suffix_context: str = Field(default="", max_length=400)


class PaperAiAction(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    kind: PaperAiActionKind
    title: str = Field(min_length=1, max_length=160)
    rationale: str = Field(default="", max_length=1200)
    file_path: str = Field(min_length=1, max_length=240)
    quote_text: str = Field(default="", max_length=16_000)
    suggested_text: str = Field(default="", max_length=24_000)
    snippet: str = Field(default="", max_length=24_000)
    bibtex_entries: str = Field(default="", max_length=24_000)
    comment_body: str = Field(default="", max_length=4000)
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    applied: bool = False
    applied_mode: str | None = None


class PaperAiToolTrace(BaseModel):
    tool: str
    label: str
    summary: str = ""
    status: Literal["ok", "error"] = "ok"


class PaperAiMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    model: str | None = None
    model_label: str | None = None
    model_usage: dict[str, int] | None = None
    created_at: datetime
    selection: PaperAiSelectionContext | None = None
    tool_traces: list[PaperAiToolTrace] = Field(default_factory=list)
    actions: list[PaperAiAction] = Field(default_factory=list)


class PaperAiThreadResponse(BaseModel):
    _cleared_at: datetime | None = PrivateAttr(default=None)
    paper_id: UUID
    last_model: str | None = None
    updated_at: datetime | None = None
    messages: list[PaperAiMessage] = Field(default_factory=list)


class PaperAiChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12_000)
    model: str | None = Field(default=None, max_length=128)
    active_file_path: str | None = Field(default=None, max_length=240)
    active_file_content: str | None = Field(default=None, max_length=250_000)
    selection: PaperAiSelectionContext | None = None
    language_pref: PaperAiLanguagePref = "auto"
    allow_external_search: bool = True
    edit_preference: PaperAiEditPref = "review_first"


class PaperWorkbenchCard(BaseModel):
    action: PaperWorkbenchActionKind
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=2000)
    paper_id: str | None = None
    paper_title: str | None = None
    target_file: str = Field(default="main.tex", max_length=240)
    # Content payloads by action kind
    bibtex_entries: str = Field(default="", max_length=32_000)
    latex_snippet: str = Field(default="", max_length=32_000)
    insert_mode: Literal["append", "before_end_document", "review_suggestion"] = (
        "before_end_document"
    )
    quote_text: str = Field(default="", max_length=12_000)
    comment_body: str = Field(default="", max_length=4000)
    comment_kind: PaperCommentKind = "comment"
    # Optional plot figure attachment from Query Workbench plotting run
    plot_project_id: str | None = None
    plot_run_id: str | None = None
    plot_file_name: Literal["figure.pdf", "figure.png"] = "figure.pdf"
    figure_target_path: str = Field(default="", max_length=240)
    figure_caption: str = Field(default="", max_length=1200)
    figure_label: str = Field(default="", max_length=120)
    # Optional paper creation from research
    template_key: Literal["aa", "zh_astro"] = "aa"
    new_paper_title: str = Field(default="", max_length=200)
    new_paper_description: str = Field(default="", max_length=1200)
    source_notes: list[str] = Field(default_factory=list, max_length=12)


class PaperHandoffApplyRequest(BaseModel):
    action: Literal[
        "sync_bibtex",
        "insert_latex_draft",
        "attach_plot_figure",
        "post_review_note",
    ]
    target_file: str = Field(default="main.tex", min_length=1, max_length=240)
    bibtex_entries: str = Field(default="", max_length=32_000)
    latex_snippet: str = Field(default="", max_length=32_000)
    insert_mode: Literal["append", "before_end_document", "review_suggestion"] = (
        "before_end_document"
    )
    quote_text: str = Field(default="", max_length=12_000)
    comment_body: str = Field(default="", max_length=4000)
    comment_kind: PaperCommentKind = "comment"
    plot_project_id: str | None = None
    plot_run_id: str | None = None
    plot_file_name: Literal["figure.pdf", "figure.png"] = "figure.pdf"
    figure_target_path: str = Field(default="", max_length=240)
    figure_caption: str = Field(default="", max_length=1200)
    figure_label: str = Field(default="", max_length=120)
    ai_action_id: str | None = Field(default=None, max_length=80)
    ai_applied_mode: str | None = Field(default=None, max_length=40)


class PaperHandoffApplyResponse(BaseModel):
    status: Literal["applied"] = "applied"
    paper_id: UUID
    paper_title: str
    action: str
    target_file: str
    message: str
    added_keys: list[str] = Field(default_factory=list)
    skipped_keys: list[str] = Field(default_factory=list)
    uploaded_figure_path: str | None = None
    comment_id: UUID | None = None
    tree_version: int | None = None


class PaperHandoffCreateRequest(BaseModel):
    title: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=1200)
    template_key: Literal["aa", "zh_astro"] = "aa"
    project_id: UUID | None = None
    latex_snippet: str = Field(default="", max_length=32_000)
    bibtex_entries: str = Field(default="", max_length=32_000)
    plot_project_id: str | None = None
    plot_run_id: str | None = None
    plot_file_name: Literal["figure.pdf", "figure.png"] = "figure.pdf"
    figure_target_path: str = Field(default="", max_length=240)
    figure_caption: str = Field(default="", max_length=1200)
    figure_label: str = Field(default="", max_length=120)


# Tool input schemas for Query Workbench <-> Paper Studio tools
class ListCollaborativePapersQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    search: str = Field(
        default="",
        max_length=120,
        description="按论文标题或文件名关键词筛选，留空返回全部可访问的协作论文。",
    )
    scope: Literal["all", "owned", "shared"] = Field(
        default="all",
        description="筛选范围：all（全部）、owned（我创建的）、shared（他人共享给我的）。",
    )


class InspectCollaborativePaperQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    paper_id: str | None = Field(
        default=None,
        max_length=64,
        description="目标协作论文 UUID（可先调用 list_collaborative_papers 获取）。",
    )
    title_query: str = Field(
        default="",
        max_length=160,
        description="若暂未给出 paper_id，可传论文标题关键词自动匹配唯一论文。",
    )
    focus: Literal["overview", "file", "activity", "audit"] = Field(
        default="overview",
        description=(
            "检查维度：overview（论文结构/协作者/章节大纲/引文键/编译状态）、"
            "file（读取指定源码文件内容）、activity（版本历史/实时协同编辑记录/批注与差异）、"
            "audit（投稿前确定性体检：缺漏引文/未定义标签/缺失插图/占位符）。"
        ),
    )
    file_path: str = Field(
        default="",
        max_length=240,
        description=(
            "当 focus='file' 时指定要读取的相对路径（如 main.tex 或 references.bib），"
            "留空默认主入口文档。"
        ),
    )
    start_line: int = Field(default=1, ge=1, le=50_000, description="读取起始行号（1起）。")
    end_line: int | None = Field(
        default=None, ge=1, le=50_000, description="读取结束行号（默认最多 220 行）。"
    )
    from_version: int | None = Field(
        default=None,
        ge=1,
        le=100_000,
        description="当 focus='activity' 时可选比对起始版本号（如 1）。",
    )
    to_version: int | None = Field(
        default=None,
        ge=1,
        le=100_000,
        description="当 focus='activity' 时可选比对目标版本号（留空比对当前实时稿）。",
    )


class PreparePaperHandoffQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: PaperWorkbenchActionKind = Field(
        description=(
            "联动动作类型："
            "sync_bibtex（将已核验 ADS 文献生成 BibTeX 同步写入论文 .bib）、"
            "insert_latex_draft（将三线表/方法/结果/摘要等 LaTeX 片段插入论文或发为改写建议）、"
            "attach_plot_figure（将本轮/项目科研绘图生成的 figure.pdf/png 导入论文并附带 figure "
            "环境代码）、"
            "post_review_note（将科学核查发现作为批注或改写建议发送到协作论文）、"
            "create_paper_from_research（基于当前研究成果一键新建一篇协作论文草稿）。"
        )
    )
    title: str = Field(
        min_length=1, max_length=200, description="卡片标题（简明概括本次同步内容）。"
    )
    summary: str = Field(
        default="", max_length=2000, description="向用户说明即将同步到论文的内容与注意事项。"
    )
    paper_id: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "目标协作论文 UUID（先用 list_collaborative_papers 获取；create_paper_from_research "
            "可留空）。"
        ),
    )
    paper_title: str | None = Field(
        default=None, max_length=200, description="目标论文标题（可选匹配或展示）。"
    )
    target_file: str = Field(
        default="main.tex",
        max_length=240,
        description="目标文件相对路径，如 main.tex 或 references.bib。",
    )
    bibtex_entries: str = Field(
        default="",
        max_length=32_000,
        description=(
            "action=sync_bibtex 或 create_paper_from_research 时提供的真实 BibTeX 条目原文。"
        ),
    )
    latex_snippet: str = Field(
        default="",
        max_length=32_000,
        description=(
            "action=insert_latex_draft / attach_plot_figure / create_paper_from_research "
            "时提供的 LaTeX 片段。"
        ),
    )
    insert_mode: Literal["append", "before_end_document", "review_suggestion"] = Field(
        default="before_end_document",
        description=(
            "LaTeX 写入方式：before_end_document（插入 \\end{document} 之前）、"
            "append（文件末尾追加）、review_suggestion（发为多人审阅改写建议）。"
        ),
    )
    quote_text: str = Field(
        default="",
        max_length=12_000,
        description="当发为批注或改写建议时，目标文件中要锚定的原始片段（必须逐字匹配）。",
    )
    comment_body: str = Field(
        default="",
        max_length=4000,
        description="批注或改写建议的说明正文。",
    )
    comment_kind: PaperCommentKind = Field(
        default="comment", description="批注类型：comment 或 suggestion。"
    )
    plot_project_id: str | None = Field(
        default=None,
        max_length=64,
        description="科研绘图所属项目 UUID（可省略，前端自动补全当前绘图）。",
    )
    plot_run_id: str | None = Field(
        default=None,
        max_length=64,
        description="科研绘图运行 ID（可省略，前端卡片支持选择本会话已生成图表）。",
    )
    plot_file_name: Literal["figure.pdf", "figure.png"] = Field(
        default="figure.pdf", description="要导入论文的图表格式，推荐 figure.pdf。"
    )
    figure_target_path: str = Field(
        default="", max_length=240, description="导入到论文中的路径，如 figures/m45_cmd.pdf。"
    )
    figure_caption: str = Field(default="", max_length=1200, description="图注文字（LaTeX）。")
    figure_label: str = Field(
        default="", max_length=120, description="图表标签名，如 fig:m45_cmd。"
    )
    template_key: Literal["aa", "zh_astro"] = Field(
        default="aa", description="新建论文模板：aa（A&A 英文期刊）或 zh_astro（中文 XeLaTeX）。"
    )
    new_paper_title: str = Field(default="", max_length=200, description="新建论文标题。")
    new_paper_description: str = Field(default="", max_length=1200, description="新建论文简介。")
    source_notes: list[str] = Field(
        default_factory=list, max_length=12, description="关键数据来源与单位核查说明列表。"
    )
