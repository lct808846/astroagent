"""Route collaborative manuscript requests to account-scoped paper tools."""

import pytest

from astroagent.skills import resolve_turn_skills
from astroagent.tool_catalog import build_turn_tool_catalog


@pytest.mark.parametrize(
    "message",
    [
        "帮我查看我最新的协作论文目前写了什么，以及谁在什么时候对哪些文件做了哪些修改。",
        "帮我看看我们的论文写到哪了，最近谁编辑了哪些文件？",
        "Summarize my latest collaborative manuscript and show who edited which files.",
        "请对我的协作论文做一次投稿前确定性体检，检查未定义引文、未定义标签、缺失插图与残留占位符。",
        "Audit my collaborative manuscript for undefined citations and missing figures.",
    ],
)
def test_collaborative_paper_read_routes_to_paper_tools(message):
    catalog = build_turn_tool_catalog(include_paper_collab=True)
    skills, resolution = resolve_turn_skills(
        message,
        available_tool_ids=set(catalog.tool_ids),
        memory_hint="天文文献检索、研究、星团",
    )
    assert [skill.id for skill in skills] == ["paper-scientific-review"]
    assert {"list_collaborative_papers", "inspect_collaborative_paper"} <= set(
        resolution.available_tool_ids
    )


def test_collaborative_paper_read_can_combine_with_explicit_literature_search():
    catalog = build_turn_tool_catalog(include_paper_collab=True)
    skills, _ = resolve_turn_skills(
        "看看我的协作论文写了什么，同时在 ADS 检索双星团文献的摘要和 bibcode。",
        available_tool_ids=set(catalog.tool_ids),
    )
    assert skills[0].id == "paper-scientific-review"
    assert "astronomy-literature-curation" in {skill.id for skill in skills}
