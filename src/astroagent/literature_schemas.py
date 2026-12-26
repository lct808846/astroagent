"""天文文献库数据结构、DOI 校验、保存回执与内部入库工具参数。"""

import re
import unicodedata
from typing import Literal
from urllib.parse import quote, unquote
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from astroagent.source_schemas import Source

DOI_PATTERN = re.compile(r"^10\.\d{4,9}/[^\s\"<>\\]+$")
BIBCODE_PATTERN = re.compile(r"^[A-Za-z0-9.&+_-]{4,40}$")
ARXIV_ID_PATTERN = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$")
_ADS_ABS_URL_RE = re.compile(
    r"^https?://(?:ui\.)?adsabs\.harvard\.edu/abs/([^/?#]+)", re.IGNORECASE
)
_ARXIV_URL_RE = re.compile(
    r"^https?://(?:export\.)?arxiv\.org/(?:abs|pdf)/([^?#]+?)(?:\.pdf)?$", re.IGNORECASE
)
_TITLE_PUNCT_RE = re.compile(r"[\W_]+", re.UNICODE)
MAX_MANUAL_LITERATURE_AUTHORS = 100
# ADS-indexed survey and consortium papers routinely contain several hundred authors.
MAX_ADS_LITERATURE_AUTHORS = 5000
MAX_LITERATURE_BATCH = 10
MAX_LITERATURE_BATCH_IMPORT = 100
MAX_LITERATURE_EXPORT_IDS = 500
MAX_LITERATURE_EXPORT_FILTER = 1000
MAX_LITERATURE_TAGS = 20
MAX_LITERATURE_TAG_LENGTH = 40
MAX_LITERATURE_NOTE_LENGTH = 4000
MAX_LITERATURE_ITEMS_PER_ACCOUNT = 5000
MAX_SUBSCRIPTIONS_PER_ACCOUNT = 10

ARXIV_ASTRO_CATEGORIES: tuple[str, ...] = (
    "astro-ph.SR",
    "astro-ph.GA",
    "astro-ph.CO",
    "astro-ph.EP",
    "astro-ph.HE",
    "astro-ph.IM",
    "astro-ph",
)

LiteratureImportSource = Literal[
    "conversation_manual",
    "conversation_agent",
    "project_snapshot",
    "manual_bibcode",
    "manual_doi",
    "manual_form",
    "bibtex_import",
    "ris_import",
    "zotero_sync",
    "digest_entry",
    "ads_citation",
]


