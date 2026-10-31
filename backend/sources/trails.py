"""Recorded paths of the planes, ships and trains the live map has seen (in memory, no external API).

Every position the flight, ship and train sources fetch is added here, so a trail starts when the server first sees an
object and only grows while the map is being used. Points closer than MIN_STEP_M to the previous one are skipped, and
each trail keeps at most MAX_POINTS from the last MAX_AGE seconds. Nothing is saved to disk: a restart clears it.
"""

import math
import threading
import time
from collections import deque

KINDS = ("flights", "ships", "trains")
MAX_AGE = 6 * 3600
MAX_POINTS = 500
MIN_STEP_M = 200
MAX_OBJECTS = 60_000  # per kind; the oldest-updated trails are dropped beyond this
PRUNE_EVERY = 300

_lock = threading.Lock()
_store: dict[str, dict[str, deque]] = {kind: {} for kind in KINDS}
_last_prune = 0.0


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6_371_000 * math.asin(min(1.0, math.sqrt(a)))


def record(kind: str, items: list[dict], id_key: str, alt_key: str | None = None, now: float | None = None) -> None:
    """Add each item's position ({id_key, lat, lon, time?, alt_key?}) to its trail."""
    now = time.time() if now is None else now
    with _lock:
        trails = _store[kind]
        for item in items:
            lat, lon = item.get("lat"), item.get("lon")
            if lat is None or lon is None or item.get(id_key) is None:
                continue
            t = item.get("time") or now
            alt = item.get(alt_key) if alt_key else None
            key = str(item[id_key])
            trail = trails.get(key)
            if trail is None:
                trail = trails[key] = deque(maxlen=MAX_POINTS)
            elif trail:
                last = trail[-1]
                if t <= last[0] or distance_m(last[1], last[2], lat, lon) < MIN_STEP_M:
                    continue
            trail.append((t, lat, lon, alt))
        _prune(now)


def _prune(now: float) -> None:
    global _last_prune
    if now - _last_prune < PRUNE_EVERY:
        return
    _last_prune = now
    cutoff = now - MAX_AGE
    for trails in _store.values():
        for key in [k for k, tr in trails.items() if not tr or tr[-1][0] < cutoff]:
            del trails[key]
        for trail in trails.values():
            while trail and trail[0][0] < cutoff:
                trail.popleft()
        if len(trails) > MAX_OBJECTS:
            oldest = sorted(trails, key=lambda k: trails[k][-1][0])[: len(trails) - MAX_OBJECTS]
            for key in oldest:
                del trails[key]


def _points(trail, since: float) -> list[list]:
    return [[round(t), lat, lon, alt] for t, lat, lon, alt in trail if t >= since]


def get(kind: str, key: str, now: float | None = None) -> list[list]:
    """One object's recorded points, oldest first: [[time, lat, lon, altitude or None], ...]."""
    now = time.time() if now is None else now
    with _lock:
        trail = _store[kind].get(str(key))
        return _points(trail, now - MAX_AGE) if trail else []


def tails(kind: str, box: tuple[float, float, float, float], minutes: int, limit: int,
          now: float | None = None) -> dict[str, list[list]]:
    """Recent points for objects last seen inside box, newest objects first, at most `limit` of them."""
    now = time.time() if now is None else now
    since = now - minutes * 60
    s, w, n, e = box
    with _lock:
        found = [(key, tr) for key, tr in _store[kind].items()
                 if len(tr) > 1 and tr[-1][0] >= since and s <= tr[-1][1] <= n and w <= tr[-1][2] <= e]
        found.sort(key=lambda kv: kv[1][-1][0], reverse=True)
        result = {}
        for key, trail in found[:limit]:
            points = _points(trail, since)
            if len(points) > 1:
                result[key] = points
        return result


def reset() -> None:
    """Forget everything (tests)."""
    global _last_prune
    with _lock:
        for trails in _store.values():
            trails.clear()
        _last_prune = 0.0
