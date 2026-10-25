# Future ideas

Features that need no paid key. They're built one at a time in the suggested order, with a commit after each. Done items are marked **(done)**.

**Done:** command bar, technical indicators, insider trading, portfolio tracker, earnings & dividends + analyst ratings.

**Still to do, in this order** (one commit each):
1. **(done)** **Earnings & dividends + analyst ratings**: new `backend/sources/company.py` (yfinance), `/api/earnings` and
   `/api/analysts`, shown in the Company tab's Earnings view. Commands `ERN`, `DVD`, `ANR`.
2. **Big investors**: Yahoo holders data (not EDGAR 13F, which would mean scanning every fund's filings),
   `/api/holders`, shown under the insider trades in Ownership. Command `HDS`.
3. **Options chain**: `/api/options?expiry=`, with the expected move from the at-the-money straddle, in the Options
   view. Command `OMON`.
4. **Yield curve**: new `treasury.py` (US Treasury daily rates, no key). Check first that Treasury answers a script
   request; then `/api/yieldcurve`, shown as a tile above the FRED content in Macro.
5. **Compare chart**: up to 4 extra symbols as % change on the main chart (`bba.compare`). Command `COMP`.
6. **Price alerts**: bell in the quote header, browser notification, list under the watchlist (`bba.alerts`). Command `ALRT`.
7. **Market heatmap**: equal-size tiles in the left panel's Heatmap view. Command `HEAT`.

## Free data sources not used yet

- **Insider trading (done)** (SEC EDGAR, Form 4): recent purchases and sales by executives and directors, with share counts and prices. Reuses the Phase 3 EDGAR client.
- **Earnings & dividends (done)** (Yahoo Finance): next earnings date, past results against analyst estimates, dividend history and yield.
- **Analyst ratings (done)** (Yahoo Finance): buy, hold and sell counts, average price target, recent upgrades and downgrades.
- **Options chain** (Yahoo Finance): calls and puts per expiry, plus the move the market expects.
- **Yield curve** (US Treasury, free, no key): daily Treasury rates from 1 month to 30 years, flagging an inverted curve. Could fill part of the Macro tab before the FRED key arrives.
- **Big investors** (SEC EDGAR, 13F): stakes held by large funds, from their quarterly holdings reports.

## Features that run in the browser (no new data source)

- **Command bar (done)**: type a ticker plus a code, e.g. `AAPL FA` for fundamentals or `AAPL N` for news, then Enter to jump there, like a real terminal. `?` lists the codes.
- **Technical indicators (done)**: moving averages (20/50/200), RSI(14) and volume on the price chart.
- **Compare chart**: 2–5 symbols on one chart as % change since a start date (e.g. AAPL vs MSFT vs S&P 500).
- **Portfolio tracker (done)**: holdings and cost basis → today's gain or loss, total return, allocation.
- **Price alerts**: "tell me when NVDA goes above $X", as a browser notification while the app is open.
- **Market heatmap**: the watchlist as colored tiles, green or red sized by the day's move.

## On hold

- **Phase 4: AI research notes** (Claude API, paid). The user doesn't want an Anthropic API key for now.
- **FRED API key**: free, but the user still needs to request one. They'll do it at the end. Once it's in `.env`, restart the server.
