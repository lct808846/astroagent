"""The workbench lets the same model choose among eligible tools."""

from astroagent.skill_schemas import SkillPreferences
from astroagent.skills import resolve_workbench_tool_selection
from astroagent.tool_catalog import build_turn_tool_catalog


def test_model_selection_can_combine_account_papers_and_ads():
    catalog = build_turn_tool_catalog(include_paper_collab=True)
    skills, resolution = resolve_workbench_tool_selection(
        available_tool_ids=set(catalog.tool_ids),
    )
    assert skills == ()
    assert resolution.selection_mode == "auto"
    assert resolution.skill_id is None
    assert {"list_collaborative_papers", "inspect_collaborative_paper", "search_ads"} <= set(
        catalog.tool_ids
    )
    assert "save_literature" not in catalog.tool_ids


def test_model_selection_does_not_expose_unavailable_paper_tools():
    catalog = build_turn_tool_catalog(include_paper_collab=False)
    skills, _ = resolve_workbench_tool_selection(available_tool_ids=set(catalog.tool_ids))
    assert not skills
    assert "inspect_collaborative_paper" not in catalog.tool_ids
    assert "prepare_paper_handoff" not in catalog.tool_ids


def test_manual_skill_stays_scoped():
    base = build_turn_tool_catalog(include_paper_collab=True)
    skills, resolution = resolve_workbench_tool_selection(
        requested_skill_id="astronomy-literature-curation",
        available_tool_ids=set(base.tool_ids),
    )
    assert [skill.id for skill in skills] == ["astronomy-literature-curation"]
    assert resolution.selection_mode == "explicit"
    active = build_turn_tool_catalog(
        include_paper_collab=True,
        skill_allowed_tools=list(resolution.available_tool_ids),
    )
    assert "search_ads" in active.tool_ids
    assert "inspect_collaborative_paper" not in active.tool_ids


def test_manual_opt_out_and_disabled_skills_still_apply():
    available = set(build_turn_tool_catalog(include_paper_collab=True).tool_ids)
    for requested, prefs in (
        ("none", SkillPreferences()),
        (
            "paper-scientific-review",
            SkillPreferences(disabled_skill_ids=["paper-scientific-review"]),
        ),
    ):
        skills, resolution = resolve_workbench_tool_selection(
            requested_skill_id=requested,
            preferences=prefs,
            available_tool_ids=available,
        )
        assert not skills
        assert resolution.selection_mode == "disabled"


def test_conversation_sends_paper_and_ads_tools_in_first_model_call(tmp_path, monkeypatch):
    from uuid import uuid4

    from langchain_core.messages import AIMessage

    from astroagent import agent as agent_module
    from astroagent.agent import AstroAgent
    from astroagent.config import LocalSettings, Settings
    from astroagent.conversation_schemas import TurnRequest
    from astroagent.conversation_service import ConversationService
    from astroagent.conversations import ConversationRepository
    from astroagent.simbad import SimbadService

    chosen_ids = []
    model_calls = []
    executed = []
    paper_id = str(uuid4())

    class FakeModel:
        def invoke(self, messages):
            model_calls.append(messages)
            if len(model_calls) == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"id": "paper-list", "name": "list_collaborative_papers", "args": {}},
                        {
                            "id": "paper-audit",
                            "name": "inspect_collaborative_paper",
                            "args": {"paper_id": paper_id, "focus": "audit"},
                        },
                    ],
                )
            return AIMessage(content="已完成测试稿的投稿前检查。")

    def create_fake_model(_settings, *, include_literature_save, tool_catalog):
        chosen_ids.extend(tool_catalog.tool_ids)
        return FakeModel()

    class FixturePaperAgent:
        def run(self, name, arguments, cards):
            executed.append(name)
            return {"status": "ok", "paper_id": paper_id, "issues": {}}, None

    monkeypatch.setattr(agent_module, "create_model", create_fake_model)
    repository = ConversationRepository(LocalSettings(data_dir=tmp_path, database_url=""))
    repository.initialize()
    try:
        service = ConversationService(repository)
        service.paper_agent = FixturePaperAgent()
        conversation = repository.create("投稿检查测试")
        request = TurnRequest(
            message="请对我的协作论文做一次投稿前体检，检查未定义引文，再从 ADS 检索相关文献。",
            client_request_id=str(uuid4()),
            expected_revision=0,
        )
        turn, status = service.submit(
            conversation["id"],
            request,
            lambda: AstroAgent(None, SimbadService(), Settings(deepseek_api_key="synthetic-key")),
        )

        assert status == 200 and turn.execution_status == "completed"
        assert turn.skill_resolution is not None and turn.skill_resolution.skill_id is None
        assert {"search_ads", "list_collaborative_papers", "inspect_collaborative_paper"} <= set(
            chosen_ids
        )
        assert executed == ["list_collaborative_papers", "inspect_collaborative_paper"]
        # Initial model call plus tool-result synthesis, no classifier.
        assert len(model_calls) == 2
    finally:
        repository.close()
