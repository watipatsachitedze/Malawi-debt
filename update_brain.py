"""Malawi Debt updater (free, no AI, no API key).
1) Scrapes MSE prices (official site first) -> data/mse_history.csv + data/mse_market.csv -> MSE_history.xlsx + mse.json
2) Reads news feeds/pages with robust patterns -> live.json (policy cards, debt stock, debt/GDP, signals)
3) Validates critical outputs; exits non-zero if key data is missing so workflows fail visibly.
Run:  python update_brain.py     (pip install openpyxl pypdf)
"""
import os, re, io, csv, json, html, sys, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

D = os.getenv("SITE_DIR", ".")
UA = {"User-Agent": "Mozilla/5.0 (compatible; malawidebt-updater/1.1; +https://malawidebt.site)"}

# Official first, then reliable third-party fallbacks. Check sites' terms before scraping.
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
PAGES = [
    "https://www.rbm.mw",
    "https://www.finance.gov.mw",
]
MAX_AGE_DAYS = 30

# Broader, more tolerant patterns. First non-None capture group is the number.
PATTERNS = {
    "import_cover": (
        r"(?:import\s+cover|months?\s+of\s+import\s+cover)[^.]{0,100}?\b(?:to|at|of|stood\s+at|was)\s+(\d+(?:\.\d+)?)\s*months?|"
        r"(\d+(?:\.\d+)?)\s*months?(?:['’]s)?\s+(?:of\s+)?import\s+cover",
        (0.5, 12), "{} months"
    ),
    "policy_rate": (
        r"(?:policy\s+rate|monetary\s+policy\s+rate|RBM\s+policy\s+rate)[^.]{0,90}?\b(?:to|at|of|held\s+at|remained\s+at)\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)",
        (5, 50), "{}%"
    ),
    "lombard": (
        r"lombard(?:\s+facility)?(?:\s+rate)?[^.]{0,70}?\b(?:to|at|of|raised\s+to)\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)",
        (5, 60), "{}%"
    ),
    "headline_cpi": (
        r"(?:headline\s+inflation|inflation\s+rate|year[- ]on[- ]year\s+inflation|YoY\s+inflation)[^.]{0,70}?\b(?:to|at|of|eased\s+to|stood\s+at)\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)",
        (1, 80), "{}%"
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
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", t, flags=re.S|re.I)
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
    with open(os.path.join(D, f), "w", encoding="utf-8") as fh:
        json.dump(o, fh, indent=1, ensure_ascii=False)

NOW = datetime.now(timezone.utc)
TODAY = (NOW + timedelta(hours=2)).date()  # Malawi CAT

# ---------------- MSE prices ----------------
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
    """Parse the clean tables on mse.co.mw / mainboard."""
    text = html_bytes.decode("utf-8", "ignore")
    day = TODAY
    # Prefer explicit date in page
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
    # Main board table rows: Symbol | Open | Close | % Change | Volume | Turnover
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S|re.I):
        cells = [clean(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S|re.I)]
        if len(cells) < 4:
            continue
        # First cell often contains the ticker (sometimes as link text)
        ticker = re.sub(r"[^A-Z0-9.]", "", cells[0].upper())
        if not re.fullmatch(r"[A-Z][A-Z0-9.]{1,9}", ticker):
            continue
        # Prefer Close Price column when present
        price = None
        chg = None
        vol = None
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
                source=host(url), fetched_at=NOW.isoformat(timespec="minutes")
            ))
    # Also catch simple "TICKER 99.73 (-0.04)" lines used in side panels
    for m in re.finditer(r"\b([A-Z]{2,10})\s+([\d,]+\.\d{1,4})\s*\(([+-]?\d+(?:\.\d+)?)\)", text):
        t, p, c = m.group(1), num(m.group(2)), num(m.group(3))
        if t and p and p > 0 and not any(r["ticker"] == t for r in out):
            out.append(dict(
                date=day.isoformat(), ticker=t, name="", price=p,
                change_pct=c if c is not None else "",
                volume="", source=host(url), fetched_at=NOW.isoformat(timespec="minutes")
            ))
    s = dict(date=day.isoformat(), source=host(url))
    return out, s

