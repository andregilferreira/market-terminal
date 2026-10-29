"""Fundamentals and filings from SEC EDGAR (Phase 3).

Rules: send SEC_USER_AGENT (name + contact email) on every request; stay under 10 requests/second.
companyfacts is several MB per company, so only the parsed result is cached, never the raw JSON.
Only US-GAAP filers in USD are covered; foreign IFRS filers get a profile and filings but no figures.
"""

import threading
import time
import xml.etree.ElementTree as ET
from datetime import date

import httpx

from backend import cache, config

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FILING_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"
COMPANY_URL = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik:010d}"

MIN_INTERVAL = 0.12  # seconds between requests, keeps us under the 10/second limit
FILING_FORMS = ("10-K", "10-Q", "8-K", "20-F", "6-K", "40-F", "10-K/A", "10-Q/A")
INSIDER_FILINGS = 40  # Form 4 filings kept from the submissions feed
ANNUAL_PERIODS = 6
QUARTERLY_PERIODS = 8

# metric -> us-gaap tags in priority order; companies switch tags over the years, so they are merged per period.
TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense"],  # last: banks
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "eps": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"],
}
# Flow metrics where a missing Q4 can be derived as full year minus Q1–Q3 (not EPS: share counts differ).
DERIVABLE = ("revenue", "gross_profit", "operating_income", "net_income")

FORM_NAMES = {"10-K": "Annual report", "10-Q": "Quarterly report", "8-K": "Current report",
              "20-F": "Annual report (foreign issuer)", "40-F": "Annual report (Canadian issuer)",
              "6-K": "Current report (foreign issuer)"}
# The 8-K items worth naming in the filings list.
EIGHT_K_ITEMS = {"1.01": "Material agreement", "2.01": "Acquisition or disposal", "2.02": "Earnings release",
                 "5.02": "Executive or board change", "5.07": "Shareholder vote", "7.01": "Reg FD disclosure",
                 "8.01": "Other events"}
# Form 4 transaction codes (the common ones; anything else shows its letter).
INSIDER_CODES = {"P": "Buy", "S": "Sale", "A": "Award", "M": "Option exercise", "F": "Tax withholding",
                 "G": "Gift", "C": "Conversion", "X": "Option exercise", "D": "Disposed to issuer"}


class EdgarUnavailable(Exception):
    """SEC_USER_AGENT isn't set."""


class NotInEdgar(Exception):
    """The symbol isn't a company filing with the SEC (e.g. FX, crypto, foreign-only listings)."""


class EdgarError(Exception):
    """The SEC request failed."""


_lock = threading.Lock()
_last_request = 0.0


def _request(url: str) -> httpx.Response | None:
    """The response, or None on a 404."""
    global _last_request
    if not config.SEC_USER_AGENT:
        raise EdgarUnavailable("Add SEC_USER_AGENT (app name + contact email) to .env to see fundamentals")
    with _lock:
        wait = _last_request + MIN_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()
    try:
        response = httpx.get(url, headers={"User-Agent": config.SEC_USER_AGENT}, timeout=20)
    except httpx.HTTPError as exc:
        raise EdgarError(f"SEC request failed: {exc}") from exc
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise EdgarError(f"SEC returned HTTP {response.status_code}")
    return response


def _get(url: str) -> dict:
    response = _request(url)
    return response.json() if response else {}


def ticker_to_cik(symbol: str) -> int | None:
    symbol = symbol.strip().upper().replace(".", "-")  # SEC writes BRK-B, like Yahoo

    def tickers():
        return {e["ticker"]: e["cik_str"] for e in _get(TICKERS_URL).values()}

    return cache.remember("edgar:tickers", cache.TTL_DAILY, tickers).get(symbol)


def _cik_or_raise(symbol: str) -> int:
    cik = ticker_to_cik(symbol)
    if cik is None:
        raise NotInEdgar(f"{symbol.upper()} is not a company filing with the SEC")
    return cik


