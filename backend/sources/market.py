"""Market data via yfinance (Phase 1).

yfinance is unofficial and scrapes Yahoo: data is delayed and can break. Keep every yfinance call
inside this module and cache results.
"""

RANGES = {"1D": ("1d", "5m"), "5D": ("5d", "30m"), "1M": ("1mo", "1d"),
          "6M": ("6mo", "1d"), "1Y": ("1y", "1d"), "5Y": ("5y", "1wk")}

# Default overview panel: indices, FX, rates, crypto.
SNAPSHOT_SYMBOLS = ["^GSPC", "^IXIC", "^DJI", "^VIX", "EURUSD=X", "GBPUSD=X", "USDJPY=X",
                    "^TNX", "GC=F", "CL=F", "BTC-USD", "ETH-USD"]


def get_quote(symbol: str) -> dict:
    """Price, change, change %, volume, market cap, currency, name."""
    raise NotImplementedError


def get_history(symbol: str, range_key: str = "6M") -> list[dict]:
    """OHLCV bars as [{time, open, high, low, close, volume}] for Lightweight Charts."""
    raise NotImplementedError


def search(query: str) -> list[dict]:
    """Ticker search results: [{symbol, name, exchange, type}]."""
    raise NotImplementedError


def get_snapshot() -> list[dict]:
    """Quotes for SNAPSHOT_SYMBOLS."""
    raise NotImplementedError
