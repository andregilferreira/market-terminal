"""Market data via yfinance (Phase 1).

yfinance is unofficial and scrapes Yahoo: data is delayed and can break. Keep every yfinance call
inside this module and cache results.
"""

import math
import time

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


# Boards: pages of tiles, each with a month of daily closes for a sparkline. DASH, FX and CRYPTO.
DASHBOARD = [
    ("Indices", [("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq"), ("^DJI", "Dow"), ("^RUT", "Russell 2000"),
                 ("^STOXX50E", "Euro Stoxx 50"), ("^FTSE", "FTSE 100"), ("^GDAXI", "DAX"), ("^N225", "Nikkei 225"),
                 ("^HSI", "Hang Seng")]),
    ("Rates & volatility", [("^IRX", "US 3M yield"), ("^FVX", "US 5Y yield"), ("^TNX", "US 10Y yield"),
                            ("^TYX", "US 30Y yield"), ("^VIX", "VIX")]),
    ("US sectors", [("XLK", "Technology"), ("XLF", "Financials"), ("XLV", "Health care"),
                    ("XLY", "Consumer discretionary"), ("XLP", "Consumer staples"), ("XLE", "Energy"),
                    ("XLI", "Industrials"), ("XLB", "Materials"), ("XLRE", "Real estate"), ("XLU", "Utilities"),
                    ("XLC", "Communication")]),
    ("Currencies", [("DX-Y.NYB", "Dollar index"), ("EURUSD=X", "EUR/USD"), ("GBPUSD=X", "GBP/USD"),
                    ("USDJPY=X", "USD/JPY"), ("USDCHF=X", "USD/CHF"), ("AUDUSD=X", "AUD/USD"),
                    ("USDCAD=X", "USD/CAD"), ("USDCNY=X", "USD/CNY")]),
    ("Commodities", [("GC=F", "Gold"), ("SI=F", "Silver"), ("CL=F", "WTI oil"), ("BZ=F", "Brent oil"),
                     ("NG=F", "Natural gas"), ("HG=F", "Copper"), ("ZW=F", "Wheat"), ("ZC=F", "Corn")]),
    ("Crypto", [("BTC-USD", "Bitcoin"), ("ETH-USD", "Ether"), ("SOL-USD", "Solana"), ("XRP-USD", "XRP")]),
]


def _tile(frame: pd.DataFrame | None, symbol: str, name: str) -> dict:
    tile = {"symbol": symbol, "name": name, "price": None, "change": None, "change_pct": None,
            "month_pct": None, "closes": []}
    if frame is None:
        return tile
    closes = [(d.strftime("%Y-%m-%d"), v) for d, c in frame["Close"].items() if (v := _num(c)) is not None]
    if not closes:
        return tile
    price = closes[-1][1]
    prev = closes[-2][1] if len(closes) > 1 else None
    first = closes[0][1]
    tile.update(price=price, change=price - prev if prev is not None else None,
                change_pct=(price - prev) / prev * 100 if prev else None,
                month_pct=(price - first) / first * 100 if first else None,
                closes=[{"date": d, "value": v} for d, v in closes])
    return tile


