"""Malawi Debt updater — live MSE tape + news signals (free, no API key).
1) Official MSE first -> data/mse_history.csv + data/mse_tape.json + mse.json
2) News patterns -> live.json
3) Validate; exit non-zero if tape is bad so Actions fail visibly.
Run: python update_brain.py  (pip install openpyxl pypdf)
"""
import os, re, io, csv, json, html, sys, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

D = os.getenv("SITE_DIR", ".")
UA = {"User-Agent": "Mozilla/5.0 (compatible; malawidebt-updater/1.2; +https://malawidebt.site)"}

MSE_PAGES = [
    "https://www.mse.co.mw/",
    "https://mse.co.mw/market/mainboard",
    "https://afx.kwayisi.org/mse/",
    "https://stockanalysis.com/list/malawi-stock-exchange/",
]
FEEDS = [
    "https://mwnation.com/feed",
    "https://www.nyasatimes.com/feed",
    "https://malawi24.com/feed",
    "https://times.mw/feed",
]
PAGES = ["https://www.rbm.mw", "https://www.finance.gov.mw"]
MAX_AGE_DAYS = 30

PATTERNS = {
    "import_cover": (
        r"(?:import\s+cover|months?\s+of\s+import\s+cover)[^.]{0,100}?\b(?:to|at|of|stood\s+at|was)\s+(\d+(?:\.\d+)?)\s*months?|"
        r"(\d+(?:\.\d+)?)\s*months?(?:['’]s)?\s+(?:of\s+)?import\s+cover",
        (0.5, 12), "{} months",
    ),
    "policy_rate": (
        r"(?:policy\s+rate|monetary\s+policy\s+rate|RBM\s+policy\s+rate)[^.]{0,90}?\b(?:to|at|of|held\s+at|remained\s+at)\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)",
        (5, 50), "{}%",
    ),
    "lombard": (
        r"lombard(?:\s+facility)?(?:\s+rate)?[^.]{0,70}?\b(?:to|at|of|raised\s+to)\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)",
        (5, 60), "{}%",
    ),
    "headline_cpi": (
        r"(?:headline\s+inflation|inflation\s+rate|year[- ]on[- ]year\s+inflation|YoY\s+inflation)[^.]{0,70}?\b(?:to|at|of|eased\s+to|stood\s+at)\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)",
        (1, 80), "{}%",
    ),
}
LABEL = {
    "import_cover": "Import cover",
    "policy_rate": "RBM policy rate",
    "lombard": "Lombard rate",
    "headline_cpi": "Headline inflation",
}

def get(u, timeout=15):
    req = urllib.request.Request(u, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout).read()

def clean(t):
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", t, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()

def host(u):
    return urllib.parse.urlparse(u).netloc

def num(x):
    try:
        return float(re.sub(r"[,%+\s]", "", str(x)).replace("−", "-").replace(",", ""))
    except (ValueError, TypeError):
        return None

