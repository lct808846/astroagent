from datetime import UTC, datetime
from unittest.mock import Mock

from astroagent.web_search import WebSearchQuery, WebSearchService, _clean_html_to_text


def search_with(items, query):
    web = WebSearchService()
    web._search_zero_key_smart = Mock(return_value=(items, "offline"))
    return web.search(query)


def test_news_markup_uses_publication_not_modified_date_and_structured_article_body():
    import json

    body = "Original publisher article with details. " * 20
    data = {
        "@graph": [
            {"@type": "WebSite"},
            {
                "@type": "NewsArticle",
                "datePublished": "2026-12-28T08:30:00Z",
                "dateModified": "2026-12-29T08:30:00Z",
                "articleBody": body,
            },
        ]
    }
    _, content, truncated, day = _clean_html_to_text(
        '<script type="application/ld+json">' + json.dumps(data) + "</script><main>Loading</main>",
        max_chars=3200,
    )
    assert day == "2026-12-28"
    assert content == body.strip()
    assert not truncated


def test_news_markup_does_not_infer_publication_from_modified_date():
    _, _, _, day = _clean_html_to_text(
        '<script type="application/ld+json">'
        '{"@type":"NewsArticle","dateModified":"2026-12-29"}'
        "</script><article>Event date 2026-12-28</article>",
        max_chars=3200,
    )
    assert day is None


def test_google_rss_uses_explicit_matching_publisher_link_not_related_link(monkeypatch):
    from xml.sax.saxutils import escape

    description = (
        '<a href="https://example.org/news/relevant">New discovery</a>'
        '<a href="https://evil.example.net/test">New discovery</a>'
        '<a href="https://example.org/news/other">Related event</a>'
    )
    rss = (
        "<rss><channel><item><title>New discovery - Example</title>"
        "<link>https://news.google.com/rss/articles/opaque</link>"
        '<source url="https://example.org">Example</source>'
        "<description>" + escape(description) + "</description>"
        "<pubDate>Tue, 29 Dec 2026 08:00:00 GMT</pubDate></item></channel></rss>"
    )
    response = Mock(content=rss.encode())
    monkeypatch.setattr("astroagent.web_search.requests.get", Mock(return_value=response))
    result = WebSearchService()._search_google_news_rss("discovery", lang="en", freshness="week")
    assert result[0]["url"] == "https://example.org/news/relevant"


def test_direct_publisher_candidate_prefers_aggregate_even_without_index_date():
    receipt, _ = search_with(
        [
            {
                "title": "New discovery",
                "url": "https://news.google.com/rss/articles/opaque",
                "domain": "example.org",
                "published_at": datetime.now(UTC).isoformat(),
            },
            {"title": "New discovery", "url": "https://example.org/news/article"},
        ],
        WebSearchQuery(query="recent news", freshness="week"),
    )
    assert receipt["results"][0]["url"] == "https://example.org/news/article"
    assert receipt["results"][0]["direct_fetchable"]
    assert "published_at" not in receipt["results"][0]


def test_general_news_search_also_tries_direct_provider_when_rss_has_enough(monkeypatch):
    web = WebSearchService()
    monkeypatch.setattr(
        web,
        "_search_google_news_rss",
        Mock(
            return_value=[
                {"title": f"Headline {i}", "url": f"https://news.google.com/rss/articles/{i}"}
                for i in range(4)
            ]
        ),
    )
    bing = Mock(return_value=[{"title": "Publisher article", "url": "https://source.org/report"}])
    monkeypatch.setattr(web, "_search_bing_rss", bing)
    receipt, _ = web.search(WebSearchQuery(query="recent technology news", freshness="week"))
    bing.assert_called_once()
    assert receipt["results"][0]["url"] == "https://source.org/report"


