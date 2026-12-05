"""Private, synchronous download for the signed-in account only."""

from threading import BoundedSemaphore

from fastapi import APIRouter, Request, Response

from astroagent.account_export import build_account_export, busy
from astroagent.api.auth import actor
from astroagent.api.conversations import get_service
from astroagent.auth_store import is_approved_user
from astroagent.errors import ServiceError
from astroagent.schemas import ErrorResponse

router = APIRouter(prefix="/api/v1/account", tags=["account"])
_export_slots = BoundedSemaphore(2)


@router.get(
    "/export",
    response_class=Response,
    responses={
        200: {
            "description": "ZIP with account metadata and user-visible conversation text",
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
        },
        **{status: {"model": ErrorResponse} for status in (401, 403, 413, 503)},
    },
)
def export_account_data(request: Request):
    user = actor(request)
    if not is_approved_user(user) or request.headers.get("sec-fetch-site") == "cross-site":
        raise ServiceError(403, "access_denied", "无权访问此功能。")
    if not _export_slots.acquire(blocking=False):
        raise busy()
    try:
        filename, data = build_account_export(get_service(request).repository, user)
    finally:
        _export_slots.release()
    return Response(
        data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
