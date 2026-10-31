# Future ideas

Features that need no paid key. They're built one at a time in the suggested order, with a commit after each. Done items are marked **(done)**.

**Done:** command bar, technical indicators, insider trading, portfolio tracker, earnings & dividends + analyst ratings, big investors, options chain, yield curve, compare chart, price alerts, market heatmap, live map with flights.

**Still to do, in this order** (one commit each):
1. **(done)** **Earnings & dividends + analyst ratings**: new `backend/sources/company.py` (yfinance), `/api/earnings` and
   `/api/analysts`, shown in the Company tab's Earnings view. Commands `ERN`, `DVD`, `ANR`.
2. **(done)** **Big investors**: Yahoo holders data (not EDGAR 13F, which would mean scanning every fund's filings),
   `/api/holders`, shown above the insider trades in Ownership (the summary matters more than a long trade list).
   Command `HDS`.
3. **(done)** **Options chain**: new `backend/sources/options.py` (yfinance), `/api/options/{symbol}?expiry=`, with the
   expected move from the at-the-money straddle, in the Options view. Defaults to the first expiry after today. Command
   `OMON`.
4. **(done)** **Yield curve**: new `treasury.py` reading the Treasury's monthly XML feed (no key; it answered script
   requests on 2026-10-26, the CSV link timed out). `/api/yieldcurve`, shown as a tile above the FRED content in Macro,
   with the curve a month and a year earlier and the 10Y–2Y / 10Y–3M spreads.
5. **(done)** **Compare chart**: up to 4 extra symbols as % change on the main chart (`bba.compare`), from a Compare
   button and bar under the chart toolbar. Command `COMP` (`MSFT COMP` adds MSFT; `COMP` alone opens the bar).
6. **(done)** **Price alerts**: bell in the quote header, browser notification plus an in-page toast, list under the
   watchlist (`bba.alerts`). Checked on every quote refresh, also in a background tab while alerts are waiting. Command `ALRT`.
7. **(done)** **Market heatmap**: the watchlist as equal-size tiles in the left panel's Heatmap view, shaded green/red by
   the day's move (full color at ±3%, text contrast checked in both themes). Command `HEAT`.
8. **(done)** **Live map + flights**: one shared map view for items 8–10 (Leaflet with OpenStreetMap tiles; pin the CDN version,
   show the OSM attribution, and respect its tile usage policy), with Flights/Ships/Trains layer toggles. Flights come
   from the OpenSky Network REST API (`/states/all`), anonymous with no key. Anonymous access gets about 400 credits a
   day and 10-second resolution. Cost grows with area (1 credit for a small box, 4 for the whole world), so query only
   the visible map bounds, cache server-side, and poll only while the map is open. Checked on 2026-10-25: it answers
   script requests. Basic auth was dropped in March 2026 (OAuth2 client credentials only), if a free account is ever
   wanted for more credits. New `sources/flights.py`, `/api/flights?bbox=`. Command `FLT` (and `MAP`). Built as a
   full-width view from a "Map" button in the top bar (`frontend/js/map.js`), polling once a minute per credit an
   update costs, so an open map uses about 1 credit a minute.
9. **(done)** **Ships**: worldwide AIS positions from aisstream.io, which needs a **free account and API key** (`AISSTREAM_API_KEY`
   in `.env`). The user agreed (2026-10-25) to build it now and add the key later. Until then the layer shows setup
   steps, like Macro does without FRED. aisstream is a WebSocket stream (reportedly one connection per key), not a
   polling API, so the backend keeps one connection for the visible area and serves the latest positions. Meanwhile,
   Finland's Digitraffic (`meri.digitraffic.fi/api/ais/v1/locations`, no key, Baltic only, send a `Digitraffic-User`
   header) can fill in. New `sources/ships.py`, `/api/ships?bbox=`. Command `SHIP`. Built 2026-10-27: Digitraffic
   was checked live (about 900 ships); the aisstream path is tested with a fake stream and a bad-key handshake only,
   so check it once the real key is in `.env`.
10. **(done)** **Trains**: there's no free worldwide live-train source. The user chose (2026-10-25) to start with the free, no-key ones:
    US/Canada via the unofficial Amtraker API (`api-v3.amtraker.com/v3/trains`: Amtrak, VIA Rail, Brightline) and
    Finland via Digitraffic (`rata.digitraffic.fi/api/v1/train-locations/latest`, official, send a `Digitraffic-User`
    header). Both answered script requests on 2026-10-25. **UK (note for later):** Network Rail's open data feeds
    cover Great Britain but need a free registration, so they're not built until the user signs up. New
    `sources/trains.py`, `/api/trains?bbox=`. Command `TRN`.
11. **(done)** **Beginner guide** (last, so it describes the finished app): a "Guide" button in the top bar opening a short
    walkthrough for someone new: what each panel and tab shows, how to search and use the command bar, the watchlist and
    portfolio, reading the chart and indicators, where the data comes from and how delayed it is, and which features
    need a key (FRED, aisstream). It should also be reachable from the command bar (`GUIDE`) and offered once on first
    visit (`bba.guideSeen`).

### Round 2 (added 2026-10-31, after comparing with Koyfin and Fincept; ideas only, no code: Fincept is AGPL)

