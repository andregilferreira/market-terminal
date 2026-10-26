"""US Treasury par yield curve from the Treasury's daily XML feed (free, no key).

The feed is published per month, once each business day in the late afternoon (New York time). The curve is
compared with a month and a year earlier, and flagged inverted when short rates sit above the 10-year.
"""

import xml.etree.ElementTree as ET
from datetime import date, timedelta

import httpx

from backend import cache

FEED = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
PAGE = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView"
        "?type=daily_treasury_yield_curve")
NS = {"d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
      "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
      "a": "http://www.w3.org/2005/Atom"}

# Feed field -> label, in maturity order. 1.5M and 4M are newer bills left out to keep the chart readable.
MATURITIES = {"BC_1MONTH": "1M", "BC_2MONTH": "2M", "BC_3MONTH": "3M", "BC_6MONTH": "6M", "BC_1YEAR": "1Y",
              "BC_2YEAR": "2Y", "BC_3YEAR": "3Y", "BC_5YEAR": "5Y", "BC_7YEAR": "7Y", "BC_10YEAR": "10Y",
              "BC_20YEAR": "20Y", "BC_30YEAR": "30Y"}


class TreasuryError(Exception):
    """The Treasury feed failed or returned nothing usable."""


def _month(year: int, month: int) -> list[dict]:
    """Every curve published in that month, oldest first: [{date, yields: {label: pct}}]."""
    def fetch():
        try:
            response = httpx.get(FEED, params={"data": "daily_treasury_yield_curve",
                                               "field_tdr_date_value_month": f"{year}{month:02d}"}, timeout=20)
            response.raise_for_status()
            root = ET.fromstring(response.content)
        except (httpx.HTTPError, ET.ParseError) as exc:
            raise TreasuryError(f"Treasury request failed: {exc}") from exc
        curves = []
        for props in root.iterfind("a:entry/a:content/m:properties", NS):
            day = props.findtext("d:NEW_DATE", namespaces=NS)
            yields = {}
            for field, label in MATURITIES.items():
                text = props.findtext(f"d:{field}", namespaces=NS)
                if text:
                    yields[label] = float(text)
            if day and yields:
                curves.append({"date": day[:10], "yields": yields})
        return sorted(curves, key=lambda c: c["date"])

    # A finished month never changes; the current one gains a curve each business day.
    done = (year, month) < (date.today().year, date.today().month)
    return cache.remember(f"treasury:{year}-{month:02d}", cache.TTL_FOREVER if done else cache.TTL_CALENDAR, fetch)


def _on_or_before(day: date) -> dict | None:
    """The last curve published on or before `day`, looking back one extra month for holidays and month starts."""
    prior = day.replace(day=1) - timedelta(days=1)
    curves = _month(prior.year, prior.month) + _month(day.year, day.month)
    earlier = [c for c in curves if c["date"] <= day.isoformat()]
    return earlier[-1] if earlier else None


def _spread(curve: dict, long: str, short: str) -> float | None:
    y = curve["yields"]
    return round(y[long] - y[short], 2) if long in y and short in y else None


def get_yield_curve() -> dict:
    """Latest curve, the curves a month and a year before it, and the 10Y–2Y and 10Y–3M spreads."""
    latest = _on_or_before(date.today())
    if latest is None:
        raise TreasuryError("Treasury returned no yield curve data")
    day = date.fromisoformat(latest["date"])
    month_ago = _on_or_before(day - timedelta(days=30))
    year_ago = _on_or_before(day - timedelta(days=365))
    spreads = {"10y_2y": _spread(latest, "10Y", "2Y"), "10y_3m": _spread(latest, "10Y", "3M")}
    return {"maturities": list(MATURITIES.values()), "latest": latest, "month_ago": month_ago,
            "year_ago": year_ago, "spreads": spreads,
            "inverted": any(s is not None and s < 0 for s in spreads.values()), "url": PAGE}