def parse_mse_generic(h, url):
    """Fallback parser for third-party pages."""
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
                source=host(url), fetched_at=NOW.isoformat(timespec="minutes")
            ))
    s = dict(date=day.isoformat(), source=host(url))
    if (m := re.search(r"total of ([\d,]+) shares.{0,80}?market value of MWK ([\d,\.]+)", text, re.I)):
        s.update(shares_traded=m.group(1).replace(",", ""), value_mwk=m.group(2).replace(",", ""))
    if (m := re.search(r"market capitali[sz]ation[^.]{0,60}?MWK ([\d\.]+ \w+)", text, re.I)):
        s["market_cap"] = m.group(1)
    if (m := re.search(r"ending with (\w+) gainers? and (\w+) losers?", text, re.I)):
        s.update(gainers=m.group(1), losers=m.group(2))
    return out, s

def build_xlsx(prices, market):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    def hdr(ws):
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="D93025")
    def fin(ws, widths):
        hdr(ws)
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
    d = lambda s: datetime.strptime(s, "%Y-%m-%d").date()
    ws = wb.active
    ws.title = "Prices"
    ws.append(["Date", "Ticker", "Name", "Close (MWK)", "Change %", "Volume", "Open", "High", "Low", "Source"])
    rows = sorted(prices.values(), key=lambda r: (r["date"], r["ticker"]), reverse=True)
    for r in rows:
        ws.append([d(r["date"]), r["ticker"], r.get("name", ""), num(r["price"]), num(r.get("change_pct")),
                   int(num(r["volume"])) if num(r.get("volume")) is not None else None,
                   num(r.get("open")), num(r.get("high")), num(r.get("low")), r.get("source", "")])
    for row in ws.iter_rows(min_row=2):
        row[0].number_format = "yyyy-mm-dd"
        row[3].number_format = "#,##0.00"
        row[4].number_format = "0.00"
        row[5].number_format = "#,##0"
        for c in row[6:9]:
            c.number_format = "#,##0.00"
    fin(ws, [12, 10, 34, 14, 10, 14, 12, 12, 12, 22])
    tick = sorted({r["ticker"] for r in rows})
    days = sorted({r["date"] for r in rows})
    ws2 = wb.create_sheet("Closing prices")
    ws2.append(["Date"] + tick)
    for day in days:
        ws2.append([d(day)] + [num(prices[(day, t)]["price"]) if (day, t) in prices else None for t in tick])
    for row in ws2.iter_rows(min_row=2):
        row[0].number_format = "yyyy-mm-dd"
    fin(ws2, [12] + [11] * len(tick))
    ws3 = wb.create_sheet("Daily market")
    ws3.append(["Date", "Shares traded", "Value traded (MWK)", "Market cap", "Gainers", "Losers", "Source"])
    for k in sorted(market, reverse=True):
        r = market[k]
        ws3.append([d(r["date"]), num(r.get("shares_traded", "")), num(r.get("value_mwk", "")),
                    r.get("market_cap", ""), r.get("gainers", ""), r.get("losers", ""), r.get("source", "")])
    for row in ws3.iter_rows(min_row=2):
        row[0].number_format = "yyyy-mm-dd"
        row[1].number_format = "#,##0"
        row[2].number_format = "#,##0.00"
    fin(ws3, [12, 16, 22, 18, 10, 10, 22])
    NUMC = {"change_pct", "masi_end", "return_pct", "market_cap_pct_gdp", "masi", "domestic", "foreign"}
    for f, title, cols in (
        ("mse_monthly.csv", "Monthly moves", ["period", "ticker", "change_pct", "source"]),
        ("mse_index.csv", "Index and analysis", ["period", "masi_end", "return_pct", "market_cap_pct_gdp", "summary", "source"]),
        ("mse_weekly_index.csv", "Weekly index 2012-18", ["date", "masi", "domestic", "foreign", "source"]),
    ):
        fp = os.path.join(D, "data", f)
        if not os.path.exists(fp):
            continue
        wx = wb.create_sheet(title)
        wx.append([c.replace("_", " ").title() for c in cols])
        for r in sorted(csv.DictReader(open(fp, encoding="utf-8")), key=lambda r: r[cols[0]], reverse=True):
            wx.append([(num(r[c]) if c in NUMC else r[c]) for c in cols])
        fin(wx, [14] + [16] * (len(cols) - 2) + [60])
    wb.save(os.path.join(D, "MSE_history.xlsx"))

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
                summ.append(s)
                print(f"MSE ok {host(u)}: {len(o)} prices")
                if "mse.co.mw" in u and len(o) >= 10:
                    break  # prefer official data
        except Exception as e:
            print("skip", u, type(e).__name__, e)
    if not new:
        print("MSE: no prices parsed from any source")
        return False
    prices = load_csv("mse_history.csv", ("date", "ticker"))
    market = load_csv("mse_market.csv", ("date",))
    for r in new:
        prices[(r["date"], r["ticker"])] = {**prices.get((r["date"], r["ticker"]), {}), **{k: v for k, v in r.items() if v != ""}}
    for s in summ:
        market[(s["date"],)] = {**market.get((s["date"],), {}), **s}
    save_csv("mse_history.csv", prices, H)
    save_csv("mse_market.csv", market, M)
    build_xlsx({k: v for k, v in prices.items()}, {k[0]: v for k, v in market.items()})
    mse = rd("mse.json", {})
    latest = max(r["date"] for r in new)
    ch = False
    for st in mse.get("stocks", []):
        r = next((x for x in new if x["ticker"] == st["t"] and x["date"] == latest), None)
        if r and r["price"] != st.get("price"):
            old = num(st.get("price")) or 0
            st["chg"] = r["change_pct"] if r["change_pct"] != "" else (round((r["price"] - old) / old * 100, 2) if old else 0)
            st["price"] = r["price"]
            ch = True
    if ch or not mse.get("updated"):
        mse["updated"] = latest
        wr("mse.json", mse)
    print(f"MSE: {len(new)} prices for {latest}, history rows {len(prices)}")
    return True

