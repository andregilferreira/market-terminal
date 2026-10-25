"""Earnings, dividends and analyst ratings, with yfinance replaced by fakes (no network)."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import company

client = TestClient(app)

NY = "America/New_York"


class FakeTicker:
    """Shaped like yfinance 1.7's responses for AAPL; any other symbol gets empty results like crypto does."""
    calls = 0
    fail = False

    def __init__(self, symbol):
        self.full = symbol == "AAPL"
        FakeTicker.calls += 1

    def _check(self):
        if FakeTicker.fail:
            raise RuntimeError("rate limited")

    @property
    def calendar(self):
        self._check()
        if not self.full:
            return {}
        return {"Dividend Date": dt.date(2026, 8, 13), "Ex-Dividend Date": dt.date(2026, 8, 10),
                "Earnings Date": [dt.date(2026, 11, 2)], "Earnings High": 2.06, "Earnings Low": 1.93,
                "Earnings Average": 1.98, "Revenue Average": 113e9}

    def get_info(self):
        self._check()
        if not self.full:
            return {"currency": "USD"}
        return {"currency": "USD", "dividendRate": 1.08, "dividendYield": 0.31, "payoutRatio": 0.12,
                "recommendationKey": "buy", "numberOfAnalystOpinions": 39}

    def get_earnings_dates(self, limit):
        self._check()
        if not self.full:
            return None
        idx = pd.DatetimeIndex(["2026-11-02 16:00", "2026-07-30 16:00", "2026-04-30 16:00"], tz=NY)
        return pd.DataFrame({"EPS Estimate": [1.98, 1.89, 1.94], "Reported EPS": [np.nan, 2.02, 2.01],
                             "Surprise(%)": [np.nan, 6.74, 3.46]}, index=idx)

    @property
    def earnings_history(self):
        return pd.DataFrame()

    @property
    def dividends(self):
        self._check()
        if not self.full:
            return pd.Series(dtype=object)
        idx = pd.DatetimeIndex(["2015-05-11 09:30", "2026-05-11 09:30", "2026-08-10 09:30"], tz=NY)
        return pd.Series([0.13, 0.27, 0.27], index=idx, name="Dividends")

    @property
    def recommendations_summary(self):
        self._check()
        if not self.full:
            return pd.DataFrame()
        return pd.DataFrame({"period": ["0m", "-1m"], "strongBuy": [6, 6], "buy": [18, 19], "hold": [14, 13],
                             "sell": [3, 3], "strongSell": [3, 3]})

    @property
    def analyst_price_targets(self):
        self._check()
        if not self.full:
            return {}
        return {"current": 347.7, "high": 405.0, "low": 240.0, "mean": 329.2, "median": 335.0}

    @property
    def upgrades_downgrades(self):
        self._check()
        if not self.full:
            return pd.DataFrame()
        idx = pd.DatetimeIndex(["2026-10-01 11:00", "2026-10-20 09:46"], name="GradeDate")
        return pd.DataFrame({"Firm": ["Needham", "Loop Capital"], "ToGrade": ["Hold", "Hold"],
                             "FromGrade": ["Hold", "Buy"], "Action": ["reit", "down"],
                             "currentPriceTarget": [0.0, 330.0], "priorPriceTarget": [0.0, 370.0]}, index=idx)

    @property
    def major_holders(self):
        self._check()
        if not self.full:
            return pd.DataFrame()
        return pd.DataFrame({"Value": [0.0165, 0.6635, 0.6746, 7707.0]},
                            index=pd.Index(["insidersPercentHeld", "institutionsPercentHeld",
                                            "institutionsFloatPercentHeld", "institutionsCount"], name="Breakdown"))

    def _holders(self, names, shares):
        self._check()
        if not self.full:
            return pd.DataFrame()
        return pd.DataFrame({"Date Reported": pd.to_datetime(["2026-06-30"] * len(names)), "Holder": names,
                             "pctHeld": [s / 1.46e10 for s in shares], "Shares": shares,
                             "Value": [s * 350 for s in shares], "pctChange": [0.016, -0.0131][:len(names)]})

    @property
    def institutional_holders(self):
        # Yahoo doesn't always sort by size.
        return self._holders(["Vanguard", "Blackrock Inc."], [959107911, 1162996939])

    @property
    def mutualfund_holders(self):
        return self._holders(["Vanguard 500 Index Fund"], [380610709])


