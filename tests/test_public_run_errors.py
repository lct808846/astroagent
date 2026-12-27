from datetime import UTC, datetime

from astroagent.agent_schemas import (
    AgentEvent,
    AgentRunSnapshot,
    AgentStep,
    AgentStepAttempt,
    ConversationTimelineResponse,
)
from astroagent.conversation_schemas import Turn
from astroagent.public_run_errors import public_event, public_run, public_timeline, public_turn
from astroagent.schemas import ChatResponse, QueryResult
from astroagent.source_schemas import ErrorInfo, Source

NOW = datetime.now(UTC).isoformat()
SECRET = "INTERNAL_ONLY synthetic recovery instruction; never display"


def test_historical_run_snapshots_and_events_omit_diagnostic_prose():
    event = AgentEvent(
        run_id="run",
        seq=1,
        type="step.failed",
        step_id="step",
        summary=SECRET,
        payload={
            "action": "query_vizier",
            "error_code": "simbad_timeout",
            "error_message": SECRET,
            "result_summary": SECRET,
        },
        created_at=NOW,
    )
    attempt = AgentStepAttempt(
        id="att",
        step_id="step",
        attempt=1,
        status="failed",
        tool_name="query_vizier",
        error_code="simbad_timeout",
        error_message=SECRET,
        result_summary=SECRET,
        stderr_excerpt=SECRET,
        retry_reason=SECRET,
        started_at=NOW,
    )
    step = AgentStep(
        id="step",
        ordinal=0,
        kind="tool",
        action="query_vizier",
        title="查询 VizieR",
        status="failed",
        error_code="simbad_timeout",
        error_message=SECRET,
        result_summary=SECRET,
        attempts=[attempt],
    )
    snapshot = AgentRunSnapshot(
        id="run",
        conversation_id="chat",
        client_request_id="req",
        state="failed",
        goal="research",
        created_at=NOW,
        updated_at=NOW,
        steps=[step],
        events=[event],
        error_code="simbad_timeout",
        error_message=SECRET,
    )
    public = public_run(snapshot)
    assert SECRET not in public.model_dump_json()
    assert public.steps[0].error_message == "目标名称解析暂时不可用，未取得数据。"
    assert public.steps[0].status == "failed" and public.steps[0].error_code == "simbad_timeout"
    assert SECRET not in public_event(event).model_dump_json()
    assert (
        SECRET
        not in public_timeline(
            ConversationTimelineResponse(conversation_id="chat", runs=[snapshot])
        ).model_dump_json()
    )
    assert SECRET in snapshot.model_dump_json()


def test_historical_query_result_projection_does_not_mutate_model_context():
    row = QueryResult(
        object_name="synthetic",
        status="error",
        source=Source(url="https://example.test", retrieved_at=NOW),
        error=ErrorInfo(code="simbad_timeout", message=SECRET, retryable=True),
    )
    turn = Turn(
        conversation_id="chat",
        turn_id="turn",
        revision=1,
        client_request_id="req",
        message="query",
        execution_status="completed",
        received_at=NOW,
        response=ChatResponse(status="partial", answer="Service unavailable", results=[row]),
    )
    view = public_turn(turn)
    assert SECRET not in view.model_dump_json()
    assert view.response.results[0].error.message == "SIMBAD 暂时不可用，未取得数据。"
    assert view.response.results[0].error.retryable
    assert SECRET in turn.model_dump_json()
