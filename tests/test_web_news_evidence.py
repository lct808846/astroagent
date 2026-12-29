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
