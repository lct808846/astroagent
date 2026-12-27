"""Regression coverage for accounting, evidence, release and run isolation."""

import json
from types import SimpleNamespace as NS

import pytest
from gaia_fixtures import SOURCE_ID, FakeResponse, FakeSession, votable
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from test_chat import ScriptedModel, StubSimbad
from test_gaia_chat import StubGaia, found, gaia_call

from astroagent.agent import AstroAgent
from astroagent.agent_inference import completed_writes, inference_copy, model_catalog, task_profile
from astroagent.agent_step_events import build_step_finished_events
from astroagent.config import Settings
from astroagent.errors import ServiceError
from astroagent.gaia import GaiaService
from astroagent.model_client import invoke_model
from astroagent.sandbox_schemas import SandboxExecuteRequest
from astroagent.sandbox_service import SandboxService
from astroagent.schemas import GaiaQuery
from astroagent.tool_catalog import build_turn_tool_catalog
from astroagent.trace_runtime import TraceRecorder, extract_message_usage
from astroagent.web_search import WebSearchQuery, WebSearchService

USAGE = dict(
    input_tokens=100, output_tokens=12, total_tokens=112, input_token_details={"cache_read": 80}
)


def test_cumulative_usage_and_retry_not_double_counted_on_resume():
    def chunks(messages):
        for content in ["答", "案"]:
            yield AIMessageChunk(content=content, usage_metadata=USAGE)

    result = invoke_model(NS(stream=chunks), [], on_delta=lambda text: None)
    assert extract_message_usage(result).total_tokens == 112
    model = ScriptedModel(AIMessage(content="", usage_metadata=USAGE), result)
    trace = TraceRecorder(conversation_id="c", turn_id="t")
    agent = AstroAgent(model, StubSimbad(), Settings(_env_file=None))
    agent.converse("你好", None, trace_recorder=trace)
    assert [s.status for s in trace.spans] == ["error", "ok"]
    saved = [s.model_dump() for s in trace.spans]
    restored = TraceRecorder(conversation_id="c", turn_id="t")
    restored.restore_model_spans(saved + saved)
    usage = restored._aggregate_usage()
    assert (usage.input_tokens, usage.cached_input_tokens, usage.total_tokens) == (200, 160, 224)


def test_lightweight_catalog_keeps_complex_requests_and_authorizations():
    catalog = build_turn_tool_catalog(include_agent_tools=True)

    def tools(text):
        return model_catalog(catalog, task_profile(text, None, None, None, catalog)).tool_ids

    assert set(tools("最近两条航天新闻")) == {"search_web", "fetch_web_page"}
    assert "create_presentation" in tools("请制作 3 页 PPT 和 1 页 PDF")
    assert tools("分析项目文件和天气数据") == catalog.tool_ids
    assert not tools("你好")


def test_receipt_view_preserves_original_and_deduplicates():
    row = {
        "index": 1,
        "url": "https://www.nasa.gov/a",
        "published_at": "2026-12-22",
        "title": "Spaceflight",
    }
    raw = json.dumps({"status": "success", "results": [row]})
    msgs = [ToolMessage(content=raw, tool_call_id=k, name="search_web") for k in ("a", "b")]
    first, second = inference_copy(msgs)
    assert json.loads(first.content)["results"] == [row]
    assert json.loads(second.content)["results"][0]["same_as"] == ["a", 1]
    assert msgs[-1].content == raw


def test_resume_requires_paired_success_and_existing_artifact():
    msg = AIMessage(
        content="", tool_calls=[dict(name="create_document", id="a", args={"title": "test"})]
    )
    reply = ToolMessage(
        name="create_document",
        tool_call_id="a",
        content=json.dumps({"status": "success", "outputs": [{"artifact_id": "existing"}]}),
    )
    assert completed_writes([msg, reply], lambda aid: aid == "existing")
    assert not completed_writes([reply], lambda aid: True)
    assert not completed_writes([msg, reply], lambda aid: False)


