"""V0.6 项目接口，写操作复用会话门锁与本机访问边界。"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from astroagent.api.catalogs import Context
from astroagent.api.conversations import Service
from astroagent.conversation_schemas import ArtifactInfo, ArtifactRequest
from astroagent.errors import ServiceError
from astroagent.image_service import project_images, require_image_library
from astroagent.project_archives import export_archive, export_manifest_preview
from astroagent.project_schemas import (
    CompareRequest,
    Comparison,
    Membership,
    MovePreviewRequest,
    MovePreviewResponse,
    Project,
    ProjectArchiveRequest,
    ProjectCreate,
    ProjectDelete,
    ProjectDeletePreview,
    ProjectDetail,
    ProjectExperimentsResponse,
    ProjectExportManifest,
    ProjectSummary,
    ProjectUpdate,
    Rerun,
    RerunRequest,
    Revision,
    Snapshot,
    SnapshotCreate,
    SnapshotRename,
    SnapshotSummary,
)
from astroagent.project_service import compare_snapshots, get_executor
from astroagent.schemas import ChatResponse, ErrorResponse

router = APIRouter(
    prefix="/api/v1/projects",
    tags=["projects"],
    responses={code: {"model": ErrorResponse} for code in (404, 409, 413, 415, 422, 503)},
)


def get_projects(service: Service):
    return service.projects


Projects = Annotated[object, Depends(get_projects)]


@router.get("", response_model=list[Project])
def list_projects(service: Projects, include_archived: bool = False):
    return service.repository.list(include_archived=include_archived)


@router.get("/archived", response_model=list[Project])
def list_archived_projects(service: Projects):
    return service.repository.list_archived()


@router.post("", response_model=Project, status_code=201)
def create(request: ProjectCreate, service: Projects):
    with service.conversations.gate:
        return service.repository.create(request)


@router.get("/memberships", response_model=dict[str, str])
def memberships(service: Projects):
    with service.repository.repo.connection() as db:
        return {
            row[0]: row[1]
            for row in db.execute("SELECT conversation_id,project_id FROM project_conversations")
        }


@router.get("/{project_id}", response_model=ProjectDetail)
def detail(project_id: UUID, service: Projects):
    return service.repository.detail(str(project_id))


@router.get("/{project_id}/summary", response_model=ProjectSummary)
def summary_view(project_id: UUID, service: Projects):
    return service.repository.summary_view(str(project_id))


class ProjectImagesChange(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=100)
    remove: bool = False
    note: str | None = Field(default=None, max_length=500)


def _image_rows(ctx, ids, *, for_model=False):
    store, user = ctx
    with store.access(user, "image_search") as db:
        require_image_library(db)
        return project_images(db, ids, admin=bool(user.get("admin")), for_model=for_model)


@router.get("/{project_id}/images")
def list_project_images(project_id: UUID, service: Projects, ctx: Context):
    return visible_project_images(project_id, service, ctx)


def visible_project_images(project_id, service, ctx, *, for_model=False):
    refs = service.repository.image_refs(str(project_id))
    rows = _image_rows(ctx, list(refs), for_model=for_model) if refs else []
    for row in rows:
        ref = refs[row["id"]]
        row["note"] = ref.get("note", "")
        row["changed"] = ref["sha256"] != row.pop("sha256")
    visible = {row["id"] for row in rows}
    return {"items": rows, "unavailable": [key for key in refs if key not in visible]}


@router.post("/{project_id}/images")
def change_project_images(
    project_id: UUID, payload: ProjectImagesChange, service: Projects, ctx: Context
):
    return update_project_images(project_id, payload, service, ctx)


def update_project_images(project_id, payload, service, ctx, *, for_model=False):
    ids = list(dict.fromkeys(str(key) for key in payload.ids))
    if not payload.remove or for_model:
        rows = _image_rows(ctx, ids, for_model=for_model)
        if len(rows) != len(ids):
            raise ServiceError(404, "image_not_found", "所选图像已不可用。")
    if payload.remove:
        changes = dict.fromkeys(ids)
    else:
        changes = {
            row["id"]: ({"note": payload.note} if payload.note is not None else {})
            | {"sha256": row["sha256"]}
            for row in rows
        }
    with service.conversations.gate:
        refs = service.repository.image_refs(str(project_id), changes)
    return {"total": len(refs)}


@router.patch("/{project_id}", response_model=Project)
def update(project_id: UUID, request: ProjectUpdate, service: Projects):
    with service.conversations.gate:
        return service.repository.update(str(project_id), request)


@router.post("/{project_id}/archive-project", response_model=Project)
def archive_project(project_id: UUID, request: Revision, service: Projects):
    with service.conversations.gate:
        return service.repository.set_archived(
            str(project_id), request.expected_revision, archived=True
        )


@router.post("/{project_id}/unarchive-project", response_model=Project)
def unarchive_project(project_id: UUID, request: Revision, service: Projects):
    with service.conversations.gate:
        return service.repository.set_archived(
            str(project_id), request.expected_revision, archived=False
        )


@router.get("/{project_id}/delete-preview", response_model=ProjectDeletePreview)
def delete_preview(project_id: UUID, service: Projects):
    return service.repository.delete_preview(str(project_id))


@router.get("/{project_id}/export-manifest", response_model=ProjectExportManifest)
def export_manifest(
    project_id: UUID,
    service: Projects,
    format_version: int = 6,
    knowledge_mode: str = "metadata",
):
    if not 1 <= format_version <= 6:
        raise ServiceError(422, "invalid_project_request", "导出格式版本需在 1 至 6 之间。")
    if knowledge_mode not in ("metadata", "full"):
        raise ServiceError(422, "invalid_project_request", "文献导出模式仅支持 metadata 或 full。")
    return export_manifest_preview(
        service.repository, str(project_id), format_version, knowledge_mode
    )


@router.delete("/{project_id}", status_code=204)
def delete(project_id: UUID, request: ProjectDelete, service: Projects):
    with service.conversations.gate:
        service.repository.delete(
            str(project_id),
            request.expected_revision,
            expected_preview_digest=request.expected_preview_digest,
        )
        service.conversations.artifacts.remove_project(str(project_id))
    return Response(status_code=204)


@router.post(
    "/{project_id}/conversations/{conversation_id}/move-preview",
    response_model=MovePreviewResponse,
)
def move_preview(
    project_id: UUID,
    conversation_id: UUID,
    request: MovePreviewRequest,
    service: Projects,
):
    return service.repository.move_preview(
        str(project_id), str(conversation_id), remove=request.remove
    )


@router.put("/{project_id}/conversations/{conversation_id}", response_model=ProjectDetail)
def assign(project_id: UUID, conversation_id: UUID, request: Membership, service: Projects):
    with service.conversations.gate:
        return service.repository.membership(str(project_id), str(conversation_id), request)


@router.delete("/{project_id}/conversations/{conversation_id}", status_code=204)
def unassign(project_id: UUID, conversation_id: UUID, request: Membership, service: Projects):
    with service.conversations.gate:
        service.repository.membership(str(project_id), str(conversation_id), request, remove=True)
    return Response(status_code=204)


@router.get("/{project_id}/experiments", response_model=ProjectExperimentsResponse)
def list_experiments(project_id: UUID, service: Projects):
    return {"items": service.repository.experiments(str(project_id))}


@router.get("/{project_id}/snapshots", response_model=list[SnapshotSummary])
def list_snapshots(
    project_id: UUID,
    service: Projects,
    limit: int | None = None,
    offset: int = 0,
):
    return service.repository.list_snapshots(str(project_id), limit=limit, offset=offset)


@router.get("/{project_id}/reruns", response_model=list[Rerun])
def list_reruns(
    project_id: UUID,
    service: Projects,
    limit: int | None = None,
    offset: int = 0,
):
    return service.repository.list_reruns(str(project_id), limit=limit, offset=offset)


@router.post("/{project_id}/snapshots", response_model=Snapshot, status_code=201)
def save_snapshot(project_id: UUID, request: SnapshotCreate, service: Projects):
    with service.conversations.gate:
        return service.repository.save_snapshot(str(project_id), request)


@router.get("/{project_id}/snapshots/{snapshot_id}", response_model=Snapshot)
def read_snapshot(project_id: UUID, snapshot_id: UUID, service: Projects):
    return service.repository.snapshot(str(project_id), str(snapshot_id))


@router.patch("/{project_id}/snapshots/{snapshot_id}", response_model=Snapshot)
def rename_snapshot(
    project_id: UUID, snapshot_id: UUID, request: SnapshotRename, service: Projects
):
    with service.conversations.gate:
        return service.repository.change_snapshot(
            str(project_id), str(snapshot_id), request.expected_revision, request.name
        )


@router.delete("/{project_id}/snapshots/{snapshot_id}", status_code=204)
def delete_snapshot(project_id: UUID, snapshot_id: UUID, request: Revision, service: Projects):
    with service.conversations.gate:
        service.repository.change_snapshot(
            str(project_id), str(snapshot_id), request.expected_revision
        )
        service.conversations.artifacts.remove_project(str(project_id), str(snapshot_id))
    return Response(status_code=204)


@router.post(
    "/{project_id}/snapshots/{snapshot_id}/artifacts", status_code=201, response_model=ArtifactInfo
)
def snapshot_artifact(
    project_id: UUID, snapshot_id: UUID, request: ArtifactRequest, service: Projects
):
    def loader():
        return ChatResponse.model_validate(
            service.repository.snapshot(str(project_id), str(snapshot_id))["response"]
        )

    return service.conversations.artifacts.generate(
        str(project_id),
        str(snapshot_id),
        request,
        snapshot_loader=loader,
        owner=(str(project_id), str(snapshot_id)),
    )


@router.post("/{project_id}/comparisons", response_model=Comparison)
def compare(project_id: UUID, request: CompareRequest, service: Projects):
    with service.repository.repo.connection() as db:
        db.execute("BEGIN")
        service.repository._project(db, str(project_id))
        left = service.repository._get(db, "snapshots", request.left_id, str(project_id))
        right = service.repository._get(db, "snapshots", request.right_id, str(project_id))
    return compare_snapshots(left, right, request.match_identifiers)


@router.post(
    "/{project_id}/snapshots/{snapshot_id}/reruns",
    response_model=Rerun,
    responses={202: {"model": Rerun}},
)
def rerun(
    project_id: UUID,
    snapshot_id: UUID,
    request: RerunRequest,
    response: Response,
    service: Projects,
):
    result, response.status_code = service.rerun(
        str(project_id), str(snapshot_id), request, get_executor
    )
    return result


@router.get("/{project_id}/reruns/{rerun_id}", response_model=Rerun)
def read_rerun(project_id: UUID, rerun_id: UUID, service: Projects):
    return service.repository.rerun(str(project_id), str(rerun_id))


@router.post(
    "/{project_id}/archive",
    response_class=Response,
    responses={
        200: {"content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def archive(project_id: UUID, request: ProjectArchiveRequest, service: Projects):
    if not service.archive_export_slot.acquire(blocking=False):
        raise ServiceError(503, "project_archive_busy", "已有项目正在归档，请稍后重试。")
    try:
        payload = export_archive(
            service.repository,
            str(project_id),
            request.expected_revision,
            request.format_version,
            request.knowledge_mode,
            request.confirmed_include_originals,
        )
        return Response(
            payload,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="astroagent-project.zip"'},
        )
    finally:
        service.archive_export_slot.release()
