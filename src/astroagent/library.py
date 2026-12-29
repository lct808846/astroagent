"""Book metadata, deterministic classification and private bibliography integration."""

import hashlib
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from astroagent.document_limits import MAX_DOCUMENT_BYTES
from astroagent.errors import ServiceError
from astroagent.literature_schemas import (
    MAX_LITERATURE_ITEMS_PER_ACCOUNT,
    LiteratureItem,
    LiteratureSourceRef,
    normalize_title_key,
    validate_doi,
    verified_doi_urls,
)
from astroagent.usage import require_storage

MAX_BYTES = MAX_DOCUMENT_BYTES
_PARSERS = threading.BoundedSemaphore(2)
_LOG = logging.getLogger(__name__)
VOCABULARY = "2026.12"
SUBJECTS = {
    "medicine.imaging": r"医学影像|医学图像|medical imag|radiolog|磁共振",
    "medicine": r"医学|临床|医药|medicin|clinical|disease|health care",
    "astronomy.stellar": r"星团|恒星|星系自行|stellar|star cluster|proper motion",
    "astronomy": r"天文|星系|银河系|宇宙|astronom|astrophys|galax|cosmolog|gaia dr",
    "data": (
        r"大规模.{0,8}数据|大数据|分布式数据|数据挖掘|统计分析|"
        r"big data|distributed data|data mining"
    ),
    "computing": r"计算机|算法|机器学习|深度学习|computer science|machine learning|algorithm",
    "ecology": r"生态|环境科学|生态系统|ecolog|ecosystem|environmental science",
    "aviation": r"低空|无人机|无人飞行器|\buav\b|drone|low.altitude",
    "other": r"(?!)",
}
LEGACY_SUBJECTS = {
    "computing.data": "data",
    "statistics": "data",
    "biology": "other",
    "engineering": "other",
    "physics": "other",
    "math": "other",
    "agriculture": "other",
    "humanities": "other",
}


def subject_keys(key):
    current = LEGACY_SUBJECTS.get(key, key)
    keys = [k for k in SUBJECTS if k == current or k.startswith(current + ".")]
    return keys + [k for k, v in LEGACY_SUBJECTS.items() if v in keys]


KINDS = {
    "patent": r"专利|patent number",
    "dataset": r"数据集|data set description|dataset publication",
    "software": r"科研软件|software package|astrophysics source code library",
    "thesis": r"学位论文|博士论文|硕士论文|dissertation|thesis",
    "guideline": r"指南|guideline",
    "standard": r"国家标准|行业标准|\bISO \d|GB/T|technical standard",
    "report": r"技术报告|technical report",
    "conference": r"会议论文|proceedings|conference paper",
    "preprint": r"预印本|preprint|arxiv:",
    "chapter": r"图书章节|book chapter",
    "issue": r"期刊整期|整期目录|full issue|complete issue",
    "book": r"教材|出版社|ISBN|textbook|monograph|university press|图书",
    "article": (
        r"期刊论文|期刊文章|学报|期刊|journal|ISSN|第\s*\d+\s*卷|vol\.?\s*\d+|"
        r"摘要.{0,2500}关键词|abstract.{0,2500}keywords"
    ),
}


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    subjects: list[str] = Field(max_length=20)
    kind: str

    @field_validator("subjects")
    @classmethod
    def valid_subjects(cls, values):
        values = [LEGACY_SUBJECTS.get(k, k) for k in values]
        if not set(values) <= SUBJECTS.keys():
            raise ValueError("未知学科")
        return list(dict.fromkeys(values)) or ["other"]

    @field_validator("kind")
    @classmethod
    def valid_kind(cls, value):
        if value and value not in KINDS:
            raise ValueError("未知文献类型")
        return value


class Book(Classification):
    title: str = Field(min_length=1, max_length=500)
    authors: str = Field(max_length=1000)
    identifier: str = Field(max_length=256)
    edition: str = Field(max_length=160)


class Inspection(BaseModel):
    book: Book
    format: Literal["pdf", "epub", "docx", "txt", "md", "tex", "html"]
    sha256: str
    evidence: dict[str, str]
    vocabulary: str
    missing: list[str]
    size: int


class SubmissionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    book: Book
    rights: str = Field(default="", max_length=500)
    confirmed: Literal[True]
    sha256: str = Field(pattern="^[a-f0-9]{64}$")


class SubmissionRevision(SubmissionInput):
    revision: int = Field(ge=1)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["publish", "return"]
    revision: int = Field(ge=1)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    reason: str = Field(default="", max_length=500)
    book: Book | None = None
    edition_id: UUID | None = None
    work_id: UUID | None = None


