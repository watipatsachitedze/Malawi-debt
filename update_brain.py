"""Malawi Debt 'brain' v2. Reads full articles, official pages and PDFs, asks Claude to extract figures,
verifies each figure against the source text, then updates live.json, mse.json and metrics.json.
Run from the site folder:  ANTHROPIC_API_KEY=... python update_brain.py   (pip install anthropic pypdf)"""
import os, re, io, json, html, hashlib, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone
import anthropic

D = os.getenv("SITE_DIR", ".")
UA = {"User-Agent": "Mozilla/5.0 (malawidebt-brain)"}
# ---- EDIT ME: point these at the exact feeds/pages to watch. Unreachable ones are skipped. ----
FEEDS = ["https://mwnation.com/feed", "https://www.nyasatimes.com/feed", "https://malawi24.com/feed", "https://times.mw/feed"]
PAGES = ["https://www.rbm.mw", "https://www.finance.gov.mw", "https://www.nsomalawi.mw", "https://mse.co.mw"]  # best: exact report / PDF links
SEARCH = ["Malawi forex reserves import cover", "Malawi public debt", "Reserve Bank of Malawi policy rate", "Malawi IMF"]
KW = re.compile(r"debt|reserve|import cover|kwacha|policy rate|inflation|treasury|imf|budget|deficit|masi|share price|exchange rate|gdp|bond", re.I)
KEYS = {"import_cover": "Import cover (months)", "policy_rate": "RBM policy rate", "lombard": "Lombard rate",
        "usd_sell": "USD selling rate (K)", "headline_cpi": "Headline inflation"}

