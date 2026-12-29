"""Authenticated collections. Never accept an owner, storage key or path from a client."""

import hashlib
import json
import re
import threading
import time
from contextlib import contextmanager
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Form, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Json

from astroagent import translation_profile as tp
from astroagent.api.auth import actor, runtime
from astroagent.api.conversations import Service
from astroagent.auth_access import administrator
from astroagent.errors import ServiceError
from astroagent.library import (
    Book,
    Classification,
    Decision,
    EditionDetail,
    EditionPage,
    Inspection,
    LibraryReceipt,
    LibraryStatus,
    LinkInput,
    Maintenance,
    PrivateFileReceipt,
    PrivateFiles,
    PrivatePdfFetch,
    PrivatePdfLink,
    SubmissionInput,
    SubmissionPage,
    SubmissionRevision,
    classify_item,
    enabled,
    ensure_private,
    installed,
    parse_document,
    parse_document_bytes,
    private_item,
    private_ready,
    set_classification,
    subject_keys,
)
from astroagent.literature_fulltext import download_available, fetch_zotero_attachments
from astroagent.literature_schemas import LiteratureAttachPdfResponse
from astroagent.pdf_translation import (
    PdfTranslation,
    PdfTranslationRequest,
    PdfTranslationResponse,
    Scope,
)
from astroagent.projects import ProjectRepository
from astroagent.usage import require_storage

HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


def no_cache(response: Response):
    response.headers.update(HEADERS)


router = APIRouter(prefix="/api/v1", tags=["library"], dependencies=[Depends(no_cache)])
Page = Annotated[int, Query(ge=1, le=10000)]
QueryText = Annotated[str, Query(max_length=200)]


def missing():
    return ServiceError(404, "library_not_found", "未找到文献或文件已下架。")


def stale():
    return ServiceError(409, "library_stale", "记录已变更，请重新打开后核对。")


@contextmanager
def access(service, *, private=False, write=False):
    repo = service.repository
    with repo.connection() as db:
        if (not private and not enabled()) or not installed(db):
            raise ServiceError(503, "library_unavailable", "文献文件服务尚未启用。")
        if write:
            with repo.transaction(db):
                if private:
                    ensure_private(db, service)
                yield db
        else:
            yield db


@router.get("/library/status", response_model=LibraryStatus)
def status(service: Service):
    with service.repository.connection() as db:
        ready = installed(db)
        return {"private": ready, "public": ready and enabled()}


@router.post("/library/inspect")
def inspect(file: UploadFile, service: Service) -> Inspection:
    with access(service, private=True):
        pass
    return parse_document(file)[0]


def event(db, user, key, action, revision, **detail):
    db.execute(
        "INSERT INTO research_library.events(actor_id,target,action,revision,detail)"
        " VALUES (?,?,?,?,?::jsonb)",
        (user["id"], key, action, revision, json.dumps(detail, default=str)),
    )


@router.get("/library/editions", response_model=EditionPage)
def editions(
    service: Service,
    q: QueryText = "",
    subject: QueryText = "",
    kind: QueryText = "",
    fmt: Literal["", "pdf", "epub", "docx", "txt", "md", "tex", "html"] = "",
    page: Page = 1,
):
    clauses, args = [], []
    if q.strip():
        clauses.append(
            "strpos(lower(concat_ws(' ',book->>'title',book->>'authors',book->>'identifier',"
            "book->>'edition',files::text)),lower(?))>0"
        )
        args.append(q.strip())
    if subject:
        children = subject_keys(subject)
        matches = (
            "EXISTS (SELECT FROM jsonb_array_elements_text(book->'subjects') s "
            "WHERE s=ANY(?::text[]))"
        )
        if subject == "other":
            matches = "(" + matches + " OR coalesce(jsonb_array_length(book->'subjects'),0)=0)"
        clauses.append(matches)
        args.append(children)
    if kind:
        clauses.append("book->>'kind'=?")
        args.append(kind)
    if fmt:
        clauses.append("files @> ?::jsonb")
        args.append(json.dumps([{"format": fmt}]))
    where = " AND ".join(clauses) or "TRUE"
    with access(service) as db:
        rows = db.execute(
            "SELECT id,work_id,book,files,revision,count(*) OVER() AS total "
            "FROM research_library.published WHERE "
            + where
            + " ORDER BY published_at DESC,id LIMIT 21 OFFSET ?",
            (*args, (page - 1) * 20),
        ).fetchall()
        return {
            "items": rows[:20],
            "has_more": len(rows) > 20,
            "total": rows[0]["total"] if rows else 0,
        }


