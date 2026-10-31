"""Recorded trails, OpenSky tracks and the /api/trail(s) routes (no network)."""

import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import flights, trails

client = TestClient(app)


@pytest.fixture(autouse=True)
def empty_trails():
    trails.reset()
    yield
    trails.reset()


def test_record_skips_small_steps_and_old_times():
    trails.record("ships", [{"mmsi": 1, "lat": 60.0, "lon": 20.0, "time": 1000}], "mmsi", now=1000)
    trails.record("ships", [{"mmsi": 1, "lat": 60.0005, "lon": 20.0, "time": 1060}], "mmsi", now=1060)  # ~55 m
    trails.record("ships", [{"mmsi": 1, "lat": 60.01, "lon": 20.0, "time": 1000}], "mmsi", now=1100)    # not newer
    trails.record("ships", [{"mmsi": 1, "lat": 60.01, "lon": 20.0, "time": 1120}], "mmsi", now=1120)
    assert trails.get("ships", "1", now=1200) == [[1000, 60.0, 20.0, None], [1120, 60.01, 20.0, None]]


def test_old_points_expire():
    trails.record("trains", [{"id": "a", "lat": 1.0, "lon": 1.0, "time": 0}], "id", now=0)
    assert trails.get("trains", "a", now=trails.MAX_AGE + 10) == []


def test_tails_only_in_box_and_recent():
    for t, lat in ((1000, 50.0), (1600, 50.1)):
        trails.record("flights", [{"icao24": "aaa111", "lat": lat, "lon": 8.0, "time": t, "alt": 9000},
                                  {"icao24": "bbb222", "lat": lat, "lon": 30.0, "time": t}], "icao24", "alt", now=t)
    found = trails.tails("flights", (45, 5, 55, 10), minutes=30, limit=10, now=1700)
    assert list(found) == ["aaa111"] and found["aaa111"][0] == [1000, 50.0, 8.0, 9000]


def test_flights_fetch_records_positions(monkeypatch):
    state = ["3ffc02", "DLH1 ", "Germany", 1, 1, 9.5, 47.7, 1470.0, False, 200.0, 90.0, 0.0, None, 1500.0, None]

    def get(url, params=None, **kwargs):
        return httpx.Response(200, json={"time": now, "states": [state]}, request=httpx.Request("GET", url))

    now = int(time.time())
    monkeypatch.setattr(flights.httpx, "get", get)
    flights.get_flights(45, 5, 50, 10)
    assert trails.get("flights", "3ffc02") == [[now, 47.7, 9.5, 1500.0]]


def fake_track(monkeypatch, status, path=None):
    def get(url, params=None, **kwargs):
        request = httpx.Request("GET", url)
        if status != 200:
            return httpx.Response(status, request=request)
        return httpx.Response(200, json={"icao24": params["icao24"], "startTime": 100, "endTime": 200,
                                         "calllsign": "DLH1 ", "path": path}, request=request)

    monkeypatch.setattr(flights.httpx, "get", get)


def test_plane_trail_uses_opensky_track_plus_newer_recording(monkeypatch):
    t = int(time.time()) - 600
    fake_track(monkeypatch, 200, [[t, 47.0, 8.0, 0.0, 90.0, False], [t + 200, 47.5, 9.0, 9000.0, 90.0, False]])
    trails.record("flights", [{"icao24": "3ffc02", "lat": 47.6, "lon": 9.2, "time": t + 100},
                              {"icao24": "3ffc02", "lat": 47.7, "lon": 9.5, "time": t + 300}], "icao24")
    data = client.get("/api/trail", params={"kind": "flights", "id": "3ffc02"}).json()
    assert data["source"] == "opensky"
    assert [p[0] for p in data["points"]] == [t, t + 200, t + 300]


def test_plane_trail_falls_back_when_opensky_refuses(monkeypatch):
    fake_track(monkeypatch, 403)
    trails.record("flights", [{"icao24": "3ffc02", "lat": 47.6, "lon": 9.2, "time": time.time()}], "icao24")
    data = client.get("/api/trail", params={"kind": "flights", "id": "3ffc02"}).json()
    assert data["source"] == "recorded" and len(data["points"]) == 1


def test_trail_routes_validate_input():
    assert client.get("/api/trail", params={"kind": "cars", "id": "1"}).status_code == 400
    assert client.get("/api/trail", params={"kind": "ships", "id": "<x>"}).status_code == 400
    assert client.get("/api/trails", params={"kind": "ships", "bbox": "1,2"}).status_code == 400
    assert client.get("/api/trails", params={"kind": "ships", "bbox": "50,10,60,30", "minutes": 0}).status_code == 422
    ok = client.get("/api/trails", params={"kind": "trains", "bbox": "50,10,60,30"})
    assert ok.status_code == 200 and ok.json()["trails"] == {}
