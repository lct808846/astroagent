"""Synthetic mid-run steering; no provider or database access."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from types import SimpleNamespace
from unittest.mock import Mock

from langchain_core.messages import AIMessage

from astroagent.agent import AstroAgent
from astroagent.agent_runs import AgentRunService
from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
from astroagent.agent_supplement import FALLBACK_REPLY, supplement_reply
from astroagent.config import Settings
from astroagent.tool_catalog import build_turn_tool_catalog


def test_supplement_reply_precedes_revised_inference_and_stale_tool_is_not_executed(monkeypatch):
    began, old_ready, reply_began, release_reply, reply_published = (
        Event(),
        Event(),
        Event(),
        Event(),
        Event(),
    )
    executor = Mock(return_value={"status": "success", "outputs": []})

    class Model:
        calls = 0

        def invoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                began.set()
                assert old_ready.wait(3)
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "stale",
                            "name": "create_document",
                            "args": {
                                "title": "旧稿",
                                "filename": "old.docx",
                                "sections": [{"heading": "结果", "paragraphs": ["旧要求"]}],
                            },
                        }
                    ],
                )
            assert reply_published.is_set()
            assert any("改成简洁版" in str(m.content) for m in messages)
            return AIMessage(content="已按新要求整理。")

    model = Model()
    hooks = AgentRunHooks("run", "conv", None, "agent", "研究报告", sandbox_executor=executor)
    agent = AstroAgent(model, Mock(), Settings(_env_file=None))
    service = AgentRunService.__new__(AgentRunService)
    service._lock = Lock()
    service._active_hooks = {"run": hooks}
    service._deferred_supplements = {}

    def record_note(run_id, **kwargs):
        assert kwargs["event_type"] == "message.note"
        assert kwargs["payload"]["kind"] == "supplement_reply"
        assert kwargs["payload"]["text"] == "明白，接下来改成简洁版。"
        reply_published.set()

    service.store = SimpleNamespace(append_event=record_note)

    def side_reply(*args):
        reply_began.set()
        assert release_reply.wait(3)
        return "明白，接下来改成简洁版。"

    monkeypatch.setattr("astroagent.agent_runs.supplement_reply", side_reply)

    def run():
        token = active_run_hooks.set(hooks)
        try:
            return agent._run(
                "研究报告",
                on_event=lambda event: None,
                tool_catalog=build_turn_tool_catalog(include_agent_tools=True),
            )
        finally:
            active_run_hooks.reset(token)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run)
        assert began.wait(3)
        service._start_supplement_reply(
            "run", SimpleNamespace(), "改成简洁版", "control", hooks, None, None
        )
        assert reply_began.wait(3)
        old_ready.set()
        assert not reply_published.is_set()
        assert model.calls == 1
        assert executor.call_count == 0
        release_reply.set()
        result = future.result(timeout=5)
    assert result.answer == "已按新要求整理。"
    assert model.calls == 2
    assert executor.call_count == 0


def test_short_reply_uses_bounded_fallback_when_provider_fails(monkeypatch):
    def unavailable(*args):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr("astroagent.agent_supplement._reply_from_model", unavailable)
    assert supplement_reply(SimpleNamespace(), "怎么卡住了") == FALLBACK_REPLY


def test_reply_model_uses_same_account_and_has_no_tools(monkeypatch):
    settings = Settings(_env_file=None)
    resolve = Mock(return_value=settings)
    monkeypatch.setattr(
        "astroagent.agent_supplement.Settings", lambda: SimpleNamespace(for_model=resolve)
    )
    factory = Mock(return_value=object())
    monkeypatch.setattr("astroagent.agent_supplement.chat_model", factory)
    invoke = Mock(return_value=AIMessage(content="我会按你的要求调整。"))
    monkeypatch.setattr("astroagent.agent_supplement.invoke_model", invoke)
    snapshot = SimpleNamespace(model="tenant-model", goal="目标", state="running", steps=[])
    result = supplement_reply(snapshot, "用英文", principal={"id": "owner"})
    assert result == "我会按你的要求调整。"
    resolve.assert_called_once_with("tenant-model", user_id="owner")
    assert factory.call_args.kwargs == {"max_tokens": 320, "parallel": False}
    assert factory.call_args.args[0].llm_read_timeout_seconds == 4.0
    assert "用英文" in invoke.call_args.args[1][1].content