class Maintenance(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["edit", "remove", "merge"]
    revision: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)
    book: Book | None = None
    file_id: UUID | None = None
    target_id: UUID | None = None


class LinkInput(BaseModel):
    edition_id: UUID
    item_id: UUID | None = None
    separate: bool = False


class LibraryStatus(BaseModel):
    public: bool
    private: bool


class LibraryFile(BaseModel):
    id: UUID
    format: Literal["pdf", "epub", "docx", "txt", "md", "tex", "html"]
    sha256: str
    size: int
    identifier: str = ""


class Edition(BaseModel):
    id: UUID
    work_id: UUID
    revision: int
    book: Book
    files: list[LibraryFile]


class EditionDetail(Edition):
    item_id: UUID | None = None


class EditionPage(BaseModel):
    items: list[Edition]
    has_more: bool
    total: int = 0


class Submission(LibraryFile):
    submitter: str = ""
    book: Book
    rights: str
    status: Literal["pending", "withdrawn", "returned", "published", "removed"]
    reason: str
    submitted_at: datetime
    revision: int
    edition_id: UUID | None
    evidence: dict[str, str]
    vocabulary: str


class SubmissionPage(BaseModel):
    items: list[Submission]
    has_more: bool
    total: int = 0


class PrivatePdfFetch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: Literal[True]
    source: Literal["auto", "arxiv"] = "auto"


class PrivatePdfLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: UUID
    client_request_id: UUID


class PrivateFetchedFile(BaseModel):
    file_id: UUID
    duplicate: bool
    filename: str
    attachment_key: str | None = None


class PrivateFetchFailure(BaseModel):
    attachment_key: str
    filename: str
    code: str
    message: str
    retryable: bool = False


class PrivateFileReceipt(BaseModel):
    item_id: UUID
    file_id: UUID
    duplicate: bool
    files: list[PrivateFetchedFile] = Field(default_factory=list)
    failures: list[PrivateFetchFailure] = Field(default_factory=list)


class PrivateAttachment(LibraryFile):
    book: Book
    evidence: dict[str, str]
    vocabulary: str


class EditionLink(BaseModel):
    edition_id: UUID
    book: Book | None
    files: list[LibraryFile] | None


class PrivateFiles(BaseModel):
    files: list[PrivateAttachment]
    links: list[EditionLink]
    classification: Classification | None


class LibraryCandidate(BaseModel):
    id: UUID
    title: str | None
    bibcode: str
    year: int | None


class LibraryReceipt(BaseModel):
    item_id: UUID | None = None
    candidates: list[LibraryCandidate] = Field(default_factory=list)


def classify(text, fmt):
    def matches(rules):
        return {
            key: found[0][:60]
            for key, pattern in rules.items()
            if (found := re.search(pattern, text, re.I | re.S))
        }

    subjects = matches(SUBJECTS)
    kinds = matches(KINDS)
    for key in tuple(subjects):
        if "." in key:
            subjects.pop(key.split(".")[0], None)
    if not kinds and fmt == "epub" and text.strip():
        kinds["book"] = "EPUB"
    # A journal reference alone should not override explicit genre metadata.
    if "issue" in kinds or "preprint" in kinds:
        kinds.pop("article", None)
    if "chapter" in kinds:
        kinds.pop("book", None)
    kind = next(iter(kinds)) if len(kinds) == 1 else ""
    return list(subjects) or ["other"], kind, {**subjects, **kinds}


def parse_document(file, *, pdf_structure_only=False):
    return parse_document_bytes(
        file.file.read(MAX_BYTES + 1),
        file.filename or "Untitled",
        pdf_structure_only=pdf_structure_only,
    )


def read_document_text(
    raw: bytes, filename: str, *, pdf_page: int | None = None, pdf_layout: bool = False
):
    mode = "pdf-layout" if pdf_layout else Path(filename).suffix.lower().lstrip(".")
    try:
        return _read_document_once(raw, mode, pdf_page=pdf_page)
    except ServiceError as original:
        if (
            pdf_page is None
            or pdf_page < 1
            or not raw.startswith(b"%PDF-")
            or original.error.code
            not in {"library_resource_limit", "library_timeout", "library_invalid"}
        ):
            raise
        # The first worker may have exhausted its own address space. Start a
        # fresh, equally constrained worker and validate the PDF structure again
        # before using independent font decoding. Never relax structural checks.
        try:
            result = _read_document_once(raw, "pdf-text-fallback", pdf_page=pdf_page)
        except ServiceError as fallback:
            if fallback.error.retryable:
                raise fallback from None
            raise original from None
        _LOG.info("library_pdf_text_recovered parser=poppler")
        return result


