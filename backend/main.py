"""FastAPI entry point: JSON API under /api/* and the static frontend at /.

Run from the project root:  python -m uvicorn backend.main:app --reload
"""

import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from backend import config
from backend.sources import (
    calendar,
    company,
    edgar,
    flights,
    macro,
    market,
    news,
    options,
    portfolio,
    screener,
    ships,
    trails,
    trains,
    treasury,
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Bloomberg Alike")
Limit = lambda default: Query(default, ge=1)


@app.middleware("http")
async def local_only(request: Request, call_next):
    # Other web pages open in the browser must not drive the API: an unknown Host means DNS rebinding, and
    # Sec-Fetch-Site says when a request comes from another site (e.g. an <img> pointing at localhost).
    host = re.sub(r":\d+$", "", request.headers.get("host", "").lower())
    if host not in config.ALLOWED_HOSTS:
        return JSONResponse(status_code=400, content={"detail": "Unknown host"})
    if request.url.path.startswith("/api/") and request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return JSONResponse(status_code=403, content={"detail": "Cross-site requests are not allowed"})
    return await call_next(request)


@app.middleware("http")
async def revalidate_frontend(request: Request, call_next):
    # Without this, browsers may keep using stale JS/CSS after the files change.
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(market.SymbolNotFound)
def symbol_not_found(request: Request, exc: market.SymbolNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": f"No data for {exc}"})


@app.exception_handler(market.MarketDataError)
def market_data_error(request: Request, exc: market.MarketDataError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(options.InvalidExpiry)
def invalid_expiry(request: Request, exc: options.InvalidExpiry) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(news.NewsError)
@app.exception_handler(calendar.CalendarError)
@app.exception_handler(macro.MacroError)
@app.exception_handler(edgar.EdgarError)
@app.exception_handler(treasury.TreasuryError)
@app.exception_handler(flights.FlightsError)
@app.exception_handler(ships.ShipsError)
@app.exception_handler(trains.TrainsError)
def upstream_error(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(macro.MacroUnavailable)
@app.exception_handler(edgar.EdgarUnavailable)
def not_configured(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(flights.FlightsRateLimited)
def flights_rate_limited(request: Request, exc: flights.FlightsRateLimited) -> JSONResponse:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else {}
    return JSONResponse(status_code=429, headers=headers,
                        content={"detail": str(exc), "retry_after": exc.retry_after})


@app.exception_handler(portfolio.PortfolioError)
def portfolio_error(request: Request, exc: portfolio.PortfolioError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(screener.ScreenerError)
def screener_failed(request: Request, exc: screener.ScreenerError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(edgar.NotInEdgar)
def not_in_edgar(request: Request, exc: edgar.NotInEdgar) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/quote/{symbol}")
def quote(symbol: str) -> dict:
    return market.get_quote(symbol)


@app.get("/api/quotes")
def quotes(symbols: str) -> list[dict]:
    """Comma-separated symbols, e.g. /api/quotes?symbols=AAPL,MSFT. Unknown symbols are left out."""
    return market.get_quotes(symbols.split(",")[:50])


@app.get("/api/history/{symbol}")
def history(symbol: str, range: str = "6M") -> list[dict]:
    if range not in market.RANGES:
        raise HTTPException(400, f"range must be one of {', '.join(market.RANGES)}")
    return market.get_history(symbol, range)


@app.get("/api/search")
def search(q: str) -> list[dict]:
    return market.search(q)


@app.get("/api/snapshot")
def snapshot() -> list[dict]:
    return market.get_snapshot()


@app.get("/api/dashboard")
def dashboard(board: str = "dash") -> dict:
    """Tiles for the DASH (world markets), FX (currencies and a cross-rate table) and CRYPTO pages."""
    if board not in market.BOARDS:
        raise HTTPException(400, "board must be dash, fx or crypto")
    return market.get_dashboard(board)


@app.get("/api/news")
def market_news(limit: int = Limit(50)) -> list[dict]:
    return news.get_market_news(min(limit, 100))


@app.get("/api/news/{symbol}")
def ticker_news(symbol: str, limit: int = Limit(20)) -> list[dict]:
    return news.get_ticker_news(symbol, min(limit, 50))


@app.get("/api/calendar")
def economic_calendar(currencies: str = "", impacts: str = "") -> list[dict]:
    """Comma-separated filters, e.g. /api/calendar?currencies=USD,EUR&impacts=High,Medium."""
    split = lambda s: [x for x in s.split(",") if x.strip()]
    return calendar.get_calendar(split(currencies), split(impacts))


@app.get("/api/macro")
def macro_series_list() -> dict:
    """The default series and whether a FRED key is configured."""
    return {"configured": macro.is_configured(),
            "series": [{"id": k, "title": t} for k, (t, _) in macro.DEFAULT_SERIES.items()]}


@app.get("/api/yieldcurve")
def yield_curve() -> dict:
    return treasury.get_yield_curve()


@app.get("/api/macro/{series_id}")
def macro_series(series_id: str, start: str | None = None) -> dict:
    return macro.get_series(series_id, start)


@app.get("/api/fundamentals/{symbol}")
def fundamentals(symbol: str) -> dict:
    return edgar.get_fundamentals(symbol)


@app.get("/api/filings/{symbol}")
def filings(symbol: str, limit: int = Limit(20)) -> list[dict]:
    return edgar.get_filings(symbol, limit=min(limit, 100))


@app.get("/api/insiders/{symbol}")
def insiders(symbol: str, limit: int = Limit(20)) -> list[dict]:
    return edgar.get_insider_trades(symbol, limit=min(limit, edgar.INSIDER_FILINGS))


@app.get("/api/earnings/{symbol}")
def earnings(symbol: str) -> dict:
    return company.get_earnings(symbol)


@app.get("/api/profile/{symbol}")
def profile(symbol: str) -> dict:
    """Company snapshot: sector, industry, description and key ratios. Stocks only (others 404)."""
    return company.get_profile(symbol)


@app.get("/api/analysts/{symbol}")
def analysts(symbol: str) -> dict:
    return company.get_analysts(symbol)


@app.get("/api/holders/{symbol}")
def holders(symbol: str) -> dict:
    return company.get_holders(symbol)


@app.get("/api/options/{symbol}")
def option_chain(symbol: str, expiry: str | None = None) -> dict:
    return options.get_options(symbol, expiry)


def _parse_bbox(bbox: str) -> tuple[float, float, float, float]:
    try:
        lamin, lomin, lamax, lomax = (float(x) for x in bbox.split(","))
    except ValueError:
        raise HTTPException(400, "bbox must be south,west,north,east in degrees")
    if not (-90 <= lamin < lamax <= 90 and -180 <= lomin < lomax <= 180):
        raise HTTPException(400, "bbox is out of range or empty")
    return lamin, lomin, lamax, lomax


@app.get("/api/flights")
def live_flights(bbox: str) -> dict:
    """Airborne aircraft in a box given as south,west,north,east degrees, e.g. /api/flights?bbox=45,5,50,10."""
    return flights.get_flights(*_parse_bbox(bbox))


@app.get("/api/ships")
def live_ships(bbox: str) -> dict:
    """Ships in a box (south,west,north,east): worldwide with AISSTREAM_API_KEY, else the Baltic from Digitraffic."""
    return ships.get_ships(*_parse_bbox(bbox))


@app.get("/api/trains")
def live_trains(bbox: str) -> dict:
    """Trains in a box (south,west,north,east): US/Canada from Amtraker and Finland from Digitraffic."""
    return trains.get_trains(*_parse_bbox(bbox))


@app.get("/api/screener")
def run_screen(filters: str = Query("", max_length=400), sector: str = "", sort: str = "market_cap",
               desc: bool = True, limit: int = Query(200, ge=1, le=1000)) -> dict:
    """US stocks over $2B matching every filter, e.g. /api/screener?filters=pe:lt:20;div_yield:gt:3&sort=div_yield."""
    try:
        parsed = screener.parse_filters(filters)
    except ValueError as exc:
        raise HTTPException(400, f"bad filters: {exc}")
    if sector and sector not in screener.SECTORS:
        raise HTTPException(400, "unknown sector")
    if sort not in (*screener.FIELDS, "symbol", "name", "sector"):
        raise HTTPException(400, "unknown sort field")
    return screener.screen(parsed, sector or None, sort, desc, limit)


CURRENCY = re.compile(r"^[A-Z]{3}$")


def _parse_holdings(text: str) -> list[tuple[str, float]]:
    holdings: dict[str, float] = {}
    try:
        for part in filter(None, text.split(",")):
            symbol, shares = part.rsplit(":", 1)
            symbol = symbol.strip().upper()
            if not symbol or len(symbol) > 20 or not float(shares) > 0:
                raise ValueError
            holdings[symbol] = holdings.get(symbol, 0) + float(shares)
    except ValueError:
        raise HTTPException(400, "holdings must look like AAPL:10,MSFT:2.5")
    if not 1 <= len(holdings) <= portfolio.MAX_HOLDINGS:
        raise HTTPException(400, f"give 1 to {portfolio.MAX_HOLDINGS} holdings")
    return list(holdings.items())


@app.get("/api/portfolio/fx")
def portfolio_fx(symbols: str = Query(..., max_length=2000), base: str = "USD") -> dict:
    """Each symbol's quote currency and the rate that turns one unit of it into `base` (pence included)."""
    base = base.upper()
    if not CURRENCY.match(base):
        raise HTTPException(400, "base must be a 3-letter currency code")
    wanted = list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))[:portfolio.MAX_HOLDINGS]
    currencies = {s: market.currency_of(s) or "USD" for s in wanted}
    rates = portfolio.fx_rates(sorted(set(currencies.values())), base)
    return {"base": base, "symbols": {s: {"currency": c, "rate": rates.get(c)} for s, c in currencies.items()}}


@app.get("/api/portfolio/analytics")
def portfolio_analytics(holdings: str = Query(..., max_length=2000), base: str = "USD") -> dict:
    """A year of the current holdings as if held, in `base`: return, volatility, Sharpe, drawdown, VaR, beta..."""
    if not CURRENCY.match(base.upper()):
        raise HTTPException(400, "base must be a 3-letter currency code")
    return portfolio.analyze(_parse_holdings(holdings), base)


@app.get("/api/metrics")
def stock_metrics(symbols: str = Query(..., max_length=2000)) -> dict:
    """Valuation figures for up to 100 symbols from the screener's snapshot: {symbol: row}. US stocks over $2B only."""
    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()][:100]
    return screener.metrics(wanted)


TRAIL_ID = re.compile(r"^[A-Za-z0-9:/._-]{1,64}$")


@app.get("/api/trail")
def trail(kind: str, id: str) -> dict:
    """One object's path: {kind, id, source, points: [[time, lat, lon, altitude], ...]}.

    Planes first try OpenSky's track of the current flight ("opensky"), adding positions recorded since its last
    waypoint; otherwise, and for ships and trains, the path is what this server has recorded ("recorded").
    """
    if kind not in trails.KINDS:
        raise HTTPException(400, "kind must be flights, ships or trains")
    if not TRAIL_ID.match(id):
        raise HTTPException(400, "invalid id")
    recorded = trails.get(kind, id)
    if kind == "flights" and re.fullmatch(r"[0-9a-f]{6}", id):
        try:
            track = flights.get_track(id)
        except (flights.FlightsError, flights.FlightsRateLimited):
            track = None
        if track:
            last = track["path"][-1][0]
            return {"kind": kind, "id": id, "source": "opensky", "start": track["start"],
                    "points": track["path"] + [p for p in recorded if p[0] > last]}
    return {"kind": kind, "id": id, "source": "recorded", "points": recorded}


@app.get("/api/trails")
def recent_trails(kind: str, bbox: str, minutes: int = Query(30, ge=1, le=360),
                  limit: int = Query(2000, ge=1, le=5000)) -> dict:
    """Recent recorded paths of objects last seen in the box: {kind, minutes, trails: {id: points}}."""
    if kind not in trails.KINDS:
        raise HTTPException(400, "kind must be flights, ships or trains")
    return {"kind": kind, "minutes": minutes, "trails": trails.tails(kind, _parse_bbox(bbox), minutes, limit)}


# TODO Phase 4: POST /api/research/news, POST /api/research/filing

# Mounted last so /api/* routes take priority.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
