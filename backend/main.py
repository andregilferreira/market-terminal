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
    ships,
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


# TODO Phase 4: POST /api/research/news, POST /api/research/filing

# Mounted last so /api/* routes take priority.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
