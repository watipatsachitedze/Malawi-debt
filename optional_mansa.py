"""Optional Mansa API helper for MSE live quotes.
Requires env MANSA_API_KEY (free key from https://mansaapi.com).
Does not run in the default workflow — call manually or wire after adding the secret.

Example:
  export MANSA_API_KEY=mansa_live_sk_...
  python optional_mansa.py
"""
import os, json, urllib.request

BASE = "https://mansaapi.com/api/v1"
KEY = os.getenv("MANSA_API_KEY", "")

def get(path):
    if not KEY:
        raise SystemExit("Set MANSA_API_KEY first (free tier: 100 req/day)")
    req = urllib.request.Request(
        BASE + path,
        headers={"Authorization": f"Bearer {KEY}", "User-Agent": "malawidebt-optional/1.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

if __name__ == "__main__":
    # Live exchange snapshot + stock list (counts as a few free-tier requests)
    ex = get("/markets/exchanges/MSE")
    print("exchange:", json.dumps(ex, indent=2)[:800])
    stocks = get("/markets/exchanges/MSE/stocks")
    items = stocks if isinstance(stocks, list) else stocks.get("data") or stocks.get("stocks") or []
    print("stocks sample:", len(items))
    for s in (items[:8] if isinstance(items, list) else []):
        print(" ", s)
