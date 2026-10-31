"""Market dashboard (DASH) from a fake yf.download (no network)."""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_market import DAYS, fake_download, ohlcv

from backend.main import app
from backend.sources import market

client = TestClient(app)


@pytest.fixture
def yahoo(monkeypatch):
    download = fake_download({"^GSPC": ohlcv([100.0, 110.0, 99.0], DAYS),
                              "BTC-USD": ohlcv([50.0, np.nan, 55.0], DAYS)})
    monkeypatch.setattr(market.yf, "download", download)
    return download


def test_dashboard_groups_and_changes(yahoo):
    data = client.get("/api/dashboard").json()
    tiles = {t["symbol"]: t for g in data["groups"] for t in g["tiles"]}
    assert data["groups"][0]["title"] == "Indices"
    spx = tiles["^GSPC"]
    assert spx["price"] == 99.0 and spx["change"] == -11.0 and spx["month_pct"] == pytest.approx(-1)
    assert [p["value"] for p in spx["closes"]] == [100.0, 110.0, 99.0]
    assert [p["value"] for p in tiles["BTC-USD"]["closes"]] == [50.0, 55.0]  # NaN day skipped
    assert tiles["XLK"]["price"] is None and tiles["XLK"]["closes"] == []    # missing symbol stays as an empty tile
    client.get("/api/dashboard")
    assert len(yahoo.calls) == 1  # cached


def test_fx_board_cross_rates(monkeypatch):
    monkeypatch.setattr(market.yf, "download", fake_download({"EURUSD=X": ohlcv([1.2, 1.2, 1.25], DAYS),
                                                                "USDJPY=X": ohlcv([150.0, 150.0, 150.0], DAYS)}))
    data = client.get("/api/dashboard", params={"board": "fx"}).json()
    m = data["matrix"]
    assert m["currencies"] == ["USD", "EUR", "JPY"]
    eur = m["rows"][1]
    assert eur[0] == pytest.approx(1.25) and eur[2] == pytest.approx(187.5)  # 1 EUR in USD and in JPY
    assert client.get("/api/dashboard", params={"board": "nope"}).status_code == 400


def test_dashboard_all_missing_is_502(monkeypatch):
    monkeypatch.setattr(market.yf, "download", fake_download({}))
    assert client.get("/api/dashboard").status_code == 502
