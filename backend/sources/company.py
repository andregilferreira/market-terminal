"""Earnings, dividends and analyst ratings via yfinance.

Like market.py, this scrapes Yahoo: fields come and go, so every accessor is read defensively and a
missing piece leaves that section empty instead of failing the whole response. Symbols with no company
data at all (FX, crypto, indices) raise SymbolNotFound (404).
"""

import pandas as pd
import yfinance as yf

from backend import cache
from backend.sources.market import MarketDataError, SymbolNotFound, _num

EARNINGS_HISTORY = 8   # reported quarters shown
DIVIDEND_YEARS = 5     # payments shown
RATING_CHANGES = 15    # latest upgrades/downgrades shown
# yfinance sometimes logs an error (e.g. "Invalid Crumb" when requests overlap) and returns empty data instead
# of raising, so a result with a missing section is only cached briefly and fetched again soon.
TTL_PARTIAL = cache.TTL_NEWS

ACTIONS = {"up": "Upgrade", "down": "Downgrade", "main": "Maintains", "reit": "Reiterates", "init": "Initiates"}


def _day(value) -> str | None:
    try:
        return pd.Timestamp(value).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def _read(errors: list, fn, empty):
    """Call one yfinance accessor; on failure remember the error and return `empty`."""
    try:
        value = fn()
    except Exception as exc:  # noqa: BLE001 - any accessor failure only empties its section
        errors.append(exc)
        return empty
    return empty if value is None else value


def _finish(symbol: str, result: dict, found: bool, errors: list) -> dict:
    if found:
        return result
    if errors:
        raise MarketDataError(f"Yahoo request failed: {errors[0]}")
    raise SymbolNotFound(symbol)


def _remember(key: str, fetch, complete) -> dict:
    """Like cache.remember, but a result that fails complete(result) is kept for TTL_PARTIAL only."""
    value = cache.get(key)
    if value is None:
        value = fetch()
        cache.set(key, value, cache.TTL_DAILY if complete(value) else TTL_PARTIAL)
    return value


def _next_earnings(cal: dict) -> dict | None:
    dates = cal.get("Earnings Date") or []
    if not dates:
        return None
    return {"date": _day(dates[0]), "eps_estimate": _num(cal.get("Earnings Average")),
            "eps_low": _num(cal.get("Earnings Low")), "eps_high": _num(cal.get("Earnings High")),
            "revenue_estimate": _num(cal.get("Revenue Average"))}


def _earnings_history(ticker, errors: list) -> list[dict]:
    """Past quarters, oldest first: [{date, eps_estimate, eps_actual, surprise_pct}]."""
    dates = _read(errors, lambda: ticker.get_earnings_dates(limit=EARNINGS_HISTORY + 4), pd.DataFrame())
    if len(dates):
        rows = [{"date": _day(ts), "eps_estimate": _num(r.get("EPS Estimate")),
                 "eps_actual": _num(r.get("Reported EPS")), "surprise_pct": _num(r.get("Surprise(%)"))}
                for ts, r in dates.iterrows()]
    else:
        # Fallback: quoteSummary keeps the last 4 quarters, keyed by quarter end, with surprise as a fraction.
        hist = _read(errors, lambda: ticker.earnings_history, pd.DataFrame())
        rows = [{"date": _day(q), "eps_estimate": _num(r.get("epsEstimate")), "eps_actual": _num(r.get("epsActual")),
                 "surprise_pct": None if (s := _num(r.get("surprisePercent"))) is None else s * 100}
                for q, r in hist.iterrows()]
    rows = sorted((r for r in rows if r["date"] and r["eps_actual"] is not None), key=lambda r: r["date"])
    return rows[-EARNINGS_HISTORY:]


