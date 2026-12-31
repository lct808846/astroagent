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


def test_specific_astronomy_news_does_not_inject_unrelated_feed(monkeypatch):
    web = WebSearchService(SimpleNamespace())
    feeds = Mock(
        return_value=[{"title": "Unrelated telescope", "url": "https://phys.org/news/other"}]
    )
    google = Mock(
        return_value=[
            {
                "title": "神舟二十四号发射",
                "url": "https://news.example.org/shenzhou",
                "domain": "news.example.org",
            }
        ]
    )
    bing = Mock(side_effect=ValueError("HTML instead of RSS"))
    monkeypatch.setattr(web, "_fetch_official_astro_feeds", feeds)
    monkeypatch.setattr(web, "_search_google_news_rss", google)
    monkeypatch.setattr(web, "_search_bing_rss", bing)
    result, _ = web._search_zero_key_smart(
        "神舟二十四号 航天 发射",
        effective_query="神舟二十四号 航天 发射",
        domain="",
        max_results=8,
        freshness="week",
    )
    assert len(result) == 1
    assert result[0]["title"] == "神舟二十四号发射"
    feeds.assert_not_called()
    bing.assert_called_once()


def test_bing_html_is_rejected_and_other_endpoint_can_return_rss(monkeypatch):
    web = WebSearchService(SimpleNamespace())

    def response(content, content_type):
        r = Mock()
        r.headers = {"Content-Type": content_type}
        r.content = content
        return r

    get = Mock(
        side_effect=[
            response(b"<!doctype html><html>not RSS</html>", "text/html"),
            response(
                b"<rss><channel><item><title>Valid</title>"
                b"<link>https://example.org/news/valid</link>"
                b"</item></channel></rss>",
                "application/xml",
            ),
        ]
    )
    monkeypatch.setattr("astroagent.web_search.requests.get", get)
    result = web._search_bing_rss("新闻", max_results=8, freshness="week")
    assert result[0]["title"] == "Valid"
    assert get.call_args_list[0].args[0] == "https://www.bing.com/search"
    assert get.call_count == 2


def test_brief_news_stops_when_verified_coverage_is_sufficient():
    web = Mock()
    urls = ["https://a.example.org/one", "https://b.example.org/two", "https://c.example.org/three"]
    web.search.return_value = (
        {"status": "success", "results": [{"title": str(i), "url": u} for i, u in enumerate(urls)]},
        [],
    )

    def fetch(args):
        return {
            "status": "success",
            "url": args.url,
            "title": args.url.rsplit("/", 1)[-1],
            "content": "Verified article.",
        }, []

    web.fetch_page.side_effect = fetch
    model = ScriptedModel(
        turn(call("search_web", "s1", query="今日新闻")),
        turn(*(call("fetch_web_page", f"f{i}", url=u) for i, u in enumerate(urls))),
        AIMessage(content="三条新闻概览。"),
    )
    result = build(model, web).chat("最近有什么新闻？")
    assert result.answer == "三条新闻概览。"
    assert web.search.call_count == 1
    assert web.fetch_page.call_count == 3
    assert "普通新闻概览已有多篇" in model.calls[-1][-1].content


def test_failed_duplicate_url_is_not_requested_again():
    web = Mock()
    web.search.return_value = (
        {
            "status": "success",
            "results": [
                {
                    "title": "Dated news article",
                    "url": "https://example.org/missing",
                    "published_at": datetime.now(UTC).isoformat(),
                }
            ],
        },
        [],
    )
    web.fetch_page.return_value = {"status": "error", "code": "http_404", "message": "Missing"}, []
    url = "https://example.org/missing"
    model = ScriptedModel(
        turn(call("search_web", "s1", query="今日新闻")),
        turn(call("fetch_web_page", "f1", url=url)),
        turn(call("fetch_web_page", "f2", url=url)),
        AIMessage(content="现有摘要未证实。"),
    )
    result = build(model, web).chat("最近有什么新闻？")
    assert result.answer == "现有摘要未证实。"
    assert web.fetch_page.call_count == 1
    assert "最近检索没有增加有效证据" in model.calls[-1][-1].content


def test_detailed_news_investigation_not_forced_to_stop_after_brief_coverage():
    web = Mock()
    urls = ["https://a.example.org/one", "https://b.example.org/two", "https://c.example.org/three"]
    web.search.return_value = (
        {"status": "success", "results": [{"title": str(i), "url": u} for i, u in enumerate(urls)]},
        [],
    )
    web.fetch_page.side_effect = lambda args: (
        {
            "status": "success",
            "url": args.url,
            "title": args.url.rsplit("/", 1)[-1],
            "content": "Verified article.",
        },
        [],
    )
    model = ScriptedModel(
        turn(call("search_web", "s1", query="今日新闻")),
        turn(*(call("fetch_web_page", f"f{i}", url=u) for i, u in enumerate(urls))),
        turn(call("search_web", "s2", query="另一个重要主题")),
        AIMessage(content="完整详细的新闻调研。"),
    )
    result = build(model, web).chat("详细调研最近新闻，逐条核实来源")
    assert result.answer == "完整详细的新闻调研。"
    assert web.search.call_count == 2


