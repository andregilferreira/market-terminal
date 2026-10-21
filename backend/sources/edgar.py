"""Fundamentals and filings from SEC EDGAR (Phase 3).

Rules: send SEC_USER_AGENT (name + contact email) on every request; stay under 10 requests/second.
"""

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"


def ticker_to_cik(symbol: str) -> int | None:
    raise NotImplementedError


def get_fundamentals(symbol: str) -> dict:
    """Annual and quarterly revenue, net income, EPS, margins from companyfacts (us-gaap tags)."""
    raise NotImplementedError


def get_filings(symbol: str, forms: tuple[str, ...] = ("10-K", "10-Q", "8-K"), limit: int = 20) -> list[dict]:
    """[{form, filed, period, url}] linking to sec.gov."""
    raise NotImplementedError


def get_filing_text(url: str, max_chars: int = 200_000) -> str:
    """Plain text of a filing (for the AI summary), trimmed to max_chars."""
    raise NotImplementedError
