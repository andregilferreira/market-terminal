"""Option chains via yfinance, with the move the market expects from the at-the-money straddle.

Yahoo lists options for US stocks and ETFs only; anything else (FX, crypto, most non-US listings) has no
expiries and raises SymbolNotFound (404). Prices are delayed about 15 minutes.
"""

import time

import pandas as pd
import yfinance as yf

from backend import cache
from backend.sources.market import MarketDataError, SymbolNotFound, _num

TTL_CHAIN = cache.TTL_HISTORY  # option prices move with the stock, so keep them fresher than company data
# Yahoo sometimes answers an empty expiry list when requests overlap (no error raised), so an empty answer is
# retried once and then only remembered briefly: a real stock must not stay "without options" for long.
TTL_NO_OPTIONS = cache.TTL_QUOTE
RETRY_DELAY = 0.5
FIELDS = {"last": "lastPrice", "bid": "bid", "ask": "ask", "volume": "volume", "open_interest": "openInterest",
          "iv": "impliedVolatility"}


class InvalidExpiry(ValueError):
    """The requested expiry isn't one Yahoo lists for this symbol."""


def _mid(side: dict | None) -> float | None:
    """Bid/ask midpoint, or the last trade when there's no two-sided quote."""
    if not side:
        return None
    if side["bid"] and side["ask"]:
        return (side["bid"] + side["ask"]) / 2
    return side["last"] or None


def _sides(frame: pd.DataFrame) -> dict[float, dict]:
    sides = {}
    for _, r in frame.iterrows():
        strike = _num(r.get("strike"))
        if strike is None:
            continue
        side = {key: _num(r.get(col)) for key, col in FIELDS.items()}
        side["iv"] = None if side["iv"] is None else side["iv"] * 100
        side["itm"] = bool(r.get("inTheMoney"))
        sides[strike] = side
    return sides


def _expected_move(rows: list[dict], price: float | None, days: int) -> dict | None:
    """Price of the straddle at the strike nearest the stock price: roughly the move priced in by expiry."""
    if price is None:
        return None
    priced = [r for r in rows if _mid(r["call"]) and _mid(r["put"])]
    if not priced:
        return None
    atm = min(priced, key=lambda r: abs(r["strike"] - price))
    move = _mid(atm["call"]) + _mid(atm["put"])
    ivs = [s["iv"] for s in (atm["call"], atm["put"]) if s["iv"]]
    return {"strike": atm["strike"], "move": move, "move_pct": move / price * 100,
            "low": price - move, "high": price + move, "days": days,
            "iv": sum(ivs) / len(ivs) if ivs else None}


def _put_call(rows: list[dict], key: str) -> float | None:
    calls = sum((r["call"] or {}).get(key) or 0 for r in rows)
    puts = sum((r["put"] or {}).get(key) or 0 for r in rows)
    return puts / calls if calls else None


def _expiries(symbol: str) -> list[str]:
    key = f"expiries:{symbol}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    try:
        expiries = list(yf.Ticker(symbol).options)
        if not expiries:
            time.sleep(RETRY_DELAY)
            expiries = list(yf.Ticker(symbol).options)
    except Exception as exc:
        raise MarketDataError(f"Yahoo request failed: {exc}") from exc
    cache.set(key, expiries, TTL_CHAIN if expiries else TTL_NO_OPTIONS)
    return expiries


def get_options(symbol: str, expiry: str | None = None) -> dict:
    """Calls and puts side by side per strike for one expiry (the next one after today by default), plus a summary."""
    symbol = symbol.strip().upper()
    expiries = _expiries(symbol)
    if not expiries:
        raise SymbolNotFound(symbol)
    if not expiry:
        # Skip a same-day expiry: once it trades out, its straddle says little about the coming move.
        today = pd.Timestamp.now().strftime("%Y-%m-%d")
        expiry = next((e for e in expiries if e > today), expiries[-1])
    if expiry not in expiries:
        raise InvalidExpiry(f"{symbol} has no options expiring {expiry}")

    def fetch():
        try:
            chain = yf.Ticker(symbol).option_chain(expiry)
        except Exception as exc:
            raise MarketDataError(f"Yahoo request failed: {exc}") from exc
        calls, puts = _sides(chain.calls), _sides(chain.puts)
        rows = [{"strike": k, "call": calls.get(k), "put": puts.get(k)} for k in sorted(calls.keys() | puts.keys())]
        underlying = chain.underlying or {}
        price = _num(underlying.get("regularMarketPrice"))
        days = max((pd.Timestamp(expiry) - pd.Timestamp.now().normalize()).days, 0)
        return {"symbol": symbol, "currency": underlying.get("currency"), "price": price,
                "expiry": expiry, "expiries": expiries, "rows": rows,
                "expected_move": _expected_move(rows, price, days),
                "put_call_volume": _put_call(rows, "volume"), "put_call_oi": _put_call(rows, "open_interest")}

    return cache.remember(f"options:{symbol}:{expiry}", TTL_CHAIN, fetch)