def _dividends(ticker, info: dict, cal: dict, errors: list) -> dict | None:
    series = _read(errors, lambda: ticker.dividends, pd.Series(dtype=float))
    if not len(series) and not info.get("dividendRate"):
        return None
    cutoff = pd.Timestamp.now(tz=series.index.tz if len(series) else None) - pd.DateOffset(years=DIVIDEND_YEARS)
    payments = [{"date": _day(ts), "amount": _num(v)} for ts, v in series.items() if ts >= cutoff]
    ex_date = cal.get("Ex-Dividend Date") or (pd.Timestamp(info["exDividendDate"], unit="s")
                                              if info.get("exDividendDate") else None)
    payout = _num(info.get("payoutRatio"))
    return {"rate": _num(info.get("dividendRate")),
            "yield_pct": _num(info.get("dividendYield")),  # yfinance 1.x already gives a percentage
            "ex_date": _day(ex_date) if ex_date is not None else None,
            "pay_date": _day(cal["Dividend Date"]) if cal.get("Dividend Date") else None,
            "payout_pct": None if payout is None else payout * 100,
            "payments": payments}


def get_earnings(symbol: str) -> dict:
    """Next earnings date and estimates, past EPS against estimates, and dividends."""
    symbol = symbol.strip().upper()

    def fetch():
        ticker = yf.Ticker(symbol)
        errors = []
        cal = _read(errors, lambda: ticker.calendar, {})
        info = _read(errors, ticker.get_info, {})
        result = {"symbol": symbol, "currency": info.get("currency"), "next": _next_earnings(cal),
                  "history": _earnings_history(ticker, errors), "dividends": _dividends(ticker, info, cal, errors)}
        found = result["next"] or result["history"] or result["dividends"]
        return _finish(symbol, result, bool(found), errors)

    return _remember(f"earnings:{symbol}", fetch, lambda r: r["next"] and r["history"])


def _counts(row) -> dict:
    keys = {"strong_buy": "strongBuy", "buy": "buy", "hold": "hold", "sell": "sell", "strong_sell": "strongSell"}
    return {k: int(_num(row.get(v)) or 0) for k, v in keys.items()}


def _rating_changes(ticker, errors: list) -> list[dict]:
    frame = _read(errors, lambda: ticker.upgrades_downgrades, pd.DataFrame())
    if not len(frame):
        return []
    frame = frame.sort_index(ascending=False).head(RATING_CHANGES)
    return [{"date": _day(ts), "firm": r.get("Firm"), "action": ACTIONS.get(r.get("Action"), r.get("Action")),
             "to_grade": r.get("ToGrade") or None, "from_grade": r.get("FromGrade") or None,
             "target": _num(r.get("currentPriceTarget")) or None,  # Yahoo uses 0 for "no target"
             "prior_target": _num(r.get("priorPriceTarget")) or None}
            for ts, r in frame.iterrows()]


def get_analysts(symbol: str) -> dict:
    """Buy/hold/sell counts (this month and last), price targets and recent rating changes."""
    symbol = symbol.strip().upper()

    def fetch():
        ticker = yf.Ticker(symbol)
        errors = []
        summary = _read(errors, lambda: ticker.recommendations_summary, pd.DataFrame())
        by_period = {r.get("period"): _counts(r) for _, r in summary.iterrows()}
        targets = _read(errors, lambda: ticker.analyst_price_targets, {})
        info = _read(errors, ticker.get_info, {})
        result = {"symbol": symbol, "currency": info.get("currency"),
                  "counts": by_period.get("0m"), "prior_counts": by_period.get("-1m"),
                  "consensus": info.get("recommendationKey") if info.get("recommendationKey") != "none" else None,
                  "analysts": int(n) if (n := _num(info.get("numberOfAnalystOpinions"))) else None,
                  "targets": {k: _num(targets.get(k)) for k in ("low", "mean", "median", "high", "current")}
                  if targets else None,
                  "changes": _rating_changes(ticker, errors)}
        found = result["counts"] or result["targets"] or result["changes"]
        return _finish(symbol, result, bool(found), errors)

    return _remember(f"analysts:{symbol}", fetch, lambda r: r["counts"] and r["targets"])


def _holder_list(frame) -> list[dict]:
    """Yahoo's top-10 holders, largest first (Yahoo doesn't always sort them)."""
    rows = [{"holder": r.get("Holder"), "reported": _day(r.get("Date Reported")), "shares": _num(r.get("Shares")),
             "pct_held": None if (p := _num(r.get("pctHeld"))) is None else p * 100, "value": _num(r.get("Value")),
             "change_pct": None if (c := _num(r.get("pctChange"))) is None else c * 100}
            for _, r in frame.iterrows() if r.get("Holder")]
    return sorted(rows, key=lambda r: r["shares"] or 0, reverse=True)


