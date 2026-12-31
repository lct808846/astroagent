"""Model-selected scopes and receipt reuse for composite document tasks."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

from langchain_core.messages import AIMessage, ToolMessage
from test_literature_chat import literature
from test_model_response_recovery import ScriptedModel, call, turn

from astroagent.agent import AstroAgent
from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
from astroagent.config import Settings
from astroagent.system_capabilities import Load, visible
from astroagent.tool_catalog import build_turn_tool_catalog
from astroagent.trace_runtime import TraceRecorder


def model_payload(messages, call_id):
    return next(
        json.loads(msg.content)
        for msg in messages
        if isinstance(msg, ToolMessage) and msg.tool_call_id == call_id
    )


def test_narrow_ads_and_four_deliverable_groups_keep_all_tools_and_reduce_catalog():
    catalog = build_turn_tool_catalog(include_agent_tools=True, system_admin=False)
    requested = ["ads_lookup", "documents", "presentations", "spreadsheets"]
    assert Load(groups=requested).groups == requested
    narrow = visible(catalog, "discovery", requested)
    broad = visible(catalog, "discovery", ["library", "files"])
    base = set(visible(catalog, "discovery", []).tool_ids)
    assert set(narrow.tool_ids) == base | {
        "search_ads",
        "explore_ads_citations",
        "create_document",
        "create_presentation",
        "create_spreadsheet",
    }
    assert set(narrow.tool_ids) < set(broad.tool_ids)
    assert not narrow.get("save_literature")
    assert not narrow.get("system_catalog_group")

    # Measure actual model-facing schema serialization (not provider token counts).
    def size(view):
        return len(
            json.dumps(
                view.model_tool_definitions(), ensure_ascii=False, separators=(",", ":")
            ).encode()
        )

    print(f"Composite scope schema UTF-8 bytes: broad={size(broad)}, narrow={size(narrow)}")
    assert size(narrow) < size(broad) * 0.9


def test_four_deliverables_and_ads_execute_after_one_discovery_round(monkeypatch):
    slides = [dict(title=f"Slide {i}") for i in range(1, 4)]
    script = ScriptedModel(
        turn(
            call(
                "system_load",
                "scope",
                groups=["ads_lookup", "documents", "presentations", "spreadsheets"],
                document_pdf_pages=1,
                document_docx_pages=1,
                presentation_pages=3,
            )
        ),
        turn(call("search_ads", "ads", query='title:"Synthetic"')),
        turn(
            call(
                "create_presentation", "ppt", title="Example", filename="test.pptx", slides=slides
            ),
            call(
                "create_document",
                "doc",
                title="Example",
                filename="test.docx",
                format="both",
                sections=[{"heading": "Result", "paragraphs": ["Synthetic research note"]}],
            ),
            call(
                "create_spreadsheet",
                "xls",
                title="Example",
                filename="test.xlsx",
                sheets=[{"name": "papers", "headers": ["bibcode"], "rows": [["synthetic"]]}],
            ),
        ),
        AIMessage(content="四份文件均已生成。"),
    )
    catalogs = []

    def factory(settings, *, tool_catalog, **kwargs):
        catalogs.append(tool_catalog)
        return script

    monkeypatch.setattr("astroagent.agent.create_model", factory)

    def sandbox(tool, args, step_id):
        names = [args["filename"]]
        if tool == "create_document" and args["format"] == "both":
            names.append("test.pdf")
        return {
            "status": "success",
            "verification": {"status": "passed"},
            "outputs": [
                {
                    "artifact_id": name,
                    "path": name,
                    "size_bytes": 42,
                    "download_url": "/api/file/" + name,
                }
                for name in names
            ],
        }

    executor = Mock(side_effect=sandbox)
    ads = Mock()
    ads.search.return_value = literature(abstract="Synthetic abstract", title="Paper")
    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        "检索并生成 PPT、Word、PDF、Excel",
        sandbox_executor=executor,
        system_context=SimpleNamespace(user={"admin": False}, service=SimpleNamespace()),
        artifact_exists_fn=lambda _: True,
    )
    token = active_run_hooks.set(hooks)
    try:
        result = AstroAgent(None, Mock(), Settings(_env_file=None), ads=ads).converse(
            hooks.goal,
            None,
            tool_catalog=build_turn_tool_catalog(include_agent_tools=True, system_admin=False),
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert result.answer == "四份文件均已生成。"
    assert len(script.calls) == 4  # discovery -> retrieval -> generation -> answer
    assert ads.search.call_count == 1
    assert [c.args[0] for c in executor.call_args_list] == [
        "create_presentation",
        "create_document",
        "create_spreadsheet",
    ]
    assert len(catalogs) == 2
    assert hooks.last_resume_state["system_groups"] == [
        "ads_lookup",
        "documents",
        "presentations",
        "spreadsheets",
    ]
    scope = model_payload(script.calls[-1], "scope")
    assert set(scope["loaded"]) == {
        "search_ads",
        "explore_ads_citations",
        "create_presentation",
        "create_document",
        "create_spreadsheet",
    }
    assert scope["active_groups"] == hooks.last_resume_state["system_groups"]
    assert model_payload(script.calls[-1], "ads")["papers"][0]["title"] == "Paper"


def test_explicit_scope_replacement_removes_old_schemas_without_losing_evidence(monkeypatch):
    script = ScriptedModel(
        turn(call("system_load", "scope1", groups=["ads_lookup", "documents"])),
        turn(call("search_ads", "ads", query='title:"Synthetic"')),
        turn(call("system_load", "scope2", groups=["spreadsheets"], replace_existing=True)),
        AIMessage(content="结果仍可引用。"),
    )
    views = []

    def factory(settings, *, tool_catalog, **kwargs):
        views.append(tool_catalog)
        return script

    monkeypatch.setattr("astroagent.agent.create_model", factory)
    ads = Mock()
    ads.search.return_value = literature(title="Paper")
    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        "查询后切换阶段",
        system_context=SimpleNamespace(user={"admin": False}, service=SimpleNamespace()),
    )
    token = active_run_hooks.set(hooks)
    try:
        result = AstroAgent(None, Mock(), Settings(_env_file=None), ads=ads).converse(
            hooks.goal,
            None,
            tool_catalog=build_turn_tool_catalog(include_agent_tools=True, system_admin=False),
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert views[1].get("search_ads") and views[1].get("create_document")
    assert views[-1].get("create_spreadsheet") and not views[-1].get("search_ads")
    assert not views[-1].get("create_document")
    assert model_payload(script.calls[-1], "ads")["papers"][0]["title"] == "Paper"
    assert hooks.last_resume_state["system_groups"] == ["spreadsheets"]


def test_repeated_identical_ads_call_reuses_only_confirmed_evidence_and_preserves_page():
    query = 'title:"Synthetic"'
    model = ScriptedModel(
        turn(call("search_ads", "a", query=query), call("search_ads", "b", query=query, rows=5)),
        turn(call("search_ads", "c", query=query), call("search_ads", "p2", query=query, start=5)),
        AIMessage(content="已获得真实检索结果。"),
    )
    ads = Mock()

    def search(arguments):
        return literature(title="Paper", abstract="a" * 1900).model_copy(
            update={"start": arguments.start, "query": arguments.query}
        )

    ads.search.side_effect = search
    trace = TraceRecorder(conversation_id="c", turn_id="t")
    events = []
    hooks = AgentRunHooks("r", "c", None, "agent", "进行两页检索")
    token = active_run_hooks.set(hooks)
    try:
        result = AstroAgent(model, Mock(), Settings(_env_file=None), ads=ads).converse(
            hooks.goal, None, trace_recorder=trace, on_event=events.append
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert ads.search.call_count == 2
    assert [item.args[0].start for item in ads.search.call_args_list] == [0, 5]
    assert len([s for s in trace.spans if s.kind == "tool_ads"]) == 2
    first = model_payload(model.calls[-1], "a")
    for cid in ("b", "c"):
        receipt = model_payload(model.calls[-1], cid)
        assert receipt["reused_from_turn"] and receipt["previous_tool_call_id"] == "a"
        assert receipt["status"] == "success" and receipt["returned_count"] == 1
        assert "papers" not in receipt
        assert len(json.dumps(receipt, ensure_ascii=False)) < len(
            json.dumps(first, ensure_ascii=False)
        )
    assert model_payload(model.calls[-1], "p2")["start"] == 5
    assert len([e for e in events if "已复用相同 ADS" in str(e.get("result_summary"))]) == 2


def test_ads_error_is_not_treated_as_confirmed_cache():
    query = 'title:"Synthetic"'
    model = ScriptedModel(
        turn(call("search_ads", "failed", query=query)),
        turn(call("search_ads", "retry", query=query)),
        AIMessage(content="第二次查询已成功。"),
    )
    ads = Mock()
    ads.search.side_effect = [literature(status="error"), literature(title="Paper")]
    hooks = AgentRunHooks("r", "c", None, "agent", "查询")
    token = active_run_hooks.set(hooks)
    try:
        result = AstroAgent(model, Mock(), Settings(_env_file=None), ads=ads).converse(
            hooks.goal, None
        )
    finally:
        active_run_hooks.reset(token)
    assert ads.search.call_count == 2
    assert result.status == "partial"  # keep the earlier failure visible, not silently erase it
    assert model_payload(model.calls[-1], "failed")["status"] == "error"
    assert model_payload(model.calls[-1], "retry")["papers"][0]["title"] == "Paper"


def test_resume_reuses_paired_ads_receipt_without_new_network_or_duplicate_batch():
    query = 'title:"Synthetic"'
    model = ScriptedModel(
        turn(call("search_ads", "before", query=query)), AIMessage(content="已查询。")
    )
    ads = Mock()
    ads.search.return_value = literature(title="Paper")
    hooks = AgentRunHooks("r", "c", None, "agent", "查询")
    token = active_run_hooks.set(hooks)
    try:
        AstroAgent(model, Mock(), Settings(_env_file=None), ads=ads).converse(hooks.goal, None)
    finally:
        active_run_hooks.reset(token)
    checkpoint = hooks.last_resume_state
    assert len(checkpoint["results"]) == 1
    assert ads.search.call_count == 1
    resume_model = ScriptedModel(
        turn(call("search_ads", "after", query=query)), AIMessage(content="继续完成。")
    )
    resumed_hooks = AgentRunHooks("r", "c", None, "agent", "查询", initial_resume_state=checkpoint)
    token = active_run_hooks.set(resumed_hooks)
    try:
        result = AstroAgent(resume_model, Mock(), Settings(_env_file=None), ads=ads).converse(
            hooks.goal, None
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert ads.search.call_count == 1
    assert len(resumed_hooks.last_resume_state["results"]) == 1
    assert model_payload(resume_model.calls[-1], "before")["papers"][0]["title"] == "Paper"
    assert model_payload(resume_model.calls[-1], "after")["previous_tool_call_id"] == "before"


def test_ads_cache_does_not_leak_between_distinct_runs_even_on_one_agent():
    query = 'title:"Synthetic"'
    model = ScriptedModel(
        turn(call("search_ads", "same", query=query)),
        AIMessage(content="查询一。"),
        turn(call("search_ads", "same", query=query)),
        AIMessage(content="查询二。"),
    )
    ads = Mock()
    ads.search.side_effect = [literature(title="Run A"), literature(title="Run B")]
    agent = AstroAgent(model, Mock(), Settings(_env_file=None), ads=ads)
    for run_id in ("r1", "r2"):
        hooks = AgentRunHooks(run_id, run_id, None, "agent", "查询")
        token = active_run_hooks.set(hooks)
        try:
            assert agent.converse(hooks.goal, None).status == "success"
        finally:
            active_run_hooks.reset(token)
    assert ads.search.call_count == 2
    assert model_payload(model.calls[1], "same")["papers"][0]["title"] == "Run A"
    assert model_payload(model.calls[3], "same")["papers"][0]["title"] == "Run B"


def test_user_supplement_can_request_fresh_ads_data():
    query = 'title:"Synthetic"'
    model = ScriptedModel(
        turn(call("search_ads", "old", query=query)),
        turn(call("search_ads", "fresh", query=query)),
        AIMessage(content="已再次查询。"),
    )
    ads = Mock()
    ads.search.side_effect = [literature(title="Old"), literature(title="Fresh")]
    hooks = AgentRunHooks("r", "c", None, "agent", "查询")
    sent = False

    def event_received(event):
        nonlocal sent
        if event["type"] == "step_completed" and not sent:
            sent = True
            hooks.add_instruction("请重新取得最新资料")

    token = active_run_hooks.set(hooks)
    try:
        result = AstroAgent(model, Mock(), Settings(_env_file=None), ads=ads).converse(
            hooks.goal, None, on_event=event_received
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert ads.search.call_count == 2
    assert model_payload(model.calls[-1], "fresh")["papers"][0]["title"] == "Fresh"


def test_resume_preserves_cache_invalidation_from_supplied_revision():
    query = 'title:"Synthetic"'
    model = ScriptedModel(
        turn(call("search_ads", "before", query=query)), AIMessage(content="已查询。")
    )
    ads = Mock()
    ads.search.side_effect = [literature(title="Old"), literature(title="Latest")]
    hooks = AgentRunHooks("r", "c", None, "agent", "查询")
    token = active_run_hooks.set(hooks)
    try:
        AstroAgent(model, Mock(), Settings(_env_file=None), ads=ads).converse(hooks.goal, None)
    finally:
        active_run_hooks.reset(token)
    checkpoint = hooks.last_resume_state
    checkpoint["messages"].append(
        {"type": "human", "content": "用户中途补充/修订指令（系统已单独安排即时回应）:\n请重查"}
    )
    resume_model = ScriptedModel(
        turn(call("search_ads", "after", query=query)), AIMessage(content="已重新查询。")
    )
    resumed_hooks = AgentRunHooks("r", "c", None, "agent", "查询", initial_resume_state=checkpoint)
    token = active_run_hooks.set(resumed_hooks)
    try:
        result = AstroAgent(resume_model, Mock(), Settings(_env_file=None), ads=ads).converse(
            hooks.goal, None
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert ads.search.call_count == 2
    assert model_payload(resume_model.calls[-1], "after")["papers"][0]["title"] == "Latest"


def test_ready_news_digest_must_not_finish_before_independent_spreadsheet(monkeypatch):
    from datetime import UTC, datetime

    from astroagent.source_schemas import Source

    urls = ["https://example.test/article1", "https://example.org/article2"]
    web = Mock()
    rows = [
        {"url": url, "title": f"News {i}", "published_at": "2026-12-31", "direct_fetchable": True}
        for i, url in enumerate(urls)
    ]
    sources = [Source(name="Web", url=u, retrieved_at=datetime.now(UTC)) for u in urls]
    web.search.return_value = {"status": "success", "results": rows}, sources
    web.fetch_page.side_effect = lambda q: (
        {
            "status": "success",
            "url": str(q.url),
            "title": f"News {urls.index(str(q.url))}",
            "content": "Verified content",
            "published_at": "2026-12-31",
        },
        [],
    )
    script = ScriptedModel(
        turn(
            call(
                "system_load",
                "scope",
                groups=["web", "spreadsheets"],
                recent_news=True,
                news_digest_count=2,
            )
        ),
        turn(call("search_web", "search", query="astronomy news")),
        turn(*(call("fetch_web_page", f"read{i}", url=u) for i, u in enumerate(urls))),
        turn(
            call(
                "create_spreadsheet",
                "xls",
                title="QA",
                filename="QA_研究院.xlsx",
                sheets=[
                    {"name": "数据", "headers": ["id"], "rows": [[1]]},
                    {"name": "摘要", "headers": ["count"], "rows": [[1]]},
                ],
            )
        ),
        AIMessage(content="新闻核实完成，表格已生成。"),
    )
    monkeypatch.setattr("astroagent.agent.create_model", lambda *a, **kw: script)
    executor = Mock(
        return_value={
            "status": "success",
            "verification": {"status": "passed"},
            "outputs": [
                {
                    "artifact_id": "xlsx",
                    "path": "QA_研究院.xlsx",
                    "size_bytes": 42,
                    "download_url": "/api/file/xlsx",
                }
            ],
        }
    )
    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        "新闻和独立Excel",
        sandbox_executor=executor,
        system_context=SimpleNamespace(user={"admin": False}, service=SimpleNamespace()),
        artifact_exists_fn=lambda _: True,
    )
    token = active_run_hooks.set(hooks)
    try:
        result = AstroAgent(None, Mock(), Settings(_env_file=None), web_search=web).converse(
            hooks.goal,
            None,
            tool_catalog=build_turn_tool_catalog(include_agent_tools=True, system_admin=False),
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    assert "表格已生成" in result.answer
    assert executor.call_count == 1
    assert web.search.call_count == 1
    assert web.fetch_page.call_count == 2
    assert len(script.calls) == 5
