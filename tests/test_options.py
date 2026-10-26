"""Option chains and the expected move, with yfinance replaced by a fake (no network)."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import options

client = TestClient(app)

EXPIRIES = ("2026-10-26", "2026-10-30", "2026-11-20")


def _side(strikes, bids, asks, itm):
    n = len(strikes)
    return pd.DataFrame({"strike": strikes, "lastPrice": [b + 0.1 for b in bids], "bid": bids, "ask": asks,
                         "volume": [100.0] * n, "openInterest": [1000.0] * n, "impliedVolatility": [0.3] * n,
                         "inTheMoney": itm})


class FakeTicker:
    """Shaped like yfinance 1.7's option data for AAPL at $101; any other symbol has no options, like crypto."""
    calls = 0
    fail = False

    def __init__(self, symbol):
        self.full = symbol == "AAPL"

    @property
    def options(self):
        if FakeTicker.fail:
            raise RuntimeError("rate limited")
        return EXPIRIES if self.full else ()

    def option_chain(self, expiry):
        FakeTicker.calls += 1
        calls = _side([95.0, 100.0, 105.0], [6.5, 3.0, 1.0], [6.7, 3.2, 1.2], [True, True, False])
        # The 110 put has no quote yet, and the 95 put trades only as a last price.
        puts = _side([95.0, 100.0, 105.0, 110.0], [0.0, 1.9, 4.5, np.nan], [0.0, 2.1, 4.7, np.nan],
                     [False, False, True, True])
        return SimpleNamespace(calls=calls, puts=puts, underlying={"regularMarketPrice": 101.0, "currency": "USD"})


@pytest.fixture(autouse=True)
def yahoo(monkeypatch):
    FakeTicker.calls = 0
    FakeTicker.fail = False
    monkeypatch.setattr(options.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(options, "RETRY_DELAY", 0)
    monkeypatch.setattr(options.pd.Timestamp, "now", classmethod(lambda cls, tz=None: pd.Timestamp("2026-10-26 14:00")))


def test_default_expiry_skips_today():
    o = options.get_options("aapl")
    assert o["symbol"] == "AAPL" and o["expiry"] == "2026-10-30" and o["expiries"] == list(EXPIRIES)
    assert o["price"] == 101.0 and o["currency"] == "USD"


def test_rows_merge_calls_and_puts_by_strike():
    rows = options.get_options("AAPL")["rows"]
    assert [r["strike"] for r in rows] == [95.0, 100.0, 105.0, 110.0]
    assert rows[1]["call"] == {"last": 3.1, "bid": 3.0, "ask": 3.2, "volume": 100.0, "open_interest": 1000.0,
                               "iv": pytest.approx(30.0), "itm": True}
    assert rows[3]["call"] is None and rows[3]["put"]["bid"] is None


def test_expected_move_from_atm_straddle():
    m = options.get_options("AAPL")["expected_move"]
    # 100 is nearest to $101: call mid 3.1 + put mid 2.0.
    assert m["strike"] == 100.0 and m["move"] == pytest.approx(5.1) and m["move_pct"] == pytest.approx(5.1 / 101 * 100)
    assert m["low"] == pytest.approx(95.9) and m["high"] == pytest.approx(106.1)
    assert m["days"] == 4 and m["iv"] == pytest.approx(30.0)


def test_put_call_ratios():
    o = options.get_options("AAPL")
    assert o["put_call_volume"] == pytest.approx(4 / 3) and o["put_call_oi"] == pytest.approx(4 / 3)


def test_mid_falls_back_to_last_trade():
    assert options._mid({"bid": 0.0, "ask": 0.0, "last": 0.1}) == 0.1
    assert options._mid({"bid": None, "ask": None, "last": None}) is None


def test_chain_is_cached_per_expiry():
    options.get_options("AAPL")
    options.get_options("AAPL")
    options.get_options("AAPL", "2026-11-20")
    assert FakeTicker.calls == 2


def test_routes():
    assert client.get("/api/options/AAPL").json()["expected_move"]["strike"] == 100.0
    assert client.get("/api/options/AAPL?expiry=2026-11-20").json()["expiry"] == "2026-11-20"
    assert client.get("/api/options/AAPL?expiry=2027-01-01").status_code == 400


def test_no_options_is_404():
    assert client.get("/api/options/BTC-USD").status_code == 404


def test_empty_expiries_are_retried_and_cached_briefly(monkeypatch):
    answers = iter([(), EXPIRIES])  # Yahoo's silent empty answer, then the real list
    monkeypatch.setattr(FakeTicker, "options", property(lambda self: next(answers)))
    assert options.get_options("AAPL")["expiry"] == "2026-10-30"

    ttls = []
    monkeypatch.setattr(options.cache, "set", lambda key, value, ttl: ttls.append(ttl))
    monkeypatch.setattr(FakeTicker, "options", property(lambda self: ()))
    with pytest.raises(options.SymbolNotFound):
        options.get_options("BTC-USD")
    assert ttls == [options.TTL_NO_OPTIONS]


def test_yahoo_failure_is_502():
    FakeTicker.fail = True
    assert client.get("/api/options/AAPL").status_code == 502
