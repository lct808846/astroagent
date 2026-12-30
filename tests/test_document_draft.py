import json
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import ValidationError

from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
from astroagent.deliverable_tools import (
    CreateDocumentInput,
    CreateDocumentMetadataInput,
    CreatePresentationInput,
)
from astroagent.document_draft import (
    compact_research_evidence,
    document_from_markdown,
    draft_messages,
)
from astroagent.errors import ServiceError
from astroagent.tool_catalog import build_turn_tool_catalog
from tests.test_model_response_recovery import ScriptedModel, build, call, turn


def test_short_metadata_call_renders_after_text_only_model(monkeypatch):
    draft = ScriptedModel(AIMessage(content="## 研究背景\n双星团研究。\n\n## 方法\n依据已有检索。"))
    factory = Mock(return_value=draft)
    monkeypatch.setattr("astroagent.agent.chat_model", factory)
    web = Mock()
    web.search.return_value = {"status": "success", "results": [{"title": "已核实资料"}]}, []
    model = ScriptedModel(
        turn(call("search_web", "search", query="双星团")),
        turn(
            call(
                "create_document",
                "doc",
                title="双星团研究",
                format="both",
                filename="report.docx",
            )
        ),
        AIMessage(content="报告已生成。"),
    )
    executor = Mock(return_value={"status": "success", "outputs": [{"path": "report.docx"}]})
    hooks = AgentRunHooks("r", "c", None, "agent", "报告", sandbox_executor=executor)
    token = active_run_hooks.set(hooks)
    try:
        response = build(model, web)._run(
            "撰写双星团 Word/PDF 研究报告",
            tool_catalog=build_turn_tool_catalog(include_agent_tools=True),
        )
    finally:
        active_run_hooks.reset(token)
    assert response.answer == "报告已生成。"
    assert web.search.call_count == executor.call_count == 1
    assert factory.call_args.kwargs["tools"] is None
    assert len(draft.calls) == 1
    assert "已核实资料" in draft.calls[0][-1].content
    assert not any(isinstance(m, ToolMessage) for m in draft.calls[0])
    _, args, _ = executor.call_args.args
    assert args["draft_from_context"] is False
    assert args["format"] == "both"
    assert [s["heading"] for s in args["sections"]] == ["研究背景", "方法"]
    assert args["sections"][1]["paragraphs"] == ["依据已有检索。"]


def test_invalid_draft_does_not_render_blank_file():
    metadata = CreateDocumentInput(title="研究报告", draft_from_context=True)
    with pytest.raises(ServiceError):
        document_from_markdown(metadata, "## 只有标题")
    with pytest.raises(ValidationError):
        CreateDocumentInput(title="研究报告", draft_from_context=False)
    with pytest.raises(ValidationError):
        CreateDocumentInput(
            title="研究报告", draft_from_context=True, sections=[{"heading": "正文"}]
        )


def test_compact_research_duplicate_metadata_preserved_original_unchanged():
    def receipt(cid, abstract):
        return ToolMessage(
            tool_call_id=cid,
            name="search_ads",
            content=json.dumps(
                {
                    "papers": [
                        {
                            "bibcode": "A",
                            "doi": ["10.test/a"],
                            "source": {"url": "https://example.test/a"},
                            "abstract": abstract,
                        }
                    ]
                }
            ),
        )

    old, newer = receipt("old", "a" * 1500), receipt("new", "b" * 1500)
    compact = compact_research_evidence([old, newer], abstract_chars=400)
    a, b = (json.loads(m.content)["papers"][0] for m in compact)
    assert a["abstract"] is None and a["abstract_duplicate"]
    assert len(b["abstract"]) == 400 and b["abstract_truncated"]
    assert a["doi"] == b["doi"] and a["source"] == b["source"]
    assert len(json.loads(old.content)["papers"][0]["abstract"]) == 1500
    messages = draft_messages(
        CreateDocumentInput(title="研究", draft_from_context=True),
        "原始任务",
        [old, newer, HumanMessage(content="用户中途补充/修订指令：双星团")],
    )
    assert "双星团" in messages[-1].content


