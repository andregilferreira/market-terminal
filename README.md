# Bloomberg Alike

A personal, Bloomberg-style market terminal built on open-source tools and free data: yfinance quotes,
TradingView Lightweight Charts, the Forex Factory calendar, FRED macro data, SEC EDGAR fundamentals, and
Claude-generated research notes.

Status: skeleton only. See `docs/PLAN.md` for the build plan.

## Setup (Windows)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # then fill in the keys
```

## Run

```powershell
python -m uvicorn backend.main:app --reload
```

Open http://localhost:8000.

## Test

```powershell
python -m pytest
```