def rd(f, default):
    try:
        with open(os.path.join(D, f), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default

def wr(f, o):
    path = os.path.join(D, f)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(o, fh, indent=1, ensure_ascii=False)

NOW = datetime.now(timezone.utc)
TODAY = (NOW + timedelta(hours=2)).date()

H = ["date", "ticker", "name", "price", "change_pct", "volume", "open", "high", "low", "source", "fetched_at"]
M = ["date", "shares_traded", "value_mwk", "market_cap", "gainers", "losers", "source"]

def load_csv(f, key):
    try:
        with open(os.path.join(D, "data", f), encoding="utf-8") as fh:
            return {tuple(r[k] for k in key): r for r in csv.DictReader(fh)}
    except Exception:
        return {}

def save_csv(f, rows, cols):
    os.makedirs(os.path.join(D, "data"), exist_ok=True)
    with open(os.path.join(D, "data", f), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        for k in sorted(rows):
            w.writerow({c: rows[k].get(c, "") for c in cols})

def parse_mse_official(html_bytes, url):
    text = html_bytes.decode("utf-8", "ignore")
    day = TODAY
    m = re.search(r"(?:Stats as at|Updated on:)\s*(\d{1,2})/(\d{1,2})/(\d{2,4})", text, re.I)
    if m:
        y = int(m.group(3))
        if y < 100:
            y += 2000
        try:
            day = datetime(y, int(m.group(2)), int(m.group(1))).date()
        except ValueError:
            pass
    else:
        cat = NOW + timedelta(hours=2)
        day = cat.date() if cat.hour >= 15 else cat.date() - timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S | re.I):
        cells = [clean(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
        if len(cells) < 4:
            continue
        ticker = re.sub(r"[^A-Z0-9.]", "", cells[0].upper())
        if not re.fullmatch(r"[A-Z][A-Z0-9.]{1,9}", ticker):
            continue
        price = chg = vol = None
        for i, c in enumerate(cells[1:], 1):
            n = num(c)
            if n is None:
                continue
            if price is None and 0.5 < n < 100000:
                price = n
            elif chg is None and -50 < n < 50 and i > 1:
                chg = n
            elif vol is None and n >= 0 and "." not in c.replace(",", ""):
                vol = int(n)
        if price and price > 0:
            out.append(dict(
                date=day.isoformat(), ticker=ticker, name="", price=price,
                change_pct=chg if chg is not None else "",
                volume=vol if vol is not None else "",
                open="", high="", low="",
                source=host(url), fetched_at=NOW.isoformat(timespec="minutes"),
            ))
    for m in re.finditer(r"\b([A-Z]{2,10})\s+([\d,]+\.\d{1,4})\s*\(([+-]?\d+(?:\.\d+)?)\)", text):
        t, p, c = m.group(1), num(m.group(2)), num(m.group(3))
        if t and p and p > 0 and not any(r["ticker"] == t for r in out):
            out.append(dict(
                date=day.isoformat(), ticker=t, name="", price=p,
                change_pct=c if c is not None else "", volume="",
                open="", high="", low="",
                source=host(url), fetched_at=NOW.isoformat(timespec="minutes"),
            ))
    return out, dict(date=day.isoformat(), source=host(url))

def parse_mse_generic(h, url):
    text = clean(h)
    day = TODAY
    m = re.search(r"TRADING SUMMARY FOR \w+,\s*(\w+ \d{1,2}, \d{4})", text, re.I)
    if m:
        try:
            day = datetime.strptime(m.group(1).title(), "%B %d, %Y").date()
        except ValueError:
            pass
    else:
        cat = NOW + timedelta(hours=2)
        day = cat.date() if cat.hour >= 16 else cat.date() - timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
    rows = [[clean(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)] for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S)]
    rows = [r for r in rows if len(r) >= 4]
    idx = dict(t=0, n=1, v=2, p=3, c=4)
    for r in rows:
        low = [c.lower() for c in r]
        if any("price" in c or "close" in c for c in low):
            for i, c in enumerate(low):
                for k, ws in (("t", ("ticker", "symbol", "code")), ("n", ("name", "company", "counter")),
                              ("v", ("vol",)), ("p", ("price", "close")), ("c", ("change", "%"))):
                    if any(w in c for w in ws):
                        idx[k] = i
            break
    out = []
    for r in rows:
        try:
            t, p = r[idx["t"]], num(r[idx["p"]])
        except IndexError:
            continue
        if re.fullmatch(r"[A-Z][A-Z0-9.]{1,9}", t) and p and p > 0:
            out.append(dict(
                date=day.isoformat(), ticker=t,
                name=r[idx["n"]] if idx["n"] < len(r) else "",
                price=p,
                change_pct="" if idx["c"] >= len(r) or num(r[idx["c"]]) is None else num(r[idx["c"]]),
                volume="" if idx["v"] >= len(r) or num(r[idx["v"]]) is None else int(num(r[idx["v"]])),
                open="", high="", low="",
                source=host(url), fetched_at=NOW.isoformat(timespec="minutes"),
            ))
    s = dict(date=day.isoformat(), source=host(url))
    if (m := re.search(r"total of ([\d,]+) shares.{0,80}?market value of MWK ([\d,\.]+)", text, re.I)):
        s.update(shares_traded=m.group(1).replace(",", ""), value_mwk=m.group(2).replace(",", ""))
    return out, s

def build_xlsx(prices, market):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    def fin(ws, widths):
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="D93025")
        ws.freeze_panes = "B2"
        try:
            ws.auto_filter.ref = ws.dimensions
        except Exception:
            pass
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
    d = lambda s: datetime.strptime(s, "%Y-%m-%d").date()
    ws = wb.active
    ws.title = "Prices"
    ws.append(["Date", "Ticker", "Name", "Close (MWK)", "Change %", "Volume", "Source"])
    rows = sorted(prices.values(), key=lambda r: (r["date"], r["ticker"]), reverse=True)
    for r in rows:
        ws.append([d(r["date"]), r["ticker"], r.get("name", ""), num(r["price"]), num(r.get("change_pct")),
                   int(num(r["volume"])) if num(r.get("volume")) is not None else None, r.get("source", "")])
    fin(ws, [12, 10, 28, 14, 10, 12, 22])
    tick = sorted({r["ticker"] for r in rows})
    days = sorted({r["date"] for r in rows})
    ws2 = wb.create_sheet("Closing prices")
    ws2.append(["Date"] + tick)
    for day in days:
        ws2.append([d(day)] + [num(prices[(day, t)]["price"]) if (day, t) in prices else None for t in tick])
    fin(ws2, [12] + [11] * max(len(tick), 1))
    wb.save(os.path.join(D, "MSE_history.xlsx"))

def write_mse_tape(prices, session_rows, latest):
    by = {}
    for (d, t), r in sorted(prices.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        ticker = r.get("ticker") or t
        by.setdefault(ticker, []).append({
            "date": r.get("date") or d,
            "price": num(r.get("price")),
            "change_pct": num(r.get("change_pct")) if r.get("change_pct") not in ("", None) else None,
            "volume": num(r.get("volume")) if r.get("volume") not in ("", None) else None,
            "source": r.get("source") or "",
        })
    for t in list(by):
        by[t] = [x for x in by[t] if x.get("price") is not None][-500:]
    session = [{
        "ticker": r.get("ticker"),
        "name": r.get("name") or "",
        "date": r.get("date") or latest,
        "price": num(r.get("price")),
        "change_pct": num(r.get("change_pct")) if r.get("change_pct") not in ("", None) else None,
        "volume": num(r.get("volume")) if r.get("volume") not in ("", None) else None,
        "source": r.get("source") or "",
    } for r in session_rows]
    wr(os.path.join("data", "mse_tape.json"), {
        "schema": "mse_tape_v1",
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "session_date": latest,
        "tickers": sorted(by.keys()),
        "session": session,
        "history": by,
        "note": "Append-only closes; official MSE preferred.",
    })
    print(f"tape: {len(session)} session, {len(by)} tickers, {sum(len(v) for v in by.values())} points")

def run_mse():
    new, summ = [], []
    for u in MSE_PAGES:
        try:
            raw = get(u)
            if "mse.co.mw" in u:
                o, s = parse_mse_official(raw, u)
            else:
                o, s = parse_mse_generic(raw.decode("utf-8", "ignore"), u)
            if o:
                new += o
                if s:
                    summ.append(s)
                print(f"MSE ok {host(u)}: {len(o)} prices")
                if "mse.co.mw" in u and len(o) >= 10:
                    break
        except Exception as e:
            print("skip", u, type(e).__name__, e)
    if not new:
        print("MSE: no prices parsed from any source")
        return False
    seen, deduped = set(), []
    for r in new:
        t = r.get("ticker")
        if not t or t in seen:
            continue
        seen.add(t)
        deduped.append(r)
    new = deduped
    prices = load_csv("mse_history.csv", ("date", "ticker"))
    market = load_csv("mse_market.csv", ("date",))
    for r in new:
        key = (r["date"], r["ticker"])
        prev = prices.get(key, {})
        merged = {**prev}
        for k, v in r.items():
            if v != "" and v is not None:
                merged[k] = v
        prices[key] = merged
    for s in summ:
        if s.get("date"):
            market[(s["date"],)] = {**market.get((s["date"],), {}), **{k: v for k, v in s.items() if v != ""}}
    save_csv("mse_history.csv", prices, H)
    save_csv("mse_market.csv", market, M)
    try:
        build_xlsx({k: v for k, v in prices.items()}, {k[0]: v for k, v in market.items()})
    except Exception as e:
        print("xlsx skip", e)
    latest = max(r["date"] for r in new)
    write_mse_tape(prices, new, latest)
    mse = rd("mse.json", {}) or {}
    stocks = mse.get("stocks") or []
    by_t = {st.get("t"): st for st in stocks if st.get("t")}
    for r in new:
        t = r["ticker"]
        st = by_t.get(t)
        if not st:
            st = {"t": t, "name": r.get("name") or t, "price": r["price"], "chg": r.get("change_pct") or 0}
            stocks.append(st)
            by_t[t] = st
            continue
        old = num(st.get("price")) or 0
        new_p = num(r.get("price"))
        if new_p is not None:
            st["chg"] = r["change_pct"] if r.get("change_pct") != "" else (round((new_p - old) / old * 100, 2) if old else 0)
            st["price"] = new_p
            if r.get("name"):
                st["name"] = r["name"]
    mse["stocks"] = stocks
    mse["updated"] = latest
    mse["source"] = mse.get("source") or "Malawi Stock Exchange"
    mse["source_url"] = "https://www.mse.co.mw/"
    wr("mse.json", mse)
    print(f"MSE: {len(new)} prices for {latest}, history rows {len(prices)}")
    return True

def collect():
    docs = []
    for u in FEEDS:
        try:
            root = ET.fromstring(get(u))
            for i in list(root.iter("item"))[:30]:
                body = clean(i.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or i.findtext("description") or "")
                try:
                    d = parsedate_to_datetime(i.findtext("pubDate")).date()
                except Exception:
                    d = None
                docs.append((i.findtext("link"), (i.findtext("title") or "") + ". " + body, d, host(u)))
        except Exception as e:
            print("skip feed", u, type(e).__name__, e)
    for u in PAGES:
        try:
            b = get(u)
            t = clean(b.decode("utf-8", "ignore")) if b[:4] != b"%PDF" else ""
            docs.append((u, t, None, host(u)))
        except Exception as e:
            print("skip page", u, type(e).__name__, e)
    return sorted(docs, key=lambda x: x[2] or TODAY, reverse=True)

def run_news():
    live = rd("live.json", {}) or {}
    vals = live.setdefault("values", {})
    sig = live.get("signals", [])
    seen = {x.get("url") for x in sig}
    docs = collect()
    def fresh(d):
        return d is None or (TODAY - d).days <= MAX_AGE_DAYS
    for k, (rx, (lo, hi), fmt) in PATTERNS.items():
        for url, text, d, src in docs:
            m = fresh(d) and re.search(rx, text, re.I)
            if not m:
                continue
            n = num(next((g for g in m.groups() if g), None))
            if n is not None and lo <= n <= hi:
                a = (d or TODAY).isoformat()
                if a >= (vals.get(k) or {}).get("as_of", ""):
                    vals[k] = dict(value=fmt.format(f"{n:g}"), sub="", source=src, url=url, as_of=a,
                                   quote=text[max(0, m.start() - 50):m.end() + 50])
                    if url not in seen:
                        sig.insert(0, dict(text=f"{LABEL[k]}: {vals[k]['value']}", metric=k, source=src, url=url, time=NOW.isoformat()))
                        seen.add(url)
                break
    # Seed empty live from metrics when news is quiet
    if not vals:
        met = rd("metrics.json", {}) or {}
        overview = {x.get("id"): x for x in (met.get("overview") or []) if isinstance(x, dict)}
        if overview.get("total"):
            vals["debt_stock"] = dict(value=overview["total"].get("value"), sub=overview["total"].get("sub", ""), source="metrics.json", as_of=met.get("updated", ""))
        if overview.get("dtd"):
            vals["debt_gdp"] = dict(value=overview["dtd"].get("value"), sub=overview["dtd"].get("sub", ""), source="metrics.json", as_of=met.get("updated", ""))
        if overview.get("cpi"):
            vals["headline_cpi"] = dict(value=overview["cpi"].get("value"), sub=overview["cpi"].get("sub", ""), source="metrics.json", as_of=met.get("updated", ""))
    live["values"] = vals
    live["signals"] = sig[:40]
    live["updated"] = NOW.isoformat()
    wr("live.json", live)
    return True

def validate():
    ok = True
    mse = rd("mse.json", {}) or {}
    stocks = mse.get("stocks") or []
    priced = sum(1 for s in stocks if num(s.get("price")))
    if priced < 10:
        print("VALIDATE FAIL: mse.json needs >=10 priced stocks")
        ok = False
    else:
        print(f"VALIDATE OK: mse.json {len(stocks)} stocks ({priced} priced), updated {mse.get('updated')}")
    hist = load_csv("mse_history.csv", ("date", "ticker"))
    if len(hist) < 5:
        print("VALIDATE FAIL: mse_history.csv almost empty")
        ok = False
    else:
        print(f"VALIDATE OK: mse_history.csv {len(hist)} rows")
    tape = rd(os.path.join("data", "mse_tape.json"), {})
    if tape.get("session"):
        print(f"VALIDATE OK: mse_tape {tape.get('session_date')} ({len(tape['session'])} names)")
    else:
        print("VALIDATE WARN: mse_tape.json empty until first good run")
    live = rd("live.json", {}) or {}
    if live.get("values"):
        print("VALIDATE OK: live.json values", list(live["values"].keys()))
    else:
        print("VALIDATE WARN: live.json values empty")
    return ok

if __name__ == "__main__":
    mse_ok = run_mse()
    run_news()
    valid = validate()
    if not mse_ok:
        print("CRITICAL: no MSE prices")
        sys.exit(1)
    if not valid:
        sys.exit(2)
    print("update_brain finished successfully")
