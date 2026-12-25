"""个人天文文献库 API：分页检索、批量导入导出、Zotero 只读同步、ADS 引文链、RAG 联动与前沿简报。"""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from astroagent.ads import AdsService
from astroagent.api.auth import actor, runtime
from astroagent.api.conversations import Service
from astroagent.config import LocalSettings, Settings
from astroagent.digest_scheduler import digest_scheduler_enabled
from astroagent.digest_service import DigestService
from astroagent.errors import ServiceError
from astroagent.literature_io import export_bibtex
from astroagent.literature_schemas import (
    LiteratureAttachPdfResponse,
    LiteratureBatchConfirmRequest,
    LiteratureBatchPreviewRequest,
    LiteratureBatchPreviewResponse,
    LiteratureDigestEntryItem,
    LiteratureDigestRunDetail,
    LiteratureDigestRunsResponse,
    LiteratureDigestSaveEntryRequest,
    LiteratureExportRequest,
    LiteratureFetchArxivPdfRequest,
    LiteratureImportConfirmRequest,
    LiteratureImportPreviewRequest,
    LiteratureImportPreviewResponse,
    LiteratureItem,
    LiteratureKnowledgeLinksResponse,
    LiteratureListResponse,
    LiteratureManualAddRequest,
    LiteraturePushToPaperRequest,
    LiteraturePushToPaperResponse,
    LiteratureRelationSaveRequest,
    LiteratureRelationsResponse,
    LiteratureSaveReceipt,
    LiteratureStatusResponse,
    LiteratureSubscriptionCreateRequest,
    LiteratureSubscriptionItem,
    LiteratureSubscriptionsResponse,
    LiteratureSubscriptionUpdateRequest,
    LiteratureUpdateRequest,
    ZoteroCollectionsResponse,
    ZoteroConnectionPutRequest,
    ZoteroConnectionStatus,
    ZoteroSyncConfirmRequest,
    ZoteroSyncPreviewRequest,
    ZoteroSyncPreviewResponse,
)
from astroagent.mcp_client import McpAdsAdapter, effective_astronomy_transport, get_mcp_pool
from astroagent.paper_ai import merge_bibtex_entries
from astroagent.schemas import ErrorResponse

router = APIRouter(
    prefix="/api/v1/literature",
    tags=["literature"],
    responses={
        code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 413, 415, 422, 429, 503)
    },
)


def get_literature(service: Service):
    return service.literature


Literature = Annotated[object, Depends(get_literature)]


def _ads_verifier():
    try:
        local = LocalSettings()
        settings = Settings()
        if effective_astronomy_transport(local) == "mcp":
            return McpAdsAdapter(get_mcp_pool(local), settings)
        return AdsService(settings.ads_api_token, settings.ads_timeout_seconds)
    except Exception:
        return None


def _identity_context(request: Request):
    identity = runtime(request)
    user = actor(request)
    return identity, user


async def _push_items_to_paper(
    request: Request,
    literature,
    payload: LiteraturePushToPaperRequest,
) -> LiteraturePushToPaperResponse:
    if not payload.item_ids:
        raise ServiceError(422, "literature_items_required", "请至少选择一篇文献推送至论文。")
    identity, user = _identity_context(request)
    paper_store = identity.papers
    paper_hub = identity.paper_hub
    items = await run_in_threadpool(literature.store.get_items_by_ids, payload.item_ids)
    if not items:
        raise ServiceError(404, "literature_not_found", "未找到所选的个人文献条目。")

    bibtex_text, citekeys = export_bibtex(
        items,
        journal_style=payload.journal_style,
        include_abstract=payload.include_abstract,
    )
    detail = await run_in_threadpool(paper_store.get_paper_detail, payload.paper_id, user)
    if detail.paper.role == "reviewer":
        raise ServiceError(
            403, "paper_read_only", "您在该论文中为审阅者权限，无法直接修改 .bib 文件。"
        )

    target_path = payload.target_file.strip() or "references.bib"
    if not target_path.lower().endswith(".bib"):
        existing_bib = next((f for f in detail.files if f.path.lower().endswith(".bib")), None)
        target_path = existing_bib.path if existing_bib else "references.bib"
    existing = next((f for f in detail.files if f.path == target_path), None)

    added_keys: list[str] = []
    skipped_keys: list[str] = []
    if existing is not None:

        def merge_existing(text: str) -> str:
            merged, added, skipped = merge_bibtex_entries(text, bibtex_text)
            added_keys.extend(added)
            skipped_keys.extend(skipped)
            return merged if added else text

        await paper_hub.apply_server_text_edit(
            payload.paper_id, existing.id, user["id"], transform=merge_existing, write_user=user
        )
    else:
        merged, added_keys, skipped_keys = merge_bibtex_entries("", bibtex_text)
        paper_after, files_after, created = await run_in_threadpool(
            paper_store.create_text_file,
            payload.paper_id,
            user,
            path=target_path,
            content=merged,
            expected_tree_version=detail.paper.tree_version,
        )
        await paper_hub.notify_tree_changed(payload.paper_id, paper_after, files_after)
        target_path = created.path

    msg = (
        f"已推送 {len(added_keys)} 条 BibTeX 至「{detail.paper.title}」的 {target_path}"
        + (f"（跳过 {len(skipped_keys)} 条重复键）" if skipped_keys else "")
        if added_keys
        else f"「{detail.paper.title}」的 {target_path} 中已包含全部 {len(skipped_keys)} 条引文键。"
    )
    return LiteraturePushToPaperResponse(
        paper_id=payload.paper_id,
        paper_title=detail.paper.title,
        target_file=target_path,
        added_keys=added_keys,
        skipped_keys=skipped_keys,
        citekeys=citekeys,
        message=msg,
    )


