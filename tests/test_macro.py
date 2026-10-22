"""FRED macro source and routes, with the FRED API replaced by a fake (no network)."""

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.main import app
from backend.sources import macro

client = TestClient(app)


@pytest.fixture
def fred(monkeypatch):
    monkeypatch.setattr(config, "FRED_API_KEY", "test-key")
    calls = []

    def get(url, params=None, **kwargs):
        calls.append((url, params))
        assert params["api_key"] == "test-key"
        request = httpx.Request("GET", url)
        if params["series_id"] == "NOPE":
            return httpx.Response(400, json={"error_message": "Bad Request. The series does not exist."},
                                  request=request)
        if url.endswith("/series"):
            return httpx.Response(200, json={"seriess": [{"title": "Unemployment Rate", "units_short": "%",
                                                          "frequency_short": "M"}]}, request=request)
        return httpx.Response(200, json={"observations": [
            {"date": "2026-07-01", "value": "4.1"}, {"date": "2026-08-01", "value": "."},
            {"date": "2026-09-01", "value": "4.3"}]}, request=request)

    monkeypatch.setattr(macro.httpx, "get", get)
    return calls


def test_series(fred):
    s = client.get("/api/macro/unrate?start=2026-01-01").json()
    assert s == {"id": "UNRATE", "title": "Unemployment rate", "units": "%", "frequency": "M",
                 "url": "https://fred.stlouisfed.org/series/UNRATE",
                 "observations": [{"date": "2026-07-01", "value": 4.1}, {"date": "2026-09-01", "value": 4.3}]}
    obs_params = fred[1][1]
    assert obs_params["observation_start"] == "2026-01-01" and obs_params["units"] == "lin"


def test_transformed_series_uses_percent_units(fred):
    s = macro.get_series("CPIAUCSL", "2026-01-01")
    assert s["units"] == "%" and fred[1][1]["units"] == "pc1"


def test_series_is_cached(fred):
    macro.get_series("UNRATE", "2026-01-01")
    macro.get_series("UNRATE", "2026-01-01")
    assert len(fred) == 2


def test_unknown_series_is_502(fred):
    response = client.get("/api/macro/NOPE")
    assert response.status_code == 502 and "does not exist" in response.json()["detail"]


def test_no_key(monkeypatch):
    monkeypatch.setattr(config, "FRED_API_KEY", "")
    assert client.get("/api/macro").json()["configured"] is False
    assert client.get("/api/macro/UNRATE").status_code == 503