def test_search_favors_official_filters_shops_and_deduplicates(monkeypatch):
    web = WebSearchService()
    rows = [
        dict(url="https://shop.tiktok.com/cart", title="Rocket launch TikTok Shop"),
        dict(url="https://example.org/news", title="Rocket launch"),
        dict(url="https://www.nasa.gov/a", title="Rocket launch"),
        dict(url="https://www.nasa.gov/a?utm_source=feed", title="Spacecraft update"),
        dict(url="https://www.nasa.gov/b", title="Astronomy awards"),
    ]
    monkeypatch.setattr(web, "_search_zero_key_smart", lambda *a, **kw: (rows, "bing_web"))
    receipt, _ = web.search(WebSearchQuery(query="航天新闻"))
    assert [r["url"] for r in receipt["results"]] == ["https://www.nasa.gov/a"]


@pytest.mark.parametrize("status", ["error", "not_found"])
def test_gaia_card_separates_failure_from_no_match(status):
    event = build_step_finished_events(
        step_id="s",
        name="query_gaia",
        started_event={},
        duration_ms=1,
        new_results=[found(status)],
        new_spans=[],
        new_messages=[],
        new_plots=[],
        new_nbodies=[],
        new_tables=[],
        new_lit_receipts=[],
    )[0]
    assert event["type"] == ("step_failed" if status == "error" else "step_completed")
    assert event.get("result_count") == (None if status == "error" else 0)
    assert "返回 0 行" not in event["result_summary"]


def test_failed_default_gaia_query_never_falls_back_to_dr3():
    gaia = StubGaia(found("error"))
    model = ScriptedModel(
        AIMessage(content="", tool_calls=[gaia_call()]),
        AIMessage(content="", tool_calls=[gaia_call("different", release="DR3")]),
        AIMessage(content="Gaia 查询失败。"),
    )
    agent = AstroAgent(model, StubSimbad(), Settings(_env_file=None), gaia=gaia)
    agent.chat("查询 Gaia，不要尝试 DR3")
    assert [q.release for q in gaia.queries] == ["DR4"]


def test_tap_maintenance_uses_same_adql_and_same_release(monkeypatch):
    import requests

    session = FakeSession()
    responses = iter(
        [
            FakeResponse(
                b'<VOTABLE><RESOURCE type="results"><INFO name="QUERY_STATUS" value="ERROR">'
                b"Service unavailable</INFO></RESOURCE></VOTABLE>"
            ),
            FakeResponse(votable()),
        ]
    )

    def post(*args, **kwargs):
        session.calls.append((args, kwargs))
        return next(responses)

    session.post = post
    monkeypatch.setattr(requests, "Session", lambda: session)
    result = GaiaService().query(GaiaQuery(mode="source_id", source_id=SOURCE_ID))
    assert result.status == "success" and result.release == "Gaia DR4"
    assert len(session.calls) == 2 and "gaia.aip.de" in result.endpoint
    assert all(kw["data"]["QUERY"] == result.adql for _, kw in session.calls)


@pytest.mark.parametrize(
    ("scope", "code"), [("other", "run_not_found"), ("c", "sandbox_input_missing")]
)
def test_missing_or_foreign_artifact_is_rejected_before_sandbox(scope, code):
    store = NS(get_run=lambda rid: NS(conversation_id="c", artifacts=[]))
    sandbox = SandboxService(NS(runs=NS(store=store)), None)
    req = SandboxExecuteRequest(run_id="r", code="pass", input_paths=["/output/missing.png"])
    with pytest.raises(ServiceError) as exc:
        sandbox.execute("conversation", scope, req)
    assert exc.value.error.code == code


def test_aggregated_headline_citation_uses_exact_feed_link():
    from astroagent.agent_inference import resolve_news_links

    url = "https://news.google.com/rss/articles/x?lang=en"
    row = {
        "index": 1,
        "url": url,
        "domain": "nasa.gov",
        "title": "Spaceflight",
        "direct_fetchable": False,
    }
    raw = json.dumps({"status": "success", "results": [row]})
    msg = ToolMessage(content=raw, tool_call_id="call", name="search_web")
    refs = {}
    receipt = inference_copy([msg], references=refs)[0]
    assert url not in receipt.content and msg.content == raw
    marker = json.loads(receipt.content)["results"][0]["citation"]
    assert resolve_news_links(marker, refs) == f"[nasa.gov](<{url}>)"
    assert "https:" not in resolve_news_links("【W3】", refs)