def _submissions(cik: int) -> dict:
    """{profile, filings, insider_filings} from the submissions feed, cached for a day."""

    def fetch():
        s = _get(SUBMISSIONS_URL.format(cik=cik))
        if not s:
            raise EdgarError(f"SEC has no submissions for CIK {cik}")
        fye = s.get("fiscalYearEnd") or ""
        profile = {
            "name": s.get("name", ""),
            "cik": cik,
            "industry": s.get("sicDescription", ""),
            "exchange": ", ".join(dict.fromkeys(e for e in s.get("exchanges") or [] if e)),  # one per listed security
            "fiscal_year_end": date(2000, int(fye[:2]), int(fye[2:])).strftime("%b %d") if len(fye) == 4 else "",
            "state": s.get("stateOfIncorporation", ""),
            "url": COMPANY_URL.format(cik=cik),
        }
        recent = s.get("filings", {}).get("recent", {})
        filings, insider_filings = [], []
        for i, form in enumerate(recent.get("form", [])):
            if form == "4" and len(insider_filings) < INSIDER_FILINGS:
                accession = recent["accessionNumber"][i].replace("-", "")
                document = recent["primaryDocument"][i]
                insider_filings.append({
                    "filed": recent["filingDate"][i],
                    # primaryDocument points at the rendered page (xslF345X06/form4.xml); the raw XML has no prefix
                    "xml": FILING_URL.format(cik=cik, accession=accession, document=document.split("/")[-1]),
                    "url": FILING_URL.format(cik=cik, accession=accession, document=document),
                })
            if form not in FILING_FORMS or len(filings) >= 100:
                continue
            items = [x.strip() for x in (recent["items"][i] or "").split(",") if x.strip()]
            filings.append({
                "form": form,
                "filed": recent["filingDate"][i],
                "period": recent["reportDate"][i] or None,
                "description": ", ".join(EIGHT_K_ITEMS[x] for x in items if x in EIGHT_K_ITEMS)
                               or FORM_NAMES.get(form.removesuffix("/A"), form)
                               + (" (amended)" if form.endswith("/A") else ""),
                "url": FILING_URL.format(cik=cik, accession=recent["accessionNumber"][i].replace("-", ""),
                                         document=recent["primaryDocument"][i]),
            })
        return {"profile": profile, "filings": filings, "insider_filings": insider_filings}

    return cache.remember(f"edgar:submissions:v2:{cik}", cache.TTL_DAILY, fetch)


def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _periods(facts: dict, tags: list[str], unit: str) -> dict[tuple[str, str], float]:
    """(start, end) -> value for every period across the tags; the first tag wins, the latest filing wins."""
    merged: dict[tuple[str, str], float] = {}
    for tag in tags:
        rows = facts.get(tag, {}).get("units", {}).get(unit, [])
        latest: dict[tuple[str, str], tuple[str, float]] = {}
        for r in rows:
            if "start" not in r:
                continue
            key = (r["start"], r["end"])
            if key not in latest or r["filed"] >= latest[key][0]:
                latest[key] = (r["filed"], r["val"])
        for key, (_, val) in latest.items():
            merged.setdefault(key, val)
    return merged


def _parse_facts(facts: dict) -> dict:
    """{annual, quarterly}: oldest first, [{start, end, revenue, net_income, eps, ...margins}]."""
    raw = {m: _periods(facts, tags, "USD/shares" if m == "eps" else "USD") for m, tags in TAGS.items()}
    annual: dict[tuple[str, str], dict] = {}
    quarterly: dict[tuple[str, str], dict] = {}
    for metric, periods in raw.items():
        for (start, end), val in periods.items():
            days = _days(start, end)
            target = annual if 350 <= days <= 380 else quarterly if 80 <= days <= 100 else None
            if target is not None:
                target.setdefault((start, end), {})[metric] = val

    # Many companies only report Q4 inside the full year: derive it from the year and its three quarters.
    for (y_start, y_end), year in annual.items():
        inside = sorted(k for k in quarterly if k[0] >= y_start and k[1] <= y_end)
        if len(inside) != 3 or abs(_days(inside[-1][1], y_end)) <= 7:
            continue
        q4_start = date.fromordinal(date.fromisoformat(inside[-1][1]).toordinal() + 1).isoformat()
        q4 = {}
        for m in DERIVABLE:
            parts = [quarterly[k].get(m) for k in inside]
            if year.get(m) is not None and None not in parts:
                q4[m] = year[m] - sum(parts)
        if q4:
            quarterly[(q4_start, y_end)] = q4

    def rows(periods: dict, count: int) -> list[dict]:
        out = []
        for (start, end), v in sorted(periods.items(), key=lambda kv: kv[0][1])[-count:]:
            revenue = v.get("revenue")
            margin = lambda m, v=v, revenue=revenue: round(v[m] / revenue * 100, 2) if revenue and v.get(m) is not None else None
            out.append({"start": start, "end": end, "revenue": revenue, "gross_profit": v.get("gross_profit"),
                        "operating_income": v.get("operating_income"), "net_income": v.get("net_income"),
                        "eps": v.get("eps"), "gross_margin": margin("gross_profit"),
                        "operating_margin": margin("operating_income"), "net_margin": margin("net_income")})
        return out

    # Drop periods with no headline numbers (e.g. a stray segment-only fact).
    keep = lambda d: {k: v for k, v in d.items() if v.get("revenue") is not None or v.get("net_income") is not None}
    return {"annual": rows(keep(annual), ANNUAL_PERIODS), "quarterly": rows(keep(quarterly), QUARTERLY_PERIODS)}