# ----------------------------------------------------------------------
# Core Library CRUD & Single Import (Existing)
# ----------------------------------------------------------------------


@router.get("/items", response_model=LiteratureListResponse)
def list_items(
    literature: Literature,
    q: str = Query(default="", max_length=200),
    year: int | None = Query(default=None, ge=1, le=9999),
    subject: str = Query(default="", max_length=64),
    kind: str = Query(default="", max_length=64),
    fmt: Literal["", "pdf", "epub"] = "",
    tag: str = Query(default="", max_length=40),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=20, ge=1, le=100),
):
    return literature.list_items(
        q=q,
        year=year,
        tag=tag,
        page=page,
        page_size=page_size,
        subject=subject,
        kind=kind,
        fmt=fmt,
    )


@router.get("/items/status", response_model=LiteratureStatusResponse)
def items_status(
    literature: Literature,
    bibcodes: str = Query(default="", max_length=2000),
):
    codes = [code.strip() for code in bibcodes.split(",") if code.strip()][:50]
    return LiteratureStatusResponse(saved=literature.status_by_bibcodes(codes))


@router.get("/items/{item_id}", response_model=LiteratureItem)
def get_item(item_id: UUID, literature: Literature):
    return literature.get_item(str(item_id))


@router.post("/items", response_model=LiteratureSaveReceipt, status_code=200)
def add_items(request: LiteratureManualAddRequest, literature: Literature):
    return literature.add_manual(request, ads_service=_ads_verifier())


@router.post("/import/preview", response_model=LiteratureImportPreviewResponse, status_code=200)
def preview_import(request: LiteratureImportPreviewRequest, literature: Literature):
    return literature.preview_manual_import(request, ads_service=_ads_verifier())


@router.post(
    "/import/extract-file",
    response_model=LiteratureImportPreviewResponse,
    status_code=200,
)
async def extract_file_import(
    literature: Literature,
    file: Annotated[UploadFile, File()],
):
    return await run_in_threadpool(
        literature.preview_file_import,
        file.file,
        file.filename or "paper.pdf",
        ads_service=_ads_verifier(),
    )


@router.post("/import/confirm", response_model=LiteratureSaveReceipt, status_code=200)
def confirm_import(request: LiteratureImportConfirmRequest, literature: Literature):
    return literature.confirm_manual_import(request, ads_service=_ads_verifier())


@router.patch("/items/{item_id}", response_model=LiteratureItem)
def update_item(item_id: UUID, request: LiteratureUpdateRequest, literature: Literature):
    return literature.update_item(str(item_id), request)


@router.delete("/items/{item_id}", status_code=204)
def delete_item(
    item_id: UUID,
    literature: Literature,
    expected_revision: int = Query(ge=1),
):
    literature.delete_item(str(item_id), expected_revision=expected_revision)
    return Response(status_code=204)


# ----------------------------------------------------------------------
# V2.6 M1: Batch BibTeX / RIS Import, Export & Push-to-Paper
# ----------------------------------------------------------------------


@router.post(
    "/import/batch/preview", response_model=LiteratureBatchPreviewResponse, status_code=200
)
def preview_batch_import(request: LiteratureBatchPreviewRequest, literature: Literature):
    return literature.preview_batch_import(
        request.content,
        fmt=request.format,
        verify_with_ads=request.verify_with_ads,
        ads_service=_ads_verifier() if request.verify_with_ads else None,
    )