def normalize_arxiv_id(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    match = _ARXIV_URL_RE.match(cleaned)
    if match:
        cleaned = match.group(1).strip()
    elif cleaned.lower().startswith("arxiv:"):
        cleaned = cleaned[6:].strip()
    if cleaned.lower().endswith(".pdf"):
        cleaned = cleaned[:-4].strip()
    cleaned = cleaned.rstrip(".,;")
    if not cleaned or len(cleaned) > 64 or not ARXIV_ID_PATTERN.fullmatch(cleaned):
        return None
    return cleaned


def base_arxiv_id(value: str | None) -> str | None:
    norm = normalize_arxiv_id(value)
    if not norm:
        return None
    return re.sub(r"v\d+$", "", norm)


def validate_doi(value: str) -> str | None:
    cleaned = value.strip()
    lower = cleaned.lower()
    for prefix in (
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
        "doi:",
    ):
        if lower.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
            break
    if "%" in cleaned:
        cleaned = unquote(cleaned).strip()
    cleaned = cleaned.rstrip(".,;")
    if not cleaned or len(cleaned) > 256 or not DOI_PATTERN.fullmatch(cleaned):
        return None
    return cleaned


def normalize_bibcode(value: str) -> str | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    match = _ADS_ABS_URL_RE.match(cleaned)
    if match:
        cleaned = unquote(match.group(1)).strip()
    elif cleaned.lower().startswith("bibcode:"):
        cleaned = cleaned[8:].strip()
    if "%" in cleaned:
        cleaned = unquote(cleaned).strip()
    if not cleaned or not BIBCODE_PATTERN.fullmatch(cleaned):
        return None
    return cleaned


def normalize_title_key(title: str | None) -> str:
    if not title:
        return ""
    folded = unicodedata.normalize("NFKC", title).casefold()
    return _TITLE_PUNCT_RE.sub(" ", folded).strip()


def detect_identifier(raw: str) -> tuple[Literal["bibcode", "doi"], str] | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    lower = cleaned.lower()
    if lower.startswith(
        (
            "10.",
            "doi:",
            "http://doi.org/",
            "https://doi.org/",
            "http://dx.doi.org/",
            "https://dx.doi.org/",
        )
    ):
        doi = validate_doi(cleaned)
        return ("doi", doi) if doi else None
    bib = normalize_bibcode(cleaned)
    if bib:
        return ("bibcode", bib)
    doi = validate_doi(cleaned)
    if doi:
        return ("doi", doi)
    return None


def verified_doi_urls(dois: list[str]) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for raw in dois:
        normalized = validate_doi(raw)
        if not normalized or normalized.lower() in seen:
            continue
        seen.add(normalized.lower())
        urls.append(f"https://doi.org/{quote(normalized, safe='/:;()_-')}")
    return urls


def normalize_tags(values: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        tag = " ".join(raw.strip().split())
        if not tag:
            continue
        if len(tag) > MAX_LITERATURE_TAG_LENGTH or "\x00" in tag:
            raise ValueError(
                f"单个标签长度须在 1–{MAX_LITERATURE_TAG_LENGTH} 字符内且不含非法字符。"
            )
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(tag)
    if len(cleaned) > MAX_LITERATURE_TAGS:
        raise ValueError(f"每条文献最多设置 {MAX_LITERATURE_TAGS} 个标签。")
    return cleaned


class LiteratureSourceRef(BaseModel):
    conversation_id: str | None = None
    turn_id: str | None = None
    project_id: str | None = None
    snapshot_id: str | None = None
    batch_index: int | None = None
    paper_index: int | None = None
    query: str | None = None
    added_via: Literal["manual", "agent"] = "manual"
    import_source: LiteratureImportSource | None = None
    import_identifier: str | None = None
    source_available: bool = True


class LiteratureItem(BaseModel):
    id: str
    provider: Literal["ADS", "manual"] = "ADS"
    bibcode: str = Field(min_length=1, max_length=64)
    title: str | None = None
    authors: list[str] = Field(default_factory=list)
    year: int | None = Field(default=None, ge=1, le=9999)
    publication: str | None = None
    doi: list[str] = Field(default_factory=list)
    doi_urls: list[str] = Field(default_factory=list)
    arxiv_id: str | None = None
    abstract: str | None = None
    citation_count: int | None = Field(default=None, ge=0)
    source: Source | None = None
    tags: list[str] = Field(default_factory=list)
    note: str = ""
    model_explanation: str | None = None
    external_refs: dict[str, str] = Field(default_factory=dict)
    origin: LiteratureSourceRef = Field(default_factory=LiteratureSourceRef)
    revision: int = Field(default=1, ge=1)
    created_at: str
    updated_at: str


class LiteratureListResponse(BaseModel):
    items: list[LiteratureItem] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    has_more: bool = False
    available_tags: list[str] = Field(default_factory=list)
    available_years: list[int] = Field(default_factory=list)


class LiteratureStatusResponse(BaseModel):
    saved: dict[str, str] = Field(default_factory=dict)


class LiteratureManualAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    client_request_id: str
    conversation_id: str | None = None
    turn_id: str | None = None
    project_id: str | None = None
    snapshot_id: str | None = None
    batch_index: StrictInt = Field(default=0, ge=0, le=20)
    paper_indices: list[StrictInt] = Field(default_factory=list, max_length=MAX_LITERATURE_BATCH)
    bibcodes: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_BATCH)
    tags: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_TAGS)
    note: str = Field(default="", max_length=MAX_LITERATURE_NOTE_LENGTH)

    @field_validator("client_request_id")
    @classmethod
    def check_request_id(cls, value: str) -> str:
        return str(UUID(value))

    @field_validator("conversation_id", "turn_id", "project_id", "snapshot_id")
    @classmethod
    def check_optional_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(value))

    @field_validator("paper_indices")
    @classmethod
    def check_indices(cls, values: list[int]) -> list[int]:
        deduped: list[int] = []
        for index in values:
            if index < 1 or index > MAX_LITERATURE_BATCH:
                raise ValueError(f"文献序号须在 1–{MAX_LITERATURE_BATCH} 范围内。")
            if index not in deduped:
                deduped.append(index)
        return deduped

    @field_validator("bibcodes")
    @classmethod
    def check_bibcodes(cls, values: list[str]) -> list[str]:
        deduped: list[str] = []
        for raw in values:
            code = raw.strip()
            if not code or not BIBCODE_PATTERN.fullmatch(code):
                raise ValueError("无效的 ADS bibcode 格式。")
            if code not in deduped:
                deduped.append(code)
        return deduped

    @field_validator("tags")
    @classmethod
    def check_tags(cls, values: list[str]) -> list[str]:
        return normalize_tags(values)

    @model_validator(mode="after")
    def check_origin_and_selection(self):
        has_turn = bool(self.conversation_id and self.turn_id)
        has_snapshot = bool(self.project_id and self.snapshot_id)
        if has_turn == has_snapshot:
            raise ValueError("必须明确提供会话轮次引用或项目快照引用之一。")
        if not self.paper_indices and not self.bibcodes:
            raise ValueError("请至少指定一条文献序号或 bibcode。")
        return self


class LiteratureUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: StrictInt = Field(ge=1)
    tags: list[str] | None = Field(default=None, max_length=MAX_LITERATURE_TAGS)
    note: str | None = Field(default=None, max_length=MAX_LITERATURE_NOTE_LENGTH)

    @field_validator("tags")
    @classmethod
    def check_tags(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        return normalize_tags(values)

    @model_validator(mode="after")
    def check_has_update(self):
        if self.tags is None and self.note is None:
            raise ValueError("请提供需要更新的标签或个人备注。")
        if self.note is not None and "\x00" in self.note:
            raise ValueError("备注不能包含空字符。")
        return self


class LiteratureSaveReceiptItem(BaseModel):
    bibcode: str
    item_id: str | None = None
    title: str | None = None
    year: int | None = None
    authors: list[str] = Field(default_factory=list)
    source_url: str | None = None
    status: Literal["added", "already_saved", "updated", "rejected", "unverified"]
    reason: str | None = None


class LiteratureImportCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    provider: Literal["ADS", "manual"] = "ADS"
    bibcode: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, max_length=500)
    authors: list[str] = Field(default_factory=list, max_length=MAX_ADS_LITERATURE_AUTHORS)
    year: StrictInt | None = Field(default=None, ge=1, le=9999)
    publication: str | None = Field(default=None, max_length=300)
    doi: list[str] = Field(default_factory=list, max_length=10)
    doi_urls: list[str] = Field(default_factory=list, max_length=10)
    arxiv_id: str | None = Field(default=None, max_length=64)
    abstract: str | None = Field(default=None, max_length=20000)
    citation_count: StrictInt | None = Field(default=None, ge=0)
    source: Source | None = None
    external_refs: dict[str, str] = Field(default_factory=dict)
    import_source: LiteratureImportSource = "manual_form"
    import_identifier: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def limit_manual_authors(self):
        if self.provider == "manual" and len(self.authors) > MAX_MANUAL_LITERATURE_AUTHORS:
            raise ValueError(f"手工录入最多支持 {MAX_MANUAL_LITERATURE_AUTHORS} 位作者。")
        return self


class LiteratureFieldConflict(BaseModel):
    field: str
    label: str
    existing_value: str
    incoming_value: str


class LiteratureDuplicateMatch(BaseModel):
    match_kind: Literal["exact_bibcode", "exact_doi", "suspected_title_year"]
    existing_item: LiteratureItem
    conflicts: list[LiteratureFieldConflict] = Field(default_factory=list)
    summary: str


class LiteratureImportPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    mode: Literal["identifier", "manual"]
    identifier: str | None = Field(default=None, max_length=300)
    title: str | None = Field(default=None, max_length=500)
    authors: list[str] = Field(default_factory=list, max_length=MAX_MANUAL_LITERATURE_AUTHORS)
    year: StrictInt | None = Field(default=None, ge=1, le=9999)
    publication: str | None = Field(default=None, max_length=300)
    bibcode: str | None = Field(default=None, max_length=120)
    doi: str | None = Field(default=None, max_length=256)
    abstract: str | None = Field(default=None, max_length=10000)

    @field_validator("authors")
    @classmethod
    def clean_authors(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in values:
            item = " ".join(raw.strip().split())
            if not item:
                continue
            if "\x00" in item or len(item) > 120:
                raise ValueError("作者姓名格式无效或过长。")
            cleaned.append(item)
        return cleaned

    @model_validator(mode="after")
    def validate_by_mode(self):
        if self.mode == "identifier":
            if not self.identifier or not self.identifier.strip():
                raise ValueError("请输入 ADS bibcode、ADS 链接或 DOI。")
            if detect_identifier(self.identifier) is None:
                raise ValueError("无法识别该标识，请检查 ADS bibcode 或 DOI 格式。")
            return self
        if not self.title or not self.title.strip():
            raise ValueError("手工录入文献必须填写标题。")
        if (
            "\x00" in self.title
            or (self.publication and "\x00" in self.publication)
            or (self.abstract and "\x00" in self.abstract)
        ):
            raise ValueError("书目文本不能包含非法空字符。")
        if self.bibcode:
            norm_bib = normalize_bibcode(self.bibcode)
            if norm_bib is None:
                raise ValueError("可选 ADS bibcode 格式无效。")
            self.bibcode = norm_bib
        else:
            self.bibcode = None
        if self.doi:
            norm_doi = validate_doi(self.doi)
            if norm_doi is None:
                raise ValueError("可选 DOI 格式无效（应以 10.xxxx/ 开头）。")
            self.doi = norm_doi
        else:
            self.doi = None
        return self


class LiteratureImportPreviewResponse(BaseModel):
    status: Literal["ready", "not_found", "lookup_error"]
    mode: Literal["identifier", "manual"]
    detected_kind: Literal["bibcode", "doi"] | None = None
    normalized_identifier: str | None = None
    candidate: LiteratureImportCandidate | None = None
    duplicate: LiteratureDuplicateMatch | None = None
    allow_manual_fallback: bool = False
    message: str | None = None
    error_code: str | None = None


class LiteratureImportConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    client_request_id: str
    mode: Literal["identifier", "manual"]
    import_source: Literal["manual_bibcode", "manual_doi", "manual_form"]
    import_identifier: str | None = Field(default=None, max_length=300)
    candidate: LiteratureImportCandidate
    tags: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_TAGS)
    note: str = Field(default="", max_length=MAX_LITERATURE_NOTE_LENGTH)
    duplicate_resolution: Literal["skip", "update_metadata", "save_as_new"] = "skip"
    existing_item_id: str | None = None
    expected_revision: StrictInt | None = Field(default=None, ge=1)

    @field_validator("client_request_id")
    @classmethod
    def check_request_id(cls, value: str) -> str:
        return str(UUID(value))

    @field_validator("existing_item_id")
    @classmethod
    def check_existing_id(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        return str(UUID(value))

    @field_validator("tags")
    @classmethod
    def check_tags(cls, values: list[str]) -> list[str]:
        return normalize_tags(values)

    @model_validator(mode="after")
    def validate_confirm(self):
        if "\x00" in self.note:
            raise ValueError("备注不能包含空字符。")
        if self.mode == "manual" and not (self.candidate.title and self.candidate.title.strip()):
            raise ValueError("手工录入文献必须提供标题。")
        if self.mode == "identifier" and not self.candidate.bibcode:
            raise ValueError("ADS 标识导入必须提供核验后的 bibcode。")
        return self


class LiteratureSaveReceipt(BaseModel):
    receipt_id: str
    client_request_id: str
    conversation_id: str | None = None
    turn_id: str | None = None
    added_via: Literal["manual", "agent"] = "manual"
    status: Literal["success", "partial", "error"]
    added_count: int = Field(default=0, ge=0)
    already_saved_count: int = Field(default=0, ge=0)
    rejected_count: int = Field(default=0, ge=0)
    replayed: bool = False
    items: list[LiteratureSaveReceiptItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: str


class SaveLiteratureQuery(BaseModel):
    """会话 Agent 内部工具参数：仅允许提交已验证 ADS 批次与位置/bibcode 引用。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_scope: Literal["current_turn", "history_turn"] = Field(
        default="current_turn",
        description=(
            "待保存 ADS 结果所在范围：current_turn 表示本轮 search_ads 返回的批次；"
            "history_turn 表示当前会话历史轮次中已展示的 ADS 批次（须提供 source_turn_id）"
        ),
    )
    source_turn_id: str | None = Field(
        default=None,
        description="当 source_scope=history_turn 时填写该历史轮次的 turn_id（UUID）",
    )
    batch_index: StrictInt = Field(
        default=0,
        ge=0,
        le=9,
        description="该轮次中第几次 ADS 检索结果（0 起，默认 0）",
    )
    paper_indices: list[StrictInt] = Field(
        default_factory=list,
        max_length=MAX_LITERATURE_BATCH,
        description="按该批次返回顺序指定的 1 起文献序号列表（例如 [1, 2, 3] 或 [1, 3]）",
    )
    bibcodes: list[str] = Field(
        default_factory=list,
        max_length=MAX_LITERATURE_BATCH,
        description="可选：待保存条目的真实 ADS bibcode 列表（须真实存在于目标批次中）",
    )
    explanation: str | None = Field(
        default=None,
        max_length=1000,
        description="可选：简短的模型相关性说明（与 ADS 原文摘要、用户个人备注严格分开保存）",
    )
    tags: list[str] = Field(
        default_factory=list,
        max_length=MAX_LITERATURE_TAGS,
        description=(
            "可选：仅当用户当前消息明确要求为新入库文献添加标签时填写（标签须来自用户消息）；"
            "已在库文献将保留原有标签与备注"
        ),
    )

    @field_validator("tags")
    @classmethod
    def check_tags(cls, values: list[str]) -> list[str]:
        return normalize_tags(values)

    @field_validator("source_turn_id")
    @classmethod
    def check_turn_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(value))

    @field_validator("paper_indices")
    @classmethod
    def check_indices(cls, values: list[int]) -> list[int]:
        deduped: list[int] = []
        for index in values:
            if index < 1 or index > MAX_LITERATURE_BATCH:
                raise ValueError(f"paper_indices 中的序号须在 1–{MAX_LITERATURE_BATCH} 之间。")
            if index not in deduped:
                deduped.append(index)
        return deduped

    @field_validator("bibcodes")
    @classmethod
    def check_bibcodes(cls, values: list[str]) -> list[str]:
        deduped: list[str] = []
        for raw in values:
            code = raw.strip()
            if not code or not BIBCODE_PATTERN.fullmatch(code):
                raise ValueError("无效的 bibcode。")
            if code not in deduped:
                deduped.append(code)
        return deduped

    @model_validator(mode="after")
    def check_scope_and_targets(self):
        if self.source_scope == "history_turn" and not self.source_turn_id:
            raise ValueError("引用历史轮次时必须提供 source_turn_id。")
        if self.source_scope == "current_turn" and self.source_turn_id is not None:
            raise ValueError("引用本轮结果时无需提供 source_turn_id。")
        if not self.paper_indices and not self.bibcodes:
            raise ValueError("必须提供至少一个 paper_indices 或 bibcodes 引用。")
        return self


# ----------------------------------------------------------------------
# V2.6: Batch BibTeX / RIS Import & Export, Push-to-Paper
# ----------------------------------------------------------------------


class LiteratureBatchPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["auto", "bibtex", "ris"] = "auto"
    content: str = Field(min_length=1, max_length=2 * 1024 * 1024)
    verify_with_ads: bool = False


class LiteratureBatchPreviewEntry(BaseModel):
    index: int = Field(ge=0)
    citekey: str | None = None
    entry_type: str | None = None
    candidate: LiteratureImportCandidate
    duplicate: LiteratureDuplicateMatch | None = None
    ads_verified: bool = False
    ads_note: str | None = None
    warnings: list[str] = Field(default_factory=list)


class LiteratureBatchPreviewResponse(BaseModel):
    detected_format: Literal["bibtex", "ris"]
    total_parsed: int = Field(ge=0)
    ads_verified_count: int = Field(default=0, ge=0)
    ads_skipped_count: int = Field(default=0, ge=0)
    entries: list[LiteratureBatchPreviewEntry] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class LiteratureBatchConfirmItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    index: StrictInt = Field(ge=0)
    candidate: LiteratureImportCandidate
    resolution: Literal["skip", "update_metadata", "save_as_new"] | None = None
    existing_item_id: str | None = None
    expected_revision: StrictInt | None = Field(default=None, ge=1)
    tags: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_TAGS)
    note: str = Field(default="", max_length=MAX_LITERATURE_NOTE_LENGTH)

    @field_validator("existing_item_id")
    @classmethod
    def check_existing_id(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        return str(UUID(value))

    @field_validator("tags")
    @classmethod
    def check_tags(cls, values: list[str]) -> list[str]:
        return normalize_tags(values)


class LiteratureBatchConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    client_request_id: str
    format: Literal["bibtex", "ris"] = "bibtex"
    default_resolution: Literal["skip", "update_metadata"] = "skip"
    tags: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_TAGS)
    items: list[LiteratureBatchConfirmItem] = Field(
        min_length=1, max_length=MAX_LITERATURE_BATCH_IMPORT
    )

    @field_validator("client_request_id")
    @classmethod
    def check_request_id(cls, value: str) -> str:
        return str(UUID(value))

    @field_validator("tags")
    @classmethod
    def check_tags(cls, values: list[str]) -> list[str]:
        return normalize_tags(values)


class LiteratureExportRequest(BaseModel):
    subject: str = Field(default="", max_length=64)
    kind: str = Field(default="", max_length=64)
    fmt: Literal["", "pdf", "epub", "docx", "txt", "md", "tex", "html"] = ""
    key_style: Literal["bibcode", "author_year_title"] = "bibcode"
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    format: Literal["bibtex", "ris"] = "bibtex"
    item_ids: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_EXPORT_IDS)
    q: str = Field(default="", max_length=200)
    year: StrictInt | None = Field(default=None, ge=1, le=9999)
    tag: str = Field(default="", max_length=MAX_LITERATURE_TAG_LENGTH)
    project_id: str | None = None
    journal_style: Literal["ads_macro", "full_name"] = "ads_macro"
    include_abstract: bool = False

    @field_validator("item_ids")
    @classmethod
    def check_item_ids(cls, values: list[str]) -> list[str]:
        deduped: list[str] = []
        for raw in values:
            uid = str(UUID(raw))
            if uid not in deduped:
                deduped.append(uid)
        return deduped

    @field_validator("project_id")
    @classmethod
    def check_project_id(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        return str(UUID(value))


class LiteraturePushToPaperRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    paper_id: UUID
    target_file: str = Field(default="references.bib", max_length=240)
    item_ids: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_BATCH_IMPORT)
    journal_style: Literal["ads_macro", "full_name"] = "ads_macro"
    include_abstract: bool = False

    @field_validator("item_ids")
    @classmethod
    def check_item_ids(cls, values: list[str]) -> list[str]:
        deduped: list[str] = []
        for raw in values:
            uid = str(UUID(raw))
            if uid not in deduped:
                deduped.append(uid)
        return deduped


class LiteraturePushToPaperResponse(BaseModel):
    paper_id: UUID
    paper_title: str
    target_file: str
    added_keys: list[str] = Field(default_factory=list)
    skipped_keys: list[str] = Field(default_factory=list)
    citekeys: dict[str, str] = Field(default_factory=dict)
    message: str


# ----------------------------------------------------------------------
# V2.6: Zotero Read-Only Sync
# ----------------------------------------------------------------------


class ZoteroConnectionStatus(BaseModel):
    connected: bool = False
    zotero_user_id: str | None = None
    key_hint: str | None = None
    read_only_verified: bool = False
    write_warning: str | None = None
    last_synced_at: str | None = None
    last_library_version: int | None = None


class ZoteroConnectionPutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    zotero_user_id: str = Field(min_length=1, max_length=32, pattern=r"^\d{1,32}$")
    api_key: str = Field(min_length=10, max_length=128)


class ZoteroCollectionInfo(BaseModel):
    key: str
    name: str
    parent_key: str | None = None
    item_count: int = Field(default=0, ge=0)


class ZoteroCollectionsResponse(BaseModel):
    collections: list[ZoteroCollectionInfo] = Field(default_factory=list)


class ZoteroSyncPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    collection_key: str | None = Field(default=None, max_length=32)
    limit: StrictInt = Field(default=100, ge=1, le=200)


class ZoteroSyncPreviewEntry(BaseModel):
    zotero_item_key: str
    zotero_version: int | None = None
    change_status: Literal["new", "updated", "unchanged"]
    candidate: LiteratureImportCandidate
    duplicate: LiteratureDuplicateMatch | None = None
    collection_names: list[str] = Field(default_factory=list)


class ZoteroSyncPreviewResponse(BaseModel):
    collection_key: str | None = None
    collection_name: str | None = None
    library_version: int | None = None
    total_fetched: int = Field(default=0, ge=0)
    new_count: int = Field(default=0, ge=0)
    updated_count: int = Field(default=0, ge=0)
    unchanged_count: int = Field(default=0, ge=0)
    entries: list[ZoteroSyncPreviewEntry] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ZoteroSyncConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    client_request_id: str
    collection_key: str | None = Field(default=None, max_length=32)
    collection_name: str | None = Field(default=None, max_length=120)
    library_version: StrictInt | None = Field(default=None, ge=0)
    add_collection_tag: bool = True
    default_resolution: Literal["skip", "update_metadata"] = "update_metadata"
    tags: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_TAGS)
    entries: list[ZoteroSyncPreviewEntry] = Field(min_length=1, max_length=200)

    @field_validator("client_request_id")
    @classmethod
    def check_request_id(cls, value: str) -> str:
        return str(UUID(value))

    @field_validator("tags")
    @classmethod
    def check_tags(cls, values: list[str]) -> list[str]:
        return normalize_tags(values)


# ----------------------------------------------------------------------
# V2.6: ADS Citation & Reference Traversal + Agent Tools
# ----------------------------------------------------------------------


class LiteratureRelationPaper(BaseModel):
    bibcode: str
    title: str | None = None
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    publication: str | None = None
    doi: list[str] = Field(default_factory=list)
    arxiv_id: str | None = None
    abstract: str | None = None
    citation_count: int | None = None
    source: Source
    already_saved_item_id: str | None = None


class LiteratureRelationsResponse(BaseModel):
    source_item_id: str
    source_bibcode: str
    kind: Literal["citations", "references", "similar"]
    sort: Literal["citation_count_desc", "date_desc", "relevance"]
    start: int = Field(default=0, ge=0)
    rows: int = Field(default=10, ge=1, le=25)
    total_found: int = Field(default=0, ge=0)
    has_more: bool = False
    ads_search_url: str
    papers: list[LiteratureRelationPaper] = Field(default_factory=list)
    error_message: str | None = None


class LiteratureRelationSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    client_request_id: str
    kind: Literal["citations", "references", "similar"] = "citations"
    bibcodes: list[str] = Field(min_length=1, max_length=20)
    tags: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_TAGS)

    @field_validator("client_request_id")
    @classmethod
    def check_request_id(cls, value: str) -> str:
        return str(UUID(value))

    @field_validator("bibcodes")
    @classmethod
    def check_bibcodes(cls, values: list[str]) -> list[str]:
        deduped: list[str] = []
        for raw in values:
            code = normalize_bibcode(raw)
            if not code:
                raise ValueError("无效的 ADS bibcode 格式。")
            if code not in deduped:
                deduped.append(code)
        return deduped

    @field_validator("tags")
    @classmethod
    def check_tags(cls, values: list[str]) -> list[str]:
        return normalize_tags(values)


class ExploreAdsCitationsQuery(BaseModel):
    """Agent 只读工具：按真实 ADS bibcode 查询施引、参考文献或相似文献。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    bibcode: str = Field(
        min_length=4,
        max_length=40,
        description="目标论文的真实 NASA ADS bibcode（例如 2018A&A...616A...1G）",
    )
    relation: Literal["citations", "references", "similar"] = Field(
        default="citations",
        description=(
            "关系类型：citations（施引文献）、references（参考文献）、similar（主题相似/协同阅读）"
        ),
    )
    rows: StrictInt = Field(
        default=5,
        ge=1,
        le=10,
        description="单页返回篇数，范围 1–10，默认 5；须满足 start + rows <= 100",
    )
    start: StrictInt = Field(
        default=0,
        ge=0,
        le=90,
        description="分页起始偏移（0 起），范围 0–90，默认 0",
    )
    sort: Literal["citation_count_desc", "date_desc", "relevance"] = Field(
        default="citation_count_desc",
        description=(
            "排序方式：citation_count_desc（被引降序，默认）、"
            "date_desc（日期降序）、relevance（相关性）"
        ),
    )

    @field_validator("bibcode")
    @classmethod
    def check_bibcode(cls, value: str) -> str:
        norm = normalize_bibcode(value)
        if not norm or norm.startswith("MANUAL-"):
            raise ValueError("请提供有效的真实 ADS bibcode。")
        return norm

    @model_validator(mode="after")
    def check_bounds(self):
        if self.start + self.rows > 100:
            raise ValueError("start + rows 不能超过 100。")
        return self


class SearchPersonalLiteratureQuery(BaseModel):
    """Agent 只读工具：在当前账号个人文献库中按关键词、标签或年份检索已收藏文献。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(
        default="",
        max_length=200,
        description="按标题、作者、bibcode、DOI、标签或个人笔记关键词过滤（可留空查看最近收藏）",
    )
    tag: str = Field(
        default="",
        max_length=MAX_LITERATURE_TAG_LENGTH,
        description="可选：按单个精确标签筛选",
    )
    year: StrictInt | None = Field(
        default=None,
        ge=1,
        le=9999,
        description="可选：按发表年份精确筛选",
    )
    limit: StrictInt = Field(
        default=10,
        ge=1,
        le=20,
        description="最多返回条目数，范围 1–20，默认 10",
    )


# ----------------------------------------------------------------------
# V2.6: Literature <-> Project RAG Knowledge Links
# ----------------------------------------------------------------------


class LinkedLiteratureSummary(BaseModel):
    literature_item_id: str
    bibcode: str
    citekey: str
    title: str | None = None
    first_author: str | None = None
    year: int | None = None
    doi: list[str] = Field(default_factory=list)
    arxiv_id: str | None = None


class LiteratureKnowledgeLinkItem(BaseModel):
    id: str
    literature_item_id: str
    project_id: str
    project_name: str
    document_id: str
    version_id: str | None = None
    filename: str
    document_state: str
    page_count: int | None = None
    document_sha256_prefix: str | None = None
    rag_indexed: bool = False
    source_kind: Literal["local_upload", "arxiv_oa", "manual_link"]
    arxiv_id: str | None = None
    created_at: str


class LiteratureKnowledgeLinksResponse(BaseModel):
    item_id: str
    links: list[LiteratureKnowledgeLinkItem] = Field(default_factory=list)


class LiteratureFetchArxivPdfRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    project_id: str
    client_request_id: str
    confirmed: bool
    arxiv_id: str | None = Field(default=None, max_length=64)

    @field_validator("project_id", "client_request_id")
    @classmethod
    def check_uuid(cls, value: str) -> str:
        return str(UUID(value))

    @field_validator("arxiv_id")
    @classmethod
    def check_arxiv(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        norm = normalize_arxiv_id(value)
        if not norm:
            raise ValueError("arXiv 编号格式无效。")
        return norm


class LiteratureAttachPdfResponse(BaseModel):
    link: LiteratureKnowledgeLinkItem
    document_id: str
    project_id: str
    duplicate: bool = False
    message: str


# ----------------------------------------------------------------------
# V2.6: Automated arXiv / ADS Subscriptions & Scheduled Digests
# ----------------------------------------------------------------------


SubscriptionSourceType = Literal["arxiv", "ads"]
SubscriptionCadence = Literal["daily", "weekly"]


class LiteratureSubscriptionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    source_type: SubscriptionSourceType
    arxiv_categories: list[str] = Field(default_factory=list, max_length=6)
    keywords: str = Field(default="", max_length=200)
    ads_query: str = Field(default="", max_length=300)
    cadence: SubscriptionCadence = "daily"
    schedule_hour_utc: StrictInt = Field(default=8, ge=0, le=23)
    schedule_weekday_utc: StrictInt | None = Field(default=None, ge=0, le=6)
    email_enabled: bool = False
    ai_summary_enabled: bool = False
    enabled: bool = True

    @field_validator("arxiv_categories")
    @classmethod
    def check_categories(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in values:
            cat = raw.strip()
            if not cat:
                continue
            if not re.fullmatch(r"[a-z-]+(?:\.[A-Za-z-]+)?", cat) or len(cat) > 32:
                raise ValueError(f"无效的 arXiv 分类「{cat}」。")
            if cat not in cleaned:
                cleaned.append(cat)
        return cleaned

    @model_validator(mode="after")
    def validate_source_fields(self):
        if self.source_type == "arxiv":
            if not self.arxiv_categories:
                raise ValueError("arXiv 订阅至少需要选择 1 个学科分类。")
        else:
            if not self.ads_query.strip():
                raise ValueError("ADS 订阅必须填写有效的 ADS 检索式。")
        if self.cadence == "weekly" and self.schedule_weekday_utc is None:
            self.schedule_weekday_utc = 0
        if self.cadence == "daily":
            self.schedule_weekday_utc = None
        return self


class LiteratureSubscriptionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=80)
    arxiv_categories: list[str] | None = Field(default=None, max_length=6)
    keywords: str | None = Field(default=None, max_length=200)
    ads_query: str | None = Field(default=None, max_length=300)
    cadence: SubscriptionCadence | None = None
    schedule_hour_utc: StrictInt | None = Field(default=None, ge=0, le=23)
    schedule_weekday_utc: StrictInt | None = Field(default=None, ge=0, le=6)
    email_enabled: bool | None = None
    ai_summary_enabled: bool | None = None
    enabled: bool | None = None

    @field_validator("arxiv_categories")
    @classmethod
    def check_categories(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        cleaned: list[str] = []
        for raw in values:
            cat = raw.strip()
            if not cat:
                continue
            if not re.fullmatch(r"[a-z-]+(?:\.[A-Za-z-]+)?", cat) or len(cat) > 32:
                raise ValueError(f"无效的 arXiv 分类「{cat}」。")
            if cat not in cleaned:
                cleaned.append(cat)
        return cleaned


class LiteratureSubscriptionItem(BaseModel):
    id: str
    name: str
    source_type: SubscriptionSourceType
    arxiv_categories: list[str] = Field(default_factory=list)
    keywords: str = ""
    ads_query: str = ""
    cadence: SubscriptionCadence
    schedule_hour_utc: int
    schedule_weekday_utc: int | None = None
    email_enabled: bool = False
    ai_summary_enabled: bool = False
    enabled: bool = True
    consecutive_failures: int = 0
    last_error: str | None = None
    last_run_at: str | None = None
    next_run_at: str | None = None
    created_at: str
    updated_at: str


class LiteratureSubscriptionsResponse(BaseModel):
    subscriptions: list[LiteratureSubscriptionItem] = Field(default_factory=list)
    max_subscriptions: int = MAX_SUBSCRIPTIONS_PER_ACCOUNT
    email_available: bool = False
    scheduler_enabled: bool = True


class LiteratureDigestEntryItem(BaseModel):
    id: str
    subscription_id: str
    run_id: str
    dedupe_key: str
    source_type: SubscriptionSourceType
    bibcode: str | None = None
    arxiv_id: str | None = None
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    publication: str | None = None
    doi: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    abstract: str | None = None
    published_at: str | None = None
    url: str
    ai_guide_note: str | None = None
    saved_item_id: str | None = None
    dismissed: bool = False
    created_at: str


class LiteratureDigestRunSummary(BaseModel):
    id: str
    subscription_id: str
    subscription_name: str
    source_type: SubscriptionSourceType
    trigger_mode: Literal["scheduled", "manual"]
    status: Literal["succeeded", "empty", "failed"]
    email_status: str = "not_requested"
    new_count: int = 0
    total_fetched: int = 0
    summary_markdown: str | None = None
    summary_model_label: str | None = None
    error_message: str | None = None
    created_at: str


class LiteratureDigestRunDetail(BaseModel):
    run: LiteratureDigestRunSummary
    entries: list[LiteratureDigestEntryItem] = Field(default_factory=list)


class LiteratureDigestRunsResponse(BaseModel):
    runs: list[LiteratureDigestRunSummary] = Field(default_factory=list)
    total: int = 0


class LiteratureDigestSaveEntryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    client_request_id: str
    tags: list[str] = Field(default_factory=list, max_length=MAX_LITERATURE_TAGS)

    @field_validator("client_request_id")
    @classmethod
    def check_request_id(cls, value: str) -> str:
        return str(UUID(value))

    @field_validator("tags")
    @classmethod
    def check_tags(cls, values: list[str]) -> list[str]:
        return normalize_tags(values)


# ----------------------------------------------------------------------
# V3.0: Automatic Chinese Translation for Literature Abstracts / Titles
# ----------------------------------------------------------------------


class LiteratureTranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    item_id: str
    target_lang: Literal["zh", "en"] = "zh"
    fields: Literal["abstract", "title_abstract"] = "abstract"

    @field_validator("item_id")
    @classmethod
    def check_item_id(cls, value: str) -> str:
        return str(UUID(value))


class LiteratureTranslateResponse(BaseModel):
    item_id: str
    target_lang: Literal["zh", "en"]
    title: str = ""
    abstract: str = ""
    translated_title: str = ""
    translated_abstract: str = ""
