"""V2.7 M5 Long-term research schedules, previews, confirmation, and deliveries API."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from astroagent.agent_schedule_schemas import (
    AgentDeliveryItem,
    AgentScheduleCreateRequest,
    AgentScheduleItem,
    AgentSchedulePreviewRequest,
    AgentSchedulePreviewResponse,
    AgentScheduleUpdateRequest,
)
from astroagent.api.conversations import Service
from astroagent.schemas import ErrorResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["schedules"],
    responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 503)},
)


def _identity_ctx(request: Request):
    identity = getattr(request.app.state, "identity", None)
    principal = getattr(request.state, "principal", None)
    return principal, (identity.store if identity is not None else None)


@router.get("/projects/{project_id}/schedules", response_model=list[AgentScheduleItem])
def list_project_schedules(project_id: UUID, service: Service) -> list[AgentScheduleItem]:
    return service.schedules.list_schedules(str(project_id))


@router.post(
    "/projects/{project_id}/schedules/preview", response_model=AgentSchedulePreviewResponse
)
def preview_project_schedule(
    project_id: UUID, body: AgentSchedulePreviewRequest, service: Service
) -> AgentSchedulePreviewResponse:
    return service.schedules.preview(body)


@router.post(
    "/projects/{project_id}/schedules",
    status_code=201,
    response_model=AgentScheduleItem,
)
def create_project_schedule(
    project_id: UUID,
    body: AgentScheduleCreateRequest,
    service: Service,
    request: Request,
) -> AgentScheduleItem:
    user, auth_store = _identity_ctx(request)
    return service.schedules.create(
        str(project_id), body, user=user, auth_store=auth_store, confirmed=True
    )


@router.patch("/projects/{project_id}/schedules/{schedule_id}", response_model=AgentScheduleItem)
def update_project_schedule(
    project_id: UUID,
    schedule_id: UUID,
    body: AgentScheduleUpdateRequest,
    service: Service,
    request: Request,
) -> AgentScheduleItem:
    user, auth_store = _identity_ctx(request)
    return service.schedules.update(
        str(project_id), str(schedule_id), body, user=user, auth_store=auth_store
    )


@router.post(
    "/projects/{project_id}/schedules/{schedule_id}/confirm", response_model=AgentScheduleItem
)
def confirm_project_schedule(
    project_id: UUID, schedule_id: UUID, service: Service, request: Request
) -> AgentScheduleItem:
    user, auth_store = _identity_ctx(request)
    return service.schedules.confirm(
        str(project_id), str(schedule_id), user=user, auth_store=auth_store
    )


@router.post(
    "/projects/{project_id}/schedules/{schedule_id}/pause", response_model=AgentScheduleItem
)
def pause_project_schedule(
    project_id: UUID, schedule_id: UUID, service: Service, request: Request
) -> AgentScheduleItem:
    user, auth_store = _identity_ctx(request)
    return service.schedules.set_enabled(
        str(project_id), str(schedule_id), False, user=user, auth_store=auth_store
    )


@router.post(
    "/projects/{project_id}/schedules/{schedule_id}/resume", response_model=AgentScheduleItem
)
def resume_project_schedule(
    project_id: UUID, schedule_id: UUID, service: Service, request: Request
) -> AgentScheduleItem:
    user, auth_store = _identity_ctx(request)
    return service.schedules.set_enabled(
        str(project_id), str(schedule_id), True, user=user, auth_store=auth_store
    )


@router.post(
    "/projects/{project_id}/schedules/{schedule_id}/run-now", response_model=AgentDeliveryItem
)
async def run_project_schedule_now(
    project_id: UUID, schedule_id: UUID, service: Service, request: Request
) -> AgentDeliveryItem:
    user, auth_store = _identity_ctx(request)
    return await run_in_threadpool(
        service.schedules.execute_delivery,
        str(project_id),
        str(schedule_id),
        user=user,
        auth_store=auth_store,
    )


@router.delete("/projects/{project_id}/schedules/{schedule_id}", status_code=204)
def delete_project_schedule(
    project_id: UUID, schedule_id: UUID, service: Service, request: Request
) -> None:
    _user, auth_store = _identity_ctx(request)
    service.schedules.delete(str(project_id), str(schedule_id), auth_store=auth_store)


@router.get(
    "/projects/{project_id}/schedules/{schedule_id}/deliveries",
    response_model=list[AgentDeliveryItem],
)
def list_schedule_deliveries(
    project_id: UUID, schedule_id: UUID, service: Service
) -> list[AgentDeliveryItem]:
    return service.schedules.list_deliveries(str(project_id), str(schedule_id))