@router.get("/library/editions/{edition_id}", response_model=EditionDetail)
def edition(edition_id: UUID, service: Service):
    with access(service) as db:
        row = db.execute(
            "SELECT id,work_id,book,files,revision FROM research_library.published WHERE id=?",
            (edition_id,),
        ).fetchone()
        if not row:
            raise missing()
        if private_ready(db):
            link = db.execute(
                "SELECT item_id FROM literature_library_links WHERE edition_id=?", (edition_id,)
            ).fetchone()
            row["item_id"] = link[0] if link else None
        return row


def submit(db, user, payload, raw, analysis):
    if payload.sha256 != hashlib.sha256(raw).hexdigest():
        raise stale()
    if db.execute(
        "SELECT 1 FROM research_library.files WHERE sha256=? AND published", (payload.sha256,)
    ).fetchone():
        raise ServiceError(409, "library_duplicate", "该文件已发布。")
    used = db.execute(
        "SELECT coalesce(sum(size),0) FROM research_library.files f "
        "JOIN research_library.submissions s USING(id) WHERE owner_id=? AND edition_id IS NULL",
        (user["id"],),
    ).fetchone()[0]
    if used + len(raw) > 512 * 1024**2:
        raise ServiceError(409, "submission_quota", "未发布投稿容量已满。")
    key = uuid4()
    db.execute(
        "INSERT INTO research_library.submissions(id,owner_id,book,rights,status) "
        "VALUES (?,?,?::jsonb,?,'pending')",
        (key, user["id"], payload.book.model_dump_json(), payload.rights),
    )
    db.execute(
        "INSERT INTO research_library.files(id,format,identifier,sha256,content,analysis)"
        " VALUES (?,?,?,?,?,?::jsonb)",
        (
            key,
            analysis["format"],
            payload.book.identifier,
            payload.sha256,
            raw,
            json.dumps(analysis, ensure_ascii=False),
        ),
    )
    event(db, user, key, "submit", 1, metadata=payload.model_dump())
    return {"id": key, "revision": 1}


@router.post("/library/submissions")
def upload(
    request: Request,
    service: Service,
    file: UploadFile,
    data: Annotated[Json[SubmissionInput], Form()],
):
    _, raw, analysis = parse_document(file, pdf_structure_only=True)
    with access(service, write=True) as db:
        return submit(db, actor(request), data, raw, analysis)


@router.post("/library/submissions/from-private/{file_id}")
def from_private(file_id: UUID, data: SubmissionInput, request: Request, service: Service):
    with access(service, write=True) as db:
        if not private_ready(db):
            raise missing()
        row = db.execute(
            "SELECT content,analysis FROM literature_files WHERE id=?", (file_id,)
        ).fetchone()
        if not row:
            raise missing()
        # Reuse only parser output, never copy the private item record or its notes.
        return submit(db, actor(request), data, row["content"], row["analysis"])


def queue(service, user, status, q, page):
    clauses, args = [], []
    if user:
        clauses.append("s.owner_id=?")
        args.append(user["id"])
    if status:
        clauses.append("s.status=?")
        args.append(status)
    if q.strip():
        clauses.append(
            "strpos(lower(concat_ws(' ',book->>'title',book->>'identifier',"
            "submitted_at::text)),lower(?))>0"
        )
        args.append(q.strip())
    with access(service) as db:
        rows = db.execute(
            "SELECT s.id,s.book,s.revision,s.status,s.rights,s.reason,s.submitted_at,"
            "count(*) OVER() AS total,"
            "coalesce(nullif(trim(u.username), ''),nullif(split_part(u.email_display,'@',1),''),"
            "left(s.owner_id,8),'') AS submitter,"
            "f.edition_id,f.format,f.size,f.sha256,f.identifier,"
            "f.analysis->'evidence' AS evidence,f.analysis->>'vocabulary' AS vocabulary "
            "FROM research_library.submissions s JOIN research_library.files f USING(id) "
            "LEFT JOIN public.auth_users u ON u.id=s.owner_id WHERE "
            + (" AND ".join(clauses) or "TRUE")
            + " ORDER BY s.submitted_at DESC,s.id LIMIT 21 OFFSET ?",
            (*args, (page - 1) * 20),
        ).fetchall()
        return {
            "items": rows[:20],
            "has_more": len(rows) > 20,
            "total": rows[0]["total"] if rows else 0,
        }