12. **(done)** **Map types and overlays**: Standard (OSM), Satellite (Esri World Imagery + labels), Dark (CARTO),
    Terrain (OpenTopoMap) from Leaflet's layers control; overlays Railway tracks (OpenRailwayMap) and Sea marks
    (OpenSeaMap). Remembered in `bba.map.base` / `bba.map.overlays`. Only the light-only maps are inverted in dark mode.
13. **(done)** **Trajectories**: click a plane, ship or train to draw its path; a Trails toggle shows the last 30 min for
    everything in view. Positions we see are recorded in memory
    (`sources/trails.py`, 6 h, 500 points); planes first try OpenSky `/tracks` (full flight, experimental), falling
    back to the recorded trail (checked live 2026-10-31: anonymous `/tracks` works). Ship trails only start when we first see the ship (no free AIS history).
14. **(done)** **Stock screener** (`SCRN`, Koyfin): instead of 500 slow `.info` calls, Yahoo's own screener
    (`yf.screen`) returns US stocks over $2B on NYSE/Nasdaq (~1,900) in about 15 requests, one sector at a time
    (it has no sector field), cached 1 h and filtered server-side. Presets and saved screens (`bba.screens`). Beta,
    margins and revenue growth aren't in Yahoo's screener quotes, so they're not filters.
15. **(done)** **Multiple watchlists with columns** (Koyfin): named lists (`bba.watchlists`, the old `bba.watchlist`
    becomes "Default") and a Columns picker (`bba.watchlist.columns`) adding market cap, P/E, yield, 1Y, volume,
    rating and a 52-week range bar under each row, from `/api/metrics` (the screener snapshot, US stocks only).
16. **(done)** **Market dashboard** (`DASH`, Koyfin): indices, rates and VIX, US sector funds, currencies,
    commodities and crypto on one screen; one batched `yf.download` of a month of daily closes, cached 5 min.
17. **(done)** **Company snapshot** (Koyfin): an Overview view, first in the Company tab (also `DES`, Bloomberg's
    code): profile and description, a 1-year price line, next earnings, ~20 key figures from Yahoo's info
    (`/api/profile`) and the analyst consensus and target range.
18. **(done)** **Portfolio analytics** (`RISK`, Fincept): today's holdings as if held for a year, converted into
    one base currency (pence handled): return, volatility, Sharpe (vs 3M T-bill), worst fall, 1-day 95% VaR, beta and
    correlation vs SPY, sector bars, per-holding contribution (`sources/portfolio.py`).
19. **(done)** **Crypto, FX and portfolio base currency** (Fincept): `FX` (majors, crosses, emerging, plus a
    cross-rate table) and `CRYPTO` (coins, stablecoins, bitcoin ETF and related stocks) boards built on the DASH tiles;
    the Portfolio view converts every holding into a chosen base currency (`bba.portfolio.base`, `/api/portfolio/fx`).
20. **DCF valuation** (Fincept): editable DCF from EDGAR free cash flow, with a sensitivity table.
21. **World Bank macro** (Fincept, no key): GDP, inflation, unemployment, debt per country in the Macro tab.

## Free data sources not used yet

- **Insider trading (done)** (SEC EDGAR, Form 4): recent purchases and sales by executives and directors, with share counts and prices. Reuses the Phase 3 EDGAR client.
- **Earnings & dividends (done)** (Yahoo Finance): next earnings date, past results against analyst estimates, dividend history and yield.
- **Analyst ratings (done)** (Yahoo Finance): buy, hold and sell counts, average price target, recent upgrades and downgrades.
- **Options chain (done)** (Yahoo Finance): calls and puts per expiry, plus the move the market expects.
- **Yield curve (done)** (US Treasury, free, no key): daily Treasury rates from 1 month to 30 years, flagging an inverted curve. Could fill part of the Macro tab before the FRED key arrives.
- **Big investors (done)** (Yahoo Finance, from 13F and fund filings): stakes held by large institutions and funds.

## Features that run in the browser (no new data source)

- **Command bar (done)**: type a ticker plus a code, e.g. `AAPL FA` for fundamentals or `AAPL N` for news, then Enter to jump there, like a real terminal. `?` lists the codes.
- **Technical indicators (done)**: moving averages (20/50/200), RSI(14) and volume on the price chart.
- **Compare chart (done)**: 2–5 symbols on one chart as % change since a start date (e.g. AAPL vs MSFT vs S&P 500).
- **Portfolio tracker (done)**: holdings and cost basis → today's gain or loss, total return, allocation.
- **Price alerts (done)**: "tell me when NVDA goes above $X", as a browser notification while the app is open.
- **Market heatmap (done)**: the watchlist as colored tiles, green or red sized by the day's move.

## On hold

- **Phase 4: AI research notes** (Claude API, paid). The user doesn't want an Anthropic API key for now.
- **FRED API key**: free, but the user still needs to request one. They'll do it at the end. Once it's in `.env`, restart the server.
- **aisstream.io API key** (item 9, ships): free sign-up at aisstream.io; same procedure as FRED.
- **Network Rail registration** (UK trains, item 10): free sign-up; not built until the user registers.
