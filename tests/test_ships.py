"""Ships source and route: Digitraffic replaced by a fake, and aisstream messages fed in directly (no network)."""

import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.main import app
from backend.sources import ships

client = TestClient(app)

NOW = time.time()


def feature(mmsi, lon, lat, age_s=60, sog=12.0, heading=69, nav=0):
    return {"mmsi": mmsi, "type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"mmsi": mmsi, "sog": sog, "cog": 70.1, "navStat": nav, "heading": heading,
                           "timestampExternal": (NOW - age_s) * 1000}}


LOCATIONS = {"type": "FeatureCollection", "dataUpdatedTime": "2026-10-27T17:02:55Z", "features": [
    feature(273273150, 28.52, 59.87),
    feature(230941190, 24.93, 60.16, age_s=10, sog=0.0, heading=511, nav=5),
    feature(265000001, 18.1, 59.3, age_s=3 * 60 * 60),  # three hours old: left out
    feature(219000001, 10.5, 57.7),                     # outside the box
]}
VESSELS = [{"mmsi": 273273150, "name": "ANDREY ZUEV ", "shipType": 70, "callSign": "UBUS2", "destination": "RU LED",
            "draught": 42, "imo": 9873125}]


@pytest.fixture
def digitraffic(monkeypatch):
    monkeypatch.setattr(config, "AISSTREAM_API_KEY", "")
    calls = []
    replies = {ships.DIGITRAFFIC_LOCATIONS: LOCATIONS, ships.DIGITRAFFIC_VESSELS: VESSELS}
    status = {"code": 200}

    def get(url, headers=None, **kwargs):
        calls.append((url, headers))
        request = httpx.Request("GET", url)
        if status["code"] != 200:
            return httpx.Response(status["code"], request=request)
        return httpx.Response(200, json=replies[url], request=request)

    monkeypatch.setattr(ships.httpx, "get", get)
    return calls, status


def test_digitraffic_ships_in_box(digitraffic):
    data = ships.get_ships(58, 20, 61, 30)
    assert data["configured"] is False and data["source"] == "Digitraffic"
    assert [s["mmsi"] for s in data["ships"]] == [230941190, 273273150]  # newest report first
    moored, cargo = data["ships"]
    assert cargo["name"] == "ANDREY ZUEV" and cargo["type"] == "Cargo" and cargo["draught_m"] == 4.2
    assert moored["heading"] is None and moored["status"] == "Moored" and moored["name"] == ""
    assert data["time"] == 1793120575.0  # 2026-10-27T17:02:55Z


def test_digitraffic_is_fetched_once_for_any_box(digitraffic):
    calls, _ = digitraffic
    ships.get_ships(58, 20, 61, 30)
    ships.get_ships(54, 10, 60, 20)
    assert [url for url, _ in calls] == [ships.DIGITRAFFIC_LOCATIONS, ships.DIGITRAFFIC_VESSELS]
    assert all(h["Digitraffic-User"] for _, h in calls)


def test_digitraffic_failure_is_502(digitraffic):
    _, status = digitraffic
    status["code"] = 503
    assert client.get("/api/ships?bbox=58,20,61,30").status_code == 502


def test_route_and_bad_bbox(digitraffic):
    assert len(client.get("/api/ships?bbox=58,20,61,30").json()["ships"]) == 2
    assert client.get("/api/ships?bbox=61,20,58,30").status_code == 400


def test_ship_types():
    assert [ships.ship_type(c) for c in (70, 89, 60, 30, 52, 37, 99, 0, None)] == [
        "Cargo", "Tanker", "Passenger", "Fishing", "Tug", "Pleasure craft", "Other", "", ""]


@pytest.fixture
def aisstream(monkeypatch):
    """A stream that never connects: tests feed it messages through handle()."""
    monkeypatch.setattr(config, "AISSTREAM_API_KEY", "test-key")
    stream = ships.Stream()
    stream.thread = type("Alive", (), {"is_alive": lambda self: True})()
    monkeypatch.setattr(ships, "stream", stream)
    return stream


def position(mmsi, lat, lon, name="", kind="PositionReport", heading=511):
    return {"MessageType": kind,
            "MetaData": {"MMSI": mmsi, "ShipName": name, "latitude": lat, "longitude": lon,
                         "time_utc": time.strftime("%Y-%m-%d %H:%M:%S.123456 +0000 UTC", time.gmtime())},
            "Message": {kind: {"Sog": 14.2, "Cog": 181.0, "TrueHeading": heading, "NavigationalStatus": 0}}}


def test_aisstream_merges_static_data(aisstream):
    aisstream.handle(position(636019825, 51.9, 3.9, name="MSC ANNA    ", heading=180))
    aisstream.handle(position(244000001, 52.0, 4.1, kind="StandardClassBPositionReport"))
    aisstream.handle({"MessageType": "ShipStaticData", "MetaData": {"MMSI": 636019825},
                      "Message": {"ShipStaticData": {"Name": "MSC ANNA", "Type": 71, "Destination": "NLRTM",
                                                     "CallSign": "D5AB1", "ImoNumber": 9777000,
                                                     "MaximumStaticDraught": 14.5,
                                                     "Dimension": {"A": 300, "B": 66, "C": 20, "D": 31}}}})
    aisstream.handle(position(338000001, 40.0, -70.0))  # outside the box
    data = ships.get_ships(51, 3, 53, 5)
    assert data["configured"] is True and data["source"] == "aisstream.io" and data["total"] == 2
    anna = next(s for s in data["ships"] if s["mmsi"] == 636019825)
    assert anna["name"] == "MSC ANNA" and anna["type"] == "Cargo" and anna["destination"] == "NLRTM"
    assert anna["length_m"] == 366 and anna["heading"] == 180 and anna["speed_kn"] == 14.2
    other = next(s for s in data["ships"] if s["mmsi"] == 244000001)
    assert other["heading"] is None and other["type"] == ""


def test_aisstream_subscribes_to_a_padded_snapped_box(aisstream):
    ships.get_ships(51.4, 3.2, 52.6, 4.9)
    assert aisstream.box == (50, 2, 54, 6) and aisstream.box_changed.is_set()
    aisstream.box_changed.clear()
    ships.get_ships(51.2, 3.5, 52.9, 4.1)  # same whole-degree box: no resubscribe
    assert not aisstream.box_changed.is_set()


def test_aisstream_rejected_key_is_502(aisstream):
    with pytest.raises(ships.ShipsError):
        aisstream.handle({"error": "Api Key Is Not Valid"})
    aisstream.rejected = "aisstream: Api Key Is Not Valid"
    response = client.get("/api/ships?bbox=51,3,53,5")
    assert response.status_code == 502 and "Not Valid" in response.json()["detail"]


def test_old_reports_are_dropped(aisstream):
    aisstream.handle(position(636019825, 51.9, 3.9))
    aisstream.ships[636019825]["time"] = time.time() - 2 * ships.MAX_AGE
    assert ships.get_ships(51, 3, 53, 5)["ships"] == [] and aisstream.ships == {}


def test_aisstream_report_without_position_is_skipped(aisstream):
    aisstream.handle(position(636019825, None, None))
    aisstream.handle(position(244000001, 52.0, 4.1))
    assert [s["mmsi"] for s in ships.get_ships(51, 3, 53, 5)["ships"]] == [244000001]