def get(u): return urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=25).read()
def clean(t): return re.sub(r"\s+", " ", html.unescape(re.sub(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", t, flags=re.S))).strip()
def pdf(b):
    from pypdf import PdfReader
    return " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(b)).pages)
norm = lambda t: re.sub(r"\s+", " ", str(t)).replace(",", "").lower()
def rd(f, default):
    try: return json.load(open(os.path.join(D, f), encoding="utf-8"))
    except Exception: return default
def wr(f, o): json.dump(o, open(os.path.join(D, f), "w", encoding="utf-8"), indent=1, ensure_ascii=False)

docs = []
def add(url, title, text, source, date=""):
    docs.append({"url": url, "title": title, "text": text[:3500], "source": source, "date": date})
for u in FEEDS:
    try:
        for i in list(ET.fromstring(get(u)).iter("item"))[:20]:
            body = clean(i.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or i.findtext("description") or "")
            if KW.search(i.findtext("title", "") + body): add(i.findtext("link"), i.findtext("title"), body, urllib.parse.urlparse(u).netloc, i.findtext("pubDate", ""))
    except Exception as e: print("skip", u, e)
for u in PAGES:
    try:
        b = get(u); add(u, u, pdf(b) if b[:4] == b"%PDF" else clean(b.decode("utf-8", "ignore")), urllib.parse.urlparse(u).netloc)
    except Exception as e: print("skip", u, e)
for q in SEARCH:  # Google News: discovery only (headline text)
    try:
        for i in list(ET.fromstring(get("https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:7d") + "&hl=en")).iter("item"))[:6]:
            add(i.findtext("link"), i.findtext("title"), i.findtext("title"), i.findtext("source") or "Google News", i.findtext("pubDate", ""))
    except Exception as e: print("skip search", q, e)

state = rd("brain_state.json", {"seen": []})
for d in docs: d["h"] = hashlib.md5((d["url"] + d["text"][:2000]).encode()).hexdigest()
docs = [d for d in docs if d["h"] not in state["seen"]][:30]       # only new or changed content
if not docs: print("nothing new"); raise SystemExit
live, mse, met = rd("live.json", {}), rd("mse.json", {}), rd("metrics.json", {})
tick = {s["t"]: s.get("price") for s in mse.get("stocks", [])}
last_pt = ((met.get("debt_stock") or {}).get("points") or [{}])[-1]

prompt = f"""Documents:\n{json.dumps([{"doc": i, "source": d["source"], "date": d["date"], "title": d["title"], "text": d["text"]} for i, d in enumerate(docs)], ensure_ascii=False)}
Current: values={json.dumps(live.get("values", {}))} mse_prices={json.dumps(tick)} last_debt_point={json.dumps(last_pt)}
Return ONLY JSON: {{"values": {{<key>: {{"value","sub","number","evidence","doc","as_of"}}}}, "debt_stock": {{"tn","number","evidence","doc","as_of"}} or null, "debt_gdp": {{"value","number","evidence","doc"}} or null, "mse": {{<TICKER>: {{"price","number","evidence","doc","as_of"}}}}, "signals": [{{"text","metric","number","evidence","doc","time"}}]}}
Keys for values: {json.dumps(KEYS)}. "evidence" = an exact quote from that doc's text containing the figure; "number" = the figure exactly as written there; as_of = YYYY-MM-DD the figure refers to.
debt_stock = TOTAL public debt in K trillions from an official or clearly attributed source. mse = latest closing share prices, only tickers in mse_prices.
Rules: only explicit figures that are newer than the current ones. Never guess, estimate, convert or infer. Omit anything uncertain."""
r = anthropic.Anthropic().messages.create(model=os.getenv("MODEL", "claude-sonnet-5-5"), max_tokens=3000, messages=[{"role": "user", "content": prompt}])
out = json.loads(re.search(r"\{.*\}", r.content[0].text, re.S).group(0))

def ok(x):  # the quote must really be in the source, and the number must really be in the quote
    try: d = docs[int(x["doc"])]
    except Exception: return None
    ev = norm(x.get("evidence", ""))
    return d if ev and ev in norm(d["text"] + " " + d["title"]) and norm(x.get("number", "#")) in ev else None
newer = lambda old, new: not old or (new or "") >= old
stamp = lambda d, x: {"source": d["source"], "url": d["url"], "as_of": x.get("as_of") or datetime.now().date().isoformat()}

vals = live.setdefault("values", {})
for k, x in (out.get("values") or {}).items():
    d = ok(x) if k in KEYS else None
    if d and newer((vals.get(k) or {}).get("as_of"), x.get("as_of")): vals[k] = {"value": x["value"], "sub": x.get("sub", ""), **stamp(d, x)}
x = out.get("debt_stock")
if x and (d := ok(x)):
    try:
        tn = float(norm(x["number"]).replace("k", "").replace("tn", "").strip())
        clk = live.setdefault("debt_clock", {})
        if 5 < tn < 200 and newer(clk.get("as_of"), x.get("as_of")):
            a = x.get("as_of") or datetime.now().date().isoformat()
            clk.update(base_kwacha=tn * 1e12, base_date=a + "T23:59:59+02:00", as_of=a,
                       note=f"Starts from the latest official stock (K{tn}tn at {a}, via {d['source']}) and adds planned borrowing since. An estimate until the next official report.")
            pts = met.setdefault("debt_stock", {}).setdefault("points", [])
            if not pts or a > pts[-1].get("date", ""): pts.append({"date": a, "tn": tn}); met["debt_stock"]["updated"] = a; wr("metrics.json", met)
    except ValueError: pass
x = out.get("debt_gdp")
if x and ok(x): live.setdefault("hero_stats", {})["debt_gdp"] = x["value"]
changed = False
for s in mse.get("stocks", []):
    x = (out.get("mse") or {}).get(s["t"])
    if x and (d := ok(x)):
        try: p = float(norm(x["number"]))
        except ValueError: continue
        old = float(s.get("price") or 0)
        if p > 0 and (not old or abs(p - old) / old < 0.4) and p != old:
            s["chg"] = round((p - old) / old * 100, 2) if old else 0; s["price"] = p; changed = True
if changed: mse["updated"] = datetime.now().date().isoformat(); wr("mse.json", mse)
seen = {x["url"] for x in live.get("signals", [])}; sig = []
for x in out.get("signals") or []:
    d = ok(x)
    if d and d["url"] not in seen: sig.append({"text": x["text"], "metric": x.get("metric"), "source": d["source"], "url": d["url"], "time": x.get("time") or datetime.now(timezone.utc).isoformat()})
live["signals"] = (sig + live.get("signals", []))[:30]
live["updated"] = datetime.now(timezone.utc).isoformat()
wr("live.json", live)
state["seen"] = (state["seen"] + [d["h"] for d in docs])[-1500:]; wr("brain_state.json", state)
print(f"docs {len(docs)} | values {list(vals)} | mse updated {changed} | new signals {len(sig)}")
