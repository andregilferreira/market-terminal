# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

Bloomberg-style market terminal. **Only the skeleton exists**: every module is a stub (`NotImplementedError` /
TODO), and only `/api/health` and the static frontend work. The full build plan is in `docs/PLAN.md`.
**Next step: Phase 1 (markets core).** Build phases in order and finish one before starting the next.

## Stack and commands

- Backend: Python 3.14, FastAPI (`backend/`). Frontend: plain HTML/CSS/JS with no build step (`frontend/`),
  served by the backend, using classic `<script>` tags and globals (`Api`, `PriceChart`).
- Setup: `python -m venv .venv`, `pip install -r requirements.txt`, copy `.env.example` to `.env`.
- Run: `python -m uvicorn backend.main:app --reload`, then open http://localhost:8000.
- Tests: `python -m pytest` (`tests/`). Mock all HTTP; tests must not hit real APIs.

## Architecture

- `backend/main.py`: routes under `/api/*`; the frontend is mounted last at `/`.
- `backend/sources/*.py`: one module per data source; each external API is only called from its own module.
  `market.py` (yfinance), `news.py` (yfinance + RSS), `calendar.py` (Forex Factory), `macro.py` (FRED),
  `edgar.py` (SEC), `ai.py` (Claude).
- `backend/cache.py`: SQLite TTL cache; every source call goes through it.
- `frontend/js/api.js` (fetch wrappers), `chart.js` (Lightweight Charts), `app.js` (UI; localStorage `bba.*`).

## Data-source rules

- Use free, trustworthy sources only. Show the source name and link on every news item and AI note.
- Forex Factory: use the public JSON calendar feed only. Never scrape forexfactory.com.
- SEC EDGAR: always send `SEC_USER_AGENT`; stay under 10 requests/second.
- yfinance is unofficial and delayed: cache it and handle failures gracefully.
- Claude API (paid): run AI only on an explicit user click, cache results forever, and label them
  "AI-generated, check sources". Check the `claude-api` skill for the current model id and SDK usage.

## Design

The user wants it modern but simple: neutral greyscale tokens on `:root`, dark mode via `prefers-color-scheme` or
`data-theme`, flat panels, one restrained accent, green/red only for price direction, monospace tabular
numbers. No gradients, glow, purple, or decorative animation, and no dated 2000s terminal look. The user likes
being able to pick fonts.

## Environment quirks (Windows)

- `git`/`gh` are not on the PowerShell PATH; use the Bash tool. `gh` is at `"/c/Program Files/GitHub CLI/gh.exe"`
  (authenticated as `and43g8l`).
- The folder is OneDrive-synced, so lock/file-in-use errors are likely sync-related.
- Remote: private GitHub repo https://github.com/and43g8l/bloomberg-alike (`origin`), branch `main`. The user wants every change versioned: after completing a change, offer to commit and push.
