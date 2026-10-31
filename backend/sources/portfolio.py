"""Portfolio analytics: a year of the current holdings "as if held", in one base currency (no external API here).

Prices come from market.get_closes, each converted into the base currency with Yahoo's daily FX rates (pence-quoted
London stocks are divided by 100). The current share counts are applied to the whole year, so this shows how today's
portfolio would have behaved, not the real history of trades. Only weekdays are used, so crypto's weekend prices
don't add zero-return days to the stocks.
"""

import math

import pandas as pd

from backend.sources import company, market

BENCHMARK = "SPY"
RISK_FREE = "^IRX"  # 13-week US Treasury bill yield, in percent
TRADING_DAYS = 252
# Yahoo quotes some markets in minor units: the currency to convert from and the divisor.
MINOR_UNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ILA": ("ILS", 100), "ZAc": ("ZAR", 100)}
MAX_HOLDINGS = 50


class PortfolioError(Exception):
    """Not enough price history to analyse."""


def fx_symbol(currency: str, base: str) -> str:
    return f"{currency}{base}=X"


def _unit(symbol: str) -> tuple[str, float]:
    raw = market.currency_of(symbol) or "USD"
    currency, divisor = MINOR_UNITS.get(raw, (raw.upper(), 1))
    return currency, divisor


def _sector(symbol: str) -> str:
    if symbol.endswith("-USD"):
        return "Crypto"
    if symbol.endswith("=X"):
        return "Currencies"
    if symbol.endswith("=F"):
        return "Commodities"
    if symbol.startswith("^"):
        return "Indices"
    try:
        return company.get_profile(symbol).get("sector") or "Funds & other"
    except market.MarketDataError:
        return "Funds & other"


def _series(closes: dict, symbol: str) -> pd.Series:
    rows = closes.get(symbol) or []
    return pd.Series([v for _, v in rows], index=pd.DatetimeIndex([d for d, _ in rows]), dtype=float)


def analyze(holdings: list[tuple[str, float]], base: str = "USD") -> dict:
    """holdings: [(symbol, shares)]. Returns metrics, per-holding figures, sector weights and the value series."""
    base = base.upper()
    units = {s: _unit(s) for s, _ in holdings}
    fx_needed = sorted({c for c, _ in units.values() if c != base})
    closes = market.get_closes([s for s, _ in holdings] + [fx_symbol(c, base) for c in fx_needed]
                               + [BENCHMARK, RISK_FREE])

    frame = pd.DataFrame({s: _series(closes, s) for s in closes}).sort_index()
    frame = frame[frame.index.dayofweek < 5].ffill()
    missing = [s for s, _ in holdings if frame.get(s) is None or frame[s].isna().all()]
    held = [(s, n) for s, n in holdings if s not in missing]
    if not held:
        raise PortfolioError("No price history for any holding")

    values = pd.DataFrame(index=frame.index)
    for symbol, shares in held:
        currency, divisor = units[symbol]
        price = frame[symbol] / divisor
        if currency != base:
            fx = frame.get(fx_symbol(currency, base))
            if fx is None or fx.isna().all():
                missing.append(symbol)
                continue
            price = price * fx
        values[symbol] = price * shares
    values = values.dropna()  # start once every holding has a price
    if len(values) < 20:
        raise PortfolioError("Less than a month of shared price history")

    total = values.sum(axis=1)
    returns = total.pct_change().dropna()
    days = len(returns)
    period_return = total.iloc[-1] / total.iloc[0] - 1
    annual_return = (1 + period_return) ** (TRADING_DAYS / days) - 1
    volatility = float(returns.std() * math.sqrt(TRADING_DAYS))
    rf_series = frame[RISK_FREE].dropna() if RISK_FREE in frame else pd.Series(dtype=float)
    risk_free = float(rf_series.iloc[-1]) / 100 if len(rf_series) else 0.0
    drawdown = total / total.cummax() - 1

    beta = correlation = None
    if BENCHMARK in frame:
        bench = frame[BENCHMARK].reindex(total.index).pct_change()
        both = pd.concat([returns, bench], axis=1, keys=["p", "b"]).dropna()
        if len(both) > 20 and both["b"].var() > 0:
            beta = float(both["p"].cov(both["b"]) / both["b"].var())
            correlation = float(both["p"].corr(both["b"]))

    now = values.iloc[-1]
    start_total = total.iloc[0]
    rows = []
    for symbol in values.columns:
        currency, _ = units[symbol]
        rows.append({"symbol": symbol, "currency": currency, "sector": _sector(symbol),
                     "value": float(now[symbol]), "weight_pct": float(now[symbol] / total.iloc[-1] * 100),
                     "return_pct": float((values[symbol].iloc[-1] / values[symbol].iloc[0] - 1) * 100),
                     "contribution_pct": float((values[symbol].iloc[-1] - values[symbol].iloc[0]) / start_total * 100)})
    rows.sort(key=lambda r: r["value"], reverse=True)
    sectors: dict[str, float] = {}
    for r in rows:
        sectors[r["sector"]] = sectors.get(r["sector"], 0) + r["weight_pct"]

    return {
        "base": base, "start": total.index[0].strftime("%Y-%m-%d"), "end": total.index[-1].strftime("%Y-%m-%d"),
        "value": float(total.iloc[-1]),
        "metrics": {"period_return_pct": float(period_return * 100), "annual_return_pct": float(annual_return * 100),
                    "volatility_pct": volatility * 100, "risk_free_pct": risk_free * 100,
                    "sharpe": (annual_return - risk_free) / volatility if volatility else None,
                    "max_drawdown_pct": float(drawdown.min() * 100),
                    "var95_pct": float(-returns.quantile(0.05) * 100),
                    "var95_value": float(-returns.quantile(0.05) * total.iloc[-1]),
                    "beta": beta, "correlation": correlation, "days": days},
        "holdings": rows,
        "sectors": sorted(({"name": k, "weight_pct": v} for k, v in sectors.items()),
                          key=lambda s: s["weight_pct"], reverse=True),
        "series": [{"date": d.strftime("%Y-%m-%d"), "value": float(v)} for d, v in total.items()],
        "missing": missing, "benchmark": BENCHMARK,
    }


def fx_rates(currencies: list[str], base: str) -> dict[str, float | None]:
    """Latest rate to convert one unit of each currency (Yahoo's raw code, e.g. "GBp") into base."""
    base = base.upper()
    units = {c: MINOR_UNITS.get(c, (c.upper(), 1)) for c in currencies}
    pairs = sorted({fx_symbol(cur, base) for cur, _ in units.values() if cur != base})
    quotes = {q["symbol"]: q["price"] for q in market.get_quotes(pairs)} if pairs else {}
    rates = {}
    for raw, (cur, divisor) in units.items():
        rate = 1.0 if cur == base else quotes.get(fx_symbol(cur, base))
        rates[raw] = rate / divisor if rate else None
    return rates
