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


def test_model_discovery_does_not_match_user_keywords():
    from astroagent.system_capabilities import visible

    catalog = build_turn_tool_catalog(include_agent_tools=True, system_admin=False)
    hooks = NS(system_context=object(), mode="agent", explicit_plan_mode=False)
    requests = (
        "最近两条航天新闻",
        "请制作 3 页 PPT 和 1 页 PDF",
        "分析项目文件和天气数据",
        "你好",
        "查询 Gaia DR3 的三条源",
        "把界面调暗一点",
        "不要改设置，只解释颜色",
    )
    for request in requests:
        profile = task_profile(request, None, hooks, None, catalog)
        assert profile == "discovery"
        assert set(model_catalog(catalog, profile).tool_ids) == {
            "system_load",
            "system_appearance",
            "load_skill",
            "update_plan",
        }
    assert visible(catalog, "discovery", ["web"]).get("search_web")
    assert visible(catalog, "discovery", ["files"]).get("create_presentation")
    assert visible(catalog, "discovery", ["astronomy"]).get("query_gaia")
    assert not visible(catalog, "discovery", []).get("query_gaia")
    assert not visible(catalog, "discovery", ["catalog_admin"]).get("system_catalog_group")
    assert (
        task_profile(
            "你好",
            None,
            NS(system_context=object(), mode="research", explicit_plan_mode=False),
            None,
            catalog,
        )
        == "full"
    )


def test_model_selected_narrow_groups_keep_broad_compatibility_and_shrink_schema():
    from astroagent.system_capabilities import Load, visible

    catalog = build_turn_tool_catalog(include_agent_tools=True, system_admin=False)
    base = set(visible(catalog, "discovery", []).tool_ids)
    for narrow, broad, exact in (
        ("library_browse", "library", {"system_personal_library", "system_public_library"}),
        ("translation_readonly", "translation", {"system_translation_read"}),
        ("documents", "files", {"create_document"}),
        ("presentations", "files", {"create_presentation"}),
        ("spreadsheets", "files", {"create_spreadsheet"}),
    ):
        assert Load(groups=[narrow]).groups == [narrow]
        compact = visible(catalog, "discovery", [narrow])
        expanded = visible(catalog, "discovery", [broad])
        assert set(compact.tool_ids) == base | exact
        assert set(compact.tool_ids) < set(expanded.tool_ids)
        for name in exact:
            assert compact.get(name) is catalog.get(name)
        assert len(json.dumps(compact.model_tool_definitions(), ensure_ascii=False)) < len(
            json.dumps(expanded.model_tool_definitions(), ensure_ascii=False)
        )
    for narrow, broad in (
        (["catalog_browse", "library_browse"], ["catalog_browse", "library"]),
        (["documents", "translation_readonly"], ["files", "translation"]),
    ):
        compact = visible(catalog, "discovery", narrow)
        expanded = visible(catalog, "discovery", broad)
        assert set(compact.tool_ids) < set(expanded.tool_ids)
        assert len(json.dumps(compact.model_tool_definitions(), ensure_ascii=False)) < (
            len(json.dumps(expanded.model_tool_definitions(), ensure_ascii=False)) * 0.75
        )


def test_verified_deliverables_supply_non_redundant_delivery_guidance_only_in_model_view():
    for payload, ready in (
        (
            {
                "status": "success",
                "verification": {"status": "passed"},
                "outputs": [{"artifact_id": "qa", "size_bytes": 42, "download_url": "/api/v1/qa"}],
                "stdout": "duplicate generator details",
            },
            True,
        ),
        ({"status": "success", "verification": {"status": "passed"}, "outputs": []}, False),
        (
            {"status": "error", "verification": {"status": "failed"}, "stdout": "error details"},
            False,
        ),
    ):
        msg = ToolMessage(name="create_document", tool_call_id="a", content=json.dumps(payload))
        view = json.loads(inference_copy([msg])[0].content)
        assert ("delivery_note" in view) is ready
        assert json.loads(msg.content) == payload
        if ready:
            assert "stdout" not in view
            assert view["outputs"] == payload["outputs"]
        elif payload.get("status") == "error":
            assert view["stdout"] == payload["stdout"]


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


def test_model_view_deduplicates_guidance_but_retains_changed_news_evidence():
    from astroagent.agent_inference import NEWS_CITATION_PROMPT

    row = {
        "index": 1,
        "url": "https://www.nasa.gov/a",
        "title": "Example",
        "published_at": "2026-12-22",
        "direct_fetchable": False,
    }
    rows = [row, dict(row, index=2), dict(row, direct_fetchable=True)]
    messages = [
        ToolMessage(
            name="search_web",
            tool_call_id=f"w{i}",
            content=json.dumps({"status": "success", "results": [r]}),
        )
        for i, r in enumerate(rows)
    ]
    original = [m.content for m in messages]
    refs = {}
    view = [json.loads(m.content) for m in inference_copy(messages, references=refs)]
    assert sum(NEWS_CITATION_PROMPT in v.get("note", "") for v in view) == 1
    assert view[1]["results"][0] == {"index": 2, "same_as": ["w0", 1]}
    assert view[2]["results"][0]["direct_fetchable"] is True
    assert view[2]["results"][0]["url"] == row["url"]
    assert [m.content for m in messages] == original
    assert len(refs) == 1


