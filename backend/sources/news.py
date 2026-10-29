"""News from RSS feeds of trustworthy outlets and, per ticker, from Yahoo via yfinance (Phase 2).

Every item keeps its source name and original link so the UI and the AI research notes can cite it.
Reuters no longer publishes a public RSS feed, so it is not included. yfinance's Ticker.news comes back
empty in 1.7, so ticker news uses yf.Search instead.
"""

import html
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import feedparser
import httpx
import yfinance as yf

from backend import cache

RSS_FEEDS = {
    "CNBC": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
    "MarketWatch": "https://feeds.marketwatch.com/marketwatch/topstories/",
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
    "ECB": "https://www.ecb.europa.eu/rss/press.html",
}
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; BloombergAlike/0.1)"}
SUMMARY_CHARS = 280


class NewsError(Exception):
    """No news source could be reached."""


def _clean(text: str | None) -> str:
    """Strip HTML tags and entities, collapse whitespace, trim to SUMMARY_CHARS."""
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()
    if len(text) > SUMMARY_CHARS:
        text = text[:SUMMARY_CHARS].rsplit(" ", 1)[0] + "…"
    return text


def _iso(struct_time) -> str | None:
    if not struct_time:
        return None
    return datetime(*struct_time[:6], tzinfo=UTC).isoformat()


def _fetch_feed(source: str, url: str) -> list[dict]:
    response = httpx.get(url, headers=HEADERS, timeout=15, follow_redirects=True)
    response.raise_for_status()
    feed = feedparser.parse(response.content)
    return [{"title": _clean(e.get("title")), "source": source, "url": e.get("link"),
             "published": _iso(e.get("published_parsed") or e.get("updated_parsed")),
             "summary": _clean(e.get("summary"))}
            for e in feed.entries if e.get("title") and e.get("link")]


def _feed(source: str, url: str) -> list[dict] | None:
    """One feed's items (cached), or None if it failed. A failed feed is skipped, not fatal."""
    try:
        return cache.remember(f"rss:{source}", cache.TTL_NEWS, lambda: _fetch_feed(source, url))
    except Exception:  # noqa: BLE001 - a failed feed is skipped, not fatal
        return None


def _merge(items: list[dict], limit: int) -> list[dict]:
    """De-duplicate by link and by title, newest first."""
    seen, merged = set(), []
    for item in sorted(items, key=lambda i: i["published"] or "", reverse=True):
        keys = {item["url"], item["title"].lower()}
        if keys & seen:
            continue
        seen |= keys
        merged.append(item)
    return merged[:limit]


def get_market_news(limit: int = 50) -> list[dict]:
    """Merged, de-duplicated, newest-first: [{title, source, url, published, summary}]."""
    with ThreadPoolExecutor(max_workers=len(RSS_FEEDS)) as pool:
        results = list(pool.map(lambda kv: _feed(*kv), RSS_FEEDS.items()))
    if all(r is None for r in results):
        raise NewsError("No news feed could be reached")
    return _merge([item for r in results if r for item in r], limit)


def get_ticker_news(symbol: str, limit: int = 20) -> list[dict]:
    """Yahoo news for one ticker, in the same shape as get_market_news."""
    symbol = symbol.strip().upper()

    def fetch():
        try:
            found = yf.Search(symbol, max_results=0, news_count=limit).news
        except Exception as exc:
            raise NewsError(f"Yahoo news failed: {exc}") from exc
        items = []
        for n in found:
            if not n.get("title") or not n.get("link"):
                continue
            ts = n.get("providerPublishTime")
            items.append({"title": _clean(n["title"]), "source": n.get("publisher") or "Yahoo Finance",
                          "url": n["link"],
                          "published": datetime.fromtimestamp(ts, UTC).isoformat() if ts else None,
                          "summary": ""})
        return _merge(items, limit)

    return cache.remember(f"news:{symbol}:{limit}", cache.TTL_NEWS, fetch)
