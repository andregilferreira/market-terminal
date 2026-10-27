"""OpenSky flights source and route, with OpenSky replaced by a fake (no network)."""

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import flights

client = TestClient(app)

STATES = [
    ["3ffc02", "DMCFZ   ", "Germany", 1, 1, 9.53, 47.77, 1470.0, False, 53.6, 335.6, -1.9, None, 1577.0, "2677", False, 0],
    ["39de40", "TVF8223 ", "France", 1, 1, 5.02, 46.18, 9951.0, False, 212.1, 324.5, -5.2, None, None, "1000", False, 0],
    ["4b1805", "SWR12", "Switzerland", 1, 1, 8.55, 47.45, None, True, 0.0, 90.0, None, None, None, None, False, 0],
    ["4b1806", None, "Switzerland", None, 1, None, None, None, False, None, None, None, None, None, None, False, 0],
]


@pytest.fixture
def opensky(monkeypatch):
    calls = []
    reply = {"status": 200, "headers": {"X-Rate-Limit-Remaining": "397"}}

    def get(url, params=None, **kwargs):
        calls.append(params)
        request = httpx.Request("GET", url)
        if reply["status"] != 200:
            return httpx.Response(reply["status"], headers=reply["headers"], request=request)
        return httpx.Response(200, json={"time": 1793096708, "states": STATES}, headers=reply["headers"],
                              request=request)

    monkeypatch.setattr(flights.httpx, "get", get)
    return calls, reply


def test_airborne_flights_only(opensky):
    data = flights.get_flights(45.2, 5.5, 49.9, 9.1)
    assert [f["callsign"] for f in data["flights"]] == ["DMCFZ", "TVF8223"]  # on the ground / no position left out
    first, second = data["flights"]
    assert first["altitude_m"] == 1577.0 and second["altitude_m"] == 9951.0  # geometric, else barometric
    assert data["remaining"] == 397 and data["time"] == 1793096708


def test_box_snaps_outward_and_is_cached(opensky):
    calls, _ = opensky
    a = flights.get_flights(45.2, 5.5, 49.9, 9.1)
    flights.get_flights(45.7, 5.1, 49.3, 9.8)  # same whole-degree box
    assert calls == [{"lamin": 45, "lomin": 5, "lamax": 50, "lomax": 10}]
    assert a["bbox"] == [45, 5, 50, 10] and a["credits"] == 1


def test_credit_cost_grows_with_area():
    assert flights.credits((45, 5, 50, 10)) == 1
    assert flights.credits((40, 0, 50, 10)) == 2
    assert flights.credits((30, 0, 50, 20)) == 3
    assert flights.credits((-90, -180, 90, 180)) == 4
    assert flights.snap_bbox(-90.5, -181, 90.2, 180.4) == (-90, -180, 90, 180)


def test_route(opensky):
    assert len(client.get("/api/flights?bbox=45.2,5.5,49.9,9.1").json()["flights"]) == 2


@pytest.mark.parametrize("bbox", ["1,2,3", "a,b,c,d", "50,5,45,10", "45,5,95,10"])
def test_bad_bbox_is_400(opensky, bbox):
    assert client.get("/api/flights?bbox=" + bbox).status_code == 400


def test_rate_limit_is_429_with_retry(opensky):
    _, reply = opensky
    reply.update(status=429, headers={"X-Rate-Limit-Retry-After-Seconds": "3600"})
    response = client.get("/api/flights?bbox=45,5,50,10")
    assert response.status_code == 429
    assert response.json()["retry_after"] == 3600 and response.headers["Retry-After"] == "3600"


def test_failure_is_502(opensky):
    _, reply = opensky
    reply.update(status=503, headers={})
    assert client.get("/api/flights?bbox=45,5,50,10").status_code == 502