def test_brief_news_rejects_fabricated_article_url_before_http():
    web = Mock()
    known = "https://example.org/article/real"
    fake = "https://example.org/article/guessed"
    web.search.return_value = (
        {"status": "success", "results": [{"title": "News", "url": known}]},
        [],
    )
    web.fetch_page.return_value = (
        {"status": "success", "url": known, "title": "Real article", "content": "Evidence"},
        [],
    )
    model = ScriptedModel(
        turn(call("search_web", "s1", query="今日新闻")),
        turn(call("fetch_web_page", "f1", url=fake), call("fetch_web_page", "f2", url=known)),
        AIMessage(content="真实新闻。"),
    )
    result = build(model, web).chat("最近有什么科技方面的新闻吗？")
    assert result.answer == "真实新闻。"
    assert web.fetch_page.call_count == 1
    assert web.fetch_page.call_args.args[0].url == known
    assert any(
        "web_source_unverified_link" in m.content
        for m in model.calls[-1]
        if isinstance(m, ToolMessage)
    )


def test_dated_digest_has_a_final_verification_opportunity_not_endless_search():
    web = Mock()
    today = datetime.now(UTC).isoformat()
    web.search.return_value = (
        {
            "status": "success",
            "results": [
                {
                    "title": f"Substantive technology headline {i}",
                    "url": f"https://s{i}.example.org/news/technology-headline-{i}",
                    "domain": f"s{i}.example.org",
                    "published_at": today,
                }
                for i in range(5)
            ],
        },
        [],
    )
    model = ScriptedModel(
        turn(call("search_web", "s1", query="科技新闻")),
        turn(call("search_web", "s2", query="更多新闻")),
        AIMessage(content="有来源的科技新闻概览。"),
    )
    result = build(model, web).chat("最近有什么科技方面的新闻吗？")
    assert result.answer == "有来源的科技新闻概览。"
    assert web.search.call_count == 2
    assert "已完成补充核实机会" in model.calls[-1][-1].content


def test_two_verified_news_articles_are_enough_for_explicit_brief_request():
    web = Mock()
    urls = ["https://nasa.gov/mission/moon-update", "https://esa.int/science/stellar-observations"]
    today = datetime.now(UTC).date().isoformat()
    web.search.return_value = (
        {
            "status": "success",
            "results": [
                {"title": title, "url": url, "published_at": today}
                for title, url in zip(
                    ["Moon mission update", "New stellar observations"], urls, strict=True
                )
            ],
        },
        [],
    )
    web.fetch_page.side_effect = lambda args: (
        {
            "status": "success",
            "url": args.url,
            "published_at": today,
            "title": "Moon mission update" if args.url == urls[0] else "New stellar observations",
            "content": "Verified article with event details.",
        },
        [],
    )
    model = ScriptedModel(
        turn(call("search_web", "s1", query="天文航天新闻")),
        turn(*(call("fetch_web_page", f"f{i}", url=u) for i, u in enumerate(urls))),
        AIMessage(content="两条新闻。"),
    )
    result = build(model, web).chat(
        "请查找最近7天两条重要天文或航天新闻，给出具体日期、来源及链接，核实后简洁回答。"
    )
    assert result.answer == "两条新闻。"
    assert web.search.call_count == 1
    assert web.fetch_page.call_count == 2
    assert "普通新闻概览已有多篇" in model.calls[-1][-1].content


def test_duplicate_verified_headline_does_not_satisfy_two_news_request():
    web = Mock()
    urls = ["https://a.example.org/one", "https://b.example.org/copy"]
    web.search.return_value = (
        {
            "status": "success",
            "results": [{"title": "Same event", "url": u} for u in urls],
        },
        [],
    )
    web.fetch_page.side_effect = lambda args: (
        {
            "status": "success",
            "url": args.url,
            "title": "Same event",
            "content": "Article on the same event.",
        },
        [],
    )
    model = ScriptedModel(
        turn(call("search_web", "s1", query="新闻")),
        turn(*(call("fetch_web_page", f"f{i}", url=u) for i, u in enumerate(urls))),
        turn(call("search_web", "s2", query="独立事件")),
        AIMessage(content="仅核实一个事件。"),
    )
    result = build(model, web).chat("最近两条新闻，核实后简洁回答。")
    assert result.answer == "仅核实一个事件。"
    assert web.search.call_count == 2


def test_news_search_filters_home_and_section_pages_but_keeps_article():
    receipt, _ = search_with(
        [
            {"title": "Astronomy Magazine", "url": "https://astronomy.com/"},
            {
                "title": "Astronomy - NASA",
                "url": "https://www.nasa.gov/solar-system/skywatching/astronomy/",
            },
            {
                "title": "New mission update",
                "url": "https://www.nasa.gov/news-release/new-mission/",
            },
        ],
        WebSearchQuery(query="astronomy news", freshness="week"),
    )
    assert [row["url"] for row in receipt["results"]] == [
        "https://www.nasa.gov/news-release/new-mission/"
    ]
