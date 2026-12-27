"""V2.7 Agent Runs, Resumable Event Stream (SSE), Controls, Artifacts, and Logs API."""

from __future__ import annotations

import asyncio
import json
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from astroagent.agent_schema import TERMINAL_RUN_STATES
from astroagent.agent_schemas import (
    AgentApprovalDecisionRequest,
    AgentApprovalDecisionResponse,
    AgentRunArtifact,
    AgentRunControlRequest,
    AgentRunControlResponse,
    AgentRunCreateRequest,
    AgentRunSnapshot,
    AgentRunSummary,
    ConversationTimelineResponse,
)
from astroagent.api.conversations import Service, _agent_factory
from astroagent.browser_actions import BrowserReceipt, accept_receipt
from astroagent.errors import ServiceError
from astroagent.public_run_errors import public_event, public_run, public_summary, public_timeline
from astroagent.schemas import ErrorResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["runs"],
    responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 413, 415, 422, 503)},
)


def _sse_frame(event: str, payload: dict, *, event_id: int | None = None) -> bytes:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return f"{prefix}event: {event}\ndata: {encoded}\n\n".encode()


@router.post(
    "/conversations/{conversation_id}/runs",
    status_code=201,
    response_model=AgentRunSnapshot,
)
async def create_conversation_run(
    conversation_id: UUID,
    body: AgentRunCreateRequest,
    response: Response,
    service: Service,
    http_request: Request,
) -> AgentRunSnapshot:
    loop = asyncio.get_running_loop()
    factory = _agent_factory(body.model, body.reasoning_effort)
    identity = getattr(http_request.app.state, "identity", None)
    principal = getattr(http_request.state, "principal", None)
    snapshot, status_code = await run_in_threadpool(
        service.runs.submit_run,
        str(conversation_id),
        body,
        factory,
        app=http_request.app,
        principal=principal,
        auth_store=identity.store if identity is not None else None,
        event_loop=loop,
    )
    response.status_code = status_code
    return public_run(snapshot)


@router.get(
    "/conversations/{conversation_id}/timeline",
    response_model=ConversationTimelineResponse,
)
def get_conversation_timeline(
    conversation_id: UUID,
    service: Service,
) -> ConversationTimelineResponse:
    return public_timeline(service.runs.conversation_timeline(str(conversation_id)))


