"""Regression for cooperatively interrupted batches and their next model round."""

import json
from collections import Counter
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from test_model_response_recovery import ScriptedModel, call, turn

from astroagent.agent import AstroAgent
from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
from astroagent.config import Settings
from astroagent.errors import ServiceError
from astroagent.tool_catalog import build_turn_tool_catalog


def document(call_id, filename):
    return call(
        "create_document",
        call_id,
        filename=filename,
        title=filename,
        sections=[{"heading": "Result", "paragraphs": ["Synthetic report"]}],
    )


def execute(model, hooks, events=None, web=None):
    token = active_run_hooks.set(hooks)
    try:
        return AstroAgent(model, Mock(), Settings(_env_file=None), web_search=web)._run(
            hooks.goal,
            on_event=events,
            tool_catalog=build_turn_tool_catalog(
                include_agent_tools=True,
                system_admin=False if hooks.system_context is not None else None,
            ),
        )
    finally:
        active_run_hooks.reset(token)


def assert_protocol_pairs(messages):
    # Validate the actual model-facing message view, not just the checkpoint.
    # No private content is printed.
    outstanding = set()
    for msg in messages:
        if isinstance(msg, ToolMessage):
            assert msg.tool_call_id in outstanding
            outstanding.remove(msg.tool_call_id)
        else:
            assert not outstanding
            if isinstance(msg, AIMessage):
                outstanding = {c["id"] for c in msg.tool_calls}
    assert not outstanding


@pytest.mark.parametrize("stop_in_executor", [False, True])
def test_stop_between_committed_file_and_incomplete_tool_preserves_receipt(stop_in_executor):
    committed = Counter()
    entered_b = False

    def sandbox(name, args, step):
        nonlocal entered_b
        filename = args["filename"]
        if filename == "B.docx" and stop_in_executor and not entered_b:
            entered_b = True
            hooks.stop_event.set()
            raise ServiceError(409, "generation_stopped", "Interrupted pending sandbox")
        committed[filename] += 1
        assert committed[filename] == 1, "Completed output must not be recreated"
        return {
            "status": "success",
            "verification": {"status": "passed"},
            "outputs": [
                {
                    "artifact_id": filename,
                    "path": filename,
                    "size_bytes": 100,
                    "download_url": f"/artifacts/{filename}",
                }
            ],
        }

    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        "两份文档",
        sandbox_executor=sandbox,
        artifact_exists_fn=lambda artifact_id: committed[artifact_id] == 1,
    )
    first = ScriptedModel(turn(document("a", "A.docx"), document("b", "B.docx")))

    def stop_during_b(event):
        if (
            not stop_in_executor
            and event.get("type") == "step_started"
            and event.get("step_id") == "step-2"
        ):
            hooks.stop_event.set()
            raise ServiceError(409, "generation_stopped", "Stopped")

    with pytest.raises(ServiceError) as error:
        execute(first, hooks, stop_during_b)
    assert error.value.error.code == "generation_stopped"
    assert committed == {"A.docx": 1}
    checkpoint = hooks.last_resume_state
    assert checkpoint["step_counter"] == 2
    by_id = {
        m["tool_call_id"]: json.loads(m["content"])
        for m in checkpoint["messages"]
        if m["type"] == "tool"
    }
    assert by_id["a"]["outputs"][0]["artifact_id"] == "A.docx"
    assert by_id["b"]["status"] == "interrupted"

    # Fresh hook/model simulates closing and reopening the client page.
    # Even when the model repeats the original exact A parameters, the real
    # artifact-backed receipt prevents a second write.
    resume = ScriptedModel(
        turn(document("a-new", "A.docx"), document("b-new", "B.docx")),
        AIMessage(content="两份文档均已保存。"),
    )
    continued = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        hooks.goal,
        sandbox_executor=sandbox,
        artifact_exists_fn=lambda artifact_id: committed[artifact_id] == 1,
        initial_resume_state=checkpoint,
    )
    result = execute(resume, continued)
    assert result.status == "success"
    assert committed == {"A.docx": 1, "B.docx": 1}
    for request in resume.calls:
        assert_protocol_pairs(request)
    receipts = {
        m.tool_call_id: json.loads(m.content)
        for m in resume.calls[-1]
        if isinstance(m, ToolMessage)
    }
    assert receipts["a-new"]["reused_from_checkpoint"] is True
    assert receipts["b-new"]["outputs"][0]["artifact_id"] == "B.docx"