@router.get("/library/submissions/mine", response_model=SubmissionPage)
def mine(
    request: Request, service: Service, status: QueryText = "", q: QueryText = "", page: Page = 1
):
    return queue(service, actor(request), status, q, page)


@router.get("/admin/library/submissions", response_model=SubmissionPage)
def review(
    request: Request,
    service: Service,
    status: QueryText = "pending",
    q: QueryText = "",
    page: Page = 1,
):
    administrator(actor(request))
    return queue(service, None, status, q, page)


@router.post("/library/submissions/{key}/withdraw")
def withdraw(key: UUID, revision: int, request: Request, service: Service):
    user = actor(request)
    with access(service, write=True) as db:
        if not db.execute(
            "UPDATE research_library.submissions SET status='withdrawn',revision=revision+1 "
            "WHERE id=? AND owner_id=? AND revision=? AND status IN ('pending','returned')",
            (key, user["id"], revision),
        ).rowcount:
            raise stale()
        event(db, user, key, "withdraw", revision + 1)
        return {"revision": revision + 1}


@router.patch("/library/submissions/{key}")
def revise(key: UUID, payload: SubmissionRevision, request: Request, service: Service):
    user = actor(request)
    with access(service, write=True) as db:
        if not db.execute(
            "UPDATE research_library.submissions SET book=?::jsonb,rights=?,revision=revision+1,"
            "status='pending',reason='',submitted_at=now() "
            "WHERE id=? AND owner_id=? AND revision=? "
            "AND status IN ('pending','returned','withdrawn') AND EXISTS "
            "(SELECT FROM research_library.files WHERE id=? AND sha256=?)",
            (
                payload.book.model_dump_json(),
                payload.rights,
                key,
                user["id"],
                payload.revision,
                key,
                payload.sha256,
            ),
        ).rowcount:
            raise stale()
        db.execute(
            "UPDATE research_library.files SET identifier=? WHERE id=?",
            (payload.book.identifier, key),
        )
        event(db, user, key, "revise", payload.revision + 1, metadata=payload.model_dump())
        return {"revision": payload.revision + 1}


def lock_edition(db, key):
    row = db.execute(
        "SELECT * FROM research_library.editions WHERE id=? FOR UPDATE", (key,)
    ).fetchone()
    if not row:
        raise missing()
    return row


def publish(db, row, payload):
    book = payload.book or Book.model_validate(row["book"])
    if db.execute(
        "SELECT 1 FROM research_library.files WHERE published AND (sha256=? OR "
        "(edition_id=? AND format=?))",
        (payload.sha256, payload.edition_id, row["format"]),
    ).fetchone():
        raise ServiceError(409, "library_duplicate", "文件或该版格式已发布。")
    if payload.edition_id:
        key = payload.edition_id
        lock_edition(db, key)
        db.execute("UPDATE research_library.editions SET revision=revision+1 WHERE id=?", (key,))
    else:
        key = uuid4()
        work = payload.work_id or uuid4()
        if not payload.work_id:
            db.execute("INSERT INTO research_library.works VALUES (?,?)", (work, book.title))
        elif not db.execute("SELECT 1 FROM research_library.works WHERE id=?", (work,)).fetchone():
            raise missing()
        db.execute(
            "INSERT INTO research_library.editions(id,work_id,book) VALUES (?,?,?::jsonb)",
            (key, work, book.model_dump_json()),
        )
    db.execute(
        "UPDATE research_library.files SET published=true,edition_id=?,identifier=? WHERE id=?",
        (key, book.identifier, row["id"]),
    )
    return key


