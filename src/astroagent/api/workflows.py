"""Authenticated downloads for existing workflow artifacts."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from astroagent.api.conversations import Service
from astroagent.schemas import ErrorResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["workflows"],
    responses={code: {"model": ErrorResponse} for code in (404, 409, 413, 422, 503)},
)


def get_workflows(service: Service):
    return service.workflows


Workflows = Annotated[object, Depends(get_workflows)]


@router.get(
    "/projects/{project_id}/workflows/{run_id}/outputs/{output_id}",
    response_class=Response,
    responses={
        200: {
            "content": {
                media: {"schema": {"type": "string", "format": "binary"}}
                for media in ("application/zip", "application/json", "image/png", "text/csv")
            }
        }
    },
)
def output(project_id: UUID, run_id: UUID, output_id: UUID, service: Workflows):
    info, content = service.repository.output(str(project_id), str(run_id), str(output_id))
    disposition = "inline" if info.media_type == "image/png" else "attachment"
    return Response(
        content,
        media_type=info.media_type,
        headers={
            "Content-Disposition": f'{disposition}; filename="{info.filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
