from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from astroagent.agent import AstroAgent
from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
from astroagent.config import Settings
from astroagent.errors import ServiceError
from astroagent.source_schemas import Source
from astroagent.tool_catalog import build_turn_tool_catalog


class ScriptedModel:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.calls = []

    def invoke(self, messages):
        self.calls.append(list(messages))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return reply


def call(name, call_id, **args):
    return {"name": name, "id": call_id, "args": args}


def turn(*calls):
    return AIMessage(content="", tool_calls=list(calls))


def malformed():
    return AIMessage(
        content="",
        invalid_tool_calls=[
            {"name": "create_document", "id": "broken", "args": '{"title":', "error": "bad JSON"}
        ],
    )


def build(model, web=None, **kwargs):
    return AstroAgent(model, Mock(), Settings(_env_file=None, **kwargs), web_search=web)


def test_repair_after_search_resumes_from_results_and_delivers_report_once():
    url = "https://example.test/observation"
    source = Source(name="Web", url=url, retrieved_at=datetime.now(UTC))
    web = Mock()
    web.search.return_value = {"status": "success", "results": [{"url": url}]}, [source]
    document = turn(
        call(
            "create_document",
            "new-doc",
            filename="research_report.docx",
            title="四项科技简报",
            sections=[{"heading": "核实信息", "paragraphs": ["已有检索结果"]}],
        )
    )
    model = ScriptedModel(
        turn(call("search_web", "search", query="科技主题")),
        malformed(),
        document,
        AIMessage(content="已完成简报。"),
    )
    executor = Mock(
        return_value={"status": "success", "outputs": [{"path": "research_report.docx"}]}
    )
    hooks = AgentRunHooks("r", "c", None, "agent", "简报", sandbox_executor=executor)
    token = active_run_hooks.set(hooks)
    try:
        result = build(model, web)._run(
            "检索科技主题并生成简报",
            tool_catalog=build_turn_tool_catalog(include_agent_tools=True),
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert result.answer == "已完成简报。"
    assert [s.url for s in result.sources] == [url]
    assert web.search.call_count == executor.call_count == 1
    assert hooks.retries_used == 1
    recovery_messages = model.calls[2]
    assert any(isinstance(m, ToolMessage) and m.tool_call_id == "search" for m in recovery_messages)
    assert not any(getattr(m, "invalid_tool_calls", []) for m in recovery_messages)
    assert "未执行该批工具" in recovery_messages[-1].content


def test_unknown_mixed_batch_repaired_before_any_execution():
    web = Mock()
    web.search.return_value = {"status": "success", "results": []}, []
    model = ScriptedModel(
        turn(
            call("search_web", "discarded", query="查找"),
            call("run_shell", "unsupported", command="not allowed"),
        ),
        turn(call("search_web", "new-search", query="查找")),
        AIMessage(content="已查询。"),
    )
    result = build(model, web).chat("查找")
    assert result.status == "success"
    assert web.search.call_count == 1
    assert not any(getattr(m, "tool_calls", []) for m in model.calls[1])


def test_stream_parser_error_retries_without_stream_and_resets_bad_delta():
    class BrokenStreamModel:
        def __init__(self):
            self.streaming = self.non_streaming = 0

        def stream(self, messages):
            self.streaming += 1
            yield AIMessageChunk(content="不完整的错误草稿")
            raise ValueError("malformed stream")

        def invoke(self, messages):
            self.non_streaming += 1
            return AIMessage(content="完整回复。")

    model = BrokenStreamModel()
    events = []
    result = build(model).converse("解释概念", None, on_event=events.append)
    assert result.answer == "完整回复。"
    assert model.streaming == model.non_streaming == 1
    assert any(e["type"] == "delta" and e["text"] == "不完整的错误草稿" for e in events)
    assert any(e["type"] == "reset" for e in events)
    assert any("自动纠正" in e.get("label", "") for e in events)


def test_persistent_invalid_response_retries_bounded_and_keeps_verified_sources():
    url = "https://example.test/verified"
    source = Source(name="Web", url=url, retrieved_at=datetime.now(UTC))
    web = Mock()
    web.fetch_page.return_value = (
        {
            "status": "success",
            "url": url,
            "title": "证实信息",
            "content": "确凿证据。",
            "published_at": "2026-12-25",
        },
        [source],
    )
    model = ScriptedModel(
        turn(call("fetch_web_page", "read-page", url=url)),
        malformed(),
        malformed(),
        malformed(),
    )
    result = build(model, web).chat("请核实网站后回答")
    assert model.calls and len(model.calls) == 4
    assert web.fetch_page.call_count == 1
    assert result.status == "partial"
    assert result.warnings[0].code == "model_invalid_response"
    assert [s.url for s in result.sources] == [url]


@pytest.mark.parametrize(
    "code",
    [
        "model_authentication_failed",
        "model_rate_limited",
        "model_unavailable",
        "generation_stopped",
    ],
)
def test_model_failures_outside_format_recovery_are_not_retried(code):
    model = ScriptedModel(ServiceError(503, code, "请求受阻。"))
    with pytest.raises(ServiceError) as error:
        build(model).chat("测试")
    assert error.value.error.code == code
    assert len(model.calls) == 1


def test_final_synthesis_recovery_does_not_execute_new_tool_calls():
    web = Mock()
    web.search.return_value = {"status": "success", "results": []}, []
    model = ScriptedModel(
        turn(call("search_web", "initial-search", query="检索")),
        # The forced synthesis step must not run an additional tool.
        turn(call("search_web", "must-not-run", query="检索")),
        AIMessage(content="基于已有结果回答。"),
    )
    result = build(model, web, agent_max_rounds=1).chat("检索")
    assert result.answer == "基于已有结果回答。"
    assert web.search.call_count == 1
    assert len(model.calls) == 3


def test_text_content_blocks_are_normalized_without_unnecessary_retry():
    model = ScriptedModel(
        AIMessage(
            content=[
                {"type": "text", "text": "第一段"},
                {"type": "text", "text": "第二段"},
            ]
        )
    )
    result = build(model).chat("测试")
    assert result.answer == "第一段第二段"
    assert len(model.calls) == 1


def test_timeout_after_successful_search_and_save_retains_receipts(monkeypatch):
    monkeypatch.setattr("astroagent.agent.time.sleep", lambda _: None)
    url = "https://example.test/verified"
    source = Source(name="Web", url=url, retrieved_at=datetime.now(UTC))
    web = Mock()
    web.search.return_value = {"status": "success", "results": [{"url": url}]}, [source]
    model = ScriptedModel(
        turn(call("search_web", "search", query="科技主题")),
        turn(
            call(
                "create_document",
                "doc",
                filename="research_report.docx",
                title="科技简报",
                sections=[{"heading": "核实信息", "paragraphs": ["已有检索结果"]}],
            )
        ),
        ServiceError(504, "model_timeout", "上游超时", retryable=True),
        AIMessage(content="已完成。"),
    )
    executor = Mock(
        return_value={
            "status": "success",
            "outputs": [{"path": "research_report.docx"}],
        }
    )
    hooks = AgentRunHooks("r", "c", None, "agent", "简报", sandbox_executor=executor)
    token = active_run_hooks.set(hooks)
    try:
        result = build(model, web)._run(
            "检索科技主题并生成简报",
            tool_catalog=build_turn_tool_catalog(include_agent_tools=True),
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert result.answer == "已完成。"
    assert len(model.calls) == 4
    assert web.search.call_count == executor.call_count == 1
    assert [s.url for s in result.sources] == [url]
    assert {m.tool_call_id for m in model.calls[-1] if isinstance(m, ToolMessage)} == {
        "search",
        "doc",
    }
    assert "模型请求超时" in model.calls[-1][-1].content


def test_timeout_retries_bounded_and_preserves_real_error(monkeypatch):
    monkeypatch.setattr("astroagent.agent.time.sleep", lambda _: None)
    timeout = ServiceError(504, "model_timeout", "上游超时", retryable=True)
    model = ScriptedModel(timeout, timeout, timeout)
    with pytest.raises(ServiceError) as error:
        build(model).chat("测试")
    assert error.value.error.code == "model_timeout"
    assert len(model.calls) == 3


def test_stream_timeout_recovers_stream_without_duplicate_draft(monkeypatch):
    monkeypatch.setattr("astroagent.agent.time.sleep", lambda _: None)

    class TimedOutStream:
        calls = 0

        def stream(self, messages):
            self.calls += 1
            if self.calls == 1:
                yield AIMessageChunk(content="未完成草稿")
                raise TimeoutError("upstream delay")
            yield AIMessageChunk(content="完整回复。")

    events = []
    model = TimedOutStream()
    result = build(model).converse("解释概念", None, on_event=events.append)
    assert model.calls == 2
    assert result.answer == "完整回复。"
    assert any(event["type"] == "reset" for event in events)
    assert any("重新请求" in event.get("label", "") for event in events)


@pytest.mark.parametrize("interactive", [False, True])
def test_model_can_finish_more_than_24_rounds_and_48_tools(interactive):
    from astroagent.agent_schemas import AgentBudgetSummary

    web = Mock()
    web.search.return_value = {"status": "success", "results": []}, []
    model = ScriptedModel(
        *(
            turn(
                call("search_web", f"s{i}a", query=f"NASA topic {i}a"),
                call("search_web", f"s{i}b", query=f"NASA topic {i}b"),
            )
            for i in range(26)
        ),
        AIMessage(content="研究完成。"),
    )
    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        "调研",
        budget=AgentBudgetSummary(max_rounds=24, max_tool_calls=48),
    )
    token = active_run_hooks.set(hooks if interactive else None)
    try:
        result = build(model, web)._run(
            "请逐项调研科技主题",
            tool_catalog=build_turn_tool_catalog(include_agent_tools=interactive),
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert result.answer == "研究完成。"
    assert web.search.call_count == 52
    assert len(model.calls) == 27


def test_empty_response_retries_once_and_reports_empty_instead_of_format():
    model = ScriptedModel(AIMessage(content=""), AIMessage(content=""))
    events = []
    with pytest.raises(ServiceError) as error:
        build(model).converse("生成演示文稿与演讲稿", None, on_event=events.append)
    assert error.value.error.code == "model_empty_response"
    assert len(model.calls) == 2
    assert any("没有返回有效回答" in e.get("label", "") for e in events)


@pytest.mark.parametrize("finish", ["length", "max_tokens", "content_filter"])
def test_incomplete_openai_response_never_dispatches_even_valid_looking_tool(finish):
    web = Mock()
    reply = turn(call("search_web", "incomplete", query="测试"))
    reply.response_metadata["finish_reason"] = finish
    model = ScriptedModel(reply)
    with pytest.raises(ServiceError) as error:
        build(model, web).chat("检索")
    assert error.value.error.code == "model_incomplete_response"
    assert web.search.call_count == 0
    assert len(model.calls) == 1
