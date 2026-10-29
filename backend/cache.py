"""Small SQLite key/value cache with per-entry TTL.

Suggested TTLs: quotes 60s, news 10min, calendar 1h, macro/fundamentals/filings 24h,
AI results forever (so the same item is never paid for twice).
"""

import json
import sqlite3
import time

from backend import config

TTL_QUOTE = 60
TTL_HISTORY = 5 * 60
TTL_NEWS = 10 * 60
TTL_CALENDAR = 60 * 60
TTL_DAILY = 24 * 60 * 60
TTL_FOREVER = None
PURGE_INTERVAL = 60 * 60  # expired rows are deleted at most this often, so the file stops growing

_last_purge = 0.0


def _connect() -> sqlite3.Connection:
    # A connection per call keeps this safe from FastAPI's worker threads.
    conn = sqlite3.connect(config.CACHE_PATH, timeout=10)
    conn.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT NOT NULL, expires REAL)")
    return conn


def get(key: str):
    """Return the cached value for key, or None if missing/expired."""
    with _connect() as conn:
        row = conn.execute("SELECT value, expires FROM cache WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    value, expires = row
    if expires is not None and expires < time.time():
        return None
    return json.loads(value)


def set(key: str, value, ttl: int | None) -> None:
    """Store a JSON-serialisable value; ttl=None means never expires."""
    global _last_purge
    now = time.time()
    expires = None if ttl is None else now + ttl
    with _connect() as conn:
        conn.execute("INSERT OR REPLACE INTO cache (key, value, expires) VALUES (?, ?, ?)",
                     (key, json.dumps(value), expires))
        if now - _last_purge >= PURGE_INTERVAL:
            _last_purge = now
            conn.execute("DELETE FROM cache WHERE expires < ?", (now,))


def remember(key: str, ttl: int | None, fetch):
    """Return the cached value for key, or call fetch(), cache its result and return it."""
    value = get(key)
    if value is None:
        value = fetch()
        set(key, value, ttl)
    return value
