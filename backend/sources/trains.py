"""Live train positions: US/Canada from the unofficial Amtraker API, Finland from Digitraffic (official). No keys.

There's no free worldwide source, so the map covers these two. Each source returns every train it tracks in one
request, so each is cached whole and filtered by box here; one failing source is skipped, not fatal.

Amtraker (Amtrak, VIA Rail, Brightline) gives position, route and stop times; the delay is read from the next stop.
Digitraffic gives GPS positions in one REST call and train details (type, route, delay at the last stop passed) in one
GraphQL call, matched on train number and departure date. Great Britain would need a Network Rail sign-up, so it's
not covered.
"""

import time
from datetime import datetime

import httpx

from backend import cache
from backend.sources import trails

AMTRAKER_URL = "https://api-v3.amtraker.com/v3/trains"
AMTRAKER_SITE = "https://amtraker.com"
FINLAND_LOCATIONS = "https://rata.digitraffic.fi/api/v1/train-locations/latest"
FINLAND_GRAPHQL = "https://rata.digitraffic.fi/api/v2/graphql/graphql"
FINLAND_SITE = "https://www.digitraffic.fi/en/railway-traffic/"
DIGITRAFFIC_HEADERS = {"Digitraffic-User": "MarketTerminal/1.0"}
TTL_POSITIONS = 60
TTL_DETAILS = 5 * 60
MAX_AGE = 60 * 60  # leave out trains not heard from in the last hour
MPH_TO_KMH = 1.609344

COMPASS = {"N": 0, "NE": 45, "E": 90, "SE": 135, "S": 180, "SW": 225, "W": 270, "NW": 315}

FINLAND_QUERY = """{ currentlyRunningTrains {
  trainNumber departureDate commuterLineid
  trainType { name trainCategory { name } } operator { shortCode }
  origin: timeTableRows(orderBy: {scheduledTime: ASCENDING}, take: 1) { station { name } }
  destination: timeTableRows(orderBy: {scheduledTime: DESCENDING}, take: 1) { station { name } }
  last: timeTableRows(where: {actualTime: {unequals: null}}, orderBy: {scheduledTime: DESCENDING}, take: 1) {
    differenceInMinutes station { name } }
} }"""


class TrainsError(Exception):
    """A train source failed or returned something unusable."""


