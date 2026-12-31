"""Sandbox display regression; persisted text must not contain raw NUL bytes."""

import base64
import hashlib
from types import SimpleNamespace
from unittest.mock import patch

from astroagent.sandbox_service import SandboxService


def test_console_escapes_nul_without_changing_file_bytes_or_execution_status():
    raw = b"%PDF-1.7\x00binary"
    expected_hash = hashlib.sha256(raw).hexdigest()
    sandbox = SandboxService(SimpleNamespace(), SimpleNamespace())
    reply = {
        "stdout": "中文项目符号后\x00仍可复制",
        "stderr": "stderr\x00diagnostic",
        "status": {"exit_code": 0},
        "files": {"report.pdf": {"base64": base64.b64encode(raw).decode()}},
    }
    with patch("astroagent.sandbox_service._call_executor", return_value=reply):
        result = sandbox.execute_tool(
            "sandbox_execute",
            {"language": "python", "code": "print('demo')", "save_outputs": False},
            project_id=None,
            conversation_id="demo",
            run_id=None,
            step_id=None,
        )
    assert result["status"] == "success"
    assert result["stdout"] == "中文项目符号后␀仍可复制"
    assert result["stderr"] == "stderr␀diagnostic"
    assert result["outputs"][0]["sha256"] == expected_hash
    assert result["outputs"][0]["size_bytes"] == len(raw)


def test_agent_waits_for_busy_sandbox_without_replaying_admitted_execution():
    from unittest.mock import Mock

    from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
    from astroagent.errors import ServiceError

    store = SimpleNamespace(append_event=Mock())
    sandbox = SandboxService(SimpleNamespace(runs=SimpleNamespace(store=store)), SimpleNamespace())
    hooks = AgentRunHooks("run", "conversation", None, "agent", "test")
    busy = ServiceError(409, "plot_executor_busy", "busy")
    reply = {"status": {"exit_code": 0}, "stdout": "done", "files": {}}
    token = active_run_hooks.set(hooks)
    try:
        with (
            patch.object(hooks.stop_event, "wait", return_value=False),
            patch(
                "astroagent.sandbox_service._call_executor", side_effect=[busy, busy, reply]
            ) as call,
        ):
            result = sandbox.execute_tool(
                "sandbox_execute",
                {"code": "print('demo')"},
                project_id=None,
                conversation_id="conversation",
                run_id="run",
                step_id="step",
            )
        assert result["status"] == "success"
        assert call.call_count == 3
        assert call.call_args_list[0] == call.call_args_list[1] == call.call_args_list[2]
        assert store.append_event.call_count == 1
        assert store.append_event.call_args.kwargs["payload"]["phase"] == "sandbox_queue"
    finally:
        active_run_hooks.reset(token)


def test_agent_sandbox_wait_is_cancellable_and_unknown_failure_not_retried():
    import pytest

    from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
    from astroagent.errors import ServiceError

    sandbox = SandboxService(SimpleNamespace(), SimpleNamespace())
    hooks = AgentRunHooks("run", "conversation", None, "agent", "test")
    token = active_run_hooks.set(hooks)
    try:
        for failure, expected in [
            (ServiceError(409, "plot_executor_busy", "busy"), "generation_stopped"),
            (ServiceError(503, "sandbox_unavailable", "unknown"), "sandbox_unavailable"),
            (ServiceError(409, "plot_executor_duplicate", "duplicate"), "plot_executor_duplicate"),
        ]:
            with (
                patch.object(hooks.stop_event, "wait", return_value=True),
                patch("astroagent.sandbox_service._call_executor", side_effect=failure) as call,
                pytest.raises(ServiceError) as caught,
            ):
                sandbox.execute_tool(
                    "sandbox_execute",
                    {"code": "print('demo')"},
                    project_id=None,
                    conversation_id="conversation",
                    run_id="run",
                    step_id="step",
                )
            assert caught.value.error.code == expected
            assert call.call_count == 1
    finally:
        active_run_hooks.reset(token)


def test_failed_builtin_generation_never_exposes_partial_file():
    from astroagent.sandbox_schemas import SandboxExecuteRequest

    sandbox = SandboxService(SimpleNamespace(), SimpleNamespace())
    reply = {
        "status": {"exit_code": 1},
        "stderr": "PDF required 2 pages, rendered 3",
        "files": {"report.docx": {"base64": base64.b64encode(b"partial").decode()}},
    }
    with patch("astroagent.sandbox_service._call_executor", return_value=reply):
        response = sandbox.execute(
            "conversation",
            "demo",
            SandboxExecuteRequest(code="print('demo')"),
            publish_on_success=True,
        )
    assert response.exit_code == 1
    assert response.outputs == []


def test_reuse_chinese_deliverable_name_keeps_exact_artifact_scope():
    from unittest.mock import Mock

    raw = b"synthetic artifact"
    name = "QA_研究院星团 观测(一).pdf"
    path = f"results/{name}"
    art = SimpleNamespace(
        id="artifact",
        title=name,
        path=path,
        preview_url="/artifact/content",
        source_ref=None,
        sha256=hashlib.sha256(raw).hexdigest(),
    )
    store = SimpleNamespace(
        get_run=Mock(return_value=SimpleNamespace(conversation_id="conversation", artifacts=[art])),
        get_artifact_content=Mock(return_value=(raw, "application/pdf", name)),
    )
    sandbox = SandboxService(SimpleNamespace(runs=SimpleNamespace(store=store)), SimpleNamespace())
    with patch(
        "astroagent.sandbox_service._call_executor",
        return_value={
            "status": {"exit_code": 0},
            "stdout": "",
            "files": {},
        },
    ) as call:
        result = sandbox.execute_tool(
            "sandbox_execute",
            {"code": f"open('/input/{name}', 'rb').read()", "save_outputs": False},
            project_id=None,
            conversation_id="conversation",
            run_id="run",
        )
    assert result["status"] == "success"
    assert call.call_args.kwargs["payload"]["inputs"] == {name: base64.b64encode(raw).decode()}
    store.get_artifact_content.assert_called_once_with("run", "artifact")