@pytest.fixture(autouse=True)
def yahoo(monkeypatch):
    FakeTicker.calls = 0
    FakeTicker.fail = False
    monkeypatch.setattr(company.yf, "Ticker", FakeTicker)


def test_earnings_next_and_history():
    e = company.get_earnings("aapl")
    assert e["next"] == {"date": "2026-11-02", "eps_estimate": 1.98, "eps_low": 1.93, "eps_high": 2.06,
                         "revenue_estimate": 113e9}
    # Unreported quarters are dropped; oldest first.
    assert [r["date"] for r in e["history"]] == ["2026-04-30", "2026-07-30"]
    assert e["history"][-1] == {"date": "2026-07-30", "eps_estimate": 1.89, "eps_actual": 2.02, "surprise_pct": 6.74}


def test_dividends_keep_recent_payments():
    d = company.get_earnings("AAPL")["dividends"]
    assert d["rate"] == 1.08 and d["yield_pct"] == 0.31 and d["payout_pct"] == pytest.approx(12.0)
    assert d["ex_date"] == "2026-08-10" and d["pay_date"] == "2026-08-13"
    assert [p["date"] for p in d["payments"]] == ["2026-05-11", "2026-08-10"]  # 2015 is older than 5 years


def test_analysts():
    a = company.get_analysts("AAPL")
    assert a["counts"] == {"strong_buy": 6, "buy": 18, "hold": 14, "sell": 3, "strong_sell": 3}
    assert a["prior_counts"]["buy"] == 19
    assert a["consensus"] == "buy" and a["analysts"] == 39
    assert a["targets"]["mean"] == 329.2
    # Newest first; Yahoo's 0 target means "none".
    first, second = a["changes"]
    assert first == {"date": "2026-10-20", "firm": "Loop Capital", "action": "Downgrade", "to_grade": "Hold",
                     "from_grade": "Buy", "target": 330.0, "prior_target": 370.0}
    assert second["action"] == "Reiterates" and second["target"] is None


def test_results_are_cached():
    company.get_earnings("AAPL")
    company.get_earnings("AAPL")
    assert FakeTicker.calls == 1


def test_routes():
    assert client.get("/api/earnings/AAPL").json()["next"]["date"] == "2026-11-02"
    assert client.get("/api/analysts/AAPL").json()["counts"]["hold"] == 14


def test_no_company_data_is_404():
    assert client.get("/api/earnings/BTC-USD").status_code == 404
    assert client.get("/api/analysts/EURUSD=X").status_code == 404


def test_yahoo_failure_is_502():
    FakeTicker.fail = True
    assert client.get("/api/earnings/AAPL").status_code == 502
    assert client.get("/api/analysts/AAPL").status_code == 502


def test_partial_results_expire_sooner(monkeypatch):
    ttls = []
    monkeypatch.setattr(company.cache, "set", lambda key, value, ttl: ttls.append(ttl))  # so nothing is cached
    company.get_earnings("AAPL")
    monkeypatch.setattr(FakeTicker, "calendar", property(lambda self: {}))  # Yahoo silently returned nothing
    assert company.get_earnings("AAPL")["history"]
    assert ttls == [company.cache.TTL_DAILY, company.TTL_PARTIAL]


def test_holders():
    h = company.get_holders("AAPL")
    assert h["currency"] == "USD"
    assert h["summary"] == {"insiders_pct": pytest.approx(1.65), "institutions_pct": pytest.approx(66.35),
                            "institutions_float_pct": pytest.approx(67.46), "institutions_count": 7707}
    first, second = h["institutions"]
    assert first["holder"] == "Blackrock Inc." and second["holder"] == "Vanguard"  # largest first
    assert first["reported"] == "2026-06-30" and first["change_pct"] == pytest.approx(-1.31)
    assert first["pct_held"] == pytest.approx(7.97, abs=0.01)
    assert [f["holder"] for f in h["funds"]] == ["Vanguard 500 Index Fund"]


def test_holders_routes():
    assert client.get("/api/holders/AAPL").json()["summary"]["institutions_count"] == 7707
    assert client.get("/api/holders/BTC-USD").status_code == 404
    FakeTicker.fail = True
    assert client.get("/api/holders/MSFT").status_code == 502
