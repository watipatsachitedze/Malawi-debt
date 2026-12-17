"""One-off: back-fill data/mse_history.csv and MSE_history.xlsx with daily history (open/high/low/close/volume).
Run once from the site folder:  python backfill_mse.py      (needs: pip install openpyxl)
Source: stockanalysis.com per-ticker history pages. CHECK THEIR TERMS before running, and before publishing the Excel file.
Rows already collected from the live updater are never overwritten."""
import time
from update_brain import *

SRC = "stockanalysis.com"
TICKERS = ["AIRTEL", "BHL", "CHL", "FDHB", "FMBCH", "ICON", "ILLOVO", "MPICO", "NBM", "NBS", "NICO", "NITL", "OMU", "PCL", "STANDARD", "SUNBIRD", "TNM"]
names = {s["t"]: s.get("name", "") for s in rd("mse.json", {}).get("stocks", [])}
tick = list(names) or TICKERS
prices = load_csv("mse_history.csv", ("date", "ticker")); added = 0
for t in tick:
    try: h = get(f"https://stockanalysis.com/quote/mal/{t}/history").decode("utf-8", "ignore")
    except Exception as e: print("skip", t, e); continue
    n = 0
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S):
        c = [clean(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        if len(c) < 8 or not re.match(r"[A-Z][a-z]{2} \d{1,2}, \d{4}", c[0]): continue
        day = datetime.strptime(c[0], "%b %d, %Y").date().isoformat(); k = (day, t)
        if k in prices and prices[k].get("source") != SRC: continue          # keep live / official rows
        if num(c[4]) is None: continue
        prices[k] = dict(date=day, ticker=t, name=names.get(t, ""), price=num(c[4]), open=num(c[1]), high=num(c[2]), low=num(c[3]),
                         change_pct=num(c[6]) if num(c[6]) is not None else 0, volume=int(num(c[7]) or 0), source=SRC, fetched_at=NOW.isoformat(timespec="minutes")); n += 1
    print(t, n, "rows"); added += n; time.sleep(3)           # be polite
save_csv("mse_history.csv", prices, H); build_xlsx(prices, {k[0]: v for k, v in load_csv("mse_market.csv", ("date",)).items()})
for t in tick:
    ds = sorted(k[0] for k in prices if k[1] == t)
    if ds: print(t, "history:", ds[0], "to", ds[-1], f"({len(ds)} days)")
print("added", added, "| total rows", len(prices))
