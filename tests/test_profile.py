"""Company snapshot (/api/profile) from a fake yfinance Ticker (no network)."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import company

client = TestClient(app)

INFO = {"AAPL": {"quoteType": "EQUITY", "longName": "Apple Inc.", "sector": "Technology", "industry": "Consumer Electronics",
                 "fullTimeEmployees": 150000, "marketCap": 5e12, "trailingPE": 39.5, "profitMargins": 0.276,
                 "dividendYield": 0.31, "currency": "USD", "longBusinessSummary": "Makes phones."},
        "EURUSD=X": {"quoteType": "CURRENCY", "shortName": "EUR/USD"}}


@pytest.fixture(autouse=True)
def yahoo(monkeypatch):
    class FakeTicker:
        def __init__(self, symbol):
            self.symbol = symbol

        def get_info(self):
            return INFO.get(self.symbol, {})

    monkeypatch.setattr(company.yf, "Ticker", FakeTicker)


def test_profile_ratios():
    data = client.get("/api/profile/aapl").json()
    assert data["name"] == "Apple Inc." and data["employees"] == 150000
    r = data["ratios"]
    assert r["pe"] == 39.5 and r["profit_margin"] == pytest.approx(27.6)  # fraction -> percent
    assert r["div_yield"] == 0.31 and r["roe"] is None                   # Yahoo's yield is already in percent


def test_profile_not_a_stock():
    assert client.get("/api/profile/EURUSD=X").status_code == 404
