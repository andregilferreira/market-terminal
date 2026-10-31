"""Live ship positions (AIS): worldwide from aisstream.io with a free key, else the Baltic from Finland's Digitraffic.

aisstream.io is a WebSocket stream, not a polling API, and allows one connection per key. A background thread keeps
that one connection subscribed to the last box the map asked for and remembers each ship's latest report; requests
read from memory. The stream closes after a few idle minutes (map closed) and reopens on the next request. Ships
only appear as they report (moving ships every few seconds, anchored ones every few minutes), so a new area fills
in gradually.

Without AISSTREAM_API_KEY, Digitraffic (official, no key, Baltic Sea only) fills in: one request returns every
ship it tracks, so it is cached once and filtered by box here. Names and types come from a separate vessel list.
"""

import asyncio
import json
import math
import threading
import time
from datetime import datetime

import httpx

from backend import cache, config
from backend.sources import trails

AISSTREAM_URL = "wss://stream.aisstream.io/v0/stream"
AISSTREAM_SITE = "https://aisstream.io"
DIGITRAFFIC_LOCATIONS = "https://meri.digitraffic.fi/api/ais/v1/locations"
DIGITRAFFIC_VESSELS = "https://meri.digitraffic.fi/api/ais/v1/vessels"
DIGITRAFFIC_SITE = "https://www.digitraffic.fi/en/marine-traffic/"
DIGITRAFFIC_HEADERS = {"Digitraffic-User": "BloombergAlike/1.0"}
TTL_LOCATIONS = 60
TTL_VESSELS = 60 * 60
MAX_AGE = 60 * 60       # leave out ships not heard from in the last hour
MAX_SHIPS = 5000        # most recent first; the map asks to zoom in beyond this
IDLE_CLOSE = 5 * 60     # close the aisstream connection after this long without a request
NO_HEADING = 511        # AIS "not available"
SILENT_DROPS_LIMIT = 3  # aisstream closes without a word on a bad key; give up after this many in a row

# AIS navigational status codes (ITU-R M.1371).
NAV_STATUS = {0: "Under way", 1: "At anchor", 2: "Not under command", 3: "Restricted manoeuvrability",
              4: "Constrained by draught", 5: "Moored", 6: "Aground", 7: "Fishing", 8: "Sailing",
              14: "AIS-SART active"}


class ShipsError(Exception):
    """The ship data source failed or returned something unusable."""


def is_configured() -> bool:
    return bool(config.AISSTREAM_API_KEY)


