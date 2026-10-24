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
        "accessionNumber": ["0001140361-26-040540", "0000320193-26-000019", "0000320193-26-000020", "0000320193-25-000079"],
        "primaryDocument": ["xslF345X06/form4.xml", "a8-k.htm", "aapl-20260627.htm", "aapl-20250927.htm"],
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


FORM4 = """<?xml version="1.0"?>
<ownershipDocument>
  <reportingOwner>
    <reportingOwnerId><rptOwnerName>Newstead Jennifer</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship>
      <isDirector>false</isDirector><isOfficer>true</isOfficer>
      <officerTitle>SVP, GC and Government Affairs</officerTitle>
    </reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-10-15</value></transactionDate>
      <transactionCoding><transactionCode>M</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>5000</value></transactionShares>
        <transactionPricePerShare><value>0</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
      <postTransactionAmounts><sharesOwnedFollowingTransaction><value>37194</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
    </nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-10-20</value></transactionDate>
      <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>2399</value></transactionShares>
        <transactionPricePerShare><value>339.62</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
      <postTransactionAmounts><sharesOwnedFollowingTransaction><value>34795</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>"""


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
        if url.endswith("/000114036126040540/form4.xml"):
            return httpx.Response(200, text=FORM4, request=request)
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


def test_insider_trades(sec):
    trades = client.get("/api/insiders/aapl").json()
    assert [(t["date"], t["type"], t["acquired"]) for t in trades] == [
        ("2026-10-20", "Sale", False), ("2026-10-15", "Option exercise", True)]
    sale = trades[0]
    assert sale["owner"] == "Newstead Jennifer" and sale["role"] == "SVP, GC and Government Affairs"
    assert sale["shares"] == 2399 and sale["price"] == 339.62 and sale["value"] == 814_748.38
    assert sale["owned_after"] == 34795 and sale["filed"] == "2026-10-22"
    assert sale["url"].endswith("/000114036126040540/xslF345X06/form4.xml")  # the readable page, not the raw XML
    assert trades[1]["price"] is None and trades[1]["value"] is None  # a $0 price means no cash changed hands


def test_insider_filings_are_cached_forever(sec):
    edgar.get_insider_trades("AAPL")
    edgar.cache.set("edgar:insiders:320193:20", None, None)  # the daily list expires; the filing itself stays
    edgar.get_insider_trades("AAPL")
    assert sum(url.endswith("form4.xml") for url in sec) == 1


def test_insiders_for_non_sec_symbol_is_404(sec):
    assert client.get("/api/insiders/EURUSD=X").status_code == 404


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
