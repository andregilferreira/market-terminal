"""Macro series from FRED (Phase 2). Needs a free FRED_API_KEY in .env.

Series are fetched with a FRED `units` transform so every default series reads as a percentage
(e.g. CPI as year-over-year inflation instead of an index level).
"""

from datetime import date

import httpx

from backend import cache, config

FRED_BASE = "https://api.stlouisfed.org/fred"
YEARS_BACK = 5

# id -> (title, FRED units transform: lin = as published, pc1 = % change from a year ago,
# pca = annualised % change)
DEFAULT_SERIES = {
    "CPIAUCSL": ("CPI inflation, YoY", "pc1"),
    "UNRATE": ("Unemployment rate", "lin"),
    "FEDFUNDS": ("Fed funds rate", "lin"),
    "DGS10": ("10-year Treasury yield", "lin"),
    "GDPC1": ("Real GDP growth, annualised", "pca"),
    "T10Y2Y": ("10Y–2Y spread", "lin"),
}


class MacroUnavailable(Exception):
    """FRED_API_KEY isn't set."""


class MacroError(Exception):
    """FRED failed or doesn't know the series."""


def is_configured() -> bool:
    return bool(config.FRED_API_KEY)


def _get(path: str, **params) -> dict:
    params.update(api_key=config.FRED_API_KEY, file_type="json")
    try:
        response = httpx.get(f"{FRED_BASE}/{path}", params=params, timeout=20)
    except httpx.HTTPError as exc:
        raise MacroError(f"FRED request failed: {exc}") from exc
    if response.status_code != 200:
        detail = response.json().get("error_message", "") if response.headers.get(
            "content-type", "").startswith("application/json") else ""
        raise MacroError(f"FRED returned HTTP {response.status_code} {detail}".strip())
    return response.json()


def get_series(series_id: str, start: str | None = None) -> dict:
    """{id, title, units, frequency, url, observations: [{date, value}]}, oldest first."""
    if not is_configured():
        raise MacroUnavailable("Add a free FRED_API_KEY to .env to see macro data")
    series_id = series_id.strip().upper()
    title, transform = DEFAULT_SERIES.get(series_id, (None, "lin"))
    if start is None:
        today = date.today()
        start = today.replace(year=today.year - YEARS_BACK).isoformat()

    def fetch():
        info = _get("series", series_id=series_id)["seriess"][0]
        obs = _get("series/observations", series_id=series_id, observation_start=start, units=transform)
        return {
            "id": series_id,
            "title": title or info["title"],
            "units": "%" if transform != "lin" else info.get("units_short", ""),
            "frequency": info.get("frequency_short", ""),
            "url": f"https://fred.stlouisfed.org/series/{series_id}",
            # FRED marks missing values with "."
            "observations": [{"date": o["date"], "value": float(o["value"])}
                             for o in obs["observations"] if o["value"] != "."],
        }

    return cache.remember(f"fred:{series_id}:{start}", cache.TTL_DAILY, fetch)
