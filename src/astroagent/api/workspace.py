"""V2.7 M3 Managed Workspace File Tree, Versioning, Diff, and Restore API."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query, Request

from astroagent.api.conversations import Service
from astroagent.schemas import ErrorResponse
from astroagent.workspace_schemas import (
    WorkspaceCopyToProjectRequest,
    WorkspaceCopyToProjectResponse,
    WorkspaceFileDetailResponse,
    WorkspaceFileDiffResponse,
    WorkspaceFileItem,
    WorkspaceFilePatchRequest,
    WorkspaceFileRestoreRequest,
    WorkspaceFileWriteRequest,
    WorkspaceSearchResponse,
    WorkspaceTreeResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["workspace"],
    responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 413, 422, 503)},
)


def _actor_id(request: Request) -> str | None:
    principal = getattr(request.state, "principal", None)
    return str(principal["id"]) if isinstance(principal, dict) and principal.get("id") else None


# --- Project-scoped workspace ---


@router.get("/projects/{project_id}/workspace/tree", response_model=WorkspaceTreeResponse)
def project_workspace_tree(project_id: UUID, service: Service) -> WorkspaceTreeResponse:
    return service.workspace.list_tree("project", str(project_id))


@router.get("/projects/{project_id}/workspace/search", response_model=WorkspaceSearchResponse)
def project_workspace_search(
    project_id: UUID, service: Service, q: str = Query(default="", max_length=200)
) -> WorkspaceSearchResponse:
    return service.workspace.search("project", str(project_id), q)


@router.get(
    "/projects/{project_id}/workspace/files/{file_id}",
    response_model=WorkspaceFileDetailResponse,
)
def project_workspace_get_file(
    project_id: UUID,
    file_id: UUID,
    service: Service,
    version: int | None = Query(default=None, ge=1),
    start_line: int | None = Query(default=None, ge=1),
    end_line: int | None = Query(default=None, ge=1),
) -> WorkspaceFileDetailResponse:
    return service.workspace.get_file(
        "project",
        str(project_id),
        str(file_id),
        version=version,
        start_line=start_line,
        end_line=end_line,
    )


@router.post("/projects/{project_id}/workspace/files", response_model=WorkspaceFileItem)
def project_workspace_write_file(
    project_id: UUID,
    body: WorkspaceFileWriteRequest,
    service: Service,
    request: Request,
) -> WorkspaceFileItem:
    item, _ = service.workspace.write_file(
        "project",
        str(project_id),
        path=body.path,
        content=body.content,
        expected_version=body.expected_version,
        mime_type=body.mime_type,
        summary=body.summary,
        author_kind="user",
        author_id=_actor_id(request),
        run_id=body.run_id,
        step_id=body.step_id,
    )
    return item


@router.post(
    "/projects/{project_id}/workspace/files/{file_id}/patch",
    response_model=WorkspaceFileItem,
)
def project_workspace_patch_file(
    project_id: UUID,
    file_id: UUID,
    body: WorkspaceFilePatchRequest,
    service: Service,
    request: Request,
) -> WorkspaceFileItem:
    item, _ = service.workspace.patch_file(
        "project",
        str(project_id),
        str(file_id),
        expected_version=body.expected_version,
        old_text=body.old_text,
        new_text=body.new_text,
        summary=body.summary,
        author_kind="user",
        author_id=_actor_id(request),
        run_id=body.run_id,
        step_id=body.step_id,
    )
    return item


@router.get(
    "/projects/{project_id}/workspace/files/{file_id}/diff",
    response_model=WorkspaceFileDiffResponse,
)
def project_workspace_diff_file(
    project_id: UUID,
    file_id: UUID,
    service: Service,
    from_version: int = Query(default=0, ge=0),
    to_version: int = Query(..., ge=1),
) -> WorkspaceFileDiffResponse:
    return service.workspace.diff_versions(
        "project",
        str(project_id),
        str(file_id),
        from_version=from_version,
        to_version=to_version,
    )


@router.post(
    "/projects/{project_id}/workspace/files/{file_id}/restore",
    response_model=WorkspaceFileItem,
)
def project_workspace_restore_file(
    project_id: UUID,
    file_id: UUID,
    body: WorkspaceFileRestoreRequest,
    service: Service,
    request: Request,
) -> WorkspaceFileItem:
    item, _ = service.workspace.restore_version(
        "project",
        str(project_id),
        str(file_id),
        target_version=body.target_version,
        expected_version=body.expected_version,
        summary=body.summary,
        author_kind="user",
        author_id=_actor_id(request),
    )
    return item


# --- Conversation-scoped temporary workspace ---


@router.get(
    ("/conversations/{conversation_id}/workspace/tree"), response_model=WorkspaceTreeResponse
)
def conversation_workspace_tree(conversation_id: UUID, service: Service) -> WorkspaceTreeResponse:
    return service.workspace.list_tree("conversation", str(conversation_id))


@router.get(
    "/conversations/{conversation_id}/workspace/search", response_model=WorkspaceSearchResponse
)
def conversation_workspace_search(
    conversation_id: UUID, service: Service, q: str = Query(default="", max_length=200)
) -> WorkspaceSearchResponse:
    return service.workspace.search("conversation", str(conversation_id), q)


@router.get(
    "/conversations/{conversation_id}/workspace/files/{file_id}",
    response_model=WorkspaceFileDetailResponse,
)
def conversation_workspace_get_file(
    conversation_id: UUID,
    file_id: UUID,
    service: Service,
    version: int | None = Query(default=None, ge=1),
    start_line: int | None = Query(default=None, ge=1),
    end_line: int | None = Query(default=None, ge=1),
) -> WorkspaceFileDetailResponse:
    return service.workspace.get_file(
        "conversation",
        str(conversation_id),
        str(file_id),
        version=version,
        start_line=start_line,
        end_line=end_line,
    )


@router.post("/conversations/{conversation_id}/workspace/files", response_model=WorkspaceFileItem)
def conversation_workspace_write_file(
    conversation_id: UUID,
    body: WorkspaceFileWriteRequest,
    service: Service,
    request: Request,
) -> WorkspaceFileItem:
    item, _ = service.workspace.write_file(
        "conversation",
        str(conversation_id),
        path=body.path,
        content=body.content,
        expected_version=body.expected_version,
        mime_type=body.mime_type,
        summary=body.summary,
        author_kind="user",
        author_id=_actor_id(request),
        run_id=body.run_id,
        step_id=body.step_id,
    )
    return item


@router.post(
    "/conversations/{conversation_id}/workspace/files/{file_id}/patch",
    response_model=WorkspaceFileItem,
)
def conversation_workspace_patch_file(
    conversation_id: UUID,
    file_id: UUID,
    body: WorkspaceFilePatchRequest,
    service: Service,
    request: Request,
) -> WorkspaceFileItem:
    item, _ = service.workspace.patch_file(
        "conversation",
        str(conversation_id),
        str(file_id),
        expected_version=body.expected_version,
        old_text=body.old_text,
        new_text=body.new_text,
        summary=body.summary,
        author_kind="user",
        author_id=_actor_id(request),
        run_id=body.run_id,
        step_id=body.step_id,
    )
    return item


@router.get(
    "/conversations/{conversation_id}/workspace/files/{file_id}/diff",
    response_model=WorkspaceFileDiffResponse,
)
def conversation_workspace_diff_file(
    conversation_id: UUID,
    file_id: UUID,
    service: Service,
    from_version: int = Query(default=0, ge=0),
    to_version: int = Query(..., ge=1),
) -> WorkspaceFileDiffResponse:
    return service.workspace.diff_versions(
        "conversation",
        str(conversation_id),
        str(file_id),
        from_version=from_version,
        to_version=to_version,
    )


@router.post(
    "/conversations/{conversation_id}/workspace/files/{file_id}/restore",
    response_model=WorkspaceFileItem,
)
def conversation_workspace_restore_file(
    conversation_id: UUID,
    file_id: UUID,
    body: WorkspaceFileRestoreRequest,
    service: Service,
    request: Request,
) -> WorkspaceFileItem:
    item, _ = service.workspace.restore_version(
        "conversation",
        str(conversation_id),
        str(file_id),
        target_version=body.target_version,
        expected_version=body.expected_version,
        summary=body.summary,
        author_kind="user",
        author_id=_actor_id(request),
    )
    return item


@router.post(
    "/conversations/{conversation_id}/workspace/copy-to-project",
    response_model=WorkspaceCopyToProjectResponse,
)
def conversation_workspace_copy_to_project(
    conversation_id: UUID,
    body: WorkspaceCopyToProjectRequest,
    service: Service,
    request: Request,
) -> WorkspaceCopyToProjectResponse:
    return service.workspace.copy_conversation_to_project(
        str(conversation_id),
        str(body.target_project_id),
        file_ids=body.file_ids or None,
        author_id=_actor_id(request),
    )
