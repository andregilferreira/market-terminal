"""SEC EDGAR source and routes, with the SEC replaced by a fake (no network)."""

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.main import app
from backend.sources import edgar

client = TestClient(app)

TICKERS = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
           "1": {"cik_str": 1067983, "ticker": "BRK-B", "title": "BERKSHIRE HATHAWAY INC"}}

SUBMISSIONS = {
    "name": "Apple Inc.", "sicDescription": "Electronic Computers", "exchanges": ["Nasdaq", "Nasdaq", None],
    "fiscalYearEnd": "0926", "stateOfIncorporation": "CA",
    "filings": {"recent": {
        "form": ["4", "8-K", "10-Q", "10-K"],
        "filingDate": ["2026-10-22", "2026-07-31", "2026-07-31", "2025-10-31"],
        "reportDate": ["2026-10-20", "2026-07-31", "2026-06-27", "2025-09-27"],
        "accessionNumber": ["0001-26-1", "0000320193-26-000019", "0000320193-26-000020", "0000320193-25-000079"],
        "primaryDocument": ["form4.xml", "a8-k.htm", "aapl-20260627.htm", "aapl-20250927.htm"],
        "primaryDocDescription": ["", "8-K", "10-Q", "10-K"],
        "items": ["", "2.02,9.01", "", ""],
    }},
}


def fact(start, end, val, filed="2025-10-31"):
    return {"start": start, "end": end, "val": val, "filed": filed}


FACTS = {"facts": {"us-gaap": {
    # Older years under one revenue tag, newer under another: they should be merged.
    "Revenues": {"units": {"USD": [fact("2022-09-25", "2023-09-30", 383_000)]}},
    "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
        fact("2023-10-01", "2024-09-28", 390_000, "2024-11-01"),
        fact("2023-10-01", "2024-09-28", 391_000),  # restated in a later filing: this one wins
        fact("2024-09-29", "2025-09-27", 416_000),
        fact("2024-09-29", "2024-12-28", 124_000),
        fact("2024-12-29", "2025-03-29", 95_000),
        fact("2025-03-30", "2025-06-28", 94_000),
        fact("2024-09-29", "2025-06-28", 313_000),  # nine-month total: neither annual nor quarterly
    ]}},
    "NetIncomeLoss": {"units": {"USD": [
        fact("2024-09-29", "2025-09-27", 112_000),
        fact("2024-09-29", "2024-12-28", 36_000),
        fact("2024-12-29", "2025-03-29", 25_000),
        fact("2025-03-30", "2025-06-28", 23_000),
    ]}},
    "EarningsPerShareDiluted": {"units": {"USD/shares": [fact("2024-09-29", "2025-09-27", 7.46)]}},
    "GrossProfit": {"units": {"USD": [fact("2024-09-29", "2025-09-27", 208_000)]}},
}}}


@pytest.fixture
def sec(monkeypatch):
    monkeypatch.setattr(config, "SEC_USER_AGENT", "Test App test@example.com")
    monkeypatch.setattr(edgar, "MIN_INTERVAL", 0)
    calls = []

    def get(url, headers=None, **kwargs):
        calls.append(url)
        assert headers["User-Agent"] == "Test App test@example.com"
        request = httpx.Request("GET", url)
        if url == edgar.TICKERS_URL:
            return httpx.Response(200, json=TICKERS, request=request)
        if "submissions/CIK0000320193" in url:
            return httpx.Response(200, json=SUBMISSIONS, request=request)
        if "companyfacts/CIK0000320193" in url:
            return httpx.Response(200, json=FACTS, request=request)
        return httpx.Response(404, request=request)

    monkeypatch.setattr(edgar.httpx, "get", get)
    return calls


def test_ticker_to_cik(sec):
    assert edgar.ticker_to_cik("aapl") == 320193
    assert edgar.ticker_to_cik("BRK.B") == 1067983
    assert edgar.ticker_to_cik("EURUSD=X") is None


def test_fundamentals(sec):
    data = client.get("/api/fundamentals/aapl").json()
    assert data["symbol"] == "AAPL"
    assert data["profile"] == {"name": "Apple Inc.", "cik": 320193, "industry": "Electronic Computers",
                               "exchange": "Nasdaq", "fiscal_year_end": "Sep 26", "state": "CA",
                               "url": edgar.COMPANY_URL.format(cik=320193)}
    annual = data["annual"]
    assert [(r["end"], r["revenue"]) for r in annual] == [
        ("2023-09-30", 383_000), ("2024-09-28", 391_000), ("2025-09-27", 416_000)]
    latest = annual[-1]
    assert latest["eps"] == 7.46 and latest["gross_margin"] == 50.0 and latest["net_margin"] == 26.92
    assert annual[0]["net_income"] is None and annual[0]["net_margin"] is None


def test_missing_q4_is_derived(sec):
    quarterly = edgar.get_fundamentals("AAPL")["quarterly"]
    assert [q["end"] for q in quarterly] == ["2024-12-28", "2025-03-29", "2025-06-28", "2025-09-27"]
    q4 = quarterly[-1]
    assert q4["start"] == "2025-06-29" and q4["revenue"] == 103_000 and q4["net_income"] == 28_000
    assert q4["eps"] is None  # per-share figures can't be derived by subtraction


def test_filings(sec):
    filings = client.get("/api/filings/AAPL").json()
    assert [f["form"] for f in filings] == ["8-K", "10-Q", "10-K"]  # Form 4 is left out
    assert [f["description"] for f in filings] == ["Earnings release", "Quarterly report", "Annual report"]
    assert filings[1]["url"] == ("https://www.sec.gov/Archives/edgar/data/320193/000032019326000020/"
                                 "aapl-20260627.htm")


def test_results_are_cached(sec):
    edgar.get_fundamentals("AAPL")
    edgar.get_fundamentals("AAPL")
    edgar.get_filings("AAPL")
    assert len(sec) == 3  # tickers, submissions, companyfacts: each fetched once


def test_unknown_symbol_is_404(sec):
    response = client.get("/api/fundamentals/BTC-USD")
    assert response.status_code == 404 and "not a company filing with the SEC" in response.json()["detail"]


def test_sec_failure_is_502(sec, monkeypatch):
    def down(url, **kwargs):
        raise httpx.ConnectError("boom")

    monkeypatch.setattr(edgar.httpx, "get", down)
    assert client.get("/api/fundamentals/AAPL").status_code == 502


def test_no_user_agent(monkeypatch):
    monkeypatch.setattr(config, "SEC_USER_AGENT", "")
    assert client.get("/api/fundamentals/AAPL").status_code == 503
