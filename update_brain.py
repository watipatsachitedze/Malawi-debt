"""Malawi Debt updater (free, no AI, no API key).
1) Scrapes MSE prices -> appends to data/mse_history.csv + data/mse_market.csv -> rebuilds MSE_history.xlsx, updates mse.json
2) Reads news feeds/pages with fixed text patterns -> live.json (policy cards, debt stock, debt/GDP, signals)
Run from the site folder:  python update_brain.py     (pip install openpyxl pypdf)"""
import os, re, io, csv, json, html, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

D = os.getenv("SITE_DIR", ".")
UA = {"User-Agent": "Mozilla/5.0 (malawidebt-updater)"}
# ---- EDIT ME. Unreachable sources are skipped. Check each site's terms before scraping it. ----
MSE_PAGES = ["https://stockanalysis.com/list/malawi-stock-exchange/", "https://afx.kwayisi.org/mse/"]   # an HTML page with a prices table. Add the official MSE report page if it is plain HTML.
FEEDS = ["https://mwnation.com/feed", "https://www.nyasatimes.com/feed", "https://malawi24.com/feed", "https://times.mw/feed"]
PAGES = ["https://www.rbm.mw", "https://www.finance.gov.mw"]   # best: exact rates / debt-report links (HTML or PDF)
MAX_AGE_DAYS = 21
PATTERNS = {  # key: (regex, allowed range, display format). First capture group that matched is the number.
 "import_cover": (r"import cover[^.]{0,80}?\b(?:to|at|of)\s+(\d+(?:\.\d+)?)\s*months?|(\d+(?:\.\d+)?)\s*months?(?:['’]s)?\s+(?:of\s+)?import cover", (0, 12), "{} months"),
 "policy_rate": (r"policy rate[^.]{0,80}?\b(?:to|at|of)\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per ?cent)", (1, 60), "{}%"),
 "lombard": (r"lombard(?: facility)?(?: rate)?[^.]{0,60}?\b(?:to|at|of)\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per ?cent)", (1, 70), "{}%"),
 "headline_cpi": (r"(?:headline inflation|inflation rate|year-on-year inflation)[^.]{0,50}?\b(?:to|at|of)\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per ?cent)", (0, 100), "{}%"),
}
LABEL = {"import_cover": "Import cover", "policy_rate": "RBM policy rate", "lombard": "Lombard rate", "headline_cpi": "Headline inflation"}

