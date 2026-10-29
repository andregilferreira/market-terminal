"""Forex Factory calendar source and route, with the feed replaced by a fake (no network)."""

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import cache
from backend.main import app
from backend.sources import calendar

client = TestClient(app)

FEED = [
    {"title": "Non-Farm Employment Change", "country": "USD", "date": "2026-10-23T08:30:00-04:00",
     "impact": "High", "forecast": "150K", "previous": "142K"},
    {"title": "Trade Balance", "country": "NZD", "date": "2026-10-18T17:45:00-04:00",
     "impact": "Low", "forecast": "", "previous": "-1349M"},
    {"title": "German Ifo", "country": "EUR", "date": "2026-10-20T04:00:00-04:00",
     "impact": "Medium", "forecast": "87.0", "previous": "86.9"},
]


@pytest.fixture
def feed(monkeypatch):
    state = {"calls": 0, "down": False}

    def get(url, **kwargs):
        assert url == calendar.FF_FEED_URL
        state["calls"] += 1
        if state["down"]:
            raise httpx.ConnectError("rate limited")
        return httpx.Response(200, json=FEED, request=httpx.Request("GET", url))

    monkeypatch.setattr(calendar.httpx, "get", get)
    return state


def test_events_are_sorted_and_normalised(feed):
    events = calendar.get_calendar()
    assert [e["country"] for e in events] == ["NZD", "EUR", "USD"]
    assert events[0]["forecast"] is None and events[0]["previous"] == "-1349M"


def test_filters(feed):
    assert [e["country"] for e in calendar.get_calendar(currencies=["usd", "eur"])] == ["EUR", "USD"]
    assert [e["impact"] for e in calendar.get_calendar(impacts=["high"])] == ["High"]
    body = client.get("/api/calendar?currencies=EUR,USD&impacts=High,Medium").json()
    assert [e["title"] for e in body] == ["German Ifo", "Non-Farm Employment Change"]


def test_feed_is_cached(feed):
    calendar.get_calendar()
    calendar.get_calendar(impacts=["High"])
    assert feed["calls"] == 1


def test_falls_back_to_last_good_copy(feed):
    calendar.get_calendar()
    cache.set("calendar:week", None, 0)  # expire the hourly copy
    feed["down"] = True
    assert len(calendar.get_calendar()) == 3


def test_no_copy_and_feed_down_is_502(feed):
    feed["down"] = True
    assert client.get("/api/calendar").status_code == 502


def test_null_fields_are_tolerated(monkeypatch):
    event = {"title": None, "country": None, "date": "2026-10-23T08:30:00-04:00", "impact": None}
    monkeypatch.setattr(calendar.httpx, "get",
                        lambda url, **kw: httpx.Response(200, json=[event], request=httpx.Request("GET", url)))
    assert calendar.get_calendar(currencies=["USD"], impacts=["High"]) == []
    assert calendar.get_calendar()[0]["country"] == ""