def test_model_view_avoids_repeated_delivery_guidance_and_preserves_artifacts():
    messages = []
    for i, name in enumerate(("create_document", "create_presentation", "create_spreadsheet")):
        result = {
            "status": "success",
            "verification": {"status": "passed"},
            "outputs": [
                {"artifact_id": f"id{i}", "download_url": f"/api/file/{i}", "size_bytes": 10}
            ],
            "stdout": "large redundant generator output",
        }
        messages.append(ToolMessage(name=name, tool_call_id=f"tool{i}", content=json.dumps(result)))
    original = [m.content for m in messages]
    view = [json.loads(m.content) for m in inference_copy(messages)]
    assert sum("delivery_note" in r for r in view) == 1
    assert [r["outputs"] for r in view] == [json.loads(r)["outputs"] for r in original]
    assert all("stdout" not in r for r in view)
    assert [m.content for m in messages] == original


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


def test_semantic_discovery_locks_gaia_selected_release():
    from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks

    gaia = StubGaia(found("error").model_copy(update={"release": "Gaia DR3"}))
    model = ScriptedModel(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "system_load",
                    "id": "scope",
                    "args": {"groups": ["astronomy"], "gaia_release": "DR3"},
                }
            ],
        ),
        AIMessage(content="", tool_calls=[gaia_call(release="DR3")]),
        AIMessage(content="", tool_calls=[gaia_call("different", release="DR4")]),
        AIMessage(content="Gaia DR3 unavailable."),
    )
    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        "Use the third data release",
        system_context=NS(user={"admin": False}, service=NS()),
    )
    token = active_run_hooks.set(hooks)
    try:
        agent = AstroAgent(model, StubSimbad(), Settings(_env_file=None), gaia=gaia)
        agent.converse(
            hooks.goal,
            None,
            tool_catalog=build_turn_tool_catalog(include_agent_tools=True, system_admin=False),
        )
    finally:
        active_run_hooks.reset(token)
    assert [q.release for q in gaia.queries] == ["DR3"]
    assert hooks.last_resume_state["gaia_release"] == "DR3"
    assert hooks.last_resume_state["gaia_locked"] is True


def test_model_declared_offline_constraint_blocks_web_before_execution():
    from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks

    model = ScriptedModel(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "system_load",
                    "id": "scope",
                    "args": {"groups": ["web"], "web_search_allowed": False},
                }
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[{"name": "search_web", "id": "blocked", "args": {"query": "example"}}],
        ),
        AIMessage(content="No web request was sent."),
    )
    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        "Answer from what you already know",
        system_context=NS(user={"admin": False}, service=NS()),
    )
    token = active_run_hooks.set(hooks)
    try:
        agent = AstroAgent(model, StubSimbad(), Settings(_env_file=None))
        agent.converse(
            hooks.goal,
            None,
            tool_catalog=build_turn_tool_catalog(include_agent_tools=True, system_admin=False),
        )
    finally:
        active_run_hooks.reset(token)
    assert hooks.last_resume_state["semantic_no_web"] is True
    receipt = model.messages[-1][-1]
    assert isinstance(receipt, ToolMessage)
    assert json.loads(receipt.content)["code"] == "web_search_disabled"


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


def test_news_citation_marker_is_explicit_and_unverified_home_links_are_not_clickable():
    from astroagent.agent_inference import resolve_news_links

    url = "https://news.google.com/rss/articles/exact?lang=en"
    raw = json.dumps(
        {
            "status": "success",
            "results": [
                {
                    "index": 1,
                    "url": url,
                    "domain": "nasa.gov",
                    "title": "Hubble telescope observation",
                    "direct_fetchable": False,
                },
            ],
        }
    )
    refs = {}
    receipt = inference_copy(
        [ToolMessage(content=raw, tool_call_id="c", name="search_web")], references=refs
    )[0]
    payload = json.loads(receipt.content)
    assert "不代表缺少URL" in payload["note"]
    assert payload["results"][0]["citation"] == "【W1】"
    assert url not in receipt.content
    result = resolve_news_links(
        "Hubble telescope observation：[NASA](https://nasa.gov)",
        refs,
        known_urls={url},
        fallback_count=1,
    )
    assert "[NASA](https://nasa.gov)" not in result
    assert "链接未核实" in result and "未核实原文正文" in result
    assert f"[Hubble telescope observation](<{url}>)" in result
    valid = resolve_news_links("来源【W1】", refs, known_urls={url})
    assert valid == f"来源[nasa.gov](<{url}>)"
