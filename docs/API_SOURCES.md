# External data APIs & Yahoo Finance

## Yahoo Finance

**Local MSE counters are not listed on Yahoo Finance.**

Searches for NBM, AIRTEL, TNM, ILLOVO, STANDARD, etc. on Yahoo resolve to unrelated listings (e.g. Canadian NBM.V, Airtel Africa on LSE as AAF.L, European names). There is no `.MW` or Malawi board coverage for daily OHLCV via Yahoo / yfinance.

Do **not** rely on Yahoo for MSE prices or history.

## Official MSE

- Site: https://www.mse.co.mw/ and https://mse.co.mw/market/mainboard
- No public REST API documented.
- Live prices are HTML tables (scraped by `update_brain.py`).
- Historical depth comes from monthly/quarterly/annual PDF Market Performance Reports.

## Mansa Markets / Mansa API (covers MSE)

- Docs: https://mansaapi.com/docs  ·  https://www.mansamarkets.com/developers
- Free tier: 100 requests/day, no card (live quotes, indices, movers).
- Historical daily OHLCV archive is on **Pro** (and above), not free.
- Exchange code for Malawi: typically `MSE`.
- Useful endpoints (auth Bearer key):
  - `GET /api/v1/markets/exchanges/MSE`
  - `GET /api/v1/markets/exchanges/MSE/stocks`
  - `GET /api/v1/markets/exchanges/MSE/stocks/{ticker}/history?range=1Y` (Pro)

Optional integration pattern for this repo:
1. Create a free key at mansaapi.com.
2. Store it as GitHub Actions secret `MANSA_API_KEY` (never commit the key).
3. Use live quotes as a *secondary* source next to the HTML scrape; keep PDF/backfill for history unless you upgrade to Pro.

## MarketIQ Malawi

- https://marketiqmw.com/
- Best interactive daily/MASI history + CSV export in the browser.
- **No public API.**

## MyStocks Africa

- Partner API covers MSE among other African boards.
- Requires API key; not free for bulk history in most tiers.

## Recommendation for this project

| Need | Source |
|------|--------|
| Live / near-live prices | Official MSE HTML (primary) + optional Mansa free live quotes |
| Monthly / quarterly history | PDF backfill (`backfill_reports.py`) |
| Long daily series | MarketIQ CSV exports, or Mansa Pro history |
| Yahoo | Not usable for local MSE |