@router.post("/admin/library/submissions/{key}/decision")
def decision(key: UUID, payload: Decision, request: Request, service: Service):
    user = actor(request)
    administrator(user)
    with access(service, write=True) as db:
        row = db.execute(
            "SELECT s.id,s.book,f.format,f.sha256 FROM research_library.submissions s "
            "JOIN research_library.files f USING(id) WHERE s.id=? AND s.status='pending' "
            "AND s.revision=? AND f.sha256=? FOR UPDATE",
            (key, payload.revision, payload.sha256),
        ).fetchone()
        if not row:
            raise stale()
        edition_id = None
        if payload.action == "publish":
            edition_id = publish(db, row, payload)
        elif not payload.reason:
            raise ServiceError(422, "reason_required", "请填写退回原因。")
        db.execute(
            "UPDATE research_library.submissions SET status=?,reason=? WHERE id=?",
            ("published" if edition_id else "returned", payload.reason, key),
        )
        event(
            db,
            user,
            key,
            payload.action,
            payload.revision,
            decision=payload.model_dump(mode="json"),
            edition_id=edition_id,
        )
        return {"edition_id": edition_id}


@router.patch("/admin/library/editions/{key}")
def maintain(key: UUID, payload: Maintenance, request: Request, service: Service):
    user = actor(request)
    administrator(user)
    with access(service, write=True) as db:
        current = lock_edition(db, key)
        if current["revision"] != payload.revision:
            raise stale()
        if payload.action == "edit" and payload.book:
            db.execute(
                "UPDATE research_library.editions SET book=?::jsonb WHERE id=?",
                (payload.book.model_dump_json(), key),
            )
        elif payload.action == "remove":
            rows = db.execute(
                "UPDATE research_library.files SET published=false WHERE edition_id=? "
                "AND published AND (?::uuid IS NULL OR id=?) RETURNING id",
                (key, payload.file_id, payload.file_id),
            ).fetchall()
            if not rows:
                raise missing()
            for row in rows:
                db.execute(
                    "UPDATE research_library.submissions SET status='removed',reason=? WHERE id=?",
                    (payload.reason, row["id"]),
                )
        elif payload.action == "merge" and payload.target_id and payload.target_id != key:
            lock_edition(db, payload.target_id)
            if db.execute(
                "SELECT format FROM research_library.files WHERE edition_id IN (?,?) "
                "AND published GROUP BY format HAVING count(*)>1",
                (payload.target_id, key),
            ).fetchone():
                raise ServiceError(409, "format_conflict", "目标版本已有相同格式。")
            db.execute(
                "UPDATE research_library.files SET edition_id=? WHERE edition_id=? AND published",
                (payload.target_id, key),
            )
            db.execute(
                "UPDATE research_library.editions SET revision=revision+1 WHERE id=?",
                (payload.target_id,),
            )
        else:
            raise ServiceError(422, "invalid_maintenance", "请核对操作及目标版本。")
        db.execute("UPDATE research_library.editions SET revision=revision+1 WHERE id=?", (key,))
        event(
            db,
            user,
            key,
            payload.action,
            payload.revision + 1,
            change=payload.model_dump(mode="json"),
            previous=current["book"],
        )
        return {"revision": payload.revision + 1}


def store_private_file(service, item_id, parsed, book: Book | None = None):
    info, raw, analysis = parsed
    encoded = json.dumps(analysis, ensure_ascii=False)
    with access(service, private=True, write=True) as db:
        key = private_item(db, book or info.book, item_id)
        existing = db.execute(
            "SELECT id FROM literature_files WHERE item_id=? AND sha256=?", (key, info.sha256)
        ).fetchone()
        if existing:
            return {"item_id": key, "file_id": existing["id"], "duplicate": True}
        require_storage(len(raw) + len(encoded.encode()))
        file_id = uuid4()
        db.execute(
            "INSERT INTO literature_files(id,item_id,format,sha256,analysis,content)"
            " VALUES (?,?,?,?,?::jsonb,?)",
            (file_id, key, info.format, info.sha256, encoded, raw),
        )
        set_classification(db, key, book or info.book, manual=not item_id and book != info.book)
        return {"item_id": key, "file_id": file_id, "duplicate": False}