def test_bing_news_explicit_provider_wrapper_unwraps_original_article(monkeypatch):
    from urllib.parse import urlencode
    from xml.sax.saxutils import escape

    target = "https://publisher.example/news/story"
    link = "https://www.bing.com/news/apiclick.aspx?" + urlencode({"url": target})
    rss = (
        "<rss><channel><item><title>Article</title><link>"
        + escape(link)
        + "</link></item></channel></rss>"
    )
    response = Mock(content=rss.encode(), headers={"Content-Type": "application/xml"})
    get = Mock(return_value=response)
    monkeypatch.setattr("astroagent.web_search.requests.get", get)
    result = WebSearchService()._search_bing_rss(
        "news", max_results=6, freshness="week", news_search=True
    )
    assert get.call_args.args[0] == "https://www.bing.com/news/search"
    assert result[0]["url"] == target


def test_opaque_news_recovery_is_bounded_and_rejects_wrong_title_or_domain(monkeypatch):
    web = WebSearchService()
    headline = "Important latest research discovery"
    rows = [
        {
            "url": f"https://news.google.com/rss/articles/{i}",
            "domain": f"source{i}.org",
            "title": headline + str(i),
        }
        for i in range(4)
    ]

    def lookup(query, **kwargs):
        assert kwargs["news_only"]
        if "source0.org" in query:
            return [
                {"url": "https://source0.org/story", "title": headline + "0"},
            ]
        return [
            {"url": "https://wrong.org/story", "title": headline + "1"},
            {"url": "https://source1.org/story", "title": "Unrelated topic"},
        ]

    bing = Mock(side_effect=lookup)
    monkeypatch.setattr(web, "_search_bing_rss", bing)
    result = web._recover_news_publisher_links(rows, [], freshness="week")
    assert bing.call_count == 2
    assert [r["url"] for r in result] == ["https://source0.org/story"]


def test_publisher_homepage_recovers_exact_same_site_anchors(monkeypatch):
    from unittest.mock import MagicMock

    web = WebSearchService()
    headline = "New research on planetary formation"
    html = f"""
        <a href="/news/story"><h2>{headline}</h2><time>Today</time></a>
        <a href="https://unrelated.example.net/story">{headline}</a>
        <a href="/news/another">Other research on planetary formation</a>
        <a href="/news">{headline}</a>
    """.encode()
    response = MagicMock(status=200, headers={"Content-Type": "text/html"})
    response.read.return_value = html
    response.__enter__.return_value = response
    connection = Mock()
    connection.getresponse.return_value = response
    pin = Mock(return_value=connection)
    monkeypatch.setattr("astroagent.web_search._pinned_http_connection", pin)
    monkeypatch.setattr(
        "astroagent.web_search._resolve_public_http_target",
        Mock(
            return_value=(("https://publisher.example/", "publisher.example", 443, "1.1.1.1"), None)
        ),
    )
    bing = Mock(side_effect=ValueError("news provider unavailable"))
    monkeypatch.setattr(web, "_search_bing_rss", bing)
    result = web._recover_news_publisher_links(
        [
            {
                "url": "https://news.google.com/rss/articles/opaque",
                "domain": "publisher.example",
                "publisher": "Publisher",
                "publisher_url": "https://publisher.example/",
                "title": headline + " - Publisher",
                "published_at": "2026-12-29",
            }
        ],
        [],
        freshness="week",
    )
    assert len(result) == 1
    assert result[0]["url"] == "https://publisher.example/news/story"
    assert result[0]["published_at"] == "2026-12-29"
    bing.assert_not_called()
    connection.close.assert_called_once()
    assert pin.call_args.args[3] == "1.1.1.1"


def test_publisher_homepage_refuses_ambiguous_matches(monkeypatch):
    from unittest.mock import MagicMock

    response = MagicMock(status=200, headers={"Content-Type": "text/html"})
    response.read.return_value = (
        b'<a href="/story-one">New astronomy discovery</a>'
        b'<a href="/story-two">New astronomy discovery</a>'
    )
    response.__enter__.return_value = response
    connection = Mock()
    connection.getresponse.return_value = response
    monkeypatch.setattr(
        "astroagent.web_search._pinned_http_connection", Mock(return_value=connection)
    )
    monkeypatch.setattr(
        "astroagent.web_search._resolve_public_http_target",
        Mock(
            return_value=(("https://publisher.example/", "publisher.example", 443, "1.1.1.1"), None)
        ),
    )
    assert (
        WebSearchService()._discover_publisher_article(
            "https://publisher.example/", "publisher.example", "newastronomydiscovery"
        )
        is None
    )