def _read_document_once(raw: bytes, mode: str, *, pdf_page: int | None = None):
    if not raw or len(raw) > MAX_BYTES:
        raise ServiceError(413, "library_size", "文件须在 100 MiB 以内且不能为空。")
    if not _PARSERS.acquire(blocking=False):
        raise ServiceError(429, "library_busy", "正在解析其他文献，请稍后重试。", retryable=True)
    try:
        process = subprocess.run(
            [
                sys.executable,
                "-I",
                str(Path(__file__).with_name("library_parser.py").resolve()),
                mode,
                *([str(pdf_page)] if pdf_page is not None else []),
            ],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=True,
            cwd="/",
            env={"PATH": os.defpath, "LANG": "C.UTF-8"},
        )
        parsed = json.loads(process.stdout)
    except subprocess.TimeoutExpired:
        _LOG.warning("library_parse_failed code=library_timeout")
        raise ServiceError(
            504, "library_timeout", "文档解析超时，请稍后重试。", retryable=True
        ) from None
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 21:
            code, message, status, retryable = (
                "library_pdf_encrypted",
                "PDF 已加密，请提供未加密的文件。",
                422,
                False,
            )
        elif exc.returncode in (22, -signal.SIGXCPU, -signal.SIGKILL):
            code, message, status, retryable = (
                "library_resource_limit",
                "文档解析达到资源安全限制，请尝试较小的文件。",
                422,
                False,
            )
        else:
            code, message, status, retryable = (
                "library_invalid",
                "无法解析文档，请核对文件格式和内容。",
                422,
                False,
            )
        _LOG.warning("library_parse_failed code=%s exit_code=%d", code, exc.returncode)
        raise ServiceError(status, code, message, retryable=retryable) from None
    except (ValueError, OSError):
        _LOG.warning("library_parse_failed code=library_parser_unavailable")
        raise ServiceError(
            503, "library_parser_unavailable", "文档解析服务暂不可用，请稍后重试。", retryable=True
        ) from None
    finally:
        _PARSERS.release()
    return parsed


def parse_document_bytes(raw: bytes, filename: str, *, pdf_structure_only=False):
    # An existing bibliographic item already supplies trusted display metadata.
    # Importing another PDF should not depend on decoding each font in its
    # first four pages. Full text is read on demand in separate workers.
    deferred = False
    # Sniff the PDF signature before selecting its dedicated worker. A valid
    # EPUB may arrive with a generic or incorrect upload filename.
    is_pdf = raw.startswith(b"%PDF-")
    if pdf_structure_only and is_pdf:
        parsed = _read_document_once(raw, "pdf-inspect")
        deferred = True
    else:
        try:
            parsed = read_document_text(raw, filename)
        except ServiceError as exc:
            if not is_pdf or exc.error.code not in {
                "library_resource_limit",
                "library_timeout",
                "library_invalid",
            }:
                raise
            # Independent structural validation. Malformed, encrypted or
            # structurally unbounded PDFs still fail closed.
            parsed = _read_document_once(raw, "pdf-inspect")
            deferred = True
    title = parsed["title"].strip() or Path(filename).stem.strip() or "Untitled"
    identifier = parsed["identifier"].strip()[:256]
    subjects, kind, evidence = classify(
        " ".join([title, identifier, parsed["sample"]]), parsed["format"]
    )
    book = Book(
        title=title[:500],
        identifier=identifier,
        authors=parsed["authors"][:1000],
        edition="",
        subjects=subjects,
        kind=kind,
    )
    inspection = Inspection(
        book=book,
        format=parsed["format"],
        sha256=hashlib.sha256(raw).hexdigest(),
        size=len(raw),
        evidence=evidence,
        vocabulary=VOCABULARY,
        missing=[k for k in ("subjects", "kind") if not getattr(book, k)],
    )
    analysis = {**inspection.model_dump(), "chapters": parsed["chapters"]}
    if deferred:
        analysis["text_sample_status"] = "deferred"
    return inspection, raw, analysis


def enabled():
    return os.getenv("ASTROAGENT_LIBRARY_ENABLED", "1") != "0"


def installed(db):
    return bool(db.execute("SELECT to_regclass('research_library.published')").fetchone()[0])


def private_ready(db):
    return bool(db.execute("SELECT to_regclass('literature_files')").fetchone()[0])


def ensure_private(db, service):
    service.literature.store._ensure_ready(db)
    if not private_ready(db):
        db.execute("SELECT research_library.prepare_private()")