@router.post("/literature/files", response_model=PrivateFileReceipt)
def save_file(
    service: Service,
    file: UploadFile,
    data: Annotated[Json[Book], Form()],
    item_id: UUID | None = None,
):
    return store_private_file(service, item_id, parse_document(file, pdf_structure_only=True), data)


@router.post("/literature/items/{item_id}/files/pdf", response_model=PrivateFileReceipt)
def save_private_pdf(item_id: UUID, service: Service, file: UploadFile):
    service.literature.store.get_item(str(item_id))
    parsed = parse_document(file, pdf_structure_only=True)
    if parsed[0].format != "pdf":
        raise ServiceError(422, "invalid_pdf", "请选择有效的 PDF 文件。")
    return store_private_file(service, item_id, parsed)


@router.post("/literature/items/{item_id}/files/fetch", response_model=PrivateFileReceipt)
def fetch_private_pdf(item_id: UUID, payload: PrivatePdfFetch, request: Request, service: Service):
    item = service.literature.store.get_item(str(item_id))
    with access(service, private=True):
        pass
    # Avoid holding a database connection during the download and isolated parsing.
    parsed = None
    settings = runtime(request).settings
    fallback = classify_item(item)

    def validate_pdf(raw, filename):
        nonlocal parsed
        candidate = parse_document_bytes(raw, filename, pdf_structure_only=True)
        if candidate[0].format != "pdf":
            raise ServiceError(422, "invalid_pdf", "未获取到有效的 PDF 文件。")
        parsed = candidate

    def save_pdf(raw, filename, source, *, attachment_name=False):
        validate_pdf(raw, filename)
        return save_parsed(filename, source, attachment_name=attachment_name)

    def save_parsed(filename, source, *, attachment_name=False):
        nonlocal parsed
        if parsed is None:
            raise ServiceError(422, "invalid_pdf", "未获取到有效的 PDF 文件。")
        info, raw, analysis = parsed
        # Do not retain the bytes when processing the next independent attachment.
        parsed = None
        analysis["source_kind"] = source
        analysis["filename"] = filename
        book = info.book.model_copy(
            update={
                "title": (filename[:-4] if attachment_name else item.title or info.book.title)[
                    :500
                ],
                "kind": fallback.kind or info.book.kind,
                "subjects": (
                    info.book.subjects if fallback.subjects == ["other"] else fallback.subjects
                ),
            }
        )
        analysis["book"] = book.model_dump()
        return store_private_file(service, item_id, (info, raw, analysis), book)

    receipts, failures, first_error = [], [], None
    zotero_key = item.external_refs.get("zotero_item_key")
    zotero_auto = payload.source == "auto" and bool(zotero_key)
    if zotero_auto:
        try:
            receipts, failures, first_error = fetch_zotero_attachments(
                service.literature,
                settings,
                zotero_key,
                save=lambda raw, filename, source: save_pdf(
                    raw, filename, source, attachment_name=True
                ),
            )
        except ServiceError as exc:
            first_error = exc
        if (
            not receipts
            and first_error
            and (
                first_error.status_code in (401, 403, 429)
                or first_error.error.code in {"library_timeout", "library_parser_unavailable"}
            )
        ):
            raise first_error
    if not receipts:
        try:
            _, filename, source = download_available(
                service.literature,
                settings,
                item,
                arxiv_only=payload.source == "arxiv",
                validate=validate_pdf,
                skip_zotero=zotero_auto,
            )
            receipt = save_parsed(filename, source)
            receipts = [{**receipt, "filename": filename}]
        except ServiceError as exc:
            if first_error:
                if failures:
                    raise ServiceError(
                        first_error.status_code,
                        first_error.error.code,
                        f"{len(failures)} 份 Zotero 附件未保存：{first_error.error.message}",
                        retryable=first_error.error.retryable,
                    ) from None
                raise first_error from None
            raise exc
    # Preserve the old single-file receipt fields for callers that only need
    # one attachment, with detailed per-file results for Zotero synchronization.
    return {
        "item_id": item_id,
        "file_id": receipts[0]["file_id"],
        "duplicate": all(receipt["duplicate"] for receipt in receipts),
        "files": receipts,
        "failures": failures,
    }


