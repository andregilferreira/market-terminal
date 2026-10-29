"""News source and routes, with RSS fetches and yf.Search replaced by fakes (no network)."""

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import news

client = TestClient(app)


def rss(*items):
    body = "".join(f"<item><title>{t}</title><link>{l}</link><pubDate>{d}</pubDate>"
                   f"<description>{s}</description></item>" for t, l, d, s in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'


FEEDS = {
    news.RSS_FEEDS["CNBC"]: rss(("Stocks rise", "https://cnbc.com/a", "Thu, 22 Oct 2026 17:00:00 GMT",
                                 "<p>Markets &amp; <b>stocks</b>   rallied.</p>"),
                                ("Same story", "https://shared.com/x", "Thu, 22 Oct 2026 12:00:00 GMT", "")),
    news.RSS_FEEDS["MarketWatch"]: rss(("Oil falls", "https://mw.com/b", "Thu, 22 Oct 2026 18:00:00 GMT", ""),
                                       ("Same story", "https://shared.com/x", "Thu, 22 Oct 2026 12:00:00 GMT", "")),
    news.RSS_FEEDS["Federal Reserve"]: rss(("Fed statement", "https://fed.gov/c", "Wed, 21 Oct 2026 14:00:00 GMT", "")),
}


@pytest.fixture
def feeds(monkeypatch):
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        if url not in FEEDS:  # the ECB feed "fails"
            raise httpx.ConnectError("down")
        return httpx.Response(200, text=FEEDS[url], request=httpx.Request("GET", url))

    monkeypatch.setattr(news.httpx, "get", get)
    return calls


def test_market_news_merges_dedupes_and_sorts(feeds):
    items = news.get_market_news()
    assert [i["title"] for i in items] == ["Oil falls", "Stocks rise", "Same story", "Fed statement"]
    assert items[0] == {"title": "Oil falls", "source": "MarketWatch", "url": "https://mw.com/b",
                        "published": "2026-10-22T18:00:00+00:00", "summary": ""}
    assert items[1]["summary"] == "Markets & stocks rallied."


def test_market_news_is_cached(feeds):
    news.get_market_news()
    first = len(feeds)
    news.get_market_news()
    assert len(feeds) == first + 1  # only the failed ECB feed is retried


def test_market_news_all_feeds_down_is_502(monkeypatch):
    def down(url, **kwargs):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(news.httpx, "get", down)
    assert client.get("/api/news").status_code == 502


def test_summary_is_trimmed():
    text = news._clean("word " * 200)
    assert len(text) <= news.SUMMARY_CHARS + 1 and text.endswith("…")


def test_ticker_news(monkeypatch):
    class FakeSearch:
        def __init__(self, query, **kwargs):
            assert query == "AAPL"
            self.news = [{"title": "Apple earnings", "publisher": "Reuters", "link": "https://r.com/1",
                          "providerPublishTime": 1792690956},
                         {"title": "No link"}]
    monkeypatch.setattr(news.yf, "Search", FakeSearch)
    body = client.get("/api/news/aapl").json()
    assert body == [{"title": "Apple earnings", "source": "Reuters", "url": "https://r.com/1",
                     "published": "2026-10-22T17:42:36+00:00", "summary": ""}]


def test_ticker_news_cache_is_per_limit(monkeypatch):
    class FakeSearch:
        def __init__(self, query, news_count, **kwargs):
            self.news = [{"title": f"Story {i}", "link": f"https://r.com/{i}"} for i in range(news_count)]
    monkeypatch.setattr(news.yf, "Search", FakeSearch)
    assert len(news.get_ticker_news("AAPL", 1)) == 1
    assert len(news.get_ticker_news("AAPL", 20)) == 20  # a small request doesn't shrink the default list