@router.get("/runs", response_model=list[AgentRunSummary])
def list_runs(
    service: Service,
    conversation_id: UUID | None = None,
    project_id: UUID | None = None,
    state: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[AgentRunSummary]:
    return [
        public_summary(run)
        for run in service.runs.list_runs(
            conversation_id=str(conversation_id) if conversation_id else None,
            project_id=str(project_id) if project_id else None,
            state=state,
            limit=limit,
        )
    ]


@router.get("/runs/{run_id}", response_model=AgentRunSnapshot)
def get_run(run_id: UUID, service: Service) -> AgentRunSnapshot:
    return public_run(service.runs.get_run(str(run_id)))


@router.get(
    "/runs/{run_id}/events",
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def stream_run_events(
    run_id: UUID,
    service: Service,
    request: Request,
    after: int = Query(default=0, ge=0),
):
    run_key = str(run_id)
    store = service.runs.store
    namespace = service.repository.namespace
    loop = asyncio.get_running_loop()

    # Verify ownership & existence before starting StreamingResponse.
    initial_events, initial_state, initial_last_seq = await run_in_threadpool(
        store.list_events_after, run_key, after
    )

    async def event_stream():
        cursor = int(after)
        q = store.broker.subscribe(namespace, run_key, loop)
        try:
            for ev in initial_events:
                if ev.seq <= cursor:
                    continue
                cursor = ev.seq
                yield _sse_frame(ev.type, public_event(ev).model_dump(mode="json"), event_id=ev.seq)

            # Re-check DB after subscribing to eliminate any missed events in the race window.
            catchup, state, last_seq = await run_in_threadpool(
                store.list_events_after, run_key, cursor
            )
            for ev in catchup:
                if ev.seq <= cursor:
                    continue
                cursor = ev.seq
                yield _sse_frame(ev.type, public_event(ev).model_dump(mode="json"), event_id=ev.seq)

            if state in TERMINAL_RUN_STATES:
                yield _sse_frame(
                    "sync",
                    {
                        "run_id": run_key,
                        "last_seq": max(cursor, last_seq),
                        "state": state,
                        "terminal": True,
                    },
                )
                return

            yield _sse_frame(
                "sync",
                {
                    "run_id": run_key,
                    "last_seq": max(cursor, last_seq),
                    "state": state,
                    "terminal": False,
                },
            )

            while True:
                if await request.is_disconnected():
                    return
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15.0)
                except TimeoutError:
                    # Periodic heartbeat also checks whether the run terminated quietly.
                    tail, cur_state, cur_last = await run_in_threadpool(
                        store.list_events_after, run_key, cursor
                    )
                    for ev in tail:
                        if ev.seq <= cursor:
                            continue
                        cursor = ev.seq
                        yield _sse_frame(
                            ev.type, public_event(ev).model_dump(mode="json"), event_id=ev.seq
                        )
                    if cur_state in TERMINAL_RUN_STATES:
                        yield _sse_frame(
                            "sync",
                            {
                                "run_id": run_key,
                                "last_seq": max(cursor, cur_last),
                                "state": cur_state,
                                "terminal": True,
                            },
                        )
                        return
                    yield b": ping\n\n"
                    continue

                if item is None:
                    # Queue overflow sentinel: replay missed events from DB.
                    tail, cur_state, cur_last = await run_in_threadpool(
                        store.list_events_after, run_key, cursor
                    )
                    for ev in tail:
                        if ev.seq <= cursor:
                            continue
                        cursor = ev.seq
                        yield _sse_frame(
                            ev.type, public_event(ev).model_dump(mode="json"), event_id=ev.seq
                        )
                    if cur_state in TERMINAL_RUN_STATES:
                        yield _sse_frame(
                            "sync",
                            {
                                "run_id": run_key,
                                "last_seq": max(cursor, cur_last),
                                "state": cur_state,
                                "terminal": True,
                            },
                        )
                        return
                    continue

                if item.seq <= cursor:
                    continue
                if item.seq > cursor + 1:
                    gap, _, _ = await run_in_threadpool(store.list_events_after, run_key, cursor)
                    for ev in gap:
                        if ev.seq <= cursor:
                            continue
                        cursor = ev.seq
                        yield _sse_frame(
                            ev.type, public_event(ev).model_dump(mode="json"), event_id=ev.seq
                        )
                        if ev.type == "run.finished":
                            return
                    continue

                cursor = item.seq
                yield _sse_frame(
                    item.type, public_event(item).model_dump(mode="json"), event_id=item.seq
                )
                if item.type == "run.finished":
                    return
        finally:
            store.broker.unsubscribe(namespace, run_key, q)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/runs/{run_id}/controls", response_model=AgentRunControlResponse)
async def control_run(
    run_id: UUID,
    body: AgentRunControlRequest,
    service: Service,
    http_request: Request,
) -> AgentRunControlResponse:
    loop = asyncio.get_running_loop()
    identity = getattr(http_request.app.state, "identity", None)
    principal = getattr(http_request.state, "principal", None)
    return await run_in_threadpool(
        service.runs.control_run,
        str(run_id),
        body,
        app=http_request.app,
        principal=principal,
        auth_store=identity.store if identity is not None else None,
        event_loop=loop,
    )


@router.post(
    "/runs/{run_id}/approvals/{approval_id}",
    response_model=AgentApprovalDecisionResponse,
)
def decide_run_approval(
    run_id: UUID,
    approval_id: UUID,
    body: AgentApprovalDecisionRequest,
    service: Service,
    http_request: Request,
) -> AgentApprovalDecisionResponse:
    principal = getattr(http_request.state, "principal", None) or {}
    actor = str(principal.get("id") or "user")
    return service.runs.decide_approval(
        str(run_id),
        str(approval_id),
        decision=body.decision,
        decision_by=actor,
        reason=body.reason,
    )


@router.get("/runs/{run_id}/artifacts", response_model=list[AgentRunArtifact])
def list_run_artifacts(run_id: UUID, service: Service) -> list[AgentRunArtifact]:
    return service.runs.store.list_artifacts(str(run_id))


@router.get("/runs/{run_id}/artifacts/{artifact_id}/content")
def get_run_artifact_content(
    run_id: UUID,
    artifact_id: UUID,
    service: Service,
    download: bool = Query(default=False),
    preview_text: bool = False,
) -> Response:
    artifact = next(
        (
            item
            for item in service.runs.store.list_artifacts(str(run_id))
            if item.id == str(artifact_id)
        ),
        None,
    )
    if artifact is None:
        raise ServiceError(404, "artifact_not_found", "找不到该运行产物。")
    source = artifact.source_ref or {}
    if source.get("type") == "catalog_plot":
        catalog_agent = service.catalog_agent
        if catalog_agent is None:
            raise ServiceError(403, "catalog_plot_denied", "无法核验原星表的访问权限。")
        if download and source.get("allow_download") != "true":
            raise ServiceError(403, "catalog_download_denied", "该星表未允许下载图表。")
        with catalog_agent.store.access(catalog_agent.user, "agent_catalog_plot_view") as db:
            detail = catalog_agent.store.detail(
                db, catalog_agent.user, UUID(source["catalog_id"]), int(source["version"])
            )
            if not detail.entry.policy.allow_model_summary:
                raise ServiceError(403, "catalog_plot_denied", "该星表未允许模型使用统计摘要。")
            if download and not detail.entry.policy.allow_download:
                raise ServiceError(403, "catalog_download_denied", "该星表未允许下载图表。")
    raw, mime_type, filename = service.runs.store.get_artifact_content(
        str(run_id), str(artifact_id)
    )
    if preview_text and not download:
        from astroagent.library import read_document_text

        if not filename.lower().endswith((".docx", ".pptx", ".xlsx", ".tsv", ".csv")):
            raise ServiceError(422, "unsupported_preview", "该文件不支持文字预览。")
        parsed = read_document_text(raw, filename)
        return Response(
            content="".join(part["text"] for part in parsed["chapters"]),
            media_type="text/plain",
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )
    disp_kind = "attachment" if download else "inline"
    ascii_name = filename.encode("ascii", "ignore").decode("ascii").replace('"', "_") or "artifact"
    headers = {
        "Content-Disposition": (
            f"{disp_kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
        ),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    if not download and mime_type.lower().startswith("text/html"):
        headers["Content-Security-Policy"] = "sandbox allow-scripts"
    elif not download and mime_type.lower().startswith("image/svg+xml"):
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
    return Response(content=raw, media_type=mime_type, headers=headers)


@router.post("/runs/{run_id}/browser-receipts")
def browser_receipt(run_id: UUID, body: BrowserReceipt, service: Service) -> dict[str, bool]:
    return accept_receipt(service, str(run_id), body)