@router.post(
    "/literature/items/{item_id}/files/{file_id}/link-project",
    response_model=LiteratureAttachPdfResponse,
)
def link_private_pdf(item_id: UUID, file_id: UUID, payload: PrivatePdfLink, service: Service):
    item = service.literature.store.get_item(str(item_id))
    with access(service, private=True) as db:
        if not private_ready(db):
            raise missing()
        row = db.execute(
            "SELECT content,analysis->>'filename' AS filename,"
            "analysis->>'source_kind' AS source_kind FROM literature_files "
            "WHERE id=? AND item_id=? AND format='pdf'",
            (file_id, str(item_id)),
        ).fetchone()
        if not row:
            raise missing()
    return service.literature._submit_pdf_and_link(
        item,
        project_id=str(payload.project_id),
        filename=row["filename"] or f"paper-{file_id}.pdf",
        content=bytes(row["content"]),
        client_request_id=str(payload.client_request_id),
        source_kind=row["source_kind"] or "local_upload",
    )


@router.get("/literature/items/{item_id}/files", response_model=PrivateFiles)
def files(item_id: UUID, service: Service):
    fallback = classify_item(service.literature.store.get_item(str(item_id)))
    with access(service, private=True) as db:
        if not private_ready(db):
            return {"files": [], "links": [], "classification": fallback}
        key = str(item_id)
        info = db.execute(
            "SELECT kind,subjects FROM literature_classification WHERE item_id=?", (key,)
        ).fetchone()
        rows = db.execute(
            "SELECT id,format,sha256,octet_length(content) AS size,analysis->'book' AS book,"
            "analysis->'evidence' AS evidence,analysis->>'vocabulary' AS vocabulary "
            "FROM literature_files WHERE item_id=? ORDER BY id",
            (key,),
        ).fetchall()
        links = (
            db.execute(
                "SELECT l.edition_id,p.book,p.files FROM literature_library_links l "
                "LEFT JOIN research_library.published p ON p.id=l.edition_id WHERE l.item_id=?",
                (key,),
            ).fetchall()
            if enabled()
            else []
        )
        return {"files": rows, "links": links, "classification": info or fallback}


@router.delete("/literature/files/{file_id}")
def delete_file(file_id: UUID, service: Service):
    with access(service, private=True, write=True) as db:
        if not db.execute("DELETE FROM literature_files WHERE id=?", (file_id,)).rowcount:
            raise missing()
        return {"removed": True}


@router.patch("/literature/items/{item_id}/classification")
def correct(item_id: UUID, payload: Classification, service: Service):
    with access(service, private=True, write=True) as db:
        if not db.execute("SELECT 1 FROM literature_items WHERE id=?", (str(item_id),)).fetchone():
            raise missing()
        set_classification(db, str(item_id), payload, manual=True)
        return payload


@router.post("/literature/library-links", response_model=LibraryReceipt)
def link(payload: LinkInput, service: Service):
    with access(service, write=True) as db:
        ensure_private(db, service)
        row = db.execute(
            "SELECT book FROM research_library.published WHERE id=?", (payload.edition_id,)
        ).fetchone()
        if not row:
            raise missing()
        existing = db.execute(
            "SELECT item_id FROM literature_library_links WHERE edition_id=?", (payload.edition_id,)
        ).fetchone()
        if existing:
            return {"item_id": existing[0]}
        book = Book.model_validate(row[0])
        key = private_item(db, book, payload.item_id, match=True, separate=payload.separate)
        if isinstance(key, list):
            choices = db.execute(
                "SELECT id,title,bibcode,year FROM literature_items WHERE id=ANY(?::text[])",
                (key,),
            ).fetchall()
            return {"candidates": choices}
        db.execute("INSERT INTO literature_library_links VALUES (?,?)", (payload.edition_id, key))
        set_classification(db, key, book)
        return {"item_id": key}


@router.delete("/literature/library-links/{key}")
def unlink(key: UUID, service: Service):
    with access(service, private=True, write=True) as db:
        db.execute("DELETE FROM literature_library_links WHERE edition_id=?", (key,))
        return {"removed": True}


class MoveToProjectInput(BaseModel):
    edition_id: UUID
    project_id: UUID
    item_id: UUID | None = None
    separate: bool = False