def _get_json(name: str, url: str, **kwargs):
    method = httpx.post if "json" in kwargs else httpx.get
    try:
        response = method(url, timeout=20, **kwargs)
    except httpx.HTTPError as exc:
        raise TrainsError(f"{name} request failed: {exc}") from exc
    if response.status_code != 200:
        raise TrainsError(f"{name} returned HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise TrainsError(f"{name} returned invalid JSON") from exc


def _time(text: str | None) -> float | None:
    try:
        return datetime.fromisoformat(text).timestamp()
    except (AttributeError, ValueError):
        return None


def _station_name(rows: list[dict] | None) -> str:
    # The first timetable row's station. Digitraffic names main stations "Helsinki asema" ("Helsinki station").
    return ((rows or [{}])[0].get("station") or {}).get("name", "").removesuffix(" asema")


# ---- Amtraker: Amtrak, VIA Rail, Brightline ----

def _amtrak_delay(stations: list[dict]) -> tuple[str, int | None]:
    """Next stop and minutes late there (negative = early), from its estimated vs scheduled arrival."""
    for stop in stations:
        if stop.get("status") == "Enroute":
            est, sched = _time(stop.get("arr") or stop.get("dep")), _time(stop.get("schArr") or stop.get("schDep"))
            delay = round((est - sched) / 60) if est is not None and sched is not None else None
            return stop.get("name") or "", delay
    return "", None


def _amtraker() -> list[dict]:
    def fetch():
        trains = []
        for runs in _get_json("Amtraker", AMTRAKER_URL).values():
            for t in runs:
                if t.get("trainState") != "Active" or t.get("lat") is None or t.get("lon") is None:
                    continue
                next_stop, delay = _amtrak_delay(t.get("stations") or [])
                speed = t.get("velocity")
                trains.append({
                    "id": "amtraker:" + str(t.get("trainID")), "operator": t.get("provider") or "",
                    "number": str(t.get("trainNum") or ""), "name": t.get("routeName") or "", "category": "Passenger",
                    "origin": t.get("origName") or "", "destination": t.get("destName") or "",
                    "lat": t["lat"], "lon": t["lon"], "heading": COMPASS.get(t.get("heading")),
                    "speed_kmh": round(speed * MPH_TO_KMH) if speed is not None else None,
                    "delay_min": delay, "next_stop": next_stop, "last_stop": "",
                    "time": _time(t.get("lastValTS")) or _time(t.get("updatedAt")), "region": "us"})
        return trains

    return cache.remember("trains:amtraker", TTL_POSITIONS, fetch)


# ---- Digitraffic: Finland ----

def _finland_details() -> dict:
    """Type, route and delay by "number/departure date". Optional: positions still show if this fails."""
    def fetch():
        data = _get_json("Digitraffic", FINLAND_GRAPHQL, json={"query": FINLAND_QUERY}, headers=DIGITRAFFIC_HEADERS)
        if data.get("errors") or not data.get("data"):
            raise TrainsError("Digitraffic GraphQL returned errors")
        details = {}
        for t in data["data"]["currentlyRunningTrains"]:
            last = (t.get("last") or [{}])[0]
            details[f"{t['trainNumber']}/{t['departureDate']}"] = {
                "type": t["trainType"]["name"], "category": t["trainType"]["trainCategory"]["name"],
                "line": t.get("commuterLineid") or "", "operator": t["operator"]["shortCode"].upper(),
                "origin": _station_name(t.get("origin")), "destination": _station_name(t.get("destination")),
                "delay_min": last.get("differenceInMinutes"), "last_stop": _station_name(t.get("last"))}
        return details
    try:
        return cache.remember("trains:finland:details", TTL_DETAILS, fetch)
    except TrainsError:
        return {}


def _finland() -> list[dict]:
    def fetch():
        return [{"number": p["trainNumber"], "date": p["departureDate"], "lon": p["location"]["coordinates"][0],
                 "lat": p["location"]["coordinates"][1], "speed_kmh": p.get("speed"), "time": _time(p.get("timestamp"))}
                for p in _get_json("Digitraffic", FINLAND_LOCATIONS, headers=DIGITRAFFIC_HEADERS)]

    details = _finland_details()
    trains = []
    for p in cache.remember("trains:finland:locations", TTL_POSITIONS, fetch):
        d = details.get(f"{p['number']}/{p['date']}", {})
        # Commuter trains go by their line letter ("R train"), others by type and number ("IC 7").
        if d.get("line"):
            name = d["line"] + " train"
        else:
            name = " ".join(filter(None, (d.get("type"), str(p["number"]))))
        trains.append({
            "id": f"finland:{p['number']}/{p['date']}", "operator": d.get("operator") or "VR",
            "number": str(p["number"]), "name": name, "category": d.get("category", ""),
            "origin": d.get("origin", ""), "destination": d.get("destination", ""), "lat": p["lat"], "lon": p["lon"],
            "heading": None, "speed_kmh": p["speed_kmh"], "delay_min": d.get("delay_min"), "next_stop": "",
            "last_stop": d.get("last_stop", ""), "time": p["time"], "region": "fi"})
    return trains


SOURCES = [("Amtraker", AMTRAKER_SITE, _amtraker), ("Digitraffic", FINLAND_SITE, _finland)]


def get_trains(lamin: float, lomin: float, lamax: float, lomax: float) -> dict:
    """Trains in the box: {time, trains: [...], sources: [{name, url}], failed: [names]}."""
    cutoff = time.time() - MAX_AGE
    trains, sources, failed = [], [], []
    for name, url, fetch in SOURCES:
        try:
            found = fetch()
        except TrainsError:
            failed.append(name)
            continue
        sources.append({"name": name, "url": url})
        trails.record("trains", found, "id")
        trains += [t for t in found if (t["time"] or 0) >= cutoff
                   and lamin <= t["lat"] <= lamax and lomin <= t["lon"] <= lomax]
    if not sources:
        raise TrainsError("No train source answered: " + ", ".join(failed))
    return {"time": time.time(), "trains": trains, "sources": sources, "failed": failed}
