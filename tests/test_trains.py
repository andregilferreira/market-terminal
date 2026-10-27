"""Trains source and route, with Amtraker and Digitraffic replaced by fakes (no network)."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import trains

client = TestClient(app)


def iso(minutes_from_now: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes_from_now)).isoformat()


AMTRAKER = {
    "1": [{"trainID": "1-26", "trainNum": "1", "routeName": "Sunset Limited", "provider": "Amtrak", "lat": 30.14,
           "lon": -102.40, "heading": "NW", "velocity": 50.0, "trainState": "Active", "origName": "New Orleans",
           "destName": "Los Angeles Union", "lastValTS": iso(-2), "updatedAt": iso(-1),
           "stations": [{"name": "New Orleans", "status": "Departed", "schArr": iso(-900), "arr": iso(-900)},
                        {"name": "Alpine", "status": "Enroute", "schArr": iso(10), "arr": iso(25)},
                        {"name": "El Paso", "status": "Enroute", "schArr": iso(200), "arr": iso(215)}]}],
    "92": [{"trainID": "92-27", "trainNum": "92", "routeName": "Silver Star", "provider": "Amtrak", "lat": 40.0,
            "lon": -75.0, "heading": "N", "velocity": 0, "trainState": "Predeparture", "stations": []}],
}
LOCATIONS = [
    {"trainNumber": 7, "departureDate": "2026-10-27", "speed": 139, "timestamp": iso(-0.5),
     "location": {"type": "Point", "coordinates": [30.07, 62.37]}},
    {"trainNumber": 8571, "departureDate": "2026-10-27", "speed": 0, "timestamp": iso(-1),
     "location": {"type": "Point", "coordinates": [24.94, 60.17]}},
    {"trainNumber": 45, "departureDate": "2026-10-26", "speed": 0, "timestamp": iso(-240),  # stale: left out
     "location": {"type": "Point", "coordinates": [25.0, 61.0]}},
]
GRAPHQL = {"data": {"currentlyRunningTrains": [
    {"trainNumber": 7, "departureDate": "2026-10-27", "commuterLineid": "",
     "trainType": {"name": "IC", "trainCategory": {"name": "Long-distance"}}, "operator": {"shortCode": "vr"},
     "origin": [{"station": {"name": "Helsinki asema"}}], "destination": [{"station": {"name": "Joensuu asema"}}],
     "last": [{"differenceInMinutes": 2, "station": {"name": "Tikkala"}}]},
    {"trainNumber": 8571, "departureDate": "2026-10-27", "commuterLineid": "R",
     "trainType": {"name": "HL", "trainCategory": {"name": "Commuter"}}, "operator": {"shortCode": "vr"},
     "origin": [{"station": {"name": "Riihimäki asema"}}], "destination": [{"station": {"name": "Helsinki asema"}}],
     "last": []},
]}}


@pytest.fixture
def feeds(monkeypatch):
    calls = []
    down = set()
    replies = {trains.AMTRAKER_URL: AMTRAKER, trains.FINLAND_LOCATIONS: LOCATIONS, trains.FINLAND_GRAPHQL: GRAPHQL}

    def respond(url, **kwargs):
        calls.append((url, kwargs.get("headers")))
        request = httpx.Request("GET", url)
        if url in down:
            return httpx.Response(503, request=request)
        return httpx.Response(200, json=replies[url], request=request)

    monkeypatch.setattr(trains.httpx, "get", lambda url, **kw: respond(url, **kw))
    monkeypatch.setattr(trains.httpx, "post", lambda url, **kw: respond(url, **kw))
    return calls, down


WORLD = (-90, -180, 90, 180)


def test_amtrak_train(feeds):
    data = trains.get_trains(*WORLD)
    us = [t for t in data["trains"] if t["region"] == "us"]
    assert len(us) == 1  # the train still at its origin (Predeparture) is left out
    t = us[0]
    assert t["name"] == "Sunset Limited" and t["number"] == "1" and t["operator"] == "Amtrak"
    assert t["heading"] == 315 and t["speed_kmh"] == 80 and t["next_stop"] == "Alpine" and t["delay_min"] == 15


def test_finnish_trains_get_details(feeds):
    fi = {t["number"]: t for t in trains.get_trains(*WORLD)["trains"] if t["region"] == "fi"}
    assert set(fi) == {"7", "8571"}  # the stale position is left out
    assert fi["7"]["name"] == "IC 7" and fi["7"]["origin"] == "Helsinki" and fi["7"]["destination"] == "Joensuu"
    assert fi["7"]["delay_min"] == 2 and fi["7"]["last_stop"] == "Tikkala" and fi["7"]["speed_kmh"] == 139
    assert fi["8571"]["name"] == "R train" and fi["8571"]["category"] == "Commuter" and fi["8571"]["delay_min"] is None


def test_box_filter_and_digitraffic_header(feeds):
    calls, _ = feeds
    data = trains.get_trains(59, 20, 70, 32)  # Finland only
    assert {t["region"] for t in data["trains"]} == {"fi"}
    assert all(h["Digitraffic-User"] for url, h in calls if "digitraffic" in url)


def test_finnish_details_are_optional(feeds):
    _, down = feeds
    down.add(trains.FINLAND_GRAPHQL)
    fi = [t for t in trains.get_trains(*WORLD)["trains"] if t["region"] == "fi"]
    assert {t["name"] for t in fi} == {"7", "8571"} and all(t["origin"] == "" for t in fi)


def test_one_source_down_is_skipped(feeds):
    _, down = feeds
    down.add(trains.AMTRAKER_URL)
    data = client.get("/api/trains?bbox=-90,-180,90,180").json()
    assert data["failed"] == ["Amtraker"] and [s["name"] for s in data["sources"]] == ["Digitraffic"]
    assert len(data["trains"]) == 2


def test_all_sources_down_is_502(feeds):
    _, down = feeds
    down.update({trains.AMTRAKER_URL, trains.FINLAND_LOCATIONS})
    assert client.get("/api/trains?bbox=-90,-180,90,180").status_code == 502


def test_sources_are_cached(feeds):
    calls, _ = feeds
    trains.get_trains(*WORLD)
    trains.get_trains(59, 20, 70, 32)
    assert len(calls) == 3