def get_holders(symbol: str) -> dict:
    """Ownership split (insiders vs institutions) and the largest institutional and fund holders."""
    symbol = symbol.strip().upper()

    def fetch():
        ticker = yf.Ticker(symbol)
        errors = []
        major = _read(errors, lambda: ticker.major_holders, pd.DataFrame())
        values = {k: _num(v) for k, v in major["Value"].items()} if "Value" in major else {}
        pct = lambda key: None if values.get(key) is None else values[key] * 100
        summary = {"insiders_pct": pct("insidersPercentHeld"), "institutions_pct": pct("institutionsPercentHeld"),
                   "institutions_float_pct": pct("institutionsFloatPercentHeld"),
                   "institutions_count": int(n) if (n := values.get("institutionsCount")) else None}
        info = _read(errors, ticker.get_info, {})
        result = {"symbol": symbol, "currency": info.get("currency"),
                  "summary": summary if any(v is not None for v in summary.values()) else None,
                  "institutions": _holder_list(_read(errors, lambda: ticker.institutional_holders, pd.DataFrame())),
                  "funds": _holder_list(_read(errors, lambda: ticker.mutualfund_holders, pd.DataFrame()))}
        found = result["summary"] or result["institutions"] or result["funds"]
        return _finish(symbol, result, bool(found), errors)

    return _remember(f"holders:{symbol}", fetch, lambda r: r["summary"] and r["institutions"])


# Company snapshot: Yahoo info key -> our name. Ratios Yahoo sends as fractions are turned into percent.
PROFILE_RATIOS = {"marketCap": "market_cap", "enterpriseValue": "enterprise_value", "trailingPE": "pe",
                  "forwardPE": "forward_pe", "trailingPegRatio": "peg", "priceToBook": "pb",
                  "priceToSalesTrailing12Months": "ps", "enterpriseToEbitda": "ev_ebitda", "beta": "beta",
                  "dividendYield": "div_yield", "fiftyTwoWeekLow": "low_52w", "fiftyTwoWeekHigh": "high_52w",
                  "sharesOutstanding": "shares", "totalCash": "cash", "totalDebt": "debt",
                  "freeCashflow": "free_cash_flow", "totalRevenue": "revenue", "debtToEquity": "debt_to_equity",
                  "currentPrice": "price"}
PROFILE_PERCENTS = {"profitMargins": "profit_margin", "operatingMargins": "operating_margin",
                    "grossMargins": "gross_margin", "returnOnEquity": "roe", "returnOnAssets": "roa",
                    "revenueGrowth": "revenue_growth", "earningsGrowth": "earnings_growth",
                    "payoutRatio": "payout_ratio", "heldPercentInsiders": "insiders_pct",
                    "heldPercentInstitutions": "institutions_pct"}


def get_profile(symbol: str) -> dict:
    """Who the company is and its key ratios, from Yahoo's info: {symbol, name, sector, ..., ratios: {...}}."""
    symbol = symbol.strip().upper()

    def fetch():
        errors = []
        info = _read(errors, yf.Ticker(symbol).get_info, {})
        ratios = {ours: _num(info.get(theirs)) for theirs, ours in PROFILE_RATIOS.items()}
        ratios.update({ours: v * 100 if (v := _num(info.get(theirs))) is not None else None
                       for theirs, ours in PROFILE_PERCENTS.items()})
        result = {"symbol": symbol, "name": info.get("longName") or info.get("shortName"),
                  "currency": info.get("currency"), "financial_currency": info.get("financialCurrency"),
                  "sector": info.get("sector"), "industry": info.get("industry"),
                  "country": info.get("country"), "city": info.get("city"),
                  "employees": int(n) if (n := _num(info.get("fullTimeEmployees"))) else None,
                  "website": info.get("website"), "summary": info.get("longBusinessSummary"),
                  "quote_type": info.get("quoteType"), "ratios": ratios}
        found = info.get("quoteType") == "EQUITY" and (result["sector"] or result["summary"])
        return _finish(symbol, result, bool(found), errors)

    return _remember(f"profile:{symbol}", fetch, lambda r: r["ratios"]["market_cap"] is not None)
