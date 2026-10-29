"""Market data via yfinance (Phase 1).

yfinance is unofficial and scrapes Yahoo: data is delayed and can break. Keep every yfinance call
inside this module and cache results.
"""

import math

import pandas as pd
import yfinance as yf

from backend import cache

RANGES = {"1D": ("1d", "5m"), "5D": ("5d", "30m"), "1M": ("1mo", "1d"),
          "6M": ("6mo", "1d"), "1Y": ("1y", "1d"), "5Y": ("5y", "1wk")}

# Default overview panel: indices, FX, rates, crypto.
SNAPSHOT_SYMBOLS = ["^GSPC", "^IXIC", "^DJI", "^VIX", "EURUSD=X", "GBPUSD=X", "USDJPY=X",
                    "^TNX", "GC=F", "CL=F", "BTC-USD", "ETH-USD"]
SNAPSHOT_NAMES = {"^GSPC": "S&P 500", "^IXIC": "Nasdaq", "^DJI": "Dow", "^VIX": "VIX",
                  "EURUSD=X": "EUR/USD", "GBPUSD=X": "GBP/USD", "USDJPY=X": "USD/JPY",
                  "^TNX": "US 10Y", "GC=F": "Gold", "CL=F": "WTI Oil",
                  "BTC-USD": "Bitcoin", "ETH-USD": "Ether"}


class MarketDataError(Exception):
    """Yahoo failed or returned something unusable."""


class SymbolNotFound(MarketDataError):
    """Yahoo has no data for this symbol."""


def _num(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(value) else value


def _frame_for(data: pd.DataFrame, symbol: str) -> pd.DataFrame | None:
    """Pull one ticker's OHLCV columns out of a yf.download result."""
    if isinstance(data.columns, pd.MultiIndex):
        if symbol not in data.columns.get_level_values(0):
            return None
        data = data[symbol]
    data = data.dropna(subset=["Close"])
    return data if len(data) else None


def _download_quotes(symbols: list[str]) -> dict[str, dict]:
    try:
        data = yf.download(symbols, period="5d", interval="1d", group_by="ticker",
                           auto_adjust=False, progress=False, threads=True)
    except Exception as exc:
        raise MarketDataError(f"Yahoo request failed: {exc}") from exc
    quotes = {}
    for symbol in symbols:
        frame = _frame_for(data, symbol)
        if frame is None:
            continue
        last = frame.iloc[-1]
        price = _num(last["Close"])
        prev = _num(frame.iloc[-2]["Close"]) if len(frame) > 1 else None
        change = price - prev if prev is not None else None
        quotes[symbol] = {
            "symbol": symbol,
            "price": price,
            "prev_close": prev,
            "change": change,
            "change_pct": change / prev * 100 if change is not None and prev else None,
            "volume": _num(last.get("Volume")),
            "as_of": frame.index[-1].strftime("%Y-%m-%d"),
        }
    return quotes


def get_quotes(symbols: list[str]) -> list[dict]:
    """Price, change and change % for several symbols in one Yahoo request (cached per symbol).

    Symbols Yahoo doesn't know are left out of the result.
    """
    symbols = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
    quotes = {s: q for s in symbols if (q := cache.get(f"quote:{s}")) is not None}
    missing = [s for s in symbols if s not in quotes]
    if missing:
        for symbol, quote in _download_quotes(missing).items():
            cache.set(f"quote:{symbol}", quote, cache.TTL_QUOTE)
            quotes[symbol] = quote
    return [quotes[s] for s in symbols if s in quotes]


def _details(symbol: str) -> dict:
    """Name, exchange, currency and market cap. These change slowly, so they're cached for a day."""
    def fetch():
        ticker = yf.Ticker(symbol)
        details = {"name": None, "exchange": None, "currency": None, "market_cap": None}
        try:
            info = ticker.get_info()
            details["name"] = info.get("longName") or info.get("shortName")
            details["exchange"] = info.get("fullExchangeName") or info.get("exchange")
            details["currency"] = info.get("currency")
            details["market_cap"] = _num(info.get("marketCap"))
        except Exception:  # noqa: BLE001, S110
            pass  # Name and market cap are nice to have; the quote still works without them.
        return details
    return cache.remember(f"details:{symbol}", cache.TTL_DAILY, fetch)


def get_quote(symbol: str) -> dict:
    """Price, change, change %, volume, market cap, currency, name."""
    symbol = symbol.strip().upper()
    quotes = get_quotes([symbol])
    if not quotes:
        raise SymbolNotFound(symbol)
    return {**quotes[0], **_details(symbol)}


def get_history(symbol: str, range_key: str = "6M") -> list[dict]:
    """OHLCV bars as [{time, open, high, low, close, volume}] for Lightweight Charts.

    Daily bars use "YYYY-MM-DD" times. Intraday bars use Unix seconds shifted by the exchange's UTC
    offset, because Lightweight Charts shows times as UTC and we want the exchange's local clock.
    """
    symbol = symbol.strip().upper()
    if range_key not in RANGES:
        raise ValueError(f"Unknown range {range_key!r}; use one of {', '.join(RANGES)}")
    period, interval = RANGES[range_key]
    intraday = interval.endswith("m")

    def fetch():
        try:
            data = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=True)
        except Exception as exc:
            raise MarketDataError(f"Yahoo request failed: {exc}") from exc
        data = data.dropna(subset=["Open", "High", "Low", "Close"])
        if data.empty:
            raise SymbolNotFound(symbol)
        bars = []
        for ts, row in data.iterrows():
            if intraday:
                offset = ts.utcoffset().total_seconds() if ts.tzinfo else 0
                time_value = int(ts.timestamp() + offset)
            else:
                time_value = ts.strftime("%Y-%m-%d")
            bars.append({"time": time_value, "open": float(row["Open"]), "high": float(row["High"]),
                         "low": float(row["Low"]), "close": float(row["Close"]),
                         "volume": _num(row.get("Volume")) or 0})
        return bars

    return cache.remember(f"history:{symbol}:{range_key}", cache.TTL_QUOTE if intraday else cache.TTL_HISTORY, fetch)


def search(query: str) -> list[dict]:
    """Ticker search results: [{symbol, name, exchange, type}]."""
    query = query.strip()
    if not query:
        return []

    def fetch():
        try:
            results = yf.Search(query, max_results=8, news_count=0).quotes
        except Exception as exc:
            raise MarketDataError(f"Yahoo search failed: {exc}") from exc
        return [{"symbol": r["symbol"],
                 "name": r.get("longname") or r.get("shortname") or "",
                 "exchange": r.get("exchDisp") or r.get("exchange") or "",
                 "type": r.get("typeDisp") or r.get("quoteType") or ""}
                for r in results if r.get("symbol")]

    return cache.remember(f"search:{query.lower()}", cache.TTL_DAILY, fetch)


def get_snapshot() -> list[dict]:
    """Quotes for SNAPSHOT_SYMBOLS."""
    return [{**q, "name": SNAPSHOT_NAMES[q["symbol"]]} for q in get_quotes(SNAPSHOT_SYMBOLS)]