def test_publisher_homepage_does_not_follow_cross_site_redirect(monkeypatch):
    from unittest.mock import MagicMock

    response = MagicMock(status=302, headers={"Location": "http://127.0.0.1/admin"})
    response.__enter__.return_value = response
    connection = Mock()
    connection.getresponse.return_value = response
    pin = Mock(return_value=connection)
    resolve = Mock(
        return_value=(("https://publisher.example/", "publisher.example", 443, "1.1.1.1"), None)
    )
    monkeypatch.setattr("astroagent.web_search._pinned_http_connection", pin)
    monkeypatch.setattr("astroagent.web_search._resolve_public_http_target", resolve)
    assert (
        WebSearchService()._discover_publisher_article(
            "https://publisher.example/", "publisher.example", "newastronomydiscovery"
        )
        is None
    )
    assert pin.call_count == resolve.call_count == 1


def test_news_search_does_not_count_dated_index_as_publisher_article():
    receipt, _ = search_with(
        [
            {
                "title": "News",
                "url": "https://publisher.example/news",
                "published_at": "2026-12-29",
            },
            {"title": "Original report", "url": "https://publisher.example/report"},
        ],
        WebSearchQuery(query="recent news", freshness="week"),
    )
    assert [row["url"] for row in receipt["results"]] == ["https://publisher.example/report"]


def test_domain_scoped_news_recovers_google_candidates_without_bing(monkeypatch):
    web = WebSearchService()
    bing = Mock(side_effect=ValueError("Bing blocked"))
    google = Mock(
        return_value=[
            {
                "title": "New discovery",
                "url": "https://publisher.example/news/report",
                "domain": "publisher.example",
                "published_at": "2026-12-29",
            },
            {
                "title": "Wrong source",
                "url": "https://other.example/news/report",
                "domain": "other.example",
            },
        ]
    )
    monkeypatch.setattr(web, "_search_bing_rss", bing)
    monkeypatch.setattr(web, "_search_google_news_rss", google)
    receipt, _ = web.search(
        WebSearchQuery(query="latest news", freshness="week", domain="publisher.example")
    )
    bing.assert_called_once()
    google.assert_called_once()
    assert receipt["status"] == "success"
    assert [row["url"] for row in receipt["results"]] == ["https://publisher.example/news/report"]
    assert receipt["results"][0]["publication_date_basis"] == "search_feed_or_index"


def test_news_metadata_uses_explicit_pubdate_not_related_articles():
    import json

    matching = {"@type": "NewsArticle", "headline": "Main article", "datePublished": "2026-12-28"}
    related = {"@type": "NewsArticle", "headline": "Other article", "datePublished": "2026-12-29"}
    html = (
        f'<script type="application/ld+json">{json.dumps({"@graph": [matching, related]})}</script>'
    )
    _, _, _, day = _clean_html_to_text(
        html + "<article><h1>Main article</h1></article>", max_chars=3000
    )
    assert day == "2026-12-28"
    _, _, _, ambiguous_date = _clean_html_to_text(html, max_chars=3000)
    assert ambiguous_date is None


def test_explicit_publisher_date_aliases_and_invalid_first_field():
    _, _, _, day = _clean_html_to_text(
        '<meta property="article:published_time" content="invalid">'
        '<meta name="parsely-pub-date" content="2026-12-24T17:00:00Z">'
        '<article><time datetime="2026-12-29">Updated</time></article>',
        max_chars=3000,
    )
    assert day == "2026-12-24"


