"""Stock screener over US stocks worth $2B or more on NYSE and Nasdaq, from Yahoo Finance's screener (via yfinance).

Yahoo's screener returns up to 250 quotes per request with valuation fields but no sector, so the universe is fetched
one sector at a time (about 15 requests, run one after another because overlapping yfinance calls fail) and cached for
an hour. Filtering and sorting happen here on the cached rows, so changing a screen costs no requests.
"""

import math
import threading
import time

import yfinance as yf
from yfinance import EquityQuery

from backend import cache

SECTORS = ["Technology", "Financial Services", "Healthcare", "Consumer Cyclical", "Industrials",
           "Communication Services", "Consumer Defensive", "Energy", "Basic Materials", "Real Estate", "Utilities"]
MIN_MARKET_CAP = 2e9
PAGE = 250
MAX_PAGES = 8  # per sector; Technology, the largest, has about 300
TTL_UNIVERSE = 60 * 60
TTL_PARTIAL = 10 * 60

# field -> Yahoo quote key. Percentages are in percent (2.5 means 2.5%), as Yahoo sends them.
FIELDS = {
    "price": "regularMarketPrice",
    "change_pct": "regularMarketChangePercent",
    "market_cap": "marketCap",
    "pe": "trailingPE",
    "forward_pe": "forwardPE",
    "pb": "priceToBook",
    "div_yield": "dividendYield",
    "eps": "epsTrailingTwelveMonths",
    "change_52w_pct": "fiftyTwoWeekChangePercent",
    "from_high_pct": "fiftyTwoWeekHighChangePercent",
    "vs_200d_pct": "twoHundredDayAverageChangePercent",
    "volume": "regularMarketVolume",
    "avg_volume": "averageDailyVolume3Month",
    "rating": None,  # analysts' average, 1 = strong buy ... 5 = strong sell
}
OPS = {"gt": lambda a, b: a > b, "lt": lambda a, b: a < b}
MAX_FILTERS = 10


_build_lock = threading.Lock()  # one universe build at a time; later callers wait for it and use the cache


class ScreenerError(Exception):
    """Yahoo's screener failed for every sector."""


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not math.isnan(value) else None


def _rating(text) -> float | None:
    # averageAnalystRating looks like "1.8 - Buy".
    try:
        return float(str(text).split(" ")[0])
    except (TypeError, ValueError):
        return None


def _row(q: dict, sector: str) -> dict:
    row = {"symbol": q.get("symbol"), "name": q.get("shortName") or q.get("longName") or q.get("symbol"),
           "sector": sector, "exchange": q.get("fullExchangeName") or q.get("exchange") or "",
           "currency": q.get("currency") or "USD"}
    for field, key in FIELDS.items():
        row[field] = _rating(q.get("averageAnalystRating")) if key is None else _num(q.get(key))
    row["high_52w"], row["low_52w"] = _num(q.get("fiftyTwoWeekHigh")), _num(q.get("fiftyTwoWeekLow"))
    # Yahoo sends these two as fractions (-0.12), unlike the other percentages.
    for field in ("from_high_pct", "vs_200d_pct"):
        if row[field] is not None:
            row[field] *= 100
    return row


def _common_stock(q: dict) -> bool:
    """Leave out preferred shares (GS-PD), which Yahoo lists under the issuer's market cap but with none of their own."""
    symbol = q.get("symbol") or ""
    return bool(symbol) and q.get("marketCap") is not None and "-P" not in symbol


def _sector(sector: str) -> list[dict]:
    query = EquityQuery("and", [EquityQuery("eq", ["region", "us"]),
                                EquityQuery("gte", ["intradaymarketcap", MIN_MARKET_CAP]),
                                EquityQuery("is-in", ["exchange", "NMS", "NYQ"]),
                                EquityQuery("eq", ["sector", sector])])
    rows: list[dict] = []
    for page in range(MAX_PAGES):
        result = yf.screen(query, size=PAGE, offset=page * PAGE, sortField="intradaymarketcap", sortAsc=False)
        quotes = (result or {}).get("quotes") or []
        rows += [_row(q, sector) for q in quotes if _common_stock(q)]
        if len(quotes) < PAGE or len(rows) >= (result or {}).get("total", 0):
            break
    return rows


def universe() -> dict:
    """{time, rows, failed: [sectors]}: every stock in the universe, largest first."""
    key = "screener:universe"
    cached = cache.get(key)
    if cached is not None:
        return cached
    with _build_lock:
        cached = cache.get(key)
        return cached if cached is not None else _build(key)


def _build(key: str) -> dict:
    rows, failed = [], []
    for sector in SECTORS:
        try:
            rows += _sector(sector)
        except Exception:  # noqa: BLE001 - yfinance raises many kinds; one failed sector shouldn't sink the rest
            failed.append(sector)
    if not rows:
        raise ScreenerError("Yahoo Finance's screener didn't answer; try again in a minute")
    seen, unique = set(), []
    for row in sorted(rows, key=lambda r: r["market_cap"] or 0, reverse=True):
        if row["symbol"] not in seen:
            seen.add(row["symbol"])
            unique.append(row)
    data = {"time": time.time(), "rows": unique, "failed": failed}
    cache.set(key, data, TTL_PARTIAL if failed else TTL_UNIVERSE)
    return data


def parse_filters(text: str) -> list[tuple[str, str, float]]:
    """'pe:lt:20;div_yield:gt:3' -> [('pe', 'lt', 20.0), ('div_yield', 'gt', 3.0)]. Raises ValueError."""
    filters = []
    for part in filter(None, (text or "").split(";")):
        field, op, value = part.split(":")
        if field not in FIELDS or op not in OPS:
            raise ValueError(f"unknown filter {field}:{op}")
        filters.append((field, op, float(value)))
    if len(filters) > MAX_FILTERS:
        raise ValueError(f"at most {MAX_FILTERS} filters")
    return filters


def screen(filters: list[tuple[str, str, float]], sector: str | None = None, sort: str = "market_cap",
           desc: bool = True, limit: int = 200) -> dict:
    """Rows matching every filter (a stock missing a filtered field is left out), sorted, at most `limit`."""
    data = universe()
    rows = [r for r in data["rows"] if not sector or r["sector"] == sector]
    for field, op, value in filters:
        rows = [r for r in rows if r[field] is not None and OPS[op](r[field], value)]
    if sort in ("symbol", "name", "sector"):
        rows.sort(key=lambda r: str(r[sort]).lower(), reverse=desc)
    else:
        present = [r for r in rows if r[sort] is not None]
        present.sort(key=lambda r: r[sort], reverse=desc)
        rows = present + [r for r in rows if r[sort] is None]  # missing values last either way
    return {"time": data["time"], "universe": len(data["rows"]), "matches": len(rows), "failed": data["failed"],
            "rows": rows[:limit], "sectors": SECTORS, "source": "Yahoo Finance", "url": "https://finance.yahoo.com/screener"}


def metrics(symbols: list[str]) -> dict[str, dict]:
    """Screener rows for these symbols (watchlist columns); symbols outside the universe are simply missing."""
    wanted = set(symbols)
    return {r["symbol"]: r for r in universe()["rows"] if r["symbol"] in wanted}