def get_fundamentals(symbol: str) -> dict:
    """{symbol, profile, annual, quarterly}. Figures are in USD; margins are percentages."""
    cik = _cik_or_raise(symbol)
    profile = _submissions(cik)["profile"]

    def fetch():
        facts = _get(FACTS_URL.format(cik=cik)).get("facts", {}).get("us-gaap", {})
        return _parse_facts(facts)

    data = cache.remember(f"edgar:facts:{cik}", cache.TTL_DAILY, fetch)
    return {"symbol": symbol.upper(), "profile": profile, **data}


def get_filings(symbol: str, forms: tuple[str, ...] = FILING_FORMS, limit: int = 20) -> list[dict]:
    """[{form, filed, period, description, url}] newest first, linking to sec.gov."""
    filings = _submissions(_cik_or_raise(symbol))["filings"]
    return [f for f in filings if f["form"] in forms][:limit]


def _text(node: ET.Element | None, path: str) -> str:
    found = node.find(path) if node is not None else None
    return (found.text or "").strip() if found is not None else ""


def _float(node: ET.Element, path: str) -> float | None:
    try:
        return float(_text(node, path))
    except ValueError:
        return None


def _parse_form4(xml: str, filed: str, url: str) -> list[dict]:
    """One row per common-stock transaction in a Form 4 (the derivative table is left out)."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    owners = root.findall("reportingOwner")
    names = " & ".join(_text(o, "reportingOwnerId/rptOwnerName") for o in owners)
    rel = owners[0].find("reportingOwnerRelationship") if owners else None
    roles = [_text(rel, "officerTitle") if _text(rel, "isOfficer") in ("1", "true") else "",
             "Director" if _text(rel, "isDirector") in ("1", "true") else "",
             "10% owner" if _text(rel, "isTenPercentOwner") in ("1", "true") else ""]
    role = ", ".join(r for r in roles if r) or "Other"
    rows = []
    for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = _text(t, "transactionCoding/transactionCode")
        shares = _float(t, "transactionAmounts/transactionShares/value")
        price = _float(t, "transactionAmounts/transactionPricePerShare/value")
        rows.append({
            "date": _text(t, "transactionDate/value") or filed,
            "filed": filed,
            "owner": names,
            "role": role,
            "code": code,
            "type": INSIDER_CODES.get(code, code),
            "acquired": _text(t, "transactionAmounts/transactionAcquiredDisposedCode/value") == "A",
            "shares": shares,
            "price": price or None,  # awards and gifts report 0
            "value": round(shares * price, 2) if shares and price else None,
            "owned_after": _float(t, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"),
            "url": url,
        })
    return rows


def get_insider_trades(symbol: str, limit: int = 20) -> list[dict]:
    """Transactions from the latest `limit` Form 4 filings, newest first:
    [{date, filed, owner, role, code, type, acquired, shares, price, value, owned_after, url}]."""
    cik = _cik_or_raise(symbol)
    filings = _submissions(cik)["insider_filings"][:limit]

    def fetch():
        rows = []
        for f in filings:
            def parse(f=f):
                response = _request(f["xml"])
                return _parse_form4(response.text, f["filed"], f["url"]) if response else []
            rows += cache.remember(f"edgar:form4:{f['xml']}", cache.TTL_FOREVER, parse)  # filings never change
        return sorted(rows, key=lambda r: (r["date"], r["filed"]), reverse=True)

    return cache.remember(f"edgar:insiders:{cik}:{limit}", cache.TTL_DAILY, fetch)


def get_filing_text(url: str, max_chars: int = 200_000) -> str:
    """Plain text of a filing (for the AI summary), trimmed to max_chars."""
    raise NotImplementedError  # Phase 4