def test_fetch_news_index_is_not_verified_publisher_body(monkeypatch):
    from email.message import Message
    from unittest.mock import MagicMock

    from astroagent.web_search import WebFetchQuery

    url = "https://news.google.com/rss/articles/opaque"
    headers = Message()
    headers["Content-Type"] = "text/html; charset=utf-8"
    response = MagicMock(status=200, headers=headers)
    response.read.return_value = (
        b"<html><title>Google News</title><main>Headline only</main></html>"
    )
    response.__enter__.return_value = response
    connection = Mock()
    connection.getresponse.return_value = response
    monkeypatch.setattr(
        "astroagent.web_search._pinned_http_connection", Mock(return_value=connection)
    )
    monkeypatch.setattr(
        "astroagent.web_search._resolve_public_http_target",
        Mock(return_value=((url, "news.google.com", 443, "1.1.1.1"), None)),
    )
    receipt, sources = WebSearchService().fetch_page(WebFetchQuery(url=url))
    assert receipt["status"] == "error"
    assert receipt["code"] == "web_fetch_index_only"
    assert sources == []


def test_repeat_headlines_do_not_suppress_recovery(monkeypatch):
    web = WebSearchService()
    headline = "Independent new discovery from the observatory"
    direct = [{"title": "Same headline", "url": f"https://source{i}.org/report"} for i in range(3)]
    finder = Mock(return_value="https://publisher.example/report")
    monkeypatch.setattr(web, "_discover_publisher_article", finder)
    result = web._recover_news_publisher_links(
        [
            {
                "title": headline,
                "domain": "publisher.example",
                "publisher_url": "https://publisher.example/",
                "url": "https://news.google.com/rss/articles/opaque",
            }
        ],
        direct,
        freshness="week",
    )
    finder.assert_called_once()
    assert result[0]["url"] == "https://publisher.example/report"


def test_news_evidence_guidance_preserves_user_source_scope():
    import json

    from langchain_core.messages import ToolMessage

    from astroagent.agent_inference import inference_copy

    receipt = ToolMessage(
        name="search_web",
        tool_call_id="news",
        content=json.dumps({"status": "success", "results": []}),
    )
    note = json.loads(inference_copy([receipt], references={})[0].content)["note"]
    assert "latest technology news" in note
    assert "检索语言、地区、站点与准确实体或文章标题" in note


def test_search_deadline_keeps_fast_original_even_if_other_provider_stalls(monkeypatch):
    from threading import Event
    from time import monotonic

    web = WebSearchService(timeout_seconds=0.25)
    release = Event()
    started = Event()

    def stalled(*args, **kwargs):
        started.set()
        release.wait(3)
        return []

    monkeypatch.setattr(web, "_search_bing_rss", stalled)
    monkeypatch.setattr(
        web,
        "_search_google_news_rss",
        Mock(return_value=[{"title": "Direct source", "url": "https://publisher.example/report"}]),
    )
    begin = monotonic()
    try:
        receipt, _ = web.search(WebSearchQuery(query="recent technology news"))
        assert started.is_set()
        assert monotonic() - begin < 1.0
        assert receipt["status"] == "success"
        assert receipt["direct_candidate_count"] == 1
    finally:
        release.set()


def test_transient_provider_cooldown_does_not_repeat_failed_endpoint(monkeypatch):
    import pytest
    import requests

    web = WebSearchService()
    now = [10.0]
    monkeypatch.setattr("astroagent.web_search.monotonic", lambda: now[0])
    response = Mock()
    get = Mock(side_effect=[requests.Timeout("unreachable"), response, response])
    monkeypatch.setattr("astroagent.web_search.requests.get", get)
    endpoint = "https://www.bing.com/search"
    other = "https://news.google.com/rss/search"
    with pytest.raises(requests.Timeout):
        web._provider_get(endpoint, cap=2.5)
    with pytest.raises(requests.ConnectionError):
        web._provider_get(endpoint, cap=2.5)
    assert get.call_count == 1
    assert web._provider_get(other, cap=2.5) is response
    now[0] += 46
    assert web._provider_get(endpoint, cap=2.5) is response
    assert get.call_count == 3


