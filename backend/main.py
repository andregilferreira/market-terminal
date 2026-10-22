"""FastAPI entry point: JSON API under /api/* and the static frontend at /.

Run from the project root:  python -m uvicorn backend.main:app --reload
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.sources import market

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Bloomberg Alike")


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


# TODO Phase 2: /api/news, /api/news/{symbol}, /api/calendar, /api/macro/{series_id}
# TODO Phase 3: /api/fundamentals/{symbol}, /api/filings/{symbol}
# TODO Phase 4: POST /api/research/news, POST /api/research/filing

# Mounted last so /api/* routes take priority.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
