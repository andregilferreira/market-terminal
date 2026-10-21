"""Small SQLite key/value cache with per-entry TTL.

Suggested TTLs: quotes 60s, news 10min, calendar 1h, macro/fundamentals/filings 24h,
AI results forever (so the same item is never paid for twice).
"""

TTL_QUOTE = 60
TTL_NEWS = 10 * 60
TTL_CALENDAR = 60 * 60
TTL_DAILY = 24 * 60 * 60
TTL_FOREVER = None


def get(key: str):
    """Return the cached value for key, or None if missing/expired."""
    raise NotImplementedError


def set(key: str, value, ttl: int | None) -> None:
    """Store a JSON-serialisable value; ttl=None means never expires."""
    raise NotImplementedError
