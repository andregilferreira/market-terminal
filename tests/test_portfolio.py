"""Portfolio analytics from fake prices (no network)."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import company, market, portfolio

client = TestClient(app)

DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-05", periods=60)]


def line(start, step):
    return [[d, start + i * step] for i, d in enumerate(DAYS)]


@pytest.fixture
def prices(monkeypatch):
    closes = {"AAA": line(100, 1), "LON.L": line(200, 0), "SPY": line(500, 2), "^IRX": line(4, 0),
              "GBPUSD=X": line(1.25, 0)}
    currencies = {"AAA": "USD", "LON.L": "GBp"}
    asked = []

    def get_closes(symbols, period="1y"):
        asked.append(sorted(symbols))
        return {s: closes.get(s, []) for s in symbols}

    monkeypatch.setattr(market, "get_closes", get_closes)
    monkeypatch.setattr(market, "currency_of", lambda s: currencies.get(s, "USD"))
    monkeypatch.setattr(company, "get_profile", lambda s: {"sector": "Technology"})
    return asked


def test_analytics_converts_and_measures(prices):
    data = portfolio.analyze([("AAA", 10), ("LON.L", 100)], "USD")
    assert "GBPUSD=X" in prices[0]
    lon = next(h for h in data["holdings"] if h["symbol"] == "LON.L")
    assert lon["currency"] == "GBP" and lon["value"] == pytest.approx(100 * 2.00 * 1.25)  # pence -> pounds -> dollars
    m = data["metrics"]
    assert m["period_return_pct"] == pytest.approx((10 * 159 + 250) / (10 * 100 + 250) * 100 - 100)
    assert m["max_drawdown_pct"] == 0 and m["risk_free_pct"] == 4
    assert m["beta"] is not None and data["sectors"] == [{"name": "Technology", "weight_pct": pytest.approx(100)}]
    assert sum(h["weight_pct"] for h in data["holdings"]) == pytest.approx(100)


def test_unknown_holding_is_listed_as_missing(prices):
    data = portfolio.analyze([("AAA", 1), ("NOPE", 1)], "USD")
    assert data["missing"] == ["NOPE"] and [h["symbol"] for h in data["holdings"]] == ["AAA"]


def test_route_validates(prices):
    assert client.get("/api/portfolio/analytics", params={"holdings": "AAA:10"}).status_code == 200
    assert client.get("/api/portfolio/analytics", params={"holdings": "AAA:-1"}).status_code == 400
    assert client.get("/api/portfolio/analytics", params={"holdings": "AAA:1", "base": "dollars"}).status_code == 400
    assert client.get("/api/portfolio/analytics", params={"holdings": "NOPE:1"}).status_code == 422


def test_fx_route_handles_pence(monkeypatch):
    monkeypatch.setattr(market, "currency_of", lambda s: {"VOD.L": "GBp", "SAP.DE": "EUR"}.get(s, "USD"))
    monkeypatch.setattr(market, "get_quotes", lambda pairs: [{"symbol": "GBPEUR=X", "price": 1.2},
                                                             {"symbol": "USDEUR=X", "price": 0.9}])
    data = client.get("/api/portfolio/fx", params={"symbols": "vod.l,SAP.DE,AAPL", "base": "eur"}).json()
    rates = {s: v["rate"] for s, v in data["symbols"].items()}
    assert rates == {"VOD.L": pytest.approx(0.012), "SAP.DE": 1.0, "AAPL": 0.9}
