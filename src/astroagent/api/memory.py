"""Memory preferences, summary, manual creation and forgetting."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from astroagent.api.conversations import get_service
from astroagent.errors import ServiceError
from astroagent.memory_schemas import (
    ManualMemoryCreateRequest,
    MemoryCreateRequest,
    MemoryItem,
    MemoryPreferences,
    MemoryPreferencesUpdate,
    MemorySummaryOverview,
)
from astroagent.schemas import ErrorResponse

router = APIRouter(
    prefix="/api/v1/memories",
    tags=["memory"],
    responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 503)},
)


Service = Annotated[object, Depends(get_service)]


def get_memory_service(service: Service):
    memory = getattr(service, "memory", None)
    if memory is None:
        raise ServiceError(503, "memory_service_unavailable", "记忆服务暂不可用。")
    return memory


Memory = Annotated[object, Depends(get_memory_service)]


@router.get("/summary", response_model=MemorySummaryOverview)
def read_memory_summary(memory: Memory):
    return memory.summary_overview()


@router.get("/preferences", response_model=MemoryPreferences)
def read_memory_preferences(memory: Memory):
    return memory.get_preferences()


@router.put("/preferences", response_model=MemoryPreferences)
def update_memory_preferences(body: MemoryPreferencesUpdate, memory: Memory):
    return memory.update_preferences(body)


@router.post("", status_code=201, response_model=MemoryItem)
def create_memory(body: ManualMemoryCreateRequest, memory: Memory):
    return memory.create_memory(MemoryCreateRequest(summary=body.summary))


@router.delete("/{memory_id}", status_code=204)
def delete_memory(memory_id: str, memory: Memory, expected_revision: int | None = None):
    memory.delete_memory(memory_id, expected_revision=expected_revision)
    return Response(status_code=204)
