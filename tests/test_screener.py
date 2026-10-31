"""Screener: universe build from a fake Yahoo screener, filters, sorting and the route (no network)."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import screener

client = TestClient(app)


def quote(symbol, cap, pe=None, dy=None, high=-0.1, rating=None):
    return {"symbol": symbol, "shortName": symbol + " Inc", "marketCap": cap, "trailingPE": pe, "dividendYield": dy,
            "fiftyTwoWeekHighChangePercent": high, "regularMarketPrice": 10.0,
            "averageAnalystRating": rating, "fullExchangeName": "NasdaqGS"}


FAKE = {
    "Technology": [quote("AAA", 3e12, pe=35, rating="1.8 - Buy"), quote("BBB", 5e9, pe=12, dy=1.0)],
    "Utilities": [quote("CCC", 8e10, pe=18, dy=3.5), quote("BBB", 5e9),  # duplicate listing is dropped
                  quote("CCC-PA", None, pe=1, dy=6.0)],                   # preferred share is dropped
}


@pytest.fixture
def yahoo(monkeypatch):
    calls = []

    def screen(query, size, offset, sortField, sortAsc):
        sector = next(o.operands[1] for o in query.operands if o.operands[0] == "sector")
        calls.append(sector)
        if sector == "Energy":
            raise RuntimeError("Invalid Crumb")
        quotes = FAKE.get(sector, [])
        return {"total": len(quotes), "quotes": quotes}

    monkeypatch.setattr(screener.yf, "screen", screen)
    return calls


def test_universe_tags_sectors_and_survives_a_failed_sector(yahoo):
    data = screener.universe()
    assert [r["symbol"] for r in data["rows"]] == ["AAA", "CCC", "BBB"]  # largest first, no duplicates
    assert data["rows"][0]["sector"] == "Technology" and data["rows"][0]["rating"] == 1.8
    assert data["rows"][0]["from_high_pct"] == pytest.approx(-10)  # Yahoo's fraction turned into percent
    assert data["failed"] == ["Energy"]
    screener.universe()
    assert len(yahoo) == len(screener.SECTORS)  # second call came from the cache


def test_filters_and_sort(yahoo):
    result = screener.screen(screener.parse_filters("pe:lt:20"), sort="div_yield")
    assert [r["symbol"] for r in result["rows"]] == ["CCC", "BBB"] and result["matches"] == 2
    result = screener.screen([], sector="Technology", sort="pe", desc=False)
    assert [r["symbol"] for r in result["rows"]] == ["BBB", "AAA"]


def test_parse_filters_rejects_unknown():
    with pytest.raises(ValueError):
        screener.parse_filters("secret:gt:1")
    with pytest.raises(ValueError):
        screener.parse_filters("pe:eq:1")


def test_route(yahoo):
    ok = client.get("/api/screener", params={"filters": "div_yield:gt:3"})
    assert ok.status_code == 200 and [r["symbol"] for r in ok.json()["rows"]] == ["CCC"]
    assert client.get("/api/screener", params={"filters": "pe:lt:x"}).status_code == 400
    assert client.get("/api/screener", params={"sector": "Toys"}).status_code == 400
    assert client.get("/api/screener", params={"sort": "__class__"}).status_code == 400


def test_all_sectors_failing_is_502(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(screener.yf, "screen", boom)
    assert client.get("/api/screener").status_code == 502


def test_metrics_route(yahoo):
    data = client.get("/api/metrics", params={"symbols": "aaa,EURUSD=X"}).json()
    assert list(data) == ["AAA"] and data["AAA"]["pe"] == 35
