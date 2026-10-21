"""Forex Factory economic calendar via its public weekly JSON feed (Phase 2).

Feed only: do NOT scrape forexfactory.com pages (against their terms). The feed is rate limited,
so cache for at least an hour.
"""

FF_FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"


def get_calendar(currencies: list[str] | None = None, impacts: list[str] | None = None) -> list[dict]:
    """[{title, country, date, impact, forecast, previous, actual}] filtered by currency/impact."""
    raise NotImplementedError