@router.post("/literature/library-links/move-to-project")
def move_to_project(payload: MoveToProjectInput, service: Service):
    """把公共馆藏书目挂载到科研项目：先归入个人文献库，再把馆藏文件导入项目知识库。"""
    with access(service, write=True) as db:
        # Validate the target in the current account's project namespace.
        ProjectRepository(service.repository)._project(db, str(payload.project_id))
        ensure_private(db, service)
        row = db.execute(
            "SELECT book FROM research_library.published WHERE id=?", (payload.edition_id,)
        ).fetchone()
        if not row:
            raise missing()
        existing = db.execute(
            "SELECT item_id FROM literature_library_links WHERE edition_id=?", (payload.edition_id,)
        ).fetchone()
        book = Book.model_validate(row[0])
        if existing:
            item_id = existing[0]
        else:
            item_id = private_item(db, book, payload.item_id, match=True, separate=payload.separate)
            if isinstance(item_id, list):
                raise ServiceError(
                    409, "library_candidates_required", "发现同名书目，请先选择关联的个人书目。"
                )
            db.execute(
                "INSERT INTO literature_library_links VALUES (?,?)", (payload.edition_id, item_id)
            )
            set_classification(db, item_id, book)
        # 读取馆藏 PDF 文件（项目知识库仅支持 PDF/Markdown），导入并建立文献关联。
        file = db.execute(
            "SELECT content FROM research_library.files "
            "WHERE edition_id=? AND published AND format='pdf' ORDER BY id LIMIT 1",
            (payload.edition_id,),
        ).fetchone()
        if not file:
            raise ServiceError(
                422, "library_edition_no_pdf", "该馆藏暂无 PDF 文件，暂无法移入项目。"
            )
        content = bytes(file["content"])
    # The literature repository uses a separate transaction. Commit the personal
    # link first so a newly collected record is visible to the attachment service.
    result = service.literature.attach_local_pdf(
        str(item_id),
        project_id=str(payload.project_id),
        filename=f"library-{payload.edition_id}.pdf",
        content=content,
        client_request_id=str(uuid4()),
    )
    return {
        "item_id": item_id,
        "document_id": result.document_id,
        "project_id": result.project_id,
        "duplicate": result.duplicate,
        "message": result.message,
    }


_TRANSFERS = threading.BoundedSemaphore(8)
_RATE_LOCK = threading.Lock()
_TRAFFIC = {}


