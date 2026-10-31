"""Live aircraft positions from the OpenSky Network REST API (free, anonymous, no key).

Anonymous use gets about 400 credits a day at 10-second resolution. A request costs 1 credit for a box up to 25 square
degrees, 2 up to 100, 3 up to 400 and 4 beyond that, so only the visible map area is asked for. The box is snapped
outward to whole degrees so small pans hit the same cache entry, which lives as long as the frontend's poll interval.
"""

import math

import httpx

from backend import cache
from backend.sources import trails

URL = "https://opensky-network.org/api/states/all"
TRACKS_URL = "https://opensky-network.org/api/tracks/all"
TTL_TRACK = 300
SITE = "https://opensky-network.org"
TTL_FLIGHTS = 60


class FlightsError(Exception):
    """OpenSky failed or returned something unusable."""


class FlightsRateLimited(Exception):
    """The anonymous daily credit allowance is used up."""

    def __init__(self, retry_after: int | None):
        super().__init__("OpenSky's daily limit for anonymous use is used up")
        self.retry_after = retry_after


def snap_bbox(lamin: float, lomin: float, lamax: float, lomax: float) -> tuple[int, int, int, int]:
    """Round outward to whole degrees and clamp to valid coordinates."""
    return (max(-90, math.floor(lamin)), max(-180, math.floor(lomin)),
            min(90, math.ceil(lamax)), min(180, math.ceil(lomax)))


def credits(bbox: tuple[int, int, int, int]) -> int:
    """What OpenSky charges for one request over this box."""
    area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
    return 1 if area <= 25 else 2 if area <= 100 else 3 if area <= 400 else 4


def _parse(state: list) -> dict | None:
    # State vector fields by index: see https://openskynetwork.github.io/opensky-api/rest.html
    lon, lat, on_ground = state[5], state[6], state[8]
    if lon is None or lat is None or on_ground:
        return None
    return {"icao24": state[0], "callsign": (state[1] or "").strip(), "country": state[2],
            "lat": lat, "lon": lon, "altitude_m": state[13] if state[13] is not None else state[7],
            "speed_ms": state[9], "heading": state[10], "vertical_ms": state[11], "squawk": state[14]}


def get_flights(lamin: float, lomin: float, lamax: float, lomax: float) -> dict:
    """Airborne aircraft inside the box: {time, bbox, credits, remaining, flights: [...], url}."""
    bbox = snap_bbox(lamin, lomin, lamax, lomax)

    def fetch():
        try:
            response = httpx.get(URL, params=dict(zip(("lamin", "lomin", "lamax", "lomax"), bbox)), timeout=20)
        except httpx.HTTPError as exc:
            raise FlightsError(f"OpenSky request failed: {exc}") from exc
        if response.status_code == 429:
            retry = response.headers.get("X-Rate-Limit-Retry-After-Seconds")
            raise FlightsRateLimited(int(retry) if retry and retry.isdigit() else None)
        if response.status_code != 200:
            raise FlightsError(f"OpenSky returned HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise FlightsError("OpenSky returned invalid JSON") from exc
        remaining = response.headers.get("X-Rate-Limit-Remaining")
        flights = [f for f in map(_parse, data.get("states") or []) if f]
        trails.record("flights", [{**f, "time": data.get("time")} for f in flights], "icao24", "altitude_m")
        return {"time": data.get("time"), "bbox": list(bbox), "credits": credits(bbox),
                "remaining": int(remaining) if remaining and remaining.isdigit() else None,
                "flights": flights, "url": SITE}

    return cache.remember("flights:" + ",".join(map(str, bbox)), TTL_FLIGHTS, fetch)


def get_track(icao24: str) -> dict:
    """The aircraft's current flight from OpenSky's experimental /tracks endpoint: {start, end, callsign, path}.

    Path points are [time, lat, lon, barometric altitude or None]. OpenSky keeps waypoints sparse (turns, climbs, at
    least every 15 minutes). Raises FlightsError when there's no track or the endpoint refuses anonymous use.
    """
    def fetch():
        try:
            response = httpx.get(TRACKS_URL, params={"icao24": icao24, "time": 0}, timeout=20)
        except httpx.HTTPError as exc:
            raise FlightsError(f"OpenSky track request failed: {exc}") from exc
        if response.status_code == 429:
            retry = response.headers.get("X-Rate-Limit-Retry-After-Seconds")
            raise FlightsRateLimited(int(retry) if retry and retry.isdigit() else None)
        if response.status_code != 200:
            raise FlightsError(f"OpenSky track returned HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise FlightsError("OpenSky track returned invalid JSON") from exc
        path = [[p[0], p[1], p[2], p[3]] for p in (data or {}).get("path") or []
                if len(p) >= 4 and p[1] is not None and p[2] is not None]
        if not path:
            raise FlightsError("OpenSky has no track for this aircraft")
        return {"start": data.get("startTime"), "end": data.get("endTime"),
                "callsign": (data.get("calllsign") or data.get("callsign") or "").strip(), "path": path}

    return cache.remember("track:" + icao24, TTL_TRACK, fetch)
