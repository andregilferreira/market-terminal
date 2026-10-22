"""Market source and routes, with yfinance replaced by fakes (no network)."""

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import market

client = TestClient(app)


def ohlcv(closes, index):
    return pd.DataFrame({"Open": closes, "High": [c + 1 for c in closes], "Low": [c - 1 for c in closes],
                         "Close": closes, "Volume": [1000.0] * len(closes)}, index=index)


def fake_download(frames):
    """yf.download stand-in returning a (Ticker, Price) MultiIndex frame like group_by="ticker"."""
    calls = []

    def download(symbols, **kwargs):
        calls.append(list(symbols))
        # Like Yahoo, unknown symbols come back as all-NaN columns.
        nan = ohlcv([np.nan] * len(DAYS), DAYS)
        return pd.concat({s: frames.get(s, nan) for s in symbols}, axis=1)

    download.calls = calls
    return download


DAYS = pd.to_datetime(["2026-10-19", "2026-10-20", "2026-10-21"])


@pytest.fixture
def yahoo(monkeypatch):
    frames = {
        "AAPL": ohlcv([100.0, 110.0, 99.0], DAYS),
        # Stocks don't trade on some days crypto does: NaN rows must be skipped per ticker.
        "MSFT": ohlcv([200.0, 210.0, np.nan], DAYS),
    }
    download = fake_download(frames)
    monkeypatch.setattr(market.yf, "download", download)

    class FakeTicker:
        def __init__(self, symbol):
            self.symbol = symbol

        def get_info(self):
            return {"longName": "Apple Inc.", "fullExchangeName": "NasdaqGS", "currency": "USD",
                    "marketCap": 3.5e12}

        def history(self, period, interval, auto_adjust):
            if self.symbol == "NOPE":
                return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])
            if interval.endswith("m"):
                idx = pd.date_range("2026-10-21 09:30", periods=3, freq="5min", tz="America/New_York")
            else:
                idx = DAYS
            return ohlcv([1.0, 2.0, 3.0], idx)

    monkeypatch.setattr(market.yf, "Ticker", FakeTicker)
    return download


def test_quotes_change_and_nan_rows(yahoo):
    aapl, msft = market.get_quotes(["aapl", "MSFT"])
    assert aapl["symbol"] == "AAPL"
    assert aapl["price"] == 99.0 and aapl["prev_close"] == 110.0
    assert aapl["change"] == pytest.approx(-11.0)
    assert aapl["change_pct"] == pytest.approx(-10.0)
    assert msft["price"] == 210.0 and msft["as_of"] == "2026-10-20"


def test_quotes_are_cached(yahoo):
    market.get_quotes(["AAPL"])
    market.get_quotes(["AAPL", "MSFT"])
    assert yahoo.calls == [["AAPL"], ["MSFT"]]


def test_unknown_symbols_left_out(yahoo):
    assert [q["symbol"] for q in market.get_quotes(["AAPL", "ZZZZ"])] == ["AAPL"]


def test_quote_includes_details(yahoo):
    q = market.get_quote("AAPL")
    assert q["name"] == "Apple Inc." and q["market_cap"] == 3.5e12 and q["price"] == 99.0


def test_history_daily_uses_date_strings(yahoo):
    bars = market.get_history("AAPL", "6M")
    assert bars[0] == {"time": "2026-10-19", "open": 1.0, "high": 2.0, "low": 0.0, "close": 1.0, "volume": 1000.0}


def test_history_intraday_shows_exchange_clock(yahoo):
    bars = market.get_history("AAPL", "1D")
    # 09:30 New York shown as 09:30 on the chart's UTC axis.
    assert bars[0]["time"] == int(pd.Timestamp("2026-10-21 09:30", tz="UTC").timestamp())


def test_routes(yahoo):
    assert client.get("/api/quote/AAPL").json()["price"] == 99.0
    assert [q["symbol"] for q in client.get("/api/quotes?symbols=AAPL,MSFT").json()] == ["AAPL", "MSFT"]
    assert len(client.get("/api/history/AAPL?range=1Y").json()) == 3


def test_route_errors(yahoo):
    assert client.get("/api/quote/ZZZZ").status_code == 404
    assert client.get("/api/history/NOPE?range=1M").status_code == 404
    assert client.get("/api/history/AAPL?range=7Y").status_code == 400


def test_yahoo_failure_is_502(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("rate limited")

    monkeypatch.setattr(market.yf, "download", broken)
    assert client.get("/api/quote/AAPL").status_code == 502


def test_search(monkeypatch):
    class FakeSearch:
        def __init__(self, query, max_results, news_count):
            self.quotes = [{"symbol": "AAPL", "longname": "Apple Inc.", "exchDisp": "NASDAQ", "typeDisp": "Equity"},
                           {"shortname": "no symbol"}]

    monkeypatch.setattr(market.yf, "Search", FakeSearch)
    assert client.get("/api/search?q=apple").json() == [
        {"symbol": "AAPL", "name": "Apple Inc.", "exchange": "NASDAQ", "type": "Equity"}]