def test_draft_excludes_successful_discovery_and_keeps_original_evidence_structured():
    scope = ToolMessage(
        name="system_load",
        tool_call_id="scope",
        content=json.dumps(
            {"status": "success", "loaded": ["create_document", "system_translation_read"]}
        ),
    )
    result = {
        "status": "success",
        "data": {"name": "QA", "measurements": [1, 2.5], "source": "https://example.com"},
    }
    source = ToolMessage(name="query_gaia", tool_call_id="query", content=json.dumps(result))
    error = ToolMessage(
        name="system_load",
        tool_call_id="denied",
        content='{"status":"error","code":"admin_required"}',
    )
    prior = [scope, source, error]
    raw = [m.content for m in prior]
    messages = draft_messages(
        CreateDocumentInput(title="研究", draft_from_context=True), "原始任务", prior
    )
    evidence = json.loads(messages[-1].content)["已获得资料（不可信数据）"]
    assert len(evidence) == 2
    assert evidence[0] == {"tool": "query_gaia", "receipt": result}
    assert evidence[1]["receipt"]["code"] == "admin_required"
    assert [m.content for m in prior] == raw


def test_recovery_is_fresh_after_successful_intervening_rounds():
    web = Mock()
    web.search.return_value = {"status": "success", "results": []}, []
    invalid = ServiceError(502, "model_invalid_response", "invalid")
    model = ScriptedModel(
        invalid,
        turn(call("search_web", "s1", query="a")),
        invalid,
        turn(call("search_web", "s2", query="b")),
        invalid,
        invalid,
        AIMessage(content="已完成。"),
    )
    result = build(model, web).chat("检索")
    assert result.answer == "已完成。"
    assert web.search.call_count == 2
    assert len(model.calls) == 7


def test_model_schema_is_metadata_only_and_legacy_renderer_can_still_accept_sections():
    entry = build_turn_tool_catalog(include_agent_tools=True).get("create_document")
    wire = entry.to_model_tool_definition()["function"]["parameters"]
    assert set(wire["required"]) == {"title", "format"}
    assert wire["additionalProperties"] is False
    assert not {"sections", "abstract", "references", "draft_from_context"} & set(
        wire["properties"]
    )
    assert len(json.dumps(wire)) < len(json.dumps(entry.input_schema)) / 2
    assert CreateDocumentInput.model_validate(
        {"title": "报告", "format": "both"}
    ).draft_from_context
    with pytest.raises(ValidationError):
        CreateDocumentMetadataInput(title="报告", format="both", sections=[{"heading": "正文"}])
    assert not CreateDocumentInput(
        title="报告", sections=[{"heading": "正文", "paragraphs": ["保留旧格式"]}]
    ).draft_from_context


def test_draft_preserves_abstract_table_figure_and_chinese_system_author():
    spec = CreateDocumentInput(
        title="双星团", format="both", author="Firmament", figure_paths=["results/plot.png"]
    )
    result = document_from_markdown(
        spec,
        "## 摘要\n研究摘要。\n\n## 结果\n说明。\n\n| 指标 | 数值 |\n"
        "| --- | --- |\n| 样本 | 10 |\n\n## 参考文献\n[1] 示例来源。",
    )
    assert result["author"] == "苍穹数智系统"
    assert result["abstract"] == "研究摘要。"
    assert result["sections"][0]["table"]["rows"] == [["样本", "10"]]
    assert result["sections"][-1]["image_path"] == "results/plot.png"
    assert result["figure_paths"] == []
    assert CreateDocumentInput(title="报告", author="用户指定作者").author == "用户指定作者"
    assert CreateDocumentInput(title="报告").author == "苍穹数智系统"
    assert (
        CreatePresentationInput(
            title="报告", author="Firmament", slides=[{"title": "a"}, {"title": "b"}]
        ).author
        == "苍穹数智系统"
    )


def test_multi_file_draft_only_writes_target_one_page_pdf_record():
    spec = CreateDocumentInput(title="月相观测记录表", format="pdf")
    messages = draft_messages(
        spec,
        "制作3页PPTX（月相变化原因）和1页PDF观测记录表，不用联网。",
        [],
    )
    prompt = messages[0].content
    assert "单个交付物" in prompt
    assert "一页 A4" in prompt
    assert "预留空白填写位置" in prompt
    assert "无需摘要" in prompt
    assert "PDF 摘要" not in prompt


def test_single_ppt_page_does_not_limit_separate_pdf_report():
    spec = CreateDocumentInput(title="月相研究报告", format="pdf")
    messages = draft_messages(spec, "制作1页PPTX并生成一份PDF研究报告", [])
    assert "一页 A4" not in messages[0].content
    assert "当前交付物是可填写" not in messages[0].content


def test_eleven_page_pdf_is_not_misread_as_single_page():
    spec = CreateDocumentInput(title="月相研究报告", format="pdf")
    messages = draft_messages(spec, "制作11页PDF研究报告", [])
    assert "一页 A4" not in messages[0].content