def charge(owner, amount):
    bucket = int(time.time() // 3600)
    with _RATE_LOCK:
        previous, used = _TRAFFIC.get(owner, (bucket, 0))
        total = (used if previous == bucket else 0) + amount
        if total > 512 * 1024**2:
            raise ServiceError(429, "library_traffic", "本小时文献读取流量已达上限。")
        _TRAFFIC[owner] = (bucket, total)


class Transfer(Response):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            _TRANSFERS.release()


def byte_range(header, size):
    if not header:
        return 0, size
    match = re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", header)
    if match and (match[1] or match[2]):
        start = int(match[1]) if match[1] else max(0, size - int(match[2]))
        end = min(int(match[2]) + 1, size) if match[1] and match[2] else size
        if start < end:
            return start, end
    raise ServiceError(416, "range_invalid", "文件读取范围无效。")


def file_source(db, user, key, scope):
    args = (key,)
    if scope == "private":
        if not private_ready(db):
            raise missing()
        source = " FROM literature_files f WHERE f.id=?"
    elif scope == "submission":
        source = (
            " FROM research_library.files f JOIN research_library.submissions s "
            "ON s.id=f.id WHERE f.id=? AND s.status IN ('pending','returned','withdrawn')"
        )
        if user["admin"]:
            administrator(user)
        else:
            source += " AND s.owner_id=?"
            args += (user["id"],)
    else:
        source = (
            " FROM research_library.files f JOIN research_library.editions e "
            "ON e.id=f.edition_id WHERE f.id=? AND f.published"
        )
    return source, args


def read_file(db, user, key, scope, action, chapter, header):
    source, args = file_source(db, user, key, scope)
    row = db.execute("SELECT f.format,octet_length(f.content) AS size" + source, args).fetchone()
    if not row:
        raise missing()
    fmt, size = row["format"], row["size"]
    if action == "preview" and fmt != "pdf":
        result = db.execute(
            "SELECT ARRAY(SELECT c->>'title' FROM jsonb_array_elements(f.analysis->'chapters') c)"
            " AS chapters,f.analysis->'chapters'->?::integer->>'text' AS text" + source,
            (chapter, *args),
        ).fetchone()
        if not result or result["text"] is None:
            raise missing()
        return JSONResponse(dict(result), headers=HEADERS)
    start, end = byte_range(header, size)
    content = db.execute(
        "SELECT substring(f.content FROM ?::int FOR ?::int)" + source,
        (start + 1, end - start, *args),
    ).fetchone()
    if not content:
        raise missing()
    headers = {
        **HEADERS,
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'attachment; filename="{key}.{fmt}"',
    }
    if header:
        headers["Content-Range"] = f"bytes {start}-{end - 1}/{size}"
    return Response(
        content[0],
        status_code=206 if header else 200,
        headers=headers,
        media_type="application/pdf"
        if fmt == "pdf"
        else ("application/epub+zip" if fmt == "epub" else "application/octet-stream"),
    )


@router.get("/library/files/{file_id}/{action}", response_class=Response)
def get_file(
    file_id: UUID,
    action: Literal["preview", "download"],
    request: Request,
    service: Service,
    scope: Literal["public", "private", "submission"] = "public",
    chapter: Annotated[int, Query(ge=0, le=511)] = 0,
):
    user = actor(request)
    if not _TRANSFERS.acquire(blocking=False):
        raise ServiceError(429, "library_busy", "文献读取繁忙，请稍后重试。")
    try:
        with access(service, private=scope == "private") as db:
            response = read_file(
                db, user, file_id, scope, action, chapter, request.headers.get("range")
            )
        charge(user["id"], len(response.body))
        return Transfer(response.body, response.status_code, headers=dict(response.headers))
    except BaseException:
        _TRANSFERS.release()
        raise


def translation_source(service, user, key, scope, content):
    if scope == "project":
        with service.repository.connection() as db:
            row = db.execute(
                "SELECT project_id,document_id,record::jsonb->>'sha256' AS sha256 "
                "FROM knowledge_versions WHERE id=? AND content IS NOT NULL "
                "AND record::jsonb->>'media_type'='application/pdf'",
                (str(key),),
            ).fetchone()
            if not row:
                raise missing()
            service.knowledge.repository._document(db, row["project_id"], row["document_id"])
        if content:
            return service.knowledge.repository.content(
                row["project_id"], row["document_id"], str(key)
            )[1]
        return row["sha256"]
    with access(service, private=scope == "private") as db:
        source, args = file_source(db, user, key, scope)
        field = "f.content" if content else "f.sha256"
        row = db.execute("SELECT " + field + source + " AND f.format='pdf'", args).fetchone()
        if not row:
            raise missing()
        return row[0]


@router.get("/library/translation-profile")
def translation_profile(request: Request, service: Service) -> tp.Profile:
    actor(request)
    return tp.read(service.repository)


@router.put("/library/translation-profile")
def save_translation_profile(request: Request, service: Service, change: tp.Change) -> tp.Profile:
    actor(request)
    return tp.update(service, request, change)


@router.get("/library/translation-profile/export")
def translation_csv(request: Request, service: Service) -> Response:
    actor(request)
    return Response(
        "\ufeff" + tp.export(tp.read(service.repository).terms),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="terms.csv"'},
    )


@router.post("/library/translations/{scope}/{file_id}")
def translate_pdf(
    scope: Scope, file_id: UUID, payload: PdfTranslationRequest, request: Request, service: Service
) -> PdfTranslationResponse:
    user = actor(request)
    digest = translation_source(service, user, file_id, scope, False)

    def read(content):
        result = translation_source(service, user, file_id, scope, content)
        if not content and result != digest:
            raise stale()
        return result

    profile = tp.read(service.repository)
    return PdfTranslation.for_request(
        service.repository.settings.data_dir,
        digest,
        read,
        payload,
        profile.glossary(payload.target, payload.glossary),
        profile.model or None,
    )