def test_total_search_deadline_applies_to_default_any_freshness_bing_fallback(monkeypatch):
    import requests

    web = WebSearchService()
    get = Mock(side_effect=requests.Timeout("unreachable"))
    monkeypatch.setattr("astroagent.web_search.requests.get", get)
    import pytest

    with pytest.raises(requests.Timeout):
        web._search_bing_rss("technology news", max_results=6, freshness="any", news_search=True)
    assert get.call_count == 3
    assert all(call.kwargs["timeout"] <= 2.5 for call in get.call_args_list)


def test_fetch_deadline_returns_structured_error_and_does_not_connect_after_dns_stall(monkeypatch):
    from threading import Event
    from time import monotonic

    from astroagent.web_search import WebFetchQuery

    web = WebSearchService(timeout_seconds=0.2)
    release = Event()
    started = Event()
    url = "https://publisher.example/slow-article"

    def resolve(*args, **kwargs):
        started.set()
        release.wait(3)
        return (url, "publisher.example", 443, "1.1.1.1"), None

    monkeypatch.setattr("astroagent.web_search._resolve_public_http_target", resolve)
    pinned = Mock()
    monkeypatch.setattr("astroagent.web_search._pinned_http_connection", pinned)
    begin = monotonic()
    try:
        receipt, sources = web.fetch_page(WebFetchQuery(url=url))
        assert started.is_set()
        assert monotonic() - begin < 1.0
        assert receipt["code"] == "web_fetch_timeout"
        assert receipt["retryable"]
        assert not sources
        pinned.assert_not_called()
    finally:
        release.set()


def test_unexpected_fetch_exception_does_not_escape_as_agent_failure(monkeypatch):
    from astroagent.web_search import WebFetchQuery

    web = WebSearchService()
    monkeypatch.setattr(web, "_fetch_page", Mock(side_effect=RuntimeError("private stack detail")))
    receipt, sources = web.fetch_page(WebFetchQuery(url="https://publisher.example/abc"))
    assert receipt["status"] == "error"
    assert receipt["code"] == "web_fetch_failed"
    assert "private stack detail" not in str(receipt)
    assert not sources


def test_undated_direct_references_do_not_block_recovery_of_recent_articles(monkeypatch):
    web = WebSearchService()
    direct = [
        {"title": f"Reference {i}", "url": f"https://source{i}.org/reference"} for i in range(3)
    ]
    finder = Mock(return_value="https://publisher.example/article")
    monkeypatch.setattr(web, "_discover_publisher_article", finder)
    result = web._recover_news_publisher_links(
        [
            {
                "title": "Important new technology discovery",
                "domain": "publisher.example",
                "publisher_url": "https://publisher.example/",
                "url": "https://news.google.com/rss/articles/opaque",
            }
        ],
        direct,
        freshness="week",
    )
    assert len(result) == 1
    finder.assert_called_once()


def test_news_candidate_date_scope_is_explicit_not_a_verified_publisher_date():
    from datetime import timedelta

    now = datetime.now(UTC)
    receipt, _ = search_with(
        [
            {
                "title": "Recent report",
                "url": "https://publisher.example/story",
                "published_at": now.isoformat(),
            },
            {
                "title": "Old report",
                "url": "https://publisher.example/old",
                "published_at": (now - timedelta(days=30)).isoformat(),
            },
            {"title": "Reference search", "url": "https://publisher.example/search?q=report"},
        ],
        WebSearchQuery(query="recent news", freshness="week"),
    )
    assert len(receipt["results"]) == 2
    assert [row["index_date_matches_freshness"] for row in receipt["results"]] == [True, False]
    assert all(
        row["publication_date_basis"] == "search_feed_or_index" for row in receipt["results"]
    )


