# Plan: Bloomberg-like market terminal ("Bloomberg Alike")

## Context
The user wants a personal Bloomberg-style market app in the existing, empty folder
`C:\Users\gilpi\OneDrive\ClaudeCode\Bloomberg Alike` (do NOT create a new folder).
Requirements: open-source tools and free, trustworthy data; TradingView-style charts; the Forex
Factory economic calendar; news turned into research notes (what happened / why / what to watch);
filing summaries (revenue, risks, guidance, sentiment). Look: modern and simple, with no gradients
or glow and no dated 2000s terminal look (see the design-preferences memory).

Decisions made: Claude API for the AI features; Forex Factory **calendar feed only** (no scraping);
**phased** build.

## This session: skeleton only (no features yet)
The user wants the foundation in place now and the real build later. Create inside `Bloomberg Alike/`:
- Every file in the tree below as a **stub**: a module docstring saying what it will do, plus function
  signatures that `raise NotImplementedError` (backend) or empty sections and TODOs (frontend).
- `backend/main.py`: a minimal FastAPI app with a working `/api/health` route that serves `frontend/`, so the
  skeleton can actually start.
- `requirements.txt`, `.env.example` (FRED_API_KEY, ANTHROPIC_API_KEY, ANTHROPIC_MODEL, SEC_USER_AGENT),
  `.gitignore` (.env, venv, __pycache__, cache db).
- `frontend/css/style.css` with the color/font tokens and light/dark setup only; `index.html` with the empty
  panel layout.
- `tests/test_health.py` (a single passing test).
- `docs/PLAN.md`: this full plan (phases, sources, UI, risks) so a future session can execute it.
- `CLAUDE.md`: stack, run/test commands, architecture, data-source rules (EDGAR User-Agent, FF feed only,
  AI on click and cached), design rules, and "next step = Phase 1 per docs/PLAN.md".
- `README.md`: setup (venv, `pip install -r requirements.txt`, copy `.env.example`).
- Do not install packages, create a venv, or run `git init` unless the user asks.
- Also update the projects-overview memory (folder name and plan location; calculator is now `Math Calc/`).

## Architecture
Python backend (needed because yfinance is a Python library) + plain HTML/CSS/JS frontend with no build step,
served by the backend. This matches the Math Calc conventions (classic scripts, CSS tokens, light/dark).

```
Bloomberg Alike/
  backend/
    main.py            FastAPI app; serves /api/* and the frontend static files
    config.py          loads .env (FRED_API_KEY, ANTHROPIC_API_KEY, SEC_USER_AGENT)
    cache.py           small SQLite TTL cache (quotes ~60s, news 10m, macro/filings 24h)
    sources/
      market.py        yfinance: quote, history (OHLCV), search, indices/FX/crypto snapshot
      news.py          yfinance Ticker.news + RSS (feedparser): Reuters, CNBC, MarketWatch, Fed/ECB press
      calendar.py      Forex Factory JSON feed (nfs.faireconomy.media/ff_calendar_thisweek.json)
      macro.py         FRED API (CPI, unemployment, Fed funds, 10Y, GDP…)
      edgar.py         SEC EDGAR: ticker->CIK map, companyfacts XBRL (revenue, EPS…), filings list, 10-K/10-Q text
      ai.py            Claude API: news->research note, filing->summary (structured JSON output)
  frontend/
    index.html
    css/style.css      neutral tokens, light/dark, monospace numbers
    js/api.js          fetch wrappers
    js/chart.js        TradingView Lightweight Charts (Apache-2.0, pinned CDN version)
    js/app.js          layout, panels, watchlist (localStorage `bba.*`)
  tests/               pytest, with mocked HTTP for every source
  requirements.txt     fastapi, uvicorn, yfinance, feedparser, httpx, anthropic, python-dotenv, pytest
  .env.example  .gitignore  README.md  CLAUDE.md
```

Run with `python -m uvicorn backend.main:app --reload`, then open http://localhost:8000.
Environment: Python 3.14.7 and Node 24 are installed.

## Phases
1. **Markets core**: ticker search, quote header (price, change, volume, market cap), candlestick +
   volume chart (Lightweight Charts) with 1D/5D/1M/6M/1Y/5Y ranges, and a watchlist with periodic refresh.
2. **News, calendar, macro**: news feed (general + per ticker, with source shown on each item); FF calendar
   with impact colours and forecast/actual/previous plus a filter by currency/impact; FRED macro panel with small charts.
3. **Fundamentals (EDGAR)**: company profile; revenue, net income, EPS, and margins over time from
   companyfacts; recent filings list with links to sec.gov. EDGAR requires a `User-Agent` with a contact
   email and allows at most 10 requests/second.
4. **AI research (Claude)**:
   - News -> research note: *What happened / Why it matters / What to watch*, citing source links.
   - Filing/earnings -> summary: *Revenue, Guidance, Risks, Sentiment (positive/neutral/negative + reason), What happened*.
   - Model `claude-opus-5-5` (configurable in `.env`); consult the `claude-api` skill when implementing.
     Results are cached in SQLite so the same item is never paid for twice; generated only on a button
     click, never automatically.

## UI
A dense but clean grid: top bar (search, theme, font picker); left watchlist; center chart; right tabs
(News / Calendar / Macro / Fundamentals / Research). Flat panels with thin borders, greyscale tokens,
one restrained accent, and green/red only for price direction. No gradients, glow, or animation.

## Notes / risks
- yfinance is unofficial (scrapes Yahoo): data is delayed and can break. Isolate it in `market.py` and cache it.
- Keys: FRED (free sign-up), Anthropic (paid). Both go in `.env`, which is git-ignored.
- AI summaries can be wrong; show a "generated by AI, check sources" note and the source links.

## Verification
- `pytest` for every source module (mocked responses) and the API routes.
- Run the server and check each phase in a browser: chart loads for AAPL/EURUSD=X/BTC-USD, watchlist
  persists after reload, calendar shows this week, FRED series render, EDGAR revenue matches the 10-K,
  and AI note/summary output has all required sections.
- Offer to `git init` and create a GitHub repo at the end of phase 1, then commit after each phase
  (the user wants changes versioned on GitHub).
