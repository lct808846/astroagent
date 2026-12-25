"""Book metadata, deterministic classification and private bibliography integration."""

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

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

MAX_BYTES = 32 * 1024**2
_PARSERS = threading.BoundedSemaphore(2)
VOCABULARY = "2026.12"
SUBJECTS = {
    "medicine.imaging": r"医学影像|医学图像|medical imag|radiolog|磁共振",
    "medicine": r"医学|临床|医药|medicin|clinical|disease|health care",
    "biology": r"生物|生命科学|基因|biolog|genom|genetic",
    "astronomy.stellar": r"星团|恒星|星系自行|stellar|star cluster|proper motion",
    "astronomy": r"天文|星系|银河系|宇宙|astronom|astrophys|galax|cosmolog",
    "physics": r"物理|量子|physics|quantum",
    "math": r"数学|代数|几何学|mathemat|algebra|geometry",
    "statistics": r"统计|statistic|bayesian",
    "computing.data": r"大规模.{0,8}数据|大数据|分布式数据|big data|distributed data",
    "computing": r"计算机|算法|机器学习|深度学习|computer science|machine learning|algorithm",
    "engineering": r"工程|engineering|robotics",
    "agriculture": r"农业|农学|agricultur|agronom",
    "humanities": r"人文|社会学|经济学|历史学|humanities|sociolog|economics|social science",
}
KINDS = {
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
        if not set(values) <= SUBJECTS.keys():
            raise ValueError("未知学科")
        return list(dict.fromkeys(values))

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
    format: Literal["pdf", "epub"]
    sha256: str
    evidence: dict[str, str]
    vocabulary: str
    missing: list[str]
    size: int


class SubmissionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    book: Book
    rights: str = Field(min_length=1, max_length=500)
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
    format: Literal["pdf", "epub"]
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


class Submission(LibraryFile):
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
    return list(subjects), kind, {**subjects, **kinds}


def parse_document(file):
    raw = file.file.read(MAX_BYTES + 1)
    if not raw or len(raw) > MAX_BYTES:
        raise ServiceError(413, "library_size", "文件须在 32 MiB 以内且不能为空。")
    if not _PARSERS.acquire(blocking=False):
        raise ServiceError(429, "library_busy", "正在解析其他文献，请稍后重试。")
    try:
        process = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("library_parser.py").resolve())],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=12,
            check=True,
            cwd="/",
            env={"PATH": os.defpath, "LANG": "C.UTF-8"},
        )
        parsed = json.loads(process.stdout)
    except (subprocess.SubprocessError, ValueError, OSError) as exc:
        raise ServiceError(422, "library_invalid", "无法读取此 PDF 或 EPUB 文件。") from exc
    finally:
        _PARSERS.release()
    title = parsed["title"].strip() or Path(file.filename or "Untitled").stem.strip() or "Untitled"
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
    return inspection, raw, {**inspection.model_dump(), "chapters": parsed["chapters"]}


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


def private_filter(db, subject, kind, fmt):
    if not private_ready(db):
        return set()
    return {
        row[0]
        for row in db.execute(
            "SELECT i.id FROM literature_items i LEFT JOIN literature_classification c "
            "ON c.item_id=i.id WHERE (?='' OR EXISTS (SELECT FROM unnest(c.subjects) s "
            "WHERE s=? OR s LIKE ?)) AND (?='' OR c.kind=?) AND (?='' OR EXISTS "
            "(SELECT FROM literature_files f WHERE f.item_id=i.id AND f.format=?) OR EXISTS "
            "(SELECT FROM literature_library_links l JOIN research_library.published p "
            "ON p.id=l.edition_id, jsonb_array_elements(p.files) f "
            "WHERE ? AND l.item_id=i.id AND f->>'format'=?))",
            (subject, subject, subject + ".%", kind, kind, fmt, fmt, enabled(), fmt),
        ).fetchall()
    }


def private_item(db, book, item_id=None, *, match=False, separate=False):
    if item_id:
        if not db.execute("SELECT 1 FROM literature_items WHERE id=?", (str(item_id),)).fetchone():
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
