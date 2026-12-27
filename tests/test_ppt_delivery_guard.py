from unittest.mock import Mock

from langchain_core.messages import AIMessage

from astroagent.agent import AstroAgent
from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
from astroagent.config import Settings
from astroagent.tool_catalog import build_turn_tool_catalog


def run_ppt(message, replies, *, outputs=(), web=None, verification=None, artifact_exists=None):
    model = Mock()
    model.invoke.side_effect = replies
    executor = Mock(
        return_value={
            "status": "success",
            "outputs": outputs,
            "verification": verification or {},
        }
    )
    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        message,
        sandbox_executor=executor,
        artifact_exists_fn=artifact_exists,
    )
    token = active_run_hooks.set(hooks)
    try:
        agent = AstroAgent(model, Mock(), Settings(_env_file=None), web_search=web)
        response = agent._run(
            message, tool_catalog=build_turn_tool_catalog(include_agent_tools=True)
        )
        return response, model, executor
    finally:
        active_run_hooks.reset(token)


def make_slides():
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "create_presentation",
                "id": "make-ppt",
                "args": {
                    "title": "月球介绍",
                    "slides": [{"title": "月球介绍", "layout": "title"}] * 10,
                },
            }
        ],
    )


def test_text_only_ppt_completion_is_retried_then_returns_file_result():
    response, model, executor = run_ppt(
        "做一份介绍月亮的10页左右ppt",
        [AIMessage(content="核实完毕"), make_slides(), AIMessage(content="已生成 PowerPoint。")],
        outputs=(
            {"path": "results/moon.pptx", "download_url": "/artifact/moon", "size_bytes": 500},
        ),
    )
    assert response.status == "success"
    assert model.invoke.call_count == 3
    assert executor.call_count == 1
    assert len(executor.call_args.args[1]["slides"]) == 10


def test_followup_cannot_claim_file_if_sandbox_only_produced_preview():
    response, _, _ = run_ppt(
        "ppt呢？",
        [AIMessage(content="已完成"), make_slides(), AIMessage(content="已完成")],
        outputs=({"path": "figures/slide.png", "download_url": "/image", "size_bytes": 500},),
    )
    assert response.status == "partial"
    assert "尚未生成可下载的 PowerPoint" in response.answer


def test_ppt_research_can_exceed_two_searches_and_still_deliver():
    web = Mock()
    web.search.return_value = {"status": "success", "results": []}, []
    searches = [
        AIMessage(
            content="",
            tool_calls=[
                {"name": "search_web", "id": f"search-{i}", "args": {"query": f"moon topic {i}"}}
            ],
        )
        for i in range(4)
    ]
    response, _, executor = run_ppt(
        "生成月球主题的 PPT，核实多个来源",
        [*searches, make_slides(), AIMessage(content="已生成 PowerPoint。")],
        web=web,
        outputs=(
            {"path": "results/moon.pptx", "download_url": "/artifact/moon", "size_bytes": 500},
        ),
    )
    assert response.status == "success"
    assert web.search.call_count == 4
    assert executor.call_count == 1


def test_exact_slide_count_is_corrected_before_rendering():
    wrong = make_slides()
    right = make_slides()
    right.tool_calls[0]["id"] = "correct-count"
    right.tool_calls[0]["args"]["slides"] = right.tool_calls[0]["args"]["slides"][:4]
    response, _, executor = run_ppt(
        "制作一份4页PPT介绍月亮",
        [wrong, right, AIMessage(content="已生成4页。")],
        outputs=(
            {"path": "results/moon.pptx", "download_url": "/artifact/moon", "size_bytes": 500},
        ),
    )
    assert response.status == "success"
    assert executor.call_count == 1
    assert len(executor.call_args.args[1]["slides"]) == 4


def test_verified_unchanged_ppt_is_reused_in_same_turn():
    first = make_slides()
    repeated = make_slides()
    repeated.tool_calls[0]["id"] = "repeat-ppt"
    response, _, executor = run_ppt(
        "制作10页PPT，不要只给大纲",
        [first, repeated, AIMessage(content="已生成PPT。")],
        outputs=(
            {
                "path": "results/moon.pptx",
                "download_url": "/artifact/moon",
                "size_bytes": 500,
                "artifact_id": "existing",
            },
        ),
        verification={"status": "passed"},
        artifact_exists=lambda aid: aid == "existing",
    )
    assert response.status == "success"
    assert executor.call_count == 1


def test_revised_ppt_is_not_suppressed_by_same_turn_cache():
    first = make_slides()
    revised = make_slides()
    revised.tool_calls[0]["id"] = "revised-ppt"
    revised.tool_calls[0]["args"]["title"] = "更新后的标题"
    _, _, executor = run_ppt(
        "制作10页PPT",
        [first, revised, AIMessage(content="已更新。")],
        outputs=(
            {
                "path": "results/moon.pptx",
                "download_url": "/artifact/moon",
                "size_bytes": 500,
                "artifact_id": "existing",
            },
        ),
        verification={"status": "passed"},
        artifact_exists=lambda aid: aid == "existing",
    )
    assert executor.call_count == 2