# ---------------- news / official pages -> live.json ----------------
def collect():
    docs = []
    for u in FEEDS:
        try:
            root = ET.fromstring(get(u))
            for i in list(root.iter("item"))[:30]:
                body = clean(
                    i.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
                    or i.findtext("description") or ""
                )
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
            if b[:4] == b"%PDF":
                from pypdf import PdfReader
                t = " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(b)).pages)
            else:
                t = clean(b.decode("utf-8", "ignore"))
            docs.append((u, t, None, host(u)))
        except Exception as e:
            print("skip page", u, type(e).__name__, e)
    return sorted(docs, key=lambda x: x[2] or TODAY, reverse=True)

def run_news():
    live = rd("live.json", {})
    vals = live.setdefault("values", {})
    sig = live.get("signals", [])
    seen = {x.get("url") for x in sig}
    docs = collect()
    found = 0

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
                    vals[k] = dict(
                        value=fmt.format(f"{n:g}"), sub="", source=src, url=url, as_of=a,
                        quote=text[max(0, m.start()-50):m.end()+50]
                    )
                    if url not in seen:
                        sig.insert(0, dict(
                            text=f"{LABEL[k]}: {vals[k]['value']}", metric=k,
                            source=src, url=url, time=NOW.isoformat()
                        ))
                        seen.add(url)
                    found += 1
                break

    # Public debt stock (K trillions)
    for url, text, d, src in docs:
        m = fresh(d) and (
            re.search(r"public\s+debt[^.]{0,100}?(?:K|MWK|MK)\s?(\d{1,3}(?:\.\d+)?)\s*(?:tn|trillion)", text, re.I)
            or re.search(r"(?:K|MWK|MK)\s?(\d{1,3}(?:\.\d+)?)\s*(?:tn|trillion)[^.]{0,50}public\s+debt", text, re.I)
            or re.search(r"total\s+(?:public\s+)?debt[^.]{0,80}?(?:K|MWK|MK)?\s?(\d{1,3}(?:\.\d+)?)\s*(?:tn|trillion)", text, re.I)
        )
        if m and 5 < float(m.group(1)) < 200:
            tn = float(m.group(1))
            a = (d or TODAY).isoformat()
            clk = live.setdefault("debt_clock", {})
            if a > clk.get("as_of", ""):
                clk.update(
                    base_kwacha=tn * 1e12,
                    base_date=a + "T23:59:59+02:00",
                    as_of=a,
                    note=f"Starts from the latest reported stock (K{tn:g}tn at {a}, via {src}) and adds planned borrowing since. An estimate until the next official report."
                )
                met = rd("metrics.json", {})
                pts = met.setdefault("debt_stock", {}).setdefault("points", [])
                if not pts or a > pts[-1].get("date", ""):
                    pts.append({"date": a, "tn": tn})
                    met["debt_stock"]["updated"] = a
                    wr("metrics.json", met)
                found += 1
            break

    # Debt-to-GDP
    for url, text, d, src in docs:
        m = fresh(d) and re.search(
            r"debt[- ]to[- ]gdp[^.]{0,70}?\b(?:to|at|of|stood\s+at)\s+(\d{2,3}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)",
            text, re.I
        )
        if m and 20 < float(m.group(1)) < 250:
            live.setdefault("hero_stats", {})["debt_gdp"] = m.group(1) + "%"
            found += 1
            break

    # Seed from metrics.json if still empty (so dashboard never goes blank)
    if not vals and os.path.exists(os.path.join(D, "metrics.json")):
        met = rd("metrics.json", {})
        if met.get("inflation", {}).get("headline"):
            vals["headline_cpi"] = dict(
                value=f"{met['inflation']['headline']}%", sub=met["inflation"].get("period", ""),
                source="metrics.json", url="", as_of=met.get("updated", TODAY.isoformat()), quote="seeded from metrics"
            )
            found += 1

    live["signals"] = sig[:40]
    live["updated"] = NOW.isoformat()
    live["values"] = vals
    wr("live.json", live)
    print("news: figures updated", found, "values:", list(vals.keys()))
    return found > 0 or bool(vals)

def validate():
    """Return True if critical outputs look healthy."""
    ok = True
    mse = rd("mse.json", {})
    stocks = mse.get("stocks") or []
    if len(stocks) < 10:
        print("VALIDATE FAIL: mse.json has too few stocks")
        ok = False
    else:
        print(f"VALIDATE OK: mse.json {len(stocks)} stocks, updated {mse.get('updated')}")
    live = rd("live.json", {})
    vals = live.get("values") or {}
    if not vals:
        print("VALIDATE WARN: live.json values empty (news patterns found nothing new)")
        # not a hard fail — MSE data is more critical for daily runs
    else:
        print("VALIDATE OK: live.json values", list(vals.keys()))
    hist = load_csv("mse_history.csv", ("date", "ticker"))
    if len(hist) < 5:
        print("VALIDATE FAIL: mse_history.csv almost empty")
        ok = False
    return ok

if __name__ == "__main__":
    mse_ok = run_mse()
    news_ok = run_news()
    valid = validate()
    if not mse_ok:
        print("CRITICAL: no MSE prices obtained")
        sys.exit(1)
    if not valid:
        sys.exit(2)
    print("update_brain finished successfully")
