"""Model-selected Gaia scope keeps measurements and provenance without the full workflow prompt."""

import json
from types import SimpleNamespace as NS

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from test_chat import ScriptedModel, StubSimbad
from test_gaia_chat import StubGaia, found, gaia_call

from astroagent.agent import GAIA_LOOKUP_PROMPT, SYSTEM_PROMPT, AstroAgent
from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
from astroagent.config import Settings
from astroagent.system_capabilities import Load, visible
from astroagent.tool_catalog import build_turn_tool_catalog


def _run(group, release):
    result = found().model_copy(update={"release": f"Gaia {release}"})
    gaia = StubGaia(result)
    model = ScriptedModel(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "system_load",
                    "id": "scope",
                    "args": {"groups": [group], "gaia_release": release},
                }
            ],
        ),
        AIMessage(content="", tool_calls=[gaia_call(release=release)]),
        AIMessage(content="Query complete."),
    )
    hooks = AgentRunHooks(
        "r",
        "c",
        None,
        "agent",
        f"Query this source in {release}",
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
    return model, gaia, hooks


@pytest.mark.parametrize("release", ["DR3", "DR4"])
def test_narrow_model_selected_gaia_scope_preserves_release_and_receipt(release):
    catalog = build_turn_tool_catalog(include_agent_tools=True, system_admin=False)
    narrow = visible(catalog, "discovery", ["gaia_lookup"])
    broad = visible(catalog, "discovery", ["astronomy"])
    assert Load(groups=["gaia_lookup"]).groups == ["gaia_lookup"]
    assert set(narrow.tool_ids) < set(broad.tool_ids)
    assert narrow.get("query_gaia") is broad.get("query_gaia")
    assert narrow.get("query_simbad") is broad.get("query_simbad")
    assert not narrow.get("query_vizier")
    assert len(json.dumps(narrow.model_tool_definitions())) < len(
        json.dumps(broad.model_tool_definitions())
    )

    model, gaia, hooks = _run("gaia_lookup", release)
    baseline, _, _ = _run("astronomy", release)
    assert [q.release for q in gaia.queries] == [release]
    assert hooks.last_resume_state["gaia_release"] == release
    assert len(model.messages) == len(baseline.messages) == 3
    assert GAIA_LOOKUP_PROMPT in model.messages[1][0].content
    assert SYSTEM_PROMPT not in model.messages[1][0].content
    assert SYSTEM_PROMPT in baseline.messages[1][0].content
    assert sum(len(round_[0].content) for round_ in model.messages) < (
        sum(len(round_[0].content) for round_ in baseline.messages) * 0.5
    )
    receipt = next(
        msg
        for msg in model.messages[-1]
        if isinstance(msg, ToolMessage) and msg.name == "query_gaia"
    )
    raw = json.loads(receipt.content)
    assert raw["release"] == f"Gaia {release}"
    assert raw["source"]["url"] and raw["data"][0]["source_id"]