@router.post("/import/batch/confirm", response_model=LiteratureSaveReceipt, status_code=200)
def confirm_batch_import(request: LiteratureBatchConfirmRequest, literature: Literature):
    return literature.confirm_batch_import(request)


@router.post("/export", response_class=Response)
def export_literature(request: LiteratureExportRequest, literature: Literature):
    content, media_type, filename = literature.export_items(request)
    return Response(
        content=content.encode("utf-8"),
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename, safe='')}"
            ),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/push-to-paper", response_model=LiteraturePushToPaperResponse)
async def push_batch_to_paper(
    request: Request,
    payload: LiteraturePushToPaperRequest,
    literature: Literature,
):
    return await _push_items_to_paper(request, literature, payload)


@router.post("/items/{item_id}/push-to-paper", response_model=LiteraturePushToPaperResponse)
async def push_single_to_paper(
    item_id: UUID,
    request: Request,
    payload: LiteraturePushToPaperRequest,
    literature: Literature,
):
    merged_ids = [str(item_id), *(iid for iid in payload.item_ids if iid != str(item_id))]
    return await _push_items_to_paper(
        request, literature, payload.model_copy(update={"item_ids": merged_ids})
    )


# ----------------------------------------------------------------------
# V2.6 M1: Zotero Read-Only Sync
# ----------------------------------------------------------------------


@router.get("/zotero/status", response_model=ZoteroConnectionStatus)
def get_zotero_status(literature: Literature):
    return literature.get_zotero_status()


@router.put("/zotero/connection", response_model=ZoteroConnectionStatus)
def put_zotero_connection(
    request: Request,
    payload: ZoteroConnectionPutRequest,
    literature: Literature,
):
    identity = runtime(request)
    return literature.connect_zotero(identity.settings, payload)


@router.delete("/zotero/connection", status_code=204)
def delete_zotero_connection(literature: Literature):
    literature.disconnect_zotero()
    return Response(status_code=204)


@router.get("/zotero/collections", response_model=ZoteroCollectionsResponse)
def list_zotero_collections(request: Request, literature: Literature):
    identity = runtime(request)
    return literature.list_zotero_collections(identity.settings)


@router.post("/zotero/sync/preview", response_model=ZoteroSyncPreviewResponse)
def preview_zotero_sync(
    request: Request,
    payload: ZoteroSyncPreviewRequest,
    literature: Literature,
):
    identity = runtime(request)
    return literature.preview_zotero_sync(identity.settings, payload)


@router.post("/zotero/sync/confirm", response_model=LiteratureSaveReceipt)
def confirm_zotero_sync(
    payload: ZoteroSyncConfirmRequest,
    literature: Literature,
):
    return literature.confirm_zotero_sync(payload)


# ----------------------------------------------------------------------
# V2.6 M2: ADS Citation Traversal & Literature <-> Project RAG Links
# ----------------------------------------------------------------------


@router.get("/items/{item_id}/relations", response_model=LiteratureRelationsResponse)
def get_item_relations(
    item_id: UUID,
    literature: Literature,
    kind: Literal["citations", "references", "similar"] = Query(default="citations"),
    start: int = Query(default=0, ge=0, le=90),
    rows: int = Query(default=10, ge=1, le=10),
    sort: Literal["citation_count_desc", "date_desc", "relevance"] = Query(
        default="citation_count_desc"
    ),
):
    return literature.explore_relations(
        str(item_id),
        kind=kind,
        start=start,
        rows=rows,
        sort=sort,
        ads_service=_ads_verifier(),
    )


@router.post("/items/{item_id}/relations/save", response_model=LiteratureSaveReceipt)
def save_item_relations(
    item_id: UUID,
    payload: LiteratureRelationSaveRequest,
    literature: Literature,
):
    return literature.save_relation_papers(str(item_id), payload, ads_service=_ads_verifier())


@router.get("/items/{item_id}/knowledge-links", response_model=LiteratureKnowledgeLinksResponse)
def get_item_knowledge_links(item_id: UUID, literature: Literature):
    return literature.list_knowledge_links(str(item_id))


@router.post("/items/{item_id}/attach-pdf", response_model=LiteratureAttachPdfResponse)
async def attach_local_pdf(
    item_id: UUID,
    literature: Literature,
    file: Annotated[UploadFile, File()],
    project_id: Annotated[UUID, Form()],
    client_request_id: Annotated[UUID, Form()],
):
    buf = bytearray()
    while chunk := await file.read(65536):
        if len(buf) + len(chunk) > 20 * 1024 * 1024:
            raise ServiceError(413, "knowledge_file_size", "PDF 文件不能超过 20 MiB。")
        buf.extend(chunk)
    return await run_in_threadpool(
        literature.attach_local_pdf,
        str(item_id),
        project_id=str(project_id),
        filename=file.filename or "paper.pdf",
        content=bytes(buf),
        client_request_id=str(client_request_id),
    )


