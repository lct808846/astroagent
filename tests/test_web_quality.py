from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from astroagent.agent import AstroAgent
from astroagent.config import Settings
from astroagent.errors import ServiceError
from astroagent.source_schemas import Source
from astroagent.web_search import (
    WebFetchQuery,
    WebSearchQuery,
    WebSearchService,
    _clean_html_to_text,
)


def search_with(items, query):
    web = WebSearchService(SimpleNamespace())
    web._search_zero_key_smart = Mock(return_value=(items, "offline"))
    return web.search(query)


def test_filters_low_quality_rows_before_sources_are_built():
    matches, sources = search_with(
        [
            {
                "url": "https://www.xnxx.com./archive",
                "title": "Roman telescope",
                "domain": "nasa.gov",
            },
            {
                "url": "https://news.google.com/rss/articles/example",
                "title": "Roman telescope",
                "domain": "sub.xhamster.com",
            },
            {"url": "https://an-example.test/page", "title": "Cake recipes for dinner"},
            {"url": "https://science.nasa.gov/roman/", "title": "Roman telescope image"},
        ],
        WebSearchQuery(query="Roman telescope astronomy news", freshness="week"),
    )
    assert [r["url"] for r in matches["results"]] == ["https://science.nasa.gov/roman/"]
    assert [r.url for r in sources] == ["https://science.nasa.gov/roman/"]


def test_enforces_inline_site_as_host_not_substring():
    matches, _ = search_with(
        [
            {"url": "https://science.nasa.gov/roman/", "title": "Roman telescope"},
            {"url": "https://nasa.gov.example.test/roman/", "title": "Roman telescope"},
            {"url": "https://example.test/nasa.gov/roman/", "title": "Roman telescope"},
            {
                "url": "https://news.google.com/rss/articles/example",
                "title": "Roman telescope",
                "domain": "nasa.gov",
            },
        ],
        WebSearchQuery(query="site:nasa.gov Roman telescope"),
    )
    assert [r["url"] for r in matches["results"]] == ["https://science.nasa.gov/roman/"]


def test_blocked_fetch_has_no_clickable_url():
    web = WebSearchService(SimpleNamespace())
    out, sources = web.fetch_page(WebFetchQuery(url="https://sub.xvideos.com/item"))
    assert out["code"] == "web_fetch_blocked"
    assert out["url"] == ""
    assert sources == []


def test_publication_date_comes_from_markup_not_clock_or_article_text():
    _, _, _, day = _clean_html_to_text(
        '<meta property="article:published_time" content="2026-12-15T17:05:00Z">'
        "<article>Observed on December 8.</article>",
        max_chars=3200,
    )
    assert day == "2026-12-15"


class ScriptedModel:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.calls = []

    def invoke(self, messages):
        self.calls.append(list(messages))
        answer = next(self.answers)
        if isinstance(answer, Exception):
            raise answer
        return answer


def call(name, call_id, **kwargs):
    return {"name": name, "id": call_id, "args": kwargs}


def turn(*calls):
    return AIMessage(content="", tool_calls=list(calls))


def build(model, web):
    return AstroAgent(
        model,
        Mock(),
        Settings(_env_file=None, agent_max_tool_calls=12, agent_max_rounds=8),
        web_search=web,
    )


@pytest.mark.parametrize(
    "question,freshness",
    [
        ("最近有什么航天新闻？", "week"),
        ("请调研四个科技主题并整理报告", "any"),
    ],
)
def test_web_search_has_no_dedicated_search_or_fetch_count_limit(question, freshness):
    web = Mock()
    web.search.return_value = {"status": "success", "results": []}, []
    web.fetch_page.return_value = {"status": "success", "content": "Evidence."}, []
    # Six searches and five reads exceed both former general and news-specific quotas.
    a = turn(
        *(call("search_web", f"s{i}", query=f"NASA topic {i}", max_results=10) for i in range(6))
    )
    b = turn(
        *(
            call("fetch_web_page", f"f{i}", url=f"https://www.nasa.gov/{i}", max_chars=16000)
            for i in range(5)
        )
    )
    model = ScriptedModel(a, b, AIMessage(content="整理结果。"))
    response = build(model, web).chat(question)
    assert response.answer == "整理结果。"
    assert web.search.call_count == 6
    assert all(
        c.args[0].max_results == 10 and c.args[0].freshness == freshness
        for c in web.search.call_args_list
    )
    assert web.fetch_page.call_count == 5
    assert all(c.args[0].max_chars == 16000 for c in web.fetch_page.call_args_list)
    assert not any(
        "联网预算已用完" in m.content for m in model.calls[-1] if isinstance(m, ToolMessage)
    )


def test_news_search_does_not_force_summary_after_four_rounds():
    web = Mock()
    web.search.return_value = {"status": "success", "results": []}, []
    web.fetch_page.return_value = {"status": "success", "content": "Evidence."}, []
    model = ScriptedModel(
        *(turn(call("search_web", f"s{i}", query=f"NASA topic {i}")) for i in range(5)),
        turn(call("fetch_web_page", "f1", url="https://www.nasa.gov/news/")),
        AIMessage(content="核实后整理。"),
    )
    response = build(model, web).chat("最近有什么航天新闻？")
    assert response.answer == "核实后整理。"
    assert web.search.call_count == 5
    assert web.fetch_page.call_count == 1
    assert len(model.calls) == 7


def test_model_failure_returns_only_pages_actually_read_in_fallback():
    web = Mock()
    url = "https://www.nasa.gov/news-release/example/"
    web.search.return_value = (
        {"status": "success", "results": []},
        [
            Source(name="Web", url="https://example.test/unread", retrieved_at=datetime.now(UTC)),
        ],
    )
    web.fetch_page.return_value = (
        {
            "status": "success",
            "url": url,
            "title": "NASA release",
            "content": "Verified page body.",
            "published_at": "2026-12-15",
        },
        [Source(name="Web", url=url, retrieved_at=datetime.now(UTC))],
    )
    model = ScriptedModel(
        turn(call("search_web", "s1", query="NASA news")),
        turn(call("fetch_web_page", "f1", url=url)),
        ServiceError(502, "model_unavailable", "模型服务暂时不可用。"),
    )
    result = build(model, web).chat("最近有什么航天新闻？")
    assert result.status == "partial"
    assert url in result.answer and "2026-12-15" in result.answer
    assert "example.test" not in result.answer
    assert result.warnings[0].code == "model_unavailable"