def ship_type(code: int | None) -> str:
    """AIS ship type code to a short category."""
    if code is None:
        return ""
    if code == 30:
        return "Fishing"
    if code in (31, 32, 52):
        return "Tug"
    if code == 35:
        return "Military"
    if code == 36:
        return "Sailing"
    if code == 37:
        return "Pleasure craft"
    if code == 50:
        return "Pilot"
    if code == 51:
        return "Search and rescue"
    return {4: "High-speed craft", 6: "Passenger", 7: "Cargo", 8: "Tanker"}.get(code // 10, "Other" if code else "")


def _heading(value) -> float | None:
    return None if value is None or value == NO_HEADING else value


def _in_box(ship: dict, box: tuple) -> bool:
    return box[0] <= ship["lat"] <= box[2] and box[1] <= ship["lon"] <= box[3]


def _result(ships: list[dict], box: tuple, **extra) -> dict:
    cutoff = time.time() - MAX_AGE
    inside = sorted((s for s in ships if s["time"] >= cutoff and _in_box(s, box)), key=lambda s: -s["time"])
    return {"configured": is_configured(), "total": len(inside), "ships": inside[:MAX_SHIPS], **extra}


# ---- Digitraffic (no key, Baltic only) ----

def _digitraffic_get(url: str):
    try:
        response = httpx.get(url, headers=DIGITRAFFIC_HEADERS, timeout=20)
    except httpx.HTTPError as exc:
        raise ShipsError(f"Digitraffic request failed: {exc}") from exc
    if response.status_code != 200:
        raise ShipsError(f"Digitraffic returned HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise ShipsError("Digitraffic returned invalid JSON") from exc


def _vessels() -> dict:
    """Name, type and voyage details by MMSI. Optional: positions still show if this fails."""
    def fetch():
        return {str(v["mmsi"]): {"name": (v.get("name") or "").strip(), "type": ship_type(v.get("shipType")),
                                 "callsign": (v.get("callSign") or "").strip(),
                                 "destination": (v.get("destination") or "").strip(), "imo": v.get("imo") or None,
                                 "draught_m": v["draught"] / 10 if v.get("draught") else None}
                for v in _digitraffic_get(DIGITRAFFIC_VESSELS)}
    try:
        return cache.remember("ships:digitraffic:vessels", TTL_VESSELS, fetch)
    except ShipsError:
        return {}


def _digitraffic_ships() -> dict:
    def fetch():
        data = _digitraffic_get(DIGITRAFFIC_LOCATIONS)
        ships = []
        for feature in data.get("features") or []:
            p, (lon, lat) = feature["properties"], feature["geometry"]["coordinates"]
            ships.append({"mmsi": p["mmsi"], "lat": lat, "lon": lon, "speed_kn": p.get("sog"), "course": p.get("cog"),
                          "heading": _heading(p.get("heading")), "status": NAV_STATUS.get(p.get("navStat"), ""),
                          "time": p["timestampExternal"] / 1000})
        trails.record("ships", ships, "mmsi")
        updated = data.get("dataUpdatedTime")
        return {"time": datetime.fromisoformat(updated).timestamp() if updated else None,
                "ships": ships}

    data = cache.remember("ships:digitraffic:locations", TTL_LOCATIONS, fetch)
    vessels = _vessels()
    empty = {"name": "", "type": "", "callsign": "", "destination": "", "imo": None, "draught_m": None}
    return {"time": data["time"], "ships": [{**empty, **vessels.get(str(s["mmsi"]), {}), **s} for s in data["ships"]]}


# ---- aisstream.io (free key, worldwide) ----

def _stream_time(text: str | None) -> float:
    # MetaData.time_utc looks like "2026-10-27 17:02:55.123456789 +0000 UTC".
    try:
        return datetime.strptime(text[:19] + " +0000", "%Y-%m-%d %H:%M:%S %z").timestamp()
    except (TypeError, ValueError):
        return time.time()


class Stream:
    """One aisstream connection on a background thread, plus the latest report per ship."""

    def __init__(self):
        self.lock = threading.Lock()
        self.ships: dict[int, dict] = {}    # MMSI -> position fields
        self.statics: dict[int, dict] = {}  # MMSI -> name, type, destination...
        self.box: tuple | None = None       # the subscribed box
        self.box_changed = threading.Event()
        self.last_request = 0.0
        self.started = None                 # when the current box's subscription began
        self.error = ""
        self.rejected = ""                  # set when aisstream refuses the key; retried only after a restart
        self.thread: threading.Thread | None = None

    def handle(self, message: dict) -> None:
        """Apply one decoded stream message."""
        if "error" in message:
            raise ShipsError("aisstream: " + str(message["error"]))
        kind, meta = message.get("MessageType"), message.get("MetaData") or {}
        body = (message.get("Message") or {}).get(kind) or {}
        mmsi = meta.get("MMSI")
        if not mmsi:
            return
        with self.lock:
            if kind == "ShipStaticData":
                dim = body.get("Dimension") or {}
                length = (dim.get("A") or 0) + (dim.get("B") or 0)
                self.statics[mmsi] = {"name": (body.get("Name") or "").strip(), "type": ship_type(body.get("Type")),
                                      "callsign": (body.get("CallSign") or "").strip(),
                                      "destination": (body.get("Destination") or "").strip(),
                                      "imo": body.get("ImoNumber") or None,
                                      "draught_m": body.get("MaximumStaticDraught") or None,
                                      "length_m": length or None}
            elif kind in ("PositionReport", "StandardClassBPositionReport") and None not in (
                    meta.get("latitude"), meta.get("longitude")):
                self.ships[mmsi] = {"mmsi": mmsi, "lat": meta.get("latitude"), "lon": meta.get("longitude"),
                                    "speed_kn": body.get("Sog"), "course": body.get("Cog"),
                                    "heading": _heading(body.get("TrueHeading")),
                                    "status": NAV_STATUS.get(body.get("NavigationalStatus"), ""),
                                    "name": (meta.get("ShipName") or "").strip(), "time": _stream_time(meta.get("time_utc"))}
                trails.record("ships", [self.ships[mmsi]], "mmsi")

    def snapshot(self) -> list[dict]:
        cutoff = time.time() - MAX_AGE
        with self.lock:
            for mmsi in [m for m, s in self.ships.items() if s["time"] < cutoff]:
                del self.ships[mmsi]
            ships = []
            for mmsi, ship in self.ships.items():
                static = self.statics.get(mmsi, {})
                ships.append({"type": "", "callsign": "", "destination": "", "imo": None, "draught_m": None,
                              **static, **ship, "name": static.get("name") or ship["name"]})
            return ships

    def request(self, box: tuple) -> None:
        """Note a request for this box, starting the connection or moving the subscription if needed."""
        with self.lock:
            self.last_request = time.time()
            if box != self.box:
                self.box, self.started = box, time.time()
                self.box_changed.set()
            if not self.rejected and (self.thread is None or not self.thread.is_alive()):
                self.error = ""
                self.started = time.time()
                self.thread = threading.Thread(target=lambda: asyncio.run(self._run()), daemon=True, name="aisstream")
                self.thread.start()

    def _subscription(self) -> str:
        s, w, n, e = self.box
        return json.dumps({"APIKey": config.AISSTREAM_API_KEY, "BoundingBoxes": [[[s, w], [n, e]]],
                           "FilterMessageTypes": ["PositionReport", "StandardClassBPositionReport", "ShipStaticData"]})

    async def _run(self) -> None:
        import websockets  # installed with uvicorn[standard]

        backoff = 5
        silent_drops = 0  # connections closed before any message: that's how aisstream answers a bad key
        while time.time() - self.last_request < IDLE_CLOSE:
            received = False
            try:
                async with websockets.connect(AISSTREAM_URL, open_timeout=20) as ws:
                    self.box_changed.clear()
                    await ws.send(self._subscription())  # must arrive within 3 seconds of connecting
                    while time.time() - self.last_request < IDLE_CLOSE:
                        if self.box_changed.is_set():
                            self.box_changed.clear()
                            await ws.send(self._subscription())  # a new subscription replaces the old one
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=5)
                        except TimeoutError:
                            continue
                        self.handle(json.loads(raw))
                        self.error, backoff, received, silent_drops = "", 5, True, 0
            except ShipsError as exc:
                self.rejected = str(exc)  # e.g. a bad key: don't keep reconnecting with it
                return
            except Exception as exc:  # noqa: BLE001 - dropped connection, DNS, timeout: retry with backoff
                if isinstance(exc, websockets.ConnectionClosed) and not received:
                    silent_drops += 1
                    if silent_drops >= SILENT_DROPS_LIMIT:
                        self.rejected = ("aisstream keeps closing the connection without sending data; "
                                         "check AISSTREAM_API_KEY in .env and restart the server")
                        return
                self.error = f"aisstream connection lost ({exc.__class__.__name__}), reconnecting"
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 120)


stream = Stream()


def get_ships(lamin: float, lomin: float, lamax: float, lomax: float) -> dict:
    """Ships in the box: {configured, source, url, time, total, ships: [...], started?, error?}."""
    box = (lamin, lomin, lamax, lomax)
    if not is_configured():
        data = _digitraffic_ships()
        return _result(data["ships"], box, source="Digitraffic", url=DIGITRAFFIC_SITE, time=data["time"])
    # Subscribe a little wider than the view, snapped to whole degrees, so small pans keep the same subscription.
    stream.request((max(-90, math.floor(lamin) - 1), max(-180, math.floor(lomin) - 1),
                    min(90, math.ceil(lamax) + 1), min(180, math.ceil(lomax) + 1)))
    if stream.rejected:
        raise ShipsError(stream.rejected)
    return _result(stream.snapshot(), box, source="aisstream.io", url=AISSTREAM_SITE, time=time.time(),
                   started=stream.started, error=stream.error)
