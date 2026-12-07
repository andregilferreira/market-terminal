# Market Terminal

**A personal market terminal built entirely on free, public data.** Quotes and charts, company fundamentals, options, macro data, a stock screener, portfolio analytics, and a live map of ships, flights and trains, all in one keyboard-driven web app.

![Market Terminal](docs/screenshots/main.png)

## Features
- **Charts:** candlesticks with moving averages, RSI and volume, plus a compare mode (up to 5 symbols as % change).
- **Companies:** overview, fundamentals from SEC EDGAR filings, earnings and dividends, analyst ratings, insider trades, big holders.
- **Options chain** per expiry, with the move the market expects.
- **Macro:** US Treasury yield curve (flags inversion), economic calendar, FRED data.
- **Screener, market dashboard** (indices, rates, VIX, sectors, FX) and **multiple watchlists** with a heatmap view.
- **Portfolio:** holdings, gain/loss, allocation and risk analytics, with a base currency of your choice.
- **Live map:** flights, ships (AIS) and trains, with trails, on Leaflet/OpenStreetMap.
- **Command bar** in terminal style: `AAPL FA` for fundamentals, `AAPL N` for news, `?` for all codes.
- **Price alerts** as browser notifications.

## Tech
Python · FastAPI · SQLite cache · vanilla JavaScript (no build step) · TradingView Lightweight Charts · Leaflet · pytest
Data: Yahoo Finance (yfinance), SEC EDGAR, US Treasury, FRED, Forex Factory calendar feed, aisstream.io

## Run it

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # optional keys: FRED_API_KEY, AISSTREAM_API_KEY; SEC_USER_AGENT
python -m uvicorn backend.main:app --reload
```

Open http://localhost:8000. Most features work without any key.

## Tests

```powershell
python -m pytest
```

Every data source is tested against mocked HTTP responses.

## What I learned
<!-- 2–3 sentences in your own words: e.g. caching to respect rate limits, working with SEC XBRL data, designing a dense UI that stays readable. -->

---
*Personal project for learning; not financial advice. Not affiliated with any data provider.*
