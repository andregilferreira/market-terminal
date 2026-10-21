"""News from yfinance (per ticker) and RSS feeds from trustworthy outlets (Phase 2).

Every item keeps its source name and original link so the UI and the AI research notes can cite it.
Verify each feed URL still works before relying on it.
"""

RSS_FEEDS = {
    "Reuters": "",  # TODO: confirm a current Reuters business RSS URL
    "CNBC": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
    "MarketWatch": "https://feeds.marketwatch.com/marketwatch/topstories/",
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
    "ECB": "https://www.ecb.europa.eu/rss/press.html",
}


def get_market_news(limit: int = 50) -> list[dict]:
    """Merged, de-duplicated, newest-first: [{title, source, url, published, summary}]."""
    raise NotImplementedError


def get_ticker_news(symbol: str, limit: int = 20) -> list[dict]:
    """yfinance Ticker(symbol).news, normalised to the same shape."""
    raise NotImplementedError