def get(u): return urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=12).read()
def clean(t): return re.sub(r"\s+", " ", html.unescape(re.sub(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", t, flags=re.S))).strip()
def host(u): return urllib.parse.urlparse(u).netloc
def num(x):
    try: return float(re.sub(r"[,%+\s]", "", str(x)).replace("−", "-"))
    except ValueError: return None
def rd(f, default):
    try: return json.load(open(os.path.join(D, f), encoding="utf-8"))
    except Exception: return default
def wr(f, o): json.dump(o, open(os.path.join(D, f), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
NOW = datetime.now(timezone.utc); TODAY = (NOW + timedelta(hours=2)).date()   # Malawi time (CAT)

# ---------------- MSE prices -> history ----------------
H = ["date", "ticker", "name", "price", "change_pct", "volume", "open", "high", "low", "source", "fetched_at"]
M = ["date", "shares_traded", "value_mwk", "market_cap", "gainers", "losers", "source"]
def load_csv(f, key):
    try: return {tuple(r[k] for k in key): r for r in csv.DictReader(open(os.path.join(D, "data", f), encoding="utf-8"))}
    except Exception: return {}
def save_csv(f, rows, cols):
    os.makedirs(os.path.join(D, "data"), exist_ok=True)
    w = csv.DictWriter(open(os.path.join(D, "data", f), "w", newline="", encoding="utf-8"), cols); w.writeheader()
    for k in sorted(rows): w.writerow({c: rows[k].get(c, "") for c in cols})

def parse_mse(h, url):
    text = clean(h); day = TODAY
    m = re.search(r"TRADING SUMMARY FOR \w+,\s*(\w+ \d{1,2}, \d{4})", text, re.I)
    if m:
        try: day = datetime.strptime(m.group(1).title(), "%B %d, %Y").date()
        except ValueError: pass
    else:   # page has no date: use the last trading day (MSE closes about 15:00 Malawi time; weekends skipped)
        cat = NOW + timedelta(hours=2); day = cat.date() if cat.hour >= 16 else cat.date() - timedelta(days=1)
        while day.weekday() >= 5: day -= timedelta(days=1)
    rows = [[clean(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)] for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S)]
    rows = [r for r in rows if len(r) >= 4]
    idx = dict(t=0, n=1, v=2, p=3, c=4)                      # default column order, overridden by a header row if present
    for r in rows:
        low = [c.lower() for c in r]
        if any("price" in c or "close" in c for c in low):
            for i, c in enumerate(low):
                for k, ws in (("t", ("ticker", "symbol", "code")), ("n", ("name", "company", "counter")), ("v", ("vol",)), ("p", ("price", "close")), ("c", ("change", "%"))):
                    if any(w in c for w in ws): idx[k] = i
            break
    out = []
    for r in rows:
        try: t, p = r[idx["t"]], num(r[idx["p"]])
        except IndexError: continue
        if re.fullmatch(r"[A-Z][A-Z0-9.]{1,9}", t) and p and p > 0:
            out.append(dict(date=day.isoformat(), ticker=t, name=r[idx["n"]] if idx["n"] < len(r) else "", price=p,
                            change_pct="" if idx["c"] >= len(r) or num(r[idx["c"]]) is None else num(r[idx["c"]]),
                            volume="" if idx["v"] >= len(r) or num(r[idx["v"]]) is None else int(num(r[idx["v"]])), source=host(url), fetched_at=NOW.isoformat(timespec="minutes")))
    s = dict(date=day.isoformat(), source=host(url))
    if (m := re.search(r"total of ([\d,]+) shares.{0,80}?market value of MWK ([\d,\.]+)", text, re.I)): s.update(shares_traded=m.group(1).replace(",", ""), value_mwk=m.group(2).replace(",", ""))
    if (m := re.search(r"market capitali[sz]ation[^.]{0,60}?MWK ([\d\.]+ \w+)", text, re.I)): s["market_cap"] = m.group(1)
    if (m := re.search(r"ending with (\w+) gainers? and (\w+) losers?", text, re.I)): s.update(gainers=m.group(1), losers=m.group(2))
    return out, s

def build_xlsx(prices, market):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb = Workbook(); hdr = lambda ws: [setattr(c, "font", Font(bold=True, color="FFFFFF")) or setattr(c, "fill", PatternFill("solid", fgColor="D93025")) for c in ws[1]]
    def fin(ws, widths):
        hdr(ws); ws.freeze_panes = "B2"; ws.auto_filter.ref = ws.dimensions
        for i, w in enumerate(widths, 1): ws.column_dimensions[get_column_letter(i)].width = w
    d = lambda s: datetime.strptime(s, "%Y-%m-%d").date()
    ws = wb.active; ws.title = "Prices"; ws.append(["Date", "Ticker", "Name", "Close (MWK)", "Change %", "Volume", "Open", "High", "Low", "Source"])
    rows = sorted(prices.values(), key=lambda r: (r["date"], r["ticker"]), reverse=True)
    for r in rows: ws.append([d(r["date"]), r["ticker"], r.get("name", ""), num(r["price"]), num(r.get("change_pct")), int(num(r["volume"])) if num(r.get("volume")) is not None else None, num(r.get("open")), num(r.get("high")), num(r.get("low")), r.get("source", "")])
    for row in ws.iter_rows(min_row=2):
        row[0].number_format = "yyyy-mm-dd"; row[3].number_format = "#,##0.00"; row[4].number_format = "0.00"; row[5].number_format = "#,##0"
        for c in row[6:9]: c.number_format = "#,##0.00"
    fin(ws, [12, 10, 34, 14, 10, 14, 12, 12, 12, 22])
    tick = sorted({r["ticker"] for r in rows}); days = sorted({r["date"] for r in rows})
    ws2 = wb.create_sheet("Closing prices"); ws2.append(["Date"] + tick)
    for day in days: ws2.append([d(day)] + [num(prices[(day, t)]["price"]) if (day, t) in prices else None for t in tick])
    for row in ws2.iter_rows(min_row=2): row[0].number_format = "yyyy-mm-dd"
    fin(ws2, [12] + [11] * len(tick))
    ws3 = wb.create_sheet("Daily market"); ws3.append(["Date", "Shares traded", "Value traded (MWK)", "Market cap", "Gainers", "Losers", "Source"])
    for k in sorted(market, reverse=True): r = market[k]; ws3.append([d(r["date"]), num(r.get("shares_traded", "")), num(r.get("value_mwk", "")), r.get("market_cap", ""), r.get("gainers", ""), r.get("losers", ""), r.get("source", "")])
    for row in ws3.iter_rows(min_row=2): row[0].number_format = "yyyy-mm-dd"; row[1].number_format = "#,##0"; row[2].number_format = "#,##0.00"
    fin(ws3, [12, 16, 22, 18, 10, 10, 22])
    NUMC = {"change_pct", "masi_end", "return_pct", "market_cap_pct_gdp", "masi", "domestic", "foreign"}
    for f, title, cols in (("mse_monthly.csv", "Monthly moves", ["period", "ticker", "change_pct", "source"]),
                           ("mse_index.csv", "Index and analysis", ["period", "masi_end", "return_pct", "market_cap_pct_gdp", "summary", "source"]),
                           ("mse_weekly_index.csv", "Weekly index 2012-18", ["date", "masi", "domestic", "foreign", "source"])):
        fp = os.path.join(D, "data", f)
        if not os.path.exists(fp): continue
        wx = wb.create_sheet(title); wx.append([c.replace("_", " ").title() for c in cols])
        for r in sorted(csv.DictReader(open(fp, encoding="utf-8")), key=lambda r: r[cols[0]], reverse=True): wx.append([(num(r[c]) if c in NUMC else r[c]) for c in cols])
        fin(wx, [14] + [16] * (len(cols) - 2) + [60])
    wb.save(os.path.join(D, "MSE_history.xlsx"))

def run_mse():
    new, summ = [], []
    for u in MSE_PAGES:
        try: o, s = parse_mse(get(u).decode("utf-8", "ignore"), u); new += o; summ.append(s)
        except Exception as e: print("skip", u, e)
    if not new: print("MSE: no prices parsed"); return
    prices, market = load_csv("mse_history.csv", ("date", "ticker")), load_csv("mse_market.csv", ("date",))
    for r in new: prices[(r["date"], r["ticker"])] = {**prices.get((r["date"], r["ticker"]), {}), **{k: v for k, v in r.items() if v != ""}}
    for s in summ: market[(s["date"],)] = {**market.get((s["date"],), {}), **s}
    save_csv("mse_history.csv", prices, H); save_csv("mse_market.csv", market, M); build_xlsx({k: v for k, v in prices.items()}, {k[0]: v for k, v in market.items()})
    mse = rd("mse.json", {}); latest = max(r["date"] for r in new); ch = False
    for st in mse.get("stocks", []):
        r = next((x for x in new if x["ticker"] == st["t"] and x["date"] == latest), None)
        if r and r["price"] != st.get("price"):
            old = num(st.get("price")) or 0; st["chg"] = r["change_pct"] if r["change_pct"] != "" else (round((r["price"] - old) / old * 100, 2) if old else 0); st["price"] = r["price"]; ch = True
    if ch: mse["updated"] = latest; wr("mse.json", mse)
    print(f"MSE: {len(new)} prices for {latest}, history rows {len(prices)}")

# ---------------- news / official pages -> live.json ----------------
def collect():
    docs = []
    for u in FEEDS:
        try:
            for i in list(ET.fromstring(get(u)).iter("item"))[:25]:
                body = clean(i.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or i.findtext("description") or "")
                try: d = parsedate_to_datetime(i.findtext("pubDate")).date()
                except Exception: d = None
                docs.append((i.findtext("link"), i.findtext("title", "") + ". " + body, d, host(u)))
        except Exception as e: print("skip", u, e)
    for u in PAGES:
        try:
            b = get(u)
            if b[:4] == b"%PDF":
                from pypdf import PdfReader; t = " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(b)).pages)
            else: t = clean(b.decode("utf-8", "ignore"))
            docs.append((u, t, None, host(u)))
        except Exception as e: print("skip", u, e)
    return sorted(docs, key=lambda x: x[2] or TODAY, reverse=True)

def run_news():
    live = rd("live.json", {}); vals = live.setdefault("values", {}); sig = live.get("signals", []); seen = {x["url"] for x in sig}; docs = collect(); found = 0
    def fresh(d): return d is None or (TODAY - d).days <= MAX_AGE_DAYS
    for k, (rx, (lo, hi), fmt) in PATTERNS.items():
        for url, text, d, src in docs:
            m = fresh(d) and re.search(rx, text, re.I)
            n = m and num(next(g for g in m.groups() if g))
            if n is not None and lo <= n <= hi:
                a = (d or TODAY).isoformat()
                if a >= (vals.get(k) or {}).get("as_of", ""):
                    vals[k] = dict(value=fmt.format(f"{n:g}"), sub="", source=src, url=url, as_of=a, quote=text[max(0, m.start() - 40):m.end() + 40])
                    if url not in seen: sig.insert(0, dict(text=f"{LABEL[k]}: {vals[k]['value']}", metric=k, source=src, url=url, time=NOW.isoformat())); seen.add(url)
                    found += 1
                break
    for url, text, d, src in docs:   # total public debt in K trillions
        m = fresh(d) and (re.search(r"public debt[^.]{0,80}?(?:K|MWK|MK)\s?(\d{1,3}(?:\.\d+)?)\s*(?:tn|trillion)", text, re.I) or re.search(r"(?:K|MWK|MK)\s?(\d{1,3}(?:\.\d+)?)\s*(?:tn|trillion)[^.]{0,40}public debt", text, re.I))
        if m and 5 < float(m.group(1)) < 200:
            tn, a, clk = float(m.group(1)), (d or TODAY).isoformat(), live.setdefault("debt_clock", {})
            if a > clk.get("as_of", ""):
                clk.update(base_kwacha=tn * 1e12, base_date=a + "T23:59:59+02:00", as_of=a, note=f"Starts from the latest reported stock (K{tn:g}tn at {a}, via {src}) and adds planned borrowing since. An estimate until the next official report.")
                met = rd("metrics.json", {}); pts = met.setdefault("debt_stock", {}).setdefault("points", [])
                if not pts or a > pts[-1].get("date", ""): pts.append({"date": a, "tn": tn}); met["debt_stock"]["updated"] = a; wr("metrics.json", met)
                found += 1
            break
    for url, text, d, src in docs:
        m = fresh(d) and re.search(r"debt[- ]to[- ]gdp[^.]{0,60}?\b(?:to|at|of)\s+(\d{2,3}(?:\.\d+)?)\s*(?:%|per ?cent)", text, re.I)
        if m and 10 < float(m.group(1)) < 300: live.setdefault("hero_stats", {})["debt_gdp"] = m.group(1) + "%"; break
    live["signals"] = sig[:30]; live["updated"] = NOW.isoformat(); wr("live.json", live); print("news: figures updated", found)

if __name__ == "__main__":
    run_mse(); run_news()