@pytest.mark.parametrize("upstream", [ValueError("unexpected"), None])
def test_web_adapter_failure_does_not_abort_independent_document(upstream):
    web = Mock()
    if isinstance(upstream, Exception):
        web.fetch_page.side_effect = upstream
    else:
        web.fetch_page.return_value = upstream
    sandbox = Mock(return_value={"status": "success", "outputs": [{"path": "A.docx"}]})
    hooks = AgentRunHooks("r", "c", None, "agent", "读取网页并生成文档", sandbox_executor=sandbox)
    model = ScriptedModel(
        turn(
            call("fetch_web_page", "read", url="https://example.test/article"),
            document("doc", "A.docx"),
        ),
        AIMessage(content="网页读取失败，已完成独立文档。"),
    )
    result = execute(model, hooks, web=web)
    assert result.status == "success"
    sandbox.assert_called_once()
    assert_protocol_pairs(model.calls[-1])
    receipts = {
        m.tool_call_id: json.loads(m.content) for m in model.calls[-1] if isinstance(m, ToolMessage)
    }
    assert receipts["read"]["status"] == "error"
    assert receipts["read"]["code"] in {"web_tool_failed", "web_invalid_result"}
    assert receipts["doc"]["status"] == "success"


def test_late_heartbeat_from_previous_lease_cannot_stop_resumed_worker():
    from astroagent.agent_runs import AgentRunService

    runs = AgentRunService.__new__(AgentRunService)
    import threading

    runs._lock = threading.Lock()
    hooks = AgentRunHooks("r", "c", None, "agent", "task", lease_generation=8)
    runs._active_hooks = {"r": hooks}
    runs.fence_lost_lease("r", lease_generation=7)
    assert not hooks.stop_event.is_set()
    assert not hooks.lease_lost_event.is_set()
    runs.fence_lost_lease("r", lease_generation=8)
    assert hooks.stop_event.is_set()
    assert hooks.lease_lost_event.is_set()


@pytest.mark.parametrize("code", ["generation_stopped", "lease_lost"])
def test_web_control_signals_interrupt_and_do_not_dispatch_later_write(code):
    web = Mock()
    web.fetch_page.side_effect = ServiceError(409, code, "control")
    sandbox = Mock()
    hooks = AgentRunHooks("r", "c", None, "agent", "读取网页并生成文档", sandbox_executor=sandbox)
    model = ScriptedModel(
        turn(
            call("fetch_web_page", "read", url="https://example.test/article"),
            document("doc", "A.docx"),
        )
    )
    with pytest.raises(ServiceError) as err:
        execute(model, hooks, web=web)
    assert err.value.error.code == code
    sandbox.assert_not_called()


def test_resume_reuses_completed_web_read_and_only_requests_pending_content():
    web = Mock()
    web.fetch_page.return_value = (
        {"status": "success", "url": "https://example.test/article", "content": "Actual source"},
        [],
    )
    first = ScriptedModel(
        turn(call("fetch_web_page", "web-first", url="https://example.test/article")),
        ServiceError(409, "generation_stopped", "Stopped after read"),
    )
    hooks = AgentRunHooks("r", "c", None, "agent", "核实网页后回答")
    with pytest.raises(ServiceError) as error:
        execute(first, hooks, web=web)
    assert error.value.error.code == "generation_stopped"
    assert web.fetch_page.call_count == 1
    resume = ScriptedModel(
        turn(call("fetch_web_page", "web-again", url="https://example.test/article")),
        AIMessage(content="已完成。"),
    )
    continued = AgentRunHooks(
        "r", "c", None, "agent", hooks.goal, initial_resume_state=hooks.last_resume_state
    )
    result = execute(resume, continued, web=web)
    assert result.status == "success"
    assert web.fetch_page.call_count == 1
    assert_protocol_pairs(resume.calls[-1])


@pytest.mark.parametrize("tool_name", ["workspace_create_file", "system_appearance"])
@pytest.mark.parametrize("started_only", [True, False])
def test_unacknowledged_mutation_marker_tracks_actual_dispatch(
    monkeypatch, tool_name, started_only
):
    from types import SimpleNamespace

    hooks = AgentRunHooks("r", "c", None, "agent", "执行操作")
    entered = []

    def stop_in_callback(*args):
        entered.append(True)
        hooks.stop_event.set()
        raise ServiceError(409, "generation_stopped", "Mutation callback interrupted")

    if tool_name.startswith("workspace_"):
        hooks.workspace_executor = stop_in_callback
        args = {"path": "note.txt", "content": "synthetic"}
    else:
        hooks.system_context = SimpleNamespace(user={"admin": False}, service=SimpleNamespace())
        monkeypatch.setattr("astroagent.system_capabilities.execute", stop_in_callback)
        args = {"theme": "emerald"}
    model = ScriptedModel(turn(call(tool_name, "write", **args)))

    def before_handler(event):
        if started_only and event.get("type") == "step_started":
            hooks.stop_event.set()
            raise ServiceError(409, "generation_stopped", "Before dispatch")

    with pytest.raises(ServiceError) as err:
        execute(model, hooks, before_handler)
    assert err.value.error.code == "generation_stopped"
    state = hooks.last_resume_state
    assert entered == ([] if started_only else [True])
    expected = {} if started_only else {"write": {"name": tool_name, "step_id": "step-1"}}
    assert state["write_dispatches"] == expected