def test_specific_news_rejects_unrelated_entertainment_results():
    receipt, sources = search_with(
        [
            {
                "title": "Iride - TV series",
                "url": "https://disneyplus.com/watch/iride",
                "snippet": "Watch the series",
            },
            {
                "title": "Six radar satellites join Italy's IRIDE",
                "url": "https://www.esa.int/Applications/Observing_the_Earth/iride",
                "snippet": "New radar satellites join Italy's IRIDE",
            },
        ],
        WebSearchQuery(query="IRIDE six radar satellites join Italy", freshness="week"),
    )
    assert [r["url"] for r in receipt["results"]] == [
        "https://www.esa.int/Applications/Observing_the_Earth/iride"
    ]
    assert len(sources) == 1


def test_publisher_index_candidates_are_literal_scoped_links():
    from astroagent.web_search import _publisher_index_candidates

    html = """
      <main>
        <article>
          <a href="/news/example-report"><h3>NASA latest space mission report</h3></a>
          <time datetime="2026-12-30">30 December</time>
        </article>
        <a href="/news"><h3>View all the latest news</h3></a>
        <a href="https://example.org/news/report"><h3>Related outside article</h3></a>
        <a href="/news/example-report"><h3>NASA latest space mission report</h3></a>
      </main>"""
    rows = _publisher_index_candidates(html, "https://www.jpl.nasa.gov/news/")
    assert len(rows) == 1
    assert rows[0]["url"] == "https://www.jpl.nasa.gov/news/example-report"
    assert rows[0]["published_at"] == "2026-12-30"


def test_explicit_publisher_search_uses_direct_scoped_fallback(monkeypatch):
    web = WebSearchService()
    monkeypatch.setattr(web, "_search_bing_rss", Mock(return_value=[]))
    monkeypatch.setattr(web, "_search_google_news_rss", Mock(return_value=[]))
    official = Mock(
        return_value=[
            {
                "title": "NASA news release",
                "url": "https://www.jpl.nasa.gov/news/new-mission",
            }
        ]
    )
    monkeypatch.setattr(web, "_scoped_official_news", official)
    receipt, _ = web.search(WebSearchQuery(query="NASA news", domain="nasa.gov", freshness="week"))
    official.assert_called_once()
    assert receipt["status"] == "success"
    assert receipt["results"][0]["url"] == "https://www.jpl.nasa.gov/news/new-mission"


def test_known_publisher_landing_pages_are_never_dated_articles():
    from astroagent.web_search import is_news_index

    assert is_news_index("https://www.nasa.gov/news-release/", "2026-12-30")
    assert is_news_index("https://www.esa.int/Newsroom", "2026-12-30")
    assert not is_news_index("https://www.nasa.gov/news-release/new-report/")


def test_article_body_is_not_replaced_by_first_related_card():
    html = (
        "<title>Official mission news</title>"
        "<article><h2>Different event</h2></article>"
        "<main><h1>Official mission news</h1><p>Mission completed today.</p></main>"
    )
    _, content, _, _ = _clean_html_to_text(html, max_chars=3200)
    assert "Mission completed today." in content
    assert "Different event" not in content


def test_metadata_shell_is_not_complete_but_short_announcement_can_be():
    from astroagent.web_search import _html_evidence_kind

    shell = "<title>Expected article</title><article><h2>Unrelated headline</h2></article>"
    assert (
        _html_evidence_kind(
            shell, title="Expected article", text="Unrelated headline", published_at=None
        )
        == "limited_page"
    )
    article = "<main><h1>Official notice</h1><p>Flight was postponed.</p></main>"
    assert (
        _html_evidence_kind(
            article, title="Official notice", text="Flight was postponed.", published_at=None
        )
        == "page"
    )


def test_article_visible_publication_date_not_unlabeled_event_date():
    _, text, _, date = _clean_html_to_text(
        "<main><h1>Official mission update</h1>"
        "<div>28 DEC. 2026</div><div>publication date</div>"
        "<p>The launch occurred 27 DEC. 2026.</p></main>",
        max_chars=3200,
    )
    assert date == "2026-12-28"
    assert "27 DEC. 2026" in text
    assert (
        _clean_html_to_text(
            "<main><h1>Mission</h1><p>28 DEC. 2026</p><p>event date</p></main>",
            max_chars=3200,
        )[3]
        is None
    )