def classify_item(item: LiteratureItem) -> Classification:
    """Derive a read-only fallback for metadata imports and older records."""
    text = " ".join([item.title or "", item.publication or "", (item.abstract or "")[:4000]])
    subjects, kind, _ = classify(text, "")
    if not kind:
        if item.arxiv_id and not item.publication:
            kind = "preprint"
        elif item.publication and item.provider == "ADS":
            kind = "article"
    return Classification(subjects=subjects, kind=kind)


def private_filter(db, subject, kind, fmt):
    private = private_ready(db)
    file_ids = set()
    if (
        fmt == "pdf"
        and db.execute("SELECT to_regclass('literature_knowledge_links')").fetchone()[0]
    ):
        file_ids.update(
            row[0]
            for row in db.execute(
                "SELECT DISTINCT literature_item_id FROM literature_knowledge_links"
            ).fetchall()
        )
    if fmt and private:
        file_ids.update(
            row[0]
            for row in db.execute(
                "SELECT item_id FROM literature_files WHERE format=? UNION "
                "SELECT l.item_id FROM literature_library_links l "
                "JOIN research_library.published p "
                "ON p.id=l.edition_id, jsonb_array_elements(p.files) f "
                "WHERE ? AND f->>'format'=?",
                (fmt, enabled(), fmt),
            ).fetchall()
        )
    if not (subject or kind):
        return file_ids

    saved = {}
    if private:
        saved = {
            row[0]: (row[1], row[2])
            for row in db.execute(
                "SELECT item_id,subjects,kind FROM literature_classification"
            ).fetchall()
        }
    subjects = set(subject_keys(subject))
    matches = set()
    for row in db.execute("SELECT id,record FROM literature_items").fetchall():
        key = row[0]
        if fmt and key not in file_ids:
            continue
        if key in saved:
            labels, genre = saved[key]
            labels = labels or ["other"]
        else:
            derived = classify_item(LiteratureItem.model_validate_json(row[1]))
            labels, genre = derived.subjects, derived.kind
        if (not subject or subjects.intersection(labels)) and (not kind or genre == kind):
            matches.add(key)
    return matches


def private_item(db, book, item_id=None, *, match=False, separate=False):
    if item_id:
        if not db.execute(
            "SELECT 1 FROM literature_items WHERE id=? FOR UPDATE", (str(item_id),)
        ).fetchone():
            raise ServiceError(404, "item_missing", "未找到个人文献。")
        return str(item_id)
    doi = validate_doi(book.identifier)
    if match and not separate:
        candidates = []
        for row in db.execute("SELECT record FROM literature_items").fetchall():
            item = LiteratureItem.model_validate_json(row[0])
            if (doi and doi.lower() in [d.lower() for d in item.doi]) or (
                item.provider == "ADS" and book.identifier.casefold() == item.bibcode.casefold()
            ):
                return item.id
            if normalize_title_key(item.title) == normalize_title_key(book.title):
                candidates.append(item.id)
        if candidates:
            return candidates
    if (
        db.execute("SELECT count(*) FROM literature_items").fetchone()[0]
        >= MAX_LITERATURE_ITEMS_PER_ACCOUNT
    ):
        raise ServiceError(409, "literature_capacity_reached", "个人文献库已满。")
    now = datetime.now(UTC).isoformat()
    key = str(uuid4())
    dois = [doi] if doi else []
    item = LiteratureItem(
        id=key,
        provider="manual",
        bibcode="MANUAL-" + key[:16].upper(),
        title=book.title,
        authors=[v.strip() for v in book.authors.split(",") if v.strip()],
        publication=book.edition or None,
        doi=dois,
        doi_urls=verified_doi_urls(dois),
        created_at=now,
        updated_at=now,
        origin=LiteratureSourceRef(import_source="manual_form", import_identifier=book.identifier),
    )
    db.execute(
        "INSERT INTO literature_items"
        "(id,provider,bibcode,title,revision,created_at,updated_at,record)"
        " VALUES (?,'manual',?,?,1,?,?,?)",
        (key, item.bibcode, item.title, now, now, item.model_dump_json()),
    )
    require_storage(len(item.model_dump_json().encode()))
    return key


def set_classification(db, item_id, values, manual=False):
    db.execute(
        "INSERT INTO literature_classification(item_id,subjects,kind,manual) VALUES (?,?,?,?) "
        "ON CONFLICT(item_id) DO UPDATE SET subjects=excluded.subjects, kind=excluded.kind, "
        "manual=excluded.manual WHERE excluded.manual OR NOT literature_classification.manual "
        "AND literature_classification.kind='' "
        "AND cardinality(literature_classification.subjects)=0",
        (item_id, values.subjects, values.kind, manual),
    )
