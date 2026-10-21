"""Macro series from FRED (Phase 2). Needs a free FRED_API_KEY."""

FRED_BASE = "https://api.stlouisfed.org/fred"

DEFAULT_SERIES = {
    "CPIAUCSL": "CPI (all items)",
    "UNRATE": "Unemployment rate",
    "FEDFUNDS": "Fed funds rate",
    "DGS10": "10-year Treasury yield",
    "GDP": "GDP",
    "T10Y2Y": "10Y-2Y spread",
}


def get_series(series_id: str, start: str | None = None) -> dict:
    """{id, title, units, frequency, observations: [{date, value}]}."""
    raise NotImplementedError
