"""Treasury yield curve source and route, with the Treasury feed replaced by a fake (no network)."""

from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.sources import treasury

client = TestClient(app)

ENTRY = """<entry><content type="application/xml"><m:properties>
<d:NEW_DATE m:type="Edm.DateTime">{day}T00:00:00</d:NEW_DATE>
<d:BC_1MONTH m:type="Edm.Double">{short}</d:BC_1MONTH>
<d:BC_1_5MONTH m:type="Edm.Double">4.10</d:BC_1_5MONTH>
<d:BC_3MONTH m:type="Edm.Double">{short}</d:BC_3MONTH>
<d:BC_2YEAR m:type="Edm.Double">{two}</d:BC_2YEAR>
<d:BC_10YEAR m:type="Edm.Double">5.00</d:BC_10YEAR>
<d:BC_20YEAR m:type="Edm.Double"></d:BC_20YEAR>
</m:properties></content></entry>"""

FEED = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
      xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata" xmlns="http://www.w3.org/2005/Atom">
<title type="text">DailyTreasuryYieldCurveRateData</title>{entries}</feed>"""

# Month -> published days. October 2026 has two curves; the latest is inverted at the short end.
MONTHS = {"202610": [("2026-10-23", 4.2, 4.7), ("2026-10-26", 5.2, 4.68)],
          "202609": [("2026-09-25", 4.0, 4.5), ("2026-09-28", 4.0, 4.5)],
          "202510": [("2025-10-24", 3.9, 3.48)], "202509": [("2025-09-30", 4.0, 3.6)]}


class FixedDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 10, 27)


@pytest.fixture
def feed(monkeypatch):
    calls = []
    fail = {"on": False}

    def get(url, params=None, **kwargs):
        month = params["field_tdr_date_value_month"]
        calls.append(month)
        request = httpx.Request("GET", url)
        if fail["on"]:
            return httpx.Response(503, request=request)
        entries = "".join(ENTRY.format(day=d, short=s, two=t) for d, s, t in MONTHS.get(month, []))
        return httpx.Response(200, text=FEED.format(entries=entries), request=request)

    monkeypatch.setattr(treasury.httpx, "get", get)
    monkeypatch.setattr(treasury, "date", FixedDate)
    return calls, fail


def test_latest_curve_and_comparisons(feed):
    c = treasury.get_yield_curve()
    assert c["maturities"][:3] == ["1M", "2M", "3M"] and c["maturities"][-1] == "30Y"
    # 1.5M isn't charted; empty fields are skipped.
    assert c["latest"] == {"date": "2026-10-26", "yields": {"1M": 5.2, "3M": 5.2, "2Y": 4.68, "10Y": 5.0}}
    assert c["month_ago"]["date"] == "2026-09-25"  # Sep 26 was a weekend: last curve on or before it
    assert c["year_ago"]["date"] == "2025-10-24"


def test_spreads_and_inversion(feed):
    c = treasury.get_yield_curve()
    assert c["spreads"] == {"10y_2y": 0.32, "10y_3m": -0.2}
    assert c["inverted"] is True


def test_month_start_falls_back_to_last_month(feed, monkeypatch):
    class October1(date):
        @classmethod
        def today(cls):
            return cls(2026, 10, 1)

    monkeypatch.setattr(treasury, "date", October1)
    monkeypatch.setitem(MONTHS, "202610", [])
    assert treasury.get_yield_curve()["latest"]["date"] == "2026-09-28"


def test_past_months_are_cached(feed):
    calls, _ = feed
    treasury.get_yield_curve()
    treasury.get_yield_curve()
    assert sorted(calls) == ["202509", "202510", "202608", "202609", "202610"]


def test_route(feed):
    assert client.get("/api/yieldcurve").json()["latest"]["date"] == "2026-10-26"


def test_failure_is_502(feed):
    _, fail = feed
    fail["on"] = True
    assert client.get("/api/yieldcurve").status_code == 502