FX_BOARD = [
    ("Majors", [("EURUSD=X", "EUR/USD"), ("USDJPY=X", "USD/JPY"), ("GBPUSD=X", "GBP/USD"), ("USDCHF=X", "USD/CHF"),
                ("AUDUSD=X", "AUD/USD"), ("USDCAD=X", "USD/CAD"), ("NZDUSD=X", "NZD/USD"), ("DX-Y.NYB", "Dollar index")]),
    ("Crosses", [("EURGBP=X", "EUR/GBP"), ("EURJPY=X", "EUR/JPY"), ("EURCHF=X", "EUR/CHF"), ("GBPJPY=X", "GBP/JPY"),
                 ("EURAUD=X", "EUR/AUD"), ("AUDJPY=X", "AUD/JPY")]),
    ("Emerging markets", [("USDCNY=X", "USD/CNY"), ("USDINR=X", "USD/INR"), ("USDBRL=X", "USD/BRL"),
                          ("USDMXN=X", "USD/MXN"), ("USDZAR=X", "USD/ZAR"), ("USDTRY=X", "USD/TRY"),
                          ("USDKRW=X", "USD/KRW"), ("USDSGD=X", "USD/SGD")]),
]
CRYPTO_BOARD = [
    ("Largest", [("BTC-USD", "Bitcoin"), ("ETH-USD", "Ether"), ("XRP-USD", "XRP"), ("BNB-USD", "BNB"),
                 ("SOL-USD", "Solana"), ("DOGE-USD", "Dogecoin")]),
    ("Others", [("ADA-USD", "Cardano"), ("TRX-USD", "TRON"), ("AVAX-USD", "Avalanche"), ("LINK-USD", "Chainlink"),
                ("XLM-USD", "Stellar"), ("DOT-USD", "Polkadot"), ("LTC-USD", "Litecoin"), ("BCH-USD", "Bitcoin Cash")]),
    ("Stablecoins & related", [("USDT-USD", "Tether"), ("USDC-USD", "USD Coin"), ("IBIT", "iShares Bitcoin ETF"),
                               ("COIN", "Coinbase"), ("MSTR", "Strategy")]),
]
BOARDS = {"dash": DASHBOARD, "fx": FX_BOARD, "crypto": CRYPTO_BOARD}
# Cross-rate table on the FX board: US dollars per unit, from pairs quoted either way round.
MATRIX = {"USD": None, "EUR": ("EURUSD=X", False), "GBP": ("GBPUSD=X", False), "JPY": ("USDJPY=X", True),
          "CHF": ("USDCHF=X", True), "CAD": ("USDCAD=X", True), "AUD": ("AUDUSD=X", False), "CNY": ("USDCNY=X", True)}


def _matrix(tiles: dict[str, dict]) -> dict | None:
    usd_per = {}
    for cur, pair in MATRIX.items():
        if pair is None:
            usd_per[cur] = 1.0
            continue
        price = tiles.get(pair[0], {}).get("price")
        if price:
            usd_per[cur] = 1 / price if pair[1] else price
    currencies = [c for c in MATRIX if c in usd_per]
    if len(currencies) < 2:
        return None
    return {"currencies": currencies, "rows": [[usd_per[a] / usd_per[b] for b in currencies] for a in currencies]}


def get_dashboard(board: str = "dash") -> dict:
    """{time, groups: [{title, tiles: [{symbol, name, price, change, change_pct, month_pct, closes}]}], matrix?}."""
    def fetch():
        symbols = [s for _, items in BOARDS[board] for s, _ in items]
        try:
            data = yf.download(symbols, period="1mo", interval="1d", group_by="ticker",
                               auto_adjust=False, progress=False, threads=True)
        except Exception as exc:
            raise MarketDataError(f"Yahoo request failed: {exc}") from exc
        groups = [{"title": title, "tiles": [_tile(_frame_for(data, s), s, n) for s, n in items]}
                  for title, items in BOARDS[board]]
        if not any(t["price"] is not None for g in groups for t in g["tiles"]):
            raise MarketDataError("Yahoo returned no prices for the dashboard")
        result = {"time": time.time(), "board": board, "groups": groups}
        if board == "fx":
            result["matrix"] = _matrix({t["symbol"]: t for g in groups for t in g["tiles"]})
        return result

    return cache.remember(f"dashboard:{board}", cache.TTL_HISTORY, fetch)


def currency_of(symbol: str) -> str | None:
    """The currency Yahoo quotes this symbol in (e.g. "USD", "EUR", "GBp" for pence). Cached daily."""
    return _details(symbol.strip().upper())["currency"]


def get_closes(symbols: list[str], period: str = "1y") -> dict[str, list[list]]:
    """Daily closes per symbol, {symbol: [[YYYY-MM-DD, close], ...]}, from one batched download; cached 1 hour.

    Symbols Yahoo doesn't know come back empty.
    """
    symbols = sorted(set(symbols))

    def fetch():
        try:
            data = yf.download(symbols, period=period, interval="1d", group_by="ticker",
                               auto_adjust=True, progress=False, threads=True)
        except Exception as exc:
            raise MarketDataError(f"Yahoo request failed: {exc}") from exc
        result = {}
        for symbol in symbols:
            frame = _frame_for(data, symbol)
            result[symbol] = [] if frame is None else [
                [d.strftime("%Y-%m-%d"), v] for d, c in frame["Close"].items() if (v := _num(c)) is not None]
        return result

    return cache.remember(f"closes:{period}:{','.join(symbols)}", 60 * 60, fetch)
