"""FastAPI entry point: JSON API under /api/* and the static frontend at /.

Run from the project root:  python -m uvicorn backend.main:app --reload
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Bloomberg Alike")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


# TODO Phase 1: /api/quote/{symbol}, /api/history/{symbol}?range=, /api/search?q=, /api/snapshot
# TODO Phase 2: /api/news, /api/news/{symbol}, /api/calendar, /api/macro/{series_id}
# TODO Phase 3: /api/fundamentals/{symbol}, /api/filings/{symbol}
# TODO Phase 4: POST /api/research/news, POST /api/research/filing

# Mounted last so /api/* routes take priority.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