@router.post("/items/{item_id}/fetch-arxiv-pdf", response_model=LiteratureAttachPdfResponse)
async def fetch_arxiv_pdf(
    item_id: UUID,
    payload: LiteratureFetchArxivPdfRequest,
    literature: Literature,
):
    return await run_in_threadpool(
        literature.fetch_arxiv_pdf_to_project,
        str(item_id),
        payload,
    )


@router.delete("/items/{item_id}/knowledge-links/{link_id}", status_code=204)
def delete_item_knowledge_link(item_id: UUID, link_id: UUID, literature: Literature):
    literature.delete_knowledge_link(str(item_id), str(link_id))
    return Response(status_code=204)


# ----------------------------------------------------------------------
# V2.6 M3: Automated arXiv / ADS Subscriptions & Digests
# ----------------------------------------------------------------------


@router.get("/subscriptions", response_model=LiteratureSubscriptionsResponse)
def list_subscriptions(request: Request, literature: Literature):
    identity, user = _identity_context(request)
    email_ok = bool(identity.settings.mail_ready and user.get("active"))
    return DigestService(literature).list_subscriptions(
        email_available=email_ok,
        scheduler_enabled=digest_scheduler_enabled(),
    )


@router.post("/subscriptions", response_model=LiteratureSubscriptionItem, status_code=201)
def create_subscription(
    request: Request,
    payload: LiteratureSubscriptionCreateRequest,
    literature: Literature,
):
    identity, user = _identity_context(request)
    email_ok = bool(identity.settings.mail_ready and user.get("active"))
    return DigestService(literature).create_subscription(
        payload,
        user=user,
        auth_store=identity.store,
        email_available=email_ok,
    )


@router.patch("/subscriptions/{subscription_id}", response_model=LiteratureSubscriptionItem)
def update_subscription(
    subscription_id: UUID,
    request: Request,
    payload: LiteratureSubscriptionUpdateRequest,
    literature: Literature,
):
    identity, user = _identity_context(request)
    email_ok = bool(identity.settings.mail_ready and user.get("active"))
    return DigestService(literature).update_subscription(
        str(subscription_id),
        payload,
        user=user,
        auth_store=identity.store,
        email_available=email_ok,
    )


@router.delete("/subscriptions/{subscription_id}", status_code=204)
def delete_subscription(
    subscription_id: UUID,
    request: Request,
    literature: Literature,
):
    identity = runtime(request)
    DigestService(literature).delete_subscription(str(subscription_id), auth_store=identity.store)
    return Response(status_code=204)


@router.post("/subscriptions/{subscription_id}/run", response_model=LiteratureDigestRunDetail)
async def run_subscription_now(
    subscription_id: UUID,
    request: Request,
    literature: Literature,
):
    identity, user = _identity_context(request)
    return await run_in_threadpool(
        DigestService(literature).run_subscription,
        str(subscription_id),
        trigger_mode="manual",
        ads_service=_ads_verifier(),
        user=user,
        auth_store=identity.store,
        send_email_now=True,
    )


@router.get("/digests/runs", response_model=LiteratureDigestRunsResponse)
def list_digest_runs(
    literature: Literature,
    subscription_id: Annotated[UUID | None, Query()] = None,
    limit: int = Query(default=30, ge=1, le=100),
):
    return DigestService(literature).list_runs(
        subscription_id=str(subscription_id) if subscription_id else None,
        limit=limit,
    )


@router.get("/digests/runs/{run_id}", response_model=LiteratureDigestRunDetail)
def get_digest_run_detail(run_id: UUID, literature: Literature):
    return DigestService(literature).get_run_detail(str(run_id))


@router.post("/digests/entries/{entry_id}/save", response_model=LiteratureSaveReceipt)
def save_digest_entry(
    entry_id: UUID,
    payload: LiteratureDigestSaveEntryRequest,
    literature: Literature,
):
    receipt, _entry = DigestService(literature).save_entry_to_library(str(entry_id), payload)
    return receipt


@router.post("/digests/entries/{entry_id}/dismiss", response_model=LiteratureDigestEntryItem)
def dismiss_digest_entry(
    entry_id: UUID,
    literature: Literature,
    dismissed: bool = Query(default=True),
):
    return DigestService(literature).dismiss_entry(str(entry_id), dismissed=dismissed)