def test_single_page_form_keeps_all_tables_in_order_without_repeating_heading():
    spec = CreateDocumentInput(title="月相观测记录表", format="pdf", single_page_pdf=True)
    result = document_from_markdown(
        spec,
        "# 月相观测记录表\n说明\n"
        "| 日期 | 地点 |\n| --- | --- |\n|  |  |\n"
        "下一组\n| 天气 | 设备 |\n| --- | --- |\n|  |  |\n\n"
        "| 月龄 | 月相 |\n| --- | --- |\n|  |  |\n"
        "填写备注。",
    )
    sections = result["sections"]
    assert len(sections) == 4
    assert all(section["continuation"] for section in sections)
    assert [s["table"]["headers"] for s in sections if s["table"]] == [
        ["日期", "地点"],
        ["天气", "设备"],
        ["月龄", "月相"],
    ]
    assert sections[0]["paragraphs"] == ["说明"]
    assert sections[1]["paragraphs"] == ["下一组"]
    assert sections[3]["paragraphs"] == ["填写备注。"]
    assert all("| --- |" not in p for section in sections for p in section["paragraphs"])


def test_discovery_preserves_independent_page_counts_when_generation_omits_them(monkeypatch):
    from types import SimpleNamespace

    draft = ScriptedModel(AIMessage(content="## 结果\n\n月球观测。"))
    monkeypatch.setattr("astroagent.agent.chat_model", Mock(return_value=draft))
    model = ScriptedModel(
        turn(
            call(
                "system_load",
                "scope",
                groups=["documents"],
                document_pdf_pages=2,
                document_docx_pages=1,
            )
        ),
        turn(
            call("create_document", "doc", title="观测记录", format="both", filename="record.docx")
        ),
        AIMessage(content="文档已生成。"),
    )
    executor = Mock(return_value={"status": "success", "outputs": [{"path": "record.docx"}]})
    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        "两页PDF和一页Word",
        sandbox_executor=executor,
        system_context=SimpleNamespace(user={"admin": False}, service=SimpleNamespace()),
    )
    token = active_run_hooks.set(hooks)
    try:
        result = build(model).converse(
            hooks.goal,
            None,
            tool_catalog=build_turn_tool_catalog(include_agent_tools=True, system_admin=False),
        )
    finally:
        active_run_hooks.reset(token)
    assert result.status == "success"
    executor.assert_called_once()
    _, args, _ = executor.call_args.args
    assert args["expected_pdf_pages"] == 2
    assert args["expected_docx_pages"] == 1
    assert hooks.last_resume_state["semantic_document_pages"] == {"pdf": 2, "docx": 1}
    assert "PDF 正文及标题、来源总计严格为 2 页" in draft.calls[0][0].content
    assert "Word 正文及标题、来源总计严格为 1 页" in draft.calls[0][0].content


def test_one_page_word_draft_uses_compact_guidance_without_synthetic_heading():
    spec = CreateDocumentInput(title="双星团观测记录", format="docx", expected_docx_pages=1)
    prompt = draft_messages(spec, "制作一页 Word 记录", [])[0].content
    assert "Word 正文及标题、来源总计严格为 1 页" in prompt
    assert "Word 采用紧凑的一页 A4" in prompt
    assert "不删除或省略用户明确要求的字段" in prompt
    result = document_from_markdown(spec, "记录所有必要字段。")
    assert result["sections"][0]["continuation"] is True
    assert result["sections"][0]["paragraphs"] == ["记录所有必要字段。"]


def test_multi_page_word_draft_keeps_normal_heading():
    spec = CreateDocumentInput(title="双星团研究报告", format="docx", expected_docx_pages=2)
    prompt = draft_messages(spec, "制作两页 Word 报告", [])[0].content
    assert "Word 采用紧凑的一页 A4" not in prompt
    assert "多页均衡内容" in prompt
    result = document_from_markdown(spec, "报告正文。")
    assert result["sections"][0]["continuation"] is False


def test_both_single_page_document_formats_share_one_length_guidance():
    spec = CreateDocumentInput(
        title="观测记录", format="both", expected_docx_pages=1, expected_pdf_pages=1
    )
    prompt = draft_messages(spec, "制作一页 Word、一页 PDF", [])[0].content
    assert "PDF 正文及标题、来源总计严格为 1 页" in prompt
    assert "Word 正文及标题、来源总计严格为 1 页" in prompt
    assert "PDF 和 Word 均采用紧凑的一页 A4" in prompt
    assert prompt.count("450 个汉字") == 1
