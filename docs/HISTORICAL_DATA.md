# Historical MSE data sources

## What the repo already builds

| File | Content |
|------|--------|
| `data/mse_monthly.csv` | Per-counter % price moves by month / quarter / year (from PDF reports) |
| `data/mse_index.csv` | MASI level, period return, market-cap % GDP |
| `data/mse_weekly_index.csv` | Weekly All / Domestic / Foreign index 2012–2018 |
| `data/mse_history.csv` | Recent daily closes (from live scraper) |
| `MSE_history.xlsx` | Multi-sheet Excel: monthly pivot, index, weekly, recent daily |

Run the backfill:
```bash
pip install openpyxl pypdf
python backfill_reports.py
```
Or trigger the **backfill-reports** GitHub Action.

## MarketIQ Malawi (marketiqmw.com)

Best interactive source for long daily series and MASI back to ~1999.

- **No public API** (checked Dec 2026).
- Has CSV export buttons for period returns, daily trading data, valuation grids.
- Practical workflow: open the site → set date range → Export CSV → drop into `data/`.

## Other options

| Source | Notes |
|--------|------|
| **Mondovisione** PDFs | Primary free bulk source used by `backfill_reports.py` |
| **mse.co.mw/market/reports** | Official reports (same content, sometimes newer) |
| **Mansa Markets API** | Covers MSE; free tier (limited requests); historical OHLCV requires key |
| **MyStocks Africa** | Partner API covers MSE; needs API key |
| **Kaggle / Techsalerator** | Occasional commercial EOD packs |

## Recommended monthly Excel

After backfill:
```bash
python backfill_reports.py   # refreshes CSVs + MSE_history.xlsx
```
Sheets of interest:
- **Monthly % moves** — long format
- **Monthly pivot** — periods × tickers (easy to chart)
- **Index (MASI)** — level and returns
- **Weekly index 2012-18** — earlier history
- **Recent daily closes** — last ~90 sessions from the live scraper

For full daily history of every counter, the realistic free path is repeated CSV exports from MarketIQ or a paid African market-data API.
