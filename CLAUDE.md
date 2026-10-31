# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

Bloomberg-style market terminal. The build plan is in `docs/PLAN.md`; Phases 1–3 are done. **Phase 4 (AI research
with Claude) is on hold: the user does not want to request an Anthropic API key.** Ask before starting it (`ai.py` and
`edgar.get_filing_text` are still stubs). Build phases in order and finish one before starting the next.

After Phase 3, features from `docs/IDEAS.md` are built one at a time in its order, one commit each; it marks what's
done. New views register their command codes in the `COMMANDS` table in `app.js`. Indicator line data in `chart.js` is
padded with whitespace points so the price and RSI charts stay synced by logical range. Compare mode hides the candles and MAs and draws % change lines; other
symbols are lined up on the main symbol's bar times (forward-filled), so the RSI index sync still holds. Compare
colors are `--series-1`/`--series-2` (blue/orange, checked with the dataviz palette validator), dashed for slots 3–4;
green, red and purple are off limits. Watchlists: `bba.watchlists` = {active, lists}; `state.watchlist` is the active list (save with
`saveWatchlists()`); the Columns picker shows `/api/metrics` figures (screener snapshot) under each row. Price alerts (`bba.alerts`) are checked in `checkAlerts()` after each
quote refresh; alert symbols join the batched quote request, and the refresh timer keeps running in a hidden tab
only while alerts are waiting. Notification permission is requested on the click that creates an alert. Portfolio values are converted into a base currency
(`bba.portfolio.base`) with `/api/portfolio/fx` rates; costs are assumed to be in each symbol's own currency. The Company tab opens on Overview (`renderOverview`, `/api/profile` from Yahoo info; `DES`). Ownership loads holders and insider trades separately, so non-SEC stocks (e.g. SAP.DE) still show
holders. `scrollToPending()` lets commands such as `DVD`, `ANR` and `HDS` jump to a section once it has rendered.
Full-screen pages replace the markets layout while open: `PAGES` + `setPage(name)` in `app.js` (commands with
`page: true` keep it; picking a ticker or another command goes back to markets). Pages: the live map (`map.js`,
`LiveMap` global), the screener (`screener.js`, `Screener`), the dashboard (`dashboard.js`, `Dashboard`) and
portfolio analytics (`analytics.js`, `Analytics`; maths in `sources/portfolio.py`, prices via `market.get_closes`). Each entry in its `LAYERS` table (flights, ships, trains) defines
fetch, marker, popup, status and an optional note line, and polls only while the map is open and the tab visible. Leaflet is loaded with
`L_DISABLE_3D` and tile `will-change` off, because per-tile GPU layers showed hairline seams at 135% display scaling.
The beginner guide is a `<dialog id="guide">` written in `index.html`; update its text whenever a feature, command,
data source or key changes. It opens from the Guide button or `GUIDE` (`overlay: true`, so it doesn't close the map),
and is offered once in a toast on the first visit (`bba.guideSeen`).

## Stack and commands

- Backend: Python 3.14, FastAPI (`backend/`). Frontend: plain HTML/CSS/JS with no build step (`frontend/`),
  served by the backend, using classic `<script>` tags and globals (`Api`, `PriceChart`).
- Run: `python -m uvicorn backend.main:app --reload`, then open http://localhost:8000.
- Tests: `python -m pytest` (`tests/`). Mock all HTTP; tests must not hit real APIs. `tests/conftest.py` gives
  each test its own temporary cache database.
- The venv lives in `.venv`; use `.venv/Scripts/python` from the Bash tool.

## Architecture

- `backend/main.py`: routes under `/api/*`; the frontend is mounted last at `/`.
- `backend/sources/*.py`: one module per data source; each external API is only called from its own module.
- `backend/cache.py`: SQLite TTL cache; every source call goes through it.
- Security: a middleware in `main.py` refuses Host names outside `config.ALLOWED_HOSTS` (DNS rebinding) and `/api/*`
  requests with `Sec-Fetch-Site: cross-site/same-site` (other web pages). `limit` params must be ≥ 1, and a cache
  key must include every parameter that changes the result. `cache.set` deletes expired rows at most hourly.
  The frontend's `link()` only sets `http(s)` hrefs. Tests add `testserver` to the allowed hosts in `conftest.py`.
- `frontend/js/api.js` (fetch wrappers), `chart.js` (Lightweight Charts), `app.js` (UI; localStorage `bba.*`).

## Data-source rules

- Use free, trustworthy sources only. Show the source name and link on every news item and AI note.
- Forex Factory: use the public JSON calendar feed only. Never scrape forexfactory.com.
- SEC EDGAR: always send `SEC_USER_AGENT`; stay under 10 requests/second (`edgar._get` spaces requests).
  companyfacts is several MB per company, so cache only the parsed figures. Revenue tags vary by company and
  year, so `edgar.TAGS` lists fallbacks merged per period (banks use `RevenuesNetOfInterestExpense`). Q4 is
  derived as full year minus Q1–Q3 when not reported (not for EPS). Only US-GAAP USD figures are covered;
  IFRS filers (e.g. TSM) get a profile and filings but no figures. Non-SEC symbols (FX, crypto) return 404.
  Form 4: the submissions feed lists up to 40 recent filings (`insider_filings`); its `primaryDocument` is the
  rendered page (`xslF345X06/form4.xml`), and the raw XML is the same name without that folder. Each parsed filing
  is cached forever, the trade list daily. Only the non-derivative table (common stock) is read.
- News: RSS from CNBC, MarketWatch, the Fed and the ECB (Reuters has no public RSS). A failed feed is skipped,
  not fatal. Ticker news uses `yf.Search(...).news` because `Ticker.news` is empty in yfinance 1.7.
- The Forex Factory feed has no `actual` values (forecast and previous only). `calendar.py` keeps the last good
  copy to fall back on when the rate-limited feed fails.
- FRED needs `FRED_API_KEY`; without it `/api/macro` reports `configured: false` and the tab shows setup steps.
  The keyless `fredgraph.csv` endpoint is blocked for non-browser clients, so don't use it as a fallback.
  Series use FRED `units` transforms (pc1/pca) so every default series is a percentage.
- yfinance is unofficial and delayed: cache it and handle failures gracefully. `market.py` raises
  `SymbolNotFound` (mapped to 404) and `MarketDataError` (502). Quotes come from one batched `yf.download` of
  5 daily bars; intraday chart times are shifted to the exchange's local clock. `company.py` reads each yfinance accessor
  separately, so one missing piece leaves only that section empty. yfinance often logs an error (e.g. "Invalid Crumb"
  when requests overlap) and returns empty data instead of raising, so results with a missing section are cached for
  10 minutes instead of a day. Yahoo's calendar can keep a past earnings date; the frontend hides it.
  Options (`options.py`) exist only for US stocks and ETFs (others 404); chains are cached 5 minutes per expiry,
  and the default expiry skips a same-day one because its straddle is near zero after it trades out. Yahoo can
  silently return an empty expiry list for a real stock, so an empty list is retried once and cached for 1 minute only.
- Treasury yield curve (`treasury.py`): the XML feed at `home.treasury.gov/.../pages/xml?data=daily_treasury_yield_curve`
  is fetched per month; past months are cached forever, the current one hourly. The CSV download timed out for scripts.
- OpenSky flights (`flights.py`): anonymous, about 400 credits a day; a request costs 1–4 credits by box area. The box
  is snapped outward to whole degrees and cached 60 s; a 429 (allowance used up) maps to 429 with `retry_after`, and
  the map pauses that layer until then. Aircraft on the ground are left out.
- Ships (`ships.py`): with `AISSTREAM_API_KEY`, aisstream.io's WebSocket (one connection per key) runs on a background
  thread subscribed to the last requested box (padded 1° and snapped, so small pans don't resubscribe), keeps the
  latest report per MMSI in memory (not the SQLite cache: it's a stream) and closes after 5 idle minutes. aisstream
  answers a bad key by closing the connection silently, so 3 drops in a row with no data mark the key rejected (502
  until restart). Without a key, Digitraffic's Baltic feed (send `Digitraffic-User`) is fetched whole, cached 60 s
  (vessel names hourly) and filtered by box. Reports older than an hour are dropped; at most 5,000 ships are returned.
- Trains (`trains.py`), no keys: Amtraker (unofficial; Amtrak, VIA, Brightline; only `Active` trains, delay = next
  `Enroute` stop's estimated minus scheduled arrival) and Digitraffic Finland (REST positions + one GraphQL query for
  type, route and delay, matched on number/departure date; details optional). Each feed is fetched whole, cached
  60 s (details 5 min) and filtered by box; one failing source is skipped and listed in `failed`. GB needs Network Rail.
- Screener (`screener.py`): `yf.screen` with an `EquityQuery` (US, NMS/NYQ, cap ≥ $2B), one sector per query
  because quotes carry no sector; pages of 250, run sequentially under a lock, cached 1 h (10 min if a sector
  failed). Preferred shares (`-P` symbols, no own market cap) are dropped. Yahoo sends `fiftyTwoWeekHighChangePercent`
  and `twoHundredDayAverageChangePercent` as fractions but other percentages in percent; rows store percent.
- Trails (`trails.py`): flights, ships and trains record every fetched position in memory (6 h, 500 points, 200 m
  minimum step; cleared on restart), so a path starts when the server first sees an object. `/api/trail` for a plane
  first tries OpenSky's experimental `/tracks/all?time=0` (cached 5 min; any failure falls back to the recording).
  Map types/overlays are Leaflet's layers control; only `.tiles-invert` base maps are inverted in dark mode.
- Claude API (paid): run AI only on an explicit user click, cache results forever, and label them
  "AI-generated, check sources". Check the `claude-api` skill for the current model id and SDK usage.

## Design

The user wants it modern but simple: neutral greyscale tokens on `:root`, dark mode via `prefers-color-scheme` or
`data-theme`, flat panels, one restrained accent, green/red only for price direction, monospace tabular
numbers. No gradients, glow, purple, or decorative animation, and no dated 2000s terminal look. Fonts are fixed
(the user chose this on 2026-10-23, no font picker): IBM Plex Sans for text, IBM Plex Mono for numbers.

## Environment quirks (Windows)

- `git`/`gh` are not on the PowerShell PATH; use the Bash tool. `gh` is at `"/c/Program Files/GitHub CLI/gh.exe"`
  (authenticated as `and43g8l`).
- The folder is OneDrive-synced, so lock/file-in-use errors are likely sync-related.
- `--reload` may miss edits here, and killing the uvicorn processes can leave its `multiprocessing` worker alive,
  still answering on port 8000 next to a new server. To restart, stop every `python.exe` running uvicorn or
  `spawn_main` for this project.
- Remote: private GitHub repo https://github.com/and43g8l/bloomberg-alike (`origin`), branch `main`. The user wants every change versioned: after completing a change, offer to commit and push.
