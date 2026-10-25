# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

Bloomberg-style market terminal. The full build plan is in `docs/PLAN.md`; future feature ideas are in `docs/IDEAS.md`. **Phase 1 (markets core) is done**:
`cache.py`, `sources/market.py`, the `/api/quote|quotes|history|search|snapshot` routes, and the search, watchlist,
quote header, chart and market strip in the frontend. **Phase 2 (news, calendar, macro) is done**: `news.py`,
`calendar.py`, `macro.py`, the `/api/news[/{symbol}]`, `/api/calendar` and `/api/macro[/{id}]` routes, and the
News, Calendar and Macro side tabs (`js/sparkline.js` draws the macro charts). **Phase 3 (fundamentals) is done**:
`edgar.py`, the `/api/fundamentals/{symbol}` and `/api/filings/{symbol}` routes, and what is now the Company tab's
Financials view.
`ai.py` and `edgar.get_filing_text` are still stubs. **Phase 4 (AI research with Claude) is on hold: the user does not want to request an Anthropic API key.** Ask before starting it.
Build phases in order and finish one before starting the next.

**IDEAS.md features** are being built one at a time, in the order given in `docs/IDEAS.md`. Done so far: the **command
bar** (the `COMMANDS` table in `app.js`; the search box also accepts `AAPL FA`, `NVDA GP 1Y`, `CAL`, `?`). New views
register their command codes in `COMMANDS`. **Technical indicators** (`js/indicators.js`: SMA and Wilder RSI; `chart.js`
draws MA20/50/200 on the main chart and RSI in a second chart below it, synced by logical range; that's why line data is
padded with whitespace points). Toggles are saved in `bba.indicators`. **Insider trading**: the Fundamentals tab is now
**Company** with sub-views `Financials · Earnings · Ownership · Options` (`COMPANY_VIEWS`/`COMPANY_RENDER` in `app.js`,
`bba.company.view`; Options says "Coming soon" until its step). Ownership shows Form 4 trades from
`edgar.get_insider_trades` via `/api/insiders/{symbol}` (command `INS`). **Portfolio tracker**: the left panel switches
between `Watchlist · Portfolio · Heatmap` (`bba.leftView`, command `PORT`; Heatmap is a placeholder until its step).
Holdings live in `bba.portfolio` as `{symbol, shares, cost}`; `refreshQuotes` fetches every left-panel symbol in one
`/api/quotes` call. No FX conversion: values stay in each symbol's own currency. **Earnings & analyst ratings**: `sources/company.py`
(yfinance) behind `/api/earnings/{symbol}` (next date and estimates, last 8 quarters of EPS vs estimate, dividends) and
`/api/analysts/{symbol}` (buy/hold/sell counts vs last month, price targets, upgrades/downgrades), shown in the Company
tab's Earnings view. Commands `ERN`, `DVD` and `ANR` (the last two scroll to their section via `pendingSection`).

## Stack and commands

- Backend: Python 3.14, FastAPI (`backend/`). Frontend: plain HTML/CSS/JS with no build step (`frontend/`),
  served by the backend, using classic `<script>` tags and globals (`Api`, `PriceChart`).
- Setup: `python -m venv .venv`, `pip install -r requirements.txt`, copy `.env.example` to `.env`.
- Run: `python -m uvicorn backend.main:app --reload`, then open http://localhost:8000.
- Tests: `python -m pytest` (`tests/`). Mock all HTTP; tests must not hit real APIs. `tests/conftest.py` gives
  each test its own temporary cache database.
- The venv lives in `.venv`; use `.venv/Scripts/python` from the Bash tool.

## Architecture

- `backend/main.py`: routes under `/api/*`; the frontend is mounted last at `/`.
- `backend/sources/*.py`: one module per data source; each external API is only called from its own module.
  `market.py` and `company.py` (yfinance), `news.py` (yfinance + RSS), `calendar.py` (Forex Factory), `macro.py` (FRED),
  `edgar.py` (SEC), `ai.py` (Claude).
- `backend/cache.py`: SQLite TTL cache; every source call goes through it.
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
- Remote: private GitHub repo https://github.com/and43g8l/bloomberg-alike (`origin`), branch `main`. The user wants every change versioned: after completing a change, offer to commit and push.
