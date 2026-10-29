"""Forex Factory economic calendar via its public weekly JSON feed (Phase 2).

Feed only: do NOT scrape forexfactory.com pages (against their terms). The feed is rate limited,
so it is cached for an hour, and the last good copy is kept to fall back on if a refresh fails.
The feed has no "actual" values, only forecast and previous.
"""

import httpx

from backend import cache

FF_FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; BloombergAlike/0.1)"}
IMPACTS = ["High", "Medium", "Low", "Holiday"]


class CalendarError(Exception):
    """The feed couldn't be fetched and there is no earlier copy."""


def _fetch() -> list[dict]:
    response = httpx.get(FF_FEED_URL, headers=HEADERS, timeout=15)
    response.raise_for_status()
    events = [{"title": e.get("title") or "", "country": e.get("country") or "", "date": e.get("date"),
               "impact": e.get("impact") or "", "forecast": e.get("forecast") or None,
               "previous": e.get("previous") or None}
              for e in response.json() if e.get("date")]
    cache.set("calendar:last-good", events, cache.TTL_FOREVER)
    return sorted(events, key=lambda e: e["date"])


def _events() -> list[dict]:
    try:
        return cache.remember("calendar:week", cache.TTL_CALENDAR, _fetch)
    except Exception as exc:
        stale = cache.get("calendar:last-good")
        if stale is None:
            raise CalendarError(f"Forex Factory feed unavailable: {exc}") from exc
        return sorted(stale, key=lambda e: e["date"])


def get_calendar(currencies: list[str] | None = None, impacts: list[str] | None = None) -> list[dict]:
    """This week's events, oldest first: [{title, country, date, impact, forecast, previous}].

    `country` is a currency code (USD, EUR…) or "All". Filters are case-insensitive; empty means no filter.
    """
    wanted_ccy = {c.upper() for c in currencies or []}
    wanted_impact = {i.lower() for i in impacts or []}
    return [e for e in _events()
            if (not wanted_ccy or e["country"].upper() in wanted_ccy)
            and (not wanted_impact or e["impact"].lower() in wanted_impact)]
