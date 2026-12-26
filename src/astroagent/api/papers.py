"""Collaborative LaTeX paper workspace REST API and protected Yjs WebSocket."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from contextvars import copy_context
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import (
    APIRouter,
    File,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from astroagent.api.auth import actor, runtime
from astroagent.auth_store import is_approved_user
from astroagent.errors import ServiceError
from astroagent.execution import MODEL_TASK_SLOTS
from astroagent.paper_ai import (
    build_figure_environment,
    default_plot_figure_path,
    insert_latex_into_text,
    merge_bibtex_entries,
    run_paper_ai_turn,
)
from astroagent.paper_archive import (
    MAX_SINGLE_BINARY_BYTES,
    MAX_ZIP_UPLOAD_BYTES,
    inspect_latex_zip,
    normalize_paper_path,
)
from astroagent.paper_latex import latex_commands, mask_latex_comments
from astroagent.paper_schemas import (
    PaperAiChatRequest,
    PaperAiThreadResponse,
    PaperCommentCreateRequest,
    PaperCommentHistoryAnchor,
    PaperCommentItem,
    PaperCommentReplyRequest,
    PaperCommentResolveRequest,
    PaperCompileJobDetail,
    PaperCompileJobSummary,
    PaperCompileTriggerRequest,
    PaperCreateFromTemplateRequest,
    PaperDetail,
    PaperFileContent,
    PaperFileCreateRequest,
    PaperFileDeleteRequest,
    PaperFileMutationResponse,
    PaperFileRenameRequest,
    PaperFileSaveRequest,
    PaperHandoffApplyRequest,
    PaperHandoffApplyResponse,
    PaperHandoffCreateRequest,
    PaperImportInspectResponse,
    PaperInvitationSummary,
    PaperInviteCreateRequest,
    PaperListResponse,
    PaperMemberSummary,
    PaperMemberUpdateRequest,
    PaperSuggestionDecisionRequest,
    PaperSummary,
    PaperSynctexForwardResponse,
    PaperSynctexInverseResponse,
    PaperUpdateRequest,
    PaperUserStateUpdateRequest,
    PaperVersionCreateRequest,
    PaperVersionDiffResponse,
    PaperVersionRestoreRequest,
    PaperVersionSummary,
)
from astroagent.paper_synctex import get_or_parse_synctex_index
from astroagent.schemas import ErrorResponse

LOGGER = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/papers",
    tags=["papers"],
    responses={code: {"model": ErrorResponse} for code in (403, 404, 409, 413, 415, 422, 503)},
)


def _papers(request: Request):
    identity = runtime(request)
    return identity.papers, identity.paper_compiler, identity.paper_hub


def _content_disposition(filename: str, *, inline: bool = False) -> str:
    mode = "inline" if inline else "attachment"
    ascii_fallback = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in {'"', "\\"} else "_" for ch in filename
    )
    return (
        f"{mode}; filename=\"{ascii_fallback or 'download'}\"; filename*=UTF-8''{quote(filename)}"
    )


async def _read_bounded_upload(upload: UploadFile, limit: int, label: str) -> bytes:
    buf = bytearray()
    while True:
        chunk = await upload.read(65536)
        if not chunk:
            break
        if len(buf) + len(chunk) > limit:
            raise ServiceError(413, "paper_upload_too_large", f"{label}超过上传大小上限。")
        buf.extend(chunk)
    return bytes(buf)


# ----------------------------------------------------------------------
# Papers Lobby, Creation & Template Import
# ----------------------------------------------------------------------


@router.get("", response_model=PaperListResponse)
def list_papers(
    request: Request,
    project_id: Annotated[UUID | None, Query()] = None,
    scope: Annotated[str, Query(pattern="^(all|owned|shared)$")] = "all",
):
    store, _, _ = _papers(request)
    return store.list_papers(actor(request), project_id=project_id, scope=scope)


@router.post("/from-template", response_model=PaperDetail, status_code=201)
def create_paper_from_template(request: Request, payload: PaperCreateFromTemplateRequest):
    store, _, _ = _papers(request)
    return store.create_from_template(
        actor(request),
        title=payload.title,
        description=payload.description,
        template_key=payload.template_key,
        project_id=payload.project_id,
    )


@router.post("/import/inspect", response_model=PaperImportInspectResponse)
async def inspect_paper_zip(request: Request, file: Annotated[UploadFile, File()]):
    _ = actor(request)
    raw = await _read_bounded_upload(file, MAX_ZIP_UPLOAD_BYTES, "论文模板包")
    return await run_in_threadpool(inspect_latex_zip, raw, file.filename or "template.zip")


@router.post("/import", response_model=PaperDetail, status_code=201)
async def import_paper_zip(
    request: Request,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    main_file: Annotated[str, Form()] = "",
    project_id: Annotated[str, Form()] = "",
):
    store, _, _ = _papers(request)
    user = actor(request)
    raw = await _read_bounded_upload(file, MAX_ZIP_UPLOAD_BYTES, "论文模板包")
    parsed_project: UUID | None = None
    if project_id.strip():
        try:
            parsed_project = UUID(project_id.strip())
        except ValueError as exc:
            raise ServiceError(422, "invalid_project_id", "关联项目编号无效。") from exc
    if not main_file.strip():
        inspected = await run_in_threadpool(inspect_latex_zip, raw, file.filename or "template.zip")
        main_file = inspected.recommended_main_file
    return await run_in_threadpool(
        store.create_from_zip,
        user,
        raw_zip=raw,
        filename=file.filename or "template.zip",
        title=title,
        description=description,
        main_file=main_file,
        project_id=parsed_project,
    )


@router.post("/handoff/create-from-research", response_model=PaperDetail, status_code=201)
async def create_paper_from_research(request: Request, payload: PaperHandoffCreateRequest):
    identity = runtime(request)
    store, _, _ = _papers(request)
    user = actor(request)

    def _run() -> PaperDetail:
        detail = store.create_from_template(
            user,
            title=payload.title,
            description=payload.description,
            template_key=payload.template_key,
            project_id=payload.project_id,
        )
        paper_id = detail.paper.id
        tree_version = detail.paper.tree_version
        uploaded_fig_path: str | None = None

        if payload.plot_run_id:
            tenant = identity.tenants.for_user(user)
            raw_plot = tenant.plotting.output(
                payload.plot_project_id, payload.plot_run_id, payload.plot_file_name
            )
            ext = ".pdf" if payload.plot_file_name.endswith(".pdf") else ".png"
            target_fig = payload.figure_target_path.strip() or f"figures/siderfolio_plot{ext}"
            paper_after, _, affected = store.upload_file(
                paper_id,
                user,
                path=target_fig,
                raw=raw_plot,
                expected_tree_version=tree_version,
            )
            tree_version = paper_after.tree_version
            uploaded_fig_path = affected.path

        if payload.bibtex_entries.strip():
            bib_entry = next((f for f in detail.files if f.path.lower().endswith(".bib")), None)
            if bib_entry is not None:
                fc = store.get_file_content(paper_id, bib_entry.id, user)
                merged, _, _ = merge_bibtex_entries(fc.text_content or "", payload.bibtex_entries)
                store.save_text_file(paper_id, bib_entry.id, user, content=merged)
            else:
                merged, _, _ = merge_bibtex_entries("", payload.bibtex_entries)
                paper_after, _, _ = store.create_text_file(
                    paper_id,
                    user,
                    path="references.bib",
                    content=merged,
                    expected_tree_version=tree_version,
                )
                tree_version = paper_after.tree_version

        extra_blocks: list[str] = []
        if payload.latex_snippet.strip():
            extra_blocks.append(payload.latex_snippet.strip())
        if uploaded_fig_path and "\\includegraphics" not in payload.latex_snippet:
            extra_blocks.append(
                build_figure_environment(
                    uploaded_fig_path,
                    caption=payload.figure_caption,
                    label=payload.figure_label,
                )
            )
        if extra_blocks:
            main_entry = next((f for f in detail.files if f.is_main), None) or next(
                (f for f in detail.files if f.kind == "text"), None
            )
            if main_entry is not None:
                fc = store.get_file_content(paper_id, main_entry.id, user)
                updated_tex = insert_latex_into_text(
                    fc.text_content or "", "\n\n".join(extra_blocks), mode="before_end_document"
                )
                store.save_text_file(paper_id, main_entry.id, user, content=updated_tex)

        return store.get_paper_detail(paper_id, user)

    return await run_in_threadpool(_run)


# ----------------------------------------------------------------------
# Invitations Response (Invitee actions)
# ----------------------------------------------------------------------


@router.post("/invitations/{invitation_id}/accept", response_model=PaperInvitationSummary)
async def accept_invitation(request: Request, invitation_id: UUID):
    store, _, hub = _papers(request)
    inv = await run_in_threadpool(
        store.respond_invitation, invitation_id, actor(request), accept=True
    )
    await hub.notify_members_changed(inv.paper_id)
    return inv


@router.post("/invitations/{invitation_id}/decline", response_model=PaperInvitationSummary)
async def decline_invitation(request: Request, invitation_id: UUID):
    store, _, hub = _papers(request)
    inv = await run_in_threadpool(
        store.respond_invitation, invitation_id, actor(request), accept=False
    )
    await hub.notify_members_changed(inv.paper_id)
    return inv


# ----------------------------------------------------------------------
# Single Paper Detail, Metadata, User State, Deletion
# ----------------------------------------------------------------------


@router.get("/{paper_id}", response_model=PaperDetail)
def get_paper_detail(request: Request, paper_id: UUID):
    store, _, _ = _papers(request)
    return store.get_paper_detail(paper_id, actor(request))


@router.patch("/{paper_id}", response_model=PaperSummary)
async def update_paper(request: Request, paper_id: UUID, payload: PaperUpdateRequest):
    store, _, hub = _papers(request)
    user = actor(request)
    updated = await run_in_threadpool(
        store.update_paper,
        paper_id,
        user,
        title=payload.title,
        description=payload.description,
        main_file=payload.main_file,
        expected_tree_version=payload.expected_tree_version,
    )
    if payload.main_file is not None:
        detail = await run_in_threadpool(store.get_paper_detail, paper_id, user)
        await hub.notify_tree_changed(paper_id, detail.paper, detail.files)
    return updated


@router.delete("/{paper_id}", status_code=204)
async def delete_paper(request: Request, paper_id: UUID):
    store, _, hub = _papers(request)
    await run_in_threadpool(store.delete_paper, paper_id, actor(request))
    await hub.disconnect_all(paper_id, reason="paper_deleted")
    return Response(status_code=204)


@router.put("/{paper_id}/state", status_code=204)
def update_user_state(request: Request, paper_id: UUID, payload: PaperUserStateUpdateRequest):
    store, _, _ = _papers(request)
    store.update_user_state(paper_id, actor(request), payload.last_file_path)
    return Response(status_code=204)


# ----------------------------------------------------------------------
# Files CRUD & Binary Preview
# ----------------------------------------------------------------------


@router.get("/{paper_id}/files/{file_id}", response_model=PaperFileContent)
def get_paper_file(request: Request, paper_id: UUID, file_id: UUID):
    store, _, _ = _papers(request)
    return store.get_file_content(paper_id, file_id, actor(request))


@router.get("/{paper_id}/files/{file_id}/raw")
def get_paper_file_raw(request: Request, paper_id: UUID, file_id: UUID):
    store, _, _ = _papers(request)
    path, mime_type, content = store.get_file_raw(paper_id, file_id, actor(request))
    return Response(
        content=content,
        media_type=mime_type,
        headers={
            "Content-Disposition": _content_disposition(path.split("/")[-1], inline=True),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{paper_id}/files", response_model=PaperFileMutationResponse, status_code=201)
async def create_paper_file(request: Request, paper_id: UUID, payload: PaperFileCreateRequest):
    store, _, hub = _papers(request)
    paper, files, created = await run_in_threadpool(
        store.create_text_file,
        paper_id,
        actor(request),
        path=payload.path,
        content=payload.content,
        expected_tree_version=payload.expected_tree_version,
    )
    await hub.notify_tree_changed(paper_id, paper, files)
    return PaperFileMutationResponse(paper=paper, files=files, affected_file=created)


@router.post("/{paper_id}/files/upload", response_model=PaperFileMutationResponse, status_code=201)
async def upload_paper_file(
    request: Request,
    paper_id: UUID,
    file: Annotated[UploadFile, File()],
    path: Annotated[str, Form()] = "",
    expected_tree_version: Annotated[int, Form()] = 1,
):
    store, _, hub = _papers(request)
    raw = await _read_bounded_upload(file, MAX_SINGLE_BINARY_BYTES, "论文附件文件")
    target_path = path.strip() or (file.filename or "untitled.tex")
    user = actor(request)
    paper, files, affected = await run_in_threadpool(
        store.upload_file,
        paper_id,
        user,
        path=target_path,
        raw=raw,
        expected_tree_version=expected_tree_version,
    )
    if affected.kind == "text":
        content = await run_in_threadpool(store.get_file_content, paper_id, affected.id, user)
        await hub.apply_server_text_edit(
            paper_id, affected.id, user["id"], new_text=content.text_content or ""
        )
    else:
        hub.evict_file(paper_id, affected.id)
    await hub.notify_tree_changed(paper_id, paper, files)
    return PaperFileMutationResponse(paper=paper, files=files, affected_file=affected)


@router.put("/{paper_id}/files/{file_id}", response_model=PaperFileContent)
async def save_paper_file(
    request: Request, paper_id: UUID, file_id: UUID, payload: PaperFileSaveRequest
):
    store, _, hub = _papers(request)
    user = actor(request)
    saved = await run_in_threadpool(
        store.save_text_file, paper_id, file_id, user, content=payload.content
    )
    await hub.apply_server_text_edit(
        paper_id, file_id, user["id"], new_text=saved.text_content or ""
    )
    return saved


@router.patch("/{paper_id}/files/{file_id}/rename", response_model=PaperFileMutationResponse)
async def rename_paper_file(
    request: Request, paper_id: UUID, file_id: UUID, payload: PaperFileRenameRequest
):
    store, _, hub = _papers(request)
    paper, files, affected, _ = await run_in_threadpool(
        store.rename_file,
        paper_id,
        file_id,
        actor(request),
        new_path=payload.new_path,
        expected_tree_version=payload.expected_tree_version,
    )
    await hub.notify_tree_changed(paper_id, paper, files)
    return PaperFileMutationResponse(paper=paper, files=files, affected_file=affected)


@router.post("/{paper_id}/files/{file_id}/delete", response_model=PaperFileMutationResponse)
async def delete_paper_file(
    request: Request, paper_id: UUID, file_id: UUID, payload: PaperFileDeleteRequest
):
    store, _, hub = _papers(request)
    paper, files, _ = await run_in_threadpool(
        store.delete_file,
        paper_id,
        file_id,
        actor(request),
        expected_tree_version=payload.expected_tree_version,
    )
    hub.evict_file(paper_id, file_id)
    await hub.notify_tree_changed(paper_id, paper, files)
    return PaperFileMutationResponse(paper=paper, files=files, affected_file=None)


# ----------------------------------------------------------------------
# Members, Invitations & Instant Revocation
# ----------------------------------------------------------------------


@router.get("/directory/users")
def list_directory_users(request: Request, q: Annotated[str, Query(max_length=120)] = ""):
    store, _, _ = _papers(request)
    return {"items": store.list_directory_users(actor(request), q=q)}


@router.post("/{paper_id}/invitations", response_model=PaperInvitationSummary, status_code=201)
async def invite_member(request: Request, paper_id: UUID, payload: PaperInviteCreateRequest):
    store, _, hub = _papers(request)
    inv = await run_in_threadpool(
        store.create_invitation,
        paper_id,
        actor(request),
        account=payload.account,
        role=payload.role,
        can_download=payload.can_download,
        message=payload.message,
    )
    await hub.notify_members_changed(paper_id)
    return inv


@router.delete("/{paper_id}/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(request: Request, paper_id: UUID, invitation_id: UUID):
    store, _, hub = _papers(request)
    await run_in_threadpool(store.revoke_invitation, paper_id, invitation_id, actor(request))
    await hub.notify_members_changed(paper_id)
    return Response(status_code=204)


@router.patch("/{paper_id}/members/{member_user_id}", response_model=PaperMemberSummary)
async def update_member(
    request: Request, paper_id: UUID, member_user_id: str, payload: PaperMemberUpdateRequest
):
    store, _, hub = _papers(request)
    member = await run_in_threadpool(
        store.update_member,
        paper_id,
        member_user_id,
        actor(request),
        role=payload.role,
        can_download=payload.can_download,
    )
    await hub.notify_role_changed(paper_id, member_user_id, member.role, member.can_download)
    await hub.notify_members_changed(paper_id)
    return member


@router.delete("/{paper_id}/members/{member_user_id}", status_code=204)
async def revoke_member(request: Request, paper_id: UUID, member_user_id: str):
    store, _, hub = _papers(request)
    await run_in_threadpool(store.revoke_member, paper_id, member_user_id, actor(request))
    await hub.revoke_user(paper_id, member_user_id)
    await hub.notify_members_changed(paper_id)
    return Response(status_code=204)


# ----------------------------------------------------------------------
# Versions, Diff & Non-Destructive Restore
# ----------------------------------------------------------------------


@router.get("/{paper_id}/versions", response_model=list[PaperVersionSummary])
def list_versions(request: Request, paper_id: UUID):
    store, _, _ = _papers(request)
    return store.list_versions(paper_id, actor(request))


@router.post("/{paper_id}/versions", response_model=PaperVersionSummary, status_code=201)
async def create_version(request: Request, paper_id: UUID, payload: PaperVersionCreateRequest):
    store, _, hub = _papers(request)
    await hub.flush_paper_docs(paper_id)
    return await run_in_threadpool(
        store.create_manual_version, paper_id, actor(request), label=payload.label
    )


@router.get("/{paper_id}/versions/diff", response_model=PaperVersionDiffResponse)
def diff_versions(
    request: Request,
    paper_id: UUID,
    from_version_id: Annotated[UUID, Query()],
    to_version_id: Annotated[UUID | None, Query()] = None,
):
    store, _, _ = _papers(request)
    return store.diff_versions(
        paper_id, actor(request), from_version_id=from_version_id, to_version_id=to_version_id
    )


@router.post(
    "/{paper_id}/versions/{version_id}/restore", response_model=PaperVersionSummary, status_code=201
)
async def restore_version(
    request: Request, paper_id: UUID, version_id: UUID, payload: PaperVersionRestoreRequest
):
    store, _, hub = _papers(request)
    user = actor(request)
    await hub.flush_paper_docs(paper_id)
    new_ver, paper, files, restored_texts = await run_in_threadpool(
        store.restore_version,
        paper_id,
        version_id,
        user,
        label=payload.label,
        expected_tree_version=payload.expected_tree_version,
    )
    # Broadcast live Yjs edits to all connected editors so restored content propagates cleanly
    for fid, text in restored_texts:
        await hub.apply_server_text_edit(paper_id, fid, user["id"], new_text=text)
    await hub.notify_tree_changed(paper_id, paper, files)
    return new_ver


# ----------------------------------------------------------------------
# Review Comments, Replies, Suggestions & History Paragraph Lookup
# ----------------------------------------------------------------------


@router.get("/{paper_id}/comments", response_model=list[PaperCommentItem])
def list_comments(request: Request, paper_id: UUID):
    store, _, _ = _papers(request)
    return store.list_comments(paper_id, actor(request))


@router.post("/{paper_id}/comments", response_model=PaperCommentItem, status_code=201)
async def create_comment(request: Request, paper_id: UUID, payload: PaperCommentCreateRequest):
    store, _, hub = _papers(request)
    await hub.flush_paper_docs(paper_id)
    item = await run_in_threadpool(
        store.create_comment,
        paper_id,
        actor(request),
        file_path=payload.file_path,
        kind=payload.kind,
        start_offset=payload.start_offset,
        end_offset=payload.end_offset,
        start_line=payload.start_line,
        end_line=payload.end_line,
        quote_text=payload.quote_text,
        prefix_context=payload.prefix_context,
        suffix_context=payload.suffix_context,
        body=payload.body,
        suggested_text=payload.suggested_text,
    )
    await hub.notify_comment_event(paper_id, "created", item)
    return item


@router.post(
    "/{paper_id}/comments/{comment_id}/replies", response_model=PaperCommentItem, status_code=201
)
async def add_comment_reply(
    request: Request, paper_id: UUID, comment_id: UUID, payload: PaperCommentReplyRequest
):
    store, _, hub = _papers(request)
    item = await run_in_threadpool(
        store.add_comment_reply, paper_id, comment_id, actor(request), body=payload.body
    )
    await hub.notify_comment_event(paper_id, "replied", item)
    return item


@router.post("/{paper_id}/comments/{comment_id}/resolve", response_model=PaperCommentItem)
async def resolve_comment(
    request: Request, paper_id: UUID, comment_id: UUID, payload: PaperCommentResolveRequest
):
    store, _, hub = _papers(request)
    item = await run_in_threadpool(
        store.resolve_comment, paper_id, comment_id, actor(request), resolved=payload.resolved
    )
    await hub.notify_comment_event(paper_id, "updated", item)
    return item


@router.get(
    "/{paper_id}/comments/{comment_id}/history-anchor", response_model=PaperCommentHistoryAnchor
)
def get_comment_history_anchor(request: Request, paper_id: UUID, comment_id: UUID):
    store, _, _ = _papers(request)
    return store.get_comment_history_anchor(paper_id, comment_id, actor(request))


@router.post("/{paper_id}/comments/{comment_id}/decision", response_model=PaperCommentItem)
async def decide_suggestion(
    request: Request, paper_id: UUID, comment_id: UUID, payload: PaperSuggestionDecisionRequest
):
    store, _, hub = _papers(request)
    user = actor(request)
    await hub.flush_paper_docs(paper_id)
    item, file_id, new_text, r_start, r_end, replacement = await run_in_threadpool(
        store.decide_suggestion,
        paper_id,
        comment_id,
        user,
        decision=payload.decision,
        force_replace=payload.force_replace,
        manual_start_offset=payload.manual_start_offset,
        manual_end_offset=payload.manual_end_offset,
    )
    if file_id is not None and new_text is not None:
        replace_slice = (
            (r_start, r_end, replacement or "")
            if r_start is not None and r_end is not None
            else None
        )
        await hub.apply_server_text_edit(
            paper_id, file_id, user["id"], new_text=new_text, replace_slice=replace_slice
        )
    await hub.notify_comment_event(paper_id, "decided", item)
    return item


# ----------------------------------------------------------------------
# Isolated XeLaTeX Compile, Logs, PDF Preview & Permissioned Downloads
# ----------------------------------------------------------------------


@router.get("/{paper_id}/compiles", response_model=list[PaperCompileJobSummary])
def list_compiles(request: Request, paper_id: UUID):
    store, _, _ = _papers(request)
    return store.list_compile_jobs(paper_id, actor(request))


@router.post("/{paper_id}/compiles", response_model=PaperCompileJobSummary, status_code=202)
async def trigger_compile(
    request: Request,
    paper_id: UUID,
    payload: PaperCompileTriggerRequest | None = None,
):
    _, compiler, hub = _papers(request)
    hub.capture_loop()
    await hub.flush_paper_docs(paper_id)
    req = payload or PaperCompileTriggerRequest()
    return await run_in_threadpool(
        compiler.trigger,
        paper_id,
        actor(request),
        main_file=req.main_file,
        timeout_seconds=req.timeout_seconds,
    )


@router.get("/{paper_id}/compiles/{job_id}", response_model=PaperCompileJobDetail)
def get_compile_detail(request: Request, paper_id: UUID, job_id: UUID):
    store, _, _ = _papers(request)
    return store.get_compile_job_detail(paper_id, job_id, actor(request))


@router.get("/{paper_id}/compiles/{job_id}/pdf")
def preview_compile_pdf(request: Request, paper_id: UUID, job_id: UUID):
    """Inline PDF preview accessible to all paper members (owner, editor, reviewer)."""
    store, _, _ = _papers(request)
    pdf_bytes, filename, version_number = store.read_compile_pdf(
        paper_id, job_id, actor(request), for_download=False
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": _content_disposition(filename, inline=True),
            "X-Paper-Version-Number": str(version_number),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{paper_id}/compiles/{job_id}/download")
def download_compile_pdf(request: Request, paper_id: UUID, job_id: UUID):
    """Downloadable PDF strictly enforcing owner / authorized editor download permission."""
    store, _, _ = _papers(request)
    pdf_bytes, filename, version_number = store.read_compile_pdf(
        paper_id, job_id, actor(request), for_download=True
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": _content_disposition(filename, inline=False),
            "X-Paper-Version-Number": str(version_number),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/{paper_id}/compiles/{job_id}/synctex/forward",
    response_model=PaperSynctexForwardResponse,
)
def synctex_forward(
    request: Request,
    paper_id: UUID,
    job_id: UUID,
    file: str = Query(min_length=1, max_length=240),
    line: int = Query(ge=1, le=500_000),
    column: int = Query(default=0, ge=0, le=50_000),
):
    store, _, _ = _papers(request)
    synctex_bytes, synctex_sha, pdf_bytes, known_files = store.read_compile_synctex_context(
        paper_id, job_id, actor(request)
    )
    index = get_or_parse_synctex_index(
        str(job_id),
        synctex_sha,
        synctex_bytes,
        known_files=known_files,
        pdf_bytes=pdf_bytes,
    )
    return index.forward(file, line, column=column)


@router.get(
    "/{paper_id}/compiles/{job_id}/synctex/inverse",
    response_model=PaperSynctexInverseResponse,
)
def synctex_inverse(
    request: Request,
    paper_id: UUID,
    job_id: UUID,
    page: int = Query(ge=1, le=2000),
    x: float = Query(ge=0, le=10000),
    y: float = Query(ge=0, le=10000),
):
    store, _, _ = _papers(request)
    synctex_bytes, synctex_sha, pdf_bytes, known_files = store.read_compile_synctex_context(
        paper_id, job_id, actor(request)
    )
    index = get_or_parse_synctex_index(
        str(job_id),
        synctex_sha,
        synctex_bytes,
        known_files=known_files,
        pdf_bytes=pdf_bytes,
    )
    return index.inverse(page, x, y)


@router.get("/{paper_id}/download/source")
def download_source_zip(
    request: Request,
    paper_id: UUID,
    version_id: Annotated[UUID | None, Query()] = None,
):
    """Downloadable source ZIP strictly enforcing owner / authorized editor download permission."""
    store, _, _ = _papers(request)
    archive_bytes, filename = store.export_source_zip(
        paper_id, actor(request), version_id=version_id
    )
    return Response(
        content=archive_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": _content_disposition(filename, inline=False),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ----------------------------------------------------------------------
# Protected Paper-Level Real-Time Yjs WebSocket
# ----------------------------------------------------------------------


@router.websocket("/{paper_id}/ws")
async def paper_collab_ws(websocket: WebSocket, paper_id: UUID):
    identity = getattr(websocket.app.state, "identity", None)
    user = websocket.scope.get("state", {}).get("principal")
    session_token = websocket.scope.get("state", {}).get("session_token", "")
    if identity is None or not user or not session_token:
        await websocket.close(code=4401, reason="login_required")
        return

    store = identity.papers
    hub = identity.paper_hub
    access = await run_in_threadpool(store.check_member_role, paper_id, user["id"])
    if access is None:
        await websocket.close(code=4403, reason="paper_access_denied")
        return

    role, can_download = access
    await websocket.accept()
    conn = await hub.join(paper_id, websocket, user, role, can_download)
    last_auth_check = time.monotonic()

    try:
        while True:
            try:
                raw = await asyncio.wait_for(websocket.receive_json(), timeout=25.0)
            except TimeoutError:
                # Periodic re-validation of session & paper membership while idle
                valid = await run_in_threadpool(identity.store.authenticate, session_token, False)
                if not valid or not is_approved_user(valid):
                    await conn.send_json_safe(
                        {"type": "access_revoked", "message": "登录会话已失效，请重新登录。"}
                    )
                    await websocket.close(code=4401, reason="session_expired")
                    break
                live = await run_in_threadpool(store.check_member_role, paper_id, user["id"])
                if live is None:
                    await conn.send_json_safe(
                        {"type": "access_revoked", "message": "您的论文访问权限已被撤销。"}
                    )
                    await websocket.close(code=4403, reason="paper_access_revoked")
                    break
                conn.role, conn.can_download = live
                await conn.send_json_safe({"type": "pong", "ts": time.time()})
                last_auth_check = time.monotonic()
                continue

            if not isinstance(raw, dict):
                continue

            now = time.monotonic()
            if now - last_auth_check >= 10.0:
                valid = await run_in_threadpool(identity.store.authenticate, session_token, False)
                if not valid or not is_approved_user(valid):
                    await websocket.close(code=4401, reason="session_expired")
                    break
                live = await run_in_threadpool(store.check_member_role, paper_id, user["id"])
                if live is None:
                    await conn.send_json_safe(
                        {"type": "access_revoked", "message": "您的论文访问权限已被撤销。"}
                    )
                    await websocket.close(code=4403, reason="paper_access_revoked")
                    break
                conn.role, conn.can_download = live
                last_auth_check = now

            msg_type = str(raw.get("type") or "")
            if msg_type == "ping":
                await conn.send_json_safe({"type": "pong", "ts": time.time()})
            elif msg_type == "open_file":
                raw_fid = raw.get("file_id")
                try:
                    fid = UUID(str(raw_fid))
                except ValueError:
                    continue
                sv = raw.get("state_vector")
                await hub.handle_open_file(
                    paper_id, conn, fid, client_sv_b64=sv if isinstance(sv, str) else None
                )
            elif msg_type == "yjs_update":
                raw_fid = raw.get("file_id")
                update_b64 = raw.get("update")
                ack_id = raw.get("client_ack_id")
                if not isinstance(update_b64, str):
                    continue
                try:
                    fid = UUID(str(raw_fid))
                except ValueError:
                    continue
                await hub.handle_yjs_update(
                    paper_id,
                    conn,
                    fid,
                    update_b64,
                    client_ack_id=str(ack_id) if ack_id is not None else None,
                )
            elif msg_type == "awareness":
                await hub.handle_awareness(paper_id, conn, raw)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        await hub.leave(paper_id, conn)


# ----------------------------------------------------------------------
# Paper Studio AI Assistant (Persistent Context + Live Model Switching)
# ----------------------------------------------------------------------


def _paper_sse_frame(event: str, payload: dict) -> bytes:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {encoded}\n\n".encode()


@router.get("/{paper_id}/ai/thread", response_model=PaperAiThreadResponse)
def get_paper_ai_thread(request: Request, paper_id: UUID):
    store, _, _ = _papers(request)
    return store.load_ai_thread(paper_id, actor(request))


@router.delete("/{paper_id}/ai/thread", response_model=PaperAiThreadResponse)
def clear_paper_ai_thread(request: Request, paper_id: UUID):
    store, _, _ = _papers(request)
    return store.clear_ai_thread(paper_id, actor(request))


@router.post(
    "/{paper_id}/ai/stream",
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def stream_paper_ai_turn(request: Request, paper_id: UUID, payload: PaperAiChatRequest):
    store, _, _ = _papers(request)
    user = actor(request)
    # Fail fast on unauthorized paper access before opening SSE stream
    await run_in_threadpool(store.get_paper_detail, paper_id, user)

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, dict] | None] = asyncio.Queue()

    def push(event: str, data: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, (event, data))

    def on_event(event: dict) -> None:
        kind = str(event.get("type") or "")
        if kind == "delta":
            text = event.get("text")
            if isinstance(text, str) and text:
                push("delta", {"text": text})
        elif kind == "status":
            push(
                "status",
                {
                    "phase": event.get("phase", "thinking"),
                    "tool": event.get("tool"),
                    "label": event.get("label", "正在处理…"),
                },
            )
        elif kind == "tool_trace":
            push("tool_trace", event.get("trace") or {})
        elif kind == "action":
            push("action", event.get("action") or {})
        elif kind == "reset":
            push("reset", {})

    def worker() -> None:
        acquired = MODEL_TASK_SLOTS.acquire(blocking=False)
        if not acquired:
            push(
                "error",
                {
                    "status": 503,
                    "error": {
                        "code": "conversation_service_busy",
                        "message": "当前模型并发队列已满，请稍候数秒后重试。",
                        "retryable": True,
                    },
                },
            )
            loop.call_soon_threadsafe(queue.put_nowait, None)
            return
        try:
            user_msg, assistant_msg, thread = run_paper_ai_turn(
                store, paper_id, user, payload, on_event=on_event
            )
            push(
                "done",
                {
                    "user_message": user_msg.model_dump(mode="json"),
                    "assistant_message": assistant_msg.model_dump(mode="json"),
                    "thread": thread.model_dump(mode="json"),
                },
            )
        except ServiceError as exc:
            push(
                "error",
                {
                    "status": exc.status_code,
                    "error": exc.error.model_dump(mode="json"),
                },
            )
        except Exception:
            LOGGER.exception("Paper AI turn failed for paper %s", paper_id)
            push(
                "error",
                {
                    "status": 502,
                    "error": {
                        "code": "paper_ai_failed",
                        "message": "论文 AI 助手未能完成本次回复，请稍后重试或切换模型。",
                        "retryable": True,
                    },
                },
            )
        finally:
            MODEL_TASK_SLOTS.release()
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=copy_context().run, args=(worker,), daemon=True).start()

    async def stream():
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=15.0)
            except TimeoutError:
                yield b": ping\n\n"
                continue
            if item is None:
                break
            event, data = item
            yield _paper_sse_frame(event, data)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


# ----------------------------------------------------------------------
# Paper Handoff Apply (Used by Paper AI Action Cards & Workbench Cards)
# ----------------------------------------------------------------------


def _locate_quote_range(content: str, quote_text: str) -> tuple[int, int, int, int, str, str, str]:
    """Return offsets, lines and context for a unique selection or a general note."""
    text = content.replace("\r\n", "\n")
    quote = quote_text.replace("\r\n", "\n")
    quote = quote if quote.strip() and quote in text else quote.strip()
    if quote:
        idx = text.find(quote)
        if idx == -1 or text.find(quote, idx + 1) != -1:
            raise ServiceError(
                409, "paper_quote_conflict", "原选区已变动或匹配到多处，请重新选择。"
            )
        start = idx
        end = idx + len(quote)
    else:
        # Fallback: anchor to first non-empty line (or first 80 chars) for general review notes
        lines = text.splitlines()
        first_non_empty = next(
            ((i, ln) for i, ln in enumerate(lines) if ln.strip()), (0, text[:80] or " ")
        )
        start = sum(len(ln) + 1 for ln in lines[: first_non_empty[0]])
        quote = first_non_empty[1][:240] or " "
        end = min(len(text), start + len(quote))
    start_line = text.count("\n", 0, start) + 1
    end_line = text.count("\n", 0, max(start, end - 1)) + 1
    prefix = text[max(0, start - 160) : start]
    suffix = text[end : min(len(text), end + 160)]
    return start, end, start_line, end_line, quote, prefix, suffix


@router.post("/{paper_id}/handoff/apply", response_model=PaperHandoffApplyResponse)
async def apply_paper_handoff(request: Request, paper_id: UUID, payload: PaperHandoffApplyRequest):
    identity = runtime(request)
    store, _, hub = _papers(request)
    user = actor(request)

    detail = await run_in_threadpool(store.get_paper_detail, paper_id, user)
    paper_title = detail.paper.title
    tree_version = detail.paper.tree_version
    action = payload.action
    review_only = action == "post_review_note" or (
        action == "insert_latex_draft" and payload.insert_mode == "review_suggestion"
    )
    if not review_only and detail.paper.role == "reviewer":
        raise ServiceError(403, "paper_read_only", "审阅者仅可阅读、批注与提交修改建议。")
    if action == "insert_latex_draft" and not payload.latex_snippet.strip():
        raise ServiceError(422, "empty_latex_snippet", "待插入的 LaTeX 内容不能为空。")

    if action == "sync_bibtex":
        target_path = payload.target_file.strip() or "references.bib"
        if not target_path.lower().endswith(".bib"):
            existing_bib = next((f for f in detail.files if f.path.lower().endswith(".bib")), None)
            target_path = existing_bib.path if existing_bib else "references.bib"
        existing = next((f for f in detail.files if f.path == target_path), None)
        if existing is not None:
            added_keys: list[str] = []
            skipped_keys: list[str] = []

            def merge_existing(text: str) -> str:
                merged, added, skipped = merge_bibtex_entries(text, payload.bibtex_entries)
                added_keys.extend(added)
                skipped_keys.extend(skipped)
                return merged if added else text

            await hub.apply_server_text_edit(
                paper_id, existing.id, user["id"], transform=merge_existing, write_user=user
            )
        else:
            merged, added_keys, skipped_keys = merge_bibtex_entries("", payload.bibtex_entries)
            paper_after, files_after, created = await run_in_threadpool(
                store.create_text_file,
                paper_id,
                user,
                path=target_path,
                content=merged,
                expected_tree_version=tree_version,
            )
            tree_version = paper_after.tree_version
            await hub.notify_tree_changed(paper_id, paper_after, files_after)
            target_path = created.path
        if payload.ai_action_id:
            await run_in_threadpool(
                store.mark_ai_action_applied,
                paper_id,
                user,
                payload.ai_action_id,
                payload.ai_applied_mode or "append_bibtex",
            )
        msg = (
            f"已写入 {len(added_keys)} 条新 BibTeX 至 {target_path}"
            + (f"（自动跳过 {len(skipped_keys)} 条重复键）" if skipped_keys else "")
            if added_keys
            else f"{target_path} 中已包含全部 {len(skipped_keys)} 条引文键，无需重复写入。"
        )
        return PaperHandoffApplyResponse(
            paper_id=paper_id,
            paper_title=paper_title,
            action=action,
            target_file=target_path,
            message=msg,
            added_keys=added_keys,
            skipped_keys=skipped_keys,
            tree_version=tree_version,
        )

    if review_only:
        target_path = payload.target_file.strip() or detail.paper.main_file
        target_entry = next((f for f in detail.files if f.path == target_path), None)
        if target_entry is None:
            raise ServiceError(404, "paper_file_not_found", f"目标文件「{target_path}」不存在。")
        fc = await run_in_threadpool(store.get_file_content, paper_id, target_entry.id, user)
        start, end, sline, eline, quote, prefix, suffix = _locate_quote_range(
            fc.text_content or "", payload.quote_text
        )
        kind = (
            "suggestion"
            if (action == "insert_latex_draft" or payload.comment_kind == "suggestion")
            else "comment"
        )
        suggested = payload.latex_snippet if kind == "suggestion" else None
        if kind == "suggestion" and not (suggested or "").strip():
            raise ServiceError(422, "empty_suggestion", "改写建议内容不能为空。")
        created_comment = await run_in_threadpool(
            store.create_comment,
            paper_id,
            user,
            file_path=target_entry.path,
            kind=kind,
            start_offset=start,
            end_offset=end,
            start_line=sline,
            end_line=eline,
            quote_text=quote,
            prefix_context=prefix,
            suffix_context=suffix,
            body=payload.comment_body.strip()
            or ("AI 协同改写建议" if kind == "suggestion" else "AI 科学核查批注"),
            suggested_text=suggested,
            expected_file=(fc.id, fc.sha256),
        )
        await hub.notify_comments_changed(paper_id)
        if payload.ai_action_id:
            await run_in_threadpool(
                store.mark_ai_action_applied,
                paper_id,
                user,
                payload.ai_action_id,
                payload.ai_applied_mode or f"review_{kind}",
            )
        return PaperHandoffApplyResponse(
            paper_id=paper_id,
            paper_title=paper_title,
            action=action,
            target_file=target_entry.path,
            message=f"已发送至「{target_entry.path}」L{sline}–L{eline} 审阅列表。",
            comment_id=created_comment.id,
            tree_version=tree_version,
        )

    if action == "insert_latex_draft":
        target_path = payload.target_file.strip() or detail.paper.main_file
        target_entry = next((f for f in detail.files if f.path == target_path), None)
        if target_entry is None:
            if payload.quote_text.strip():
                raise ServiceError(409, "paper_quote_conflict", "原选区文件已变动，请重新选择。")
            paper_after, files_after, created = await run_in_threadpool(
                store.create_text_file,
                paper_id,
                user,
                path=target_path,
                content=payload.latex_snippet.strip() + "\n",
                expected_tree_version=tree_version,
            )
            tree_version = paper_after.tree_version
            await hub.notify_tree_changed(paper_id, paper_after, files_after)
            target_path = created.path
        else:

            def insert_draft(text: str) -> str:
                if payload.quote_text.strip():
                    start, end, *_ = _locate_quote_range(text, payload.quote_text)
                    return text[:start] + payload.latex_snippet + text[end:]
                return insert_latex_into_text(text, payload.latex_snippet, mode=payload.insert_mode)

            await hub.apply_server_text_edit(
                paper_id, target_entry.id, user["id"], transform=insert_draft, write_user=user
            )
        if payload.ai_action_id:
            await run_in_threadpool(
                store.mark_ai_action_applied,
                paper_id,
                user,
                payload.ai_action_id,
                payload.ai_applied_mode or "direct_apply",
            )
        return PaperHandoffApplyResponse(
            paper_id=paper_id,
            paper_title=paper_title,
            action=action,
            target_file=target_path,
            message=f"已同步更新至「{target_path}」并广播给在线协作者。",
            tree_version=tree_version,
        )

    if action == "attach_plot_figure":
        if not payload.plot_run_id:
            raise ServiceError(422, "plot_run_required", "请选择要导入论文的科研绘图运行记录。")
        target_tex = payload.target_file.strip() or detail.paper.main_file
        tex_entry = next(
            (f for f in detail.files if f.path == target_tex and f.kind == "text"), None
        )
        if tex_entry is None:
            raise ServiceError(404, "paper_file_not_found", "插图的目标 LaTeX 文件不存在。")
        fig_path = payload.figure_target_path.strip() or default_plot_figure_path(
            payload.plot_run_id, payload.plot_file_name
        )
        fig_path = normalize_paper_path(fig_path)
        if not fig_path.lower().endswith("." + payload.plot_file_name.rsplit(".", 1)[1]):
            raise ServiceError(422, "invalid_figure_path", "图文件路径的扩展名必须与绘图格式一致。")
        fig_block = payload.latex_snippet.strip() or build_figure_environment(
            fig_path, caption=payload.figure_caption, label=payload.figure_label
        )
        graphics = [
            cmd
            for cmd in latex_commands(mask_latex_comments(fig_block))
            if cmd.name == "includegraphics"
        ]
        if len(graphics) != 1:
            raise ServiceError(
                422, "invalid_figure_snippet", "插图代码须包含一条 includegraphics 命令。"
            )
        command = graphics[0]
        begin = command.end - len(command.argument) - 1
        fig_block = fig_block[:begin] + fig_path + fig_block[command.end - 1 :]

        tenant = await run_in_threadpool(identity.tenants.for_user, user)
        raw_bytes = await run_in_threadpool(
            tenant.plotting.output,
            payload.plot_project_id,
            payload.plot_run_id,
            payload.plot_file_name,
        )
        paper_after, files_after, affected = await run_in_threadpool(
            store.upload_file,
            paper_id,
            user,
            path=fig_path,
            raw=raw_bytes,
            expected_tree_version=tree_version,
        )
        tree_version = paper_after.tree_version
        hub.evict_file(paper_id, affected.id)
        await hub.notify_tree_changed(paper_id, paper_after, files_after)

        def insert_figure(text: str) -> str:
            if fig_block in text:
                return text
            return insert_latex_into_text(text, fig_block, mode=payload.insert_mode)

        await hub.apply_server_text_edit(
            paper_id, tex_entry.id, user["id"], transform=insert_figure, write_user=user
        )

        return PaperHandoffApplyResponse(
            paper_id=paper_id,
            paper_title=paper_title,
            action=action,
            target_file=target_tex,
            message=f"已将科研图表导入为「{affected.path}」并插入插图代码到「{target_tex}」。",
            uploaded_figure_path=affected.path,
            tree_version=tree_version,
        )

    raise ServiceError(422, "unsupported_handoff_action", "不支持的论文联动操作。")
