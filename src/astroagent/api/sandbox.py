"""V2.7 M3 Isolated Multi-Language Scientific Sandbox & Terminal API."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from astroagent.api.conversations import Service
from astroagent.sandbox_schemas import (
    SandboxCapabilitiesResponse,
    SandboxExecuteRequest,
    SandboxExecuteResponse,
)
from astroagent.schemas import ErrorResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["sandbox"],
    responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 413, 422, 503, 504)},
)


def _actor_id(request: Request) -> str | None:
    principal = getattr(request.state, "principal", None)
    return str(principal["id"]) if isinstance(principal, dict) and principal.get("id") else None


@router.get("/sandbox/capabilities", response_model=SandboxCapabilitiesResponse)
async def sandbox_capabilities(service: Service) -> SandboxCapabilitiesResponse:
    return await run_in_threadpool(service.sandbox.capabilities)


@router.post("/projects/{project_id}/sandbox/execute", response_model=SandboxExecuteResponse)
async def project_sandbox_execute(
    project_id: UUID,
    body: SandboxExecuteRequest,
    service: Service,
    request: Request,
) -> SandboxExecuteResponse:
    return await run_in_threadpool(
        service.sandbox.execute,
        "project",
        str(project_id),
        body,
        author_id=_actor_id(request),
    )


@router.get("/projects/{project_id}/sandbox/runs", response_model=list[SandboxExecuteResponse])
def project_sandbox_runs(project_id: UUID, service: Service) -> list[SandboxExecuteResponse]:
    return service.sandbox.list_runs("project", str(project_id))


@router.post(
    "/conversations/{conversation_id}/sandbox/execute",
    response_model=SandboxExecuteResponse,
)
async def conversation_sandbox_execute(
    conversation_id: UUID,
    body: SandboxExecuteRequest,
    service: Service,
    request: Request,
) -> SandboxExecuteResponse:
    return await run_in_threadpool(
        service.sandbox.execute,
        "conversation",
        str(conversation_id),
        body,
        author_id=_actor_id(request),
    )


@router.get(
    "/conversations/{conversation_id}/sandbox/runs",
    response_model=list[SandboxExecuteResponse],
)
def conversation_sandbox_runs(
    conversation_id: UUID, service: Service
) -> list[SandboxExecuteResponse]:
    return service.sandbox.list_runs("conversation", str(conversation_id))
