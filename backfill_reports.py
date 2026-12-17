"""Deep history from the MSE's own PDF reports (mirrored on mondovisione.com). Resumable: safe to re-run.
  monthly / quarterly / annual performance reports (2019 -> now) -> data/mse_monthly.csv (per-share % moves)
                                                                    data/mse_index.csv   (All Share Index, return, market cap % GDP, summary)
  weekly stock news (2012 -> 2018)                                  -> data/mse_weekly_index.csv (All/Domestic/Foreign index each week)
Weekly per-share prices are NOT parsed: the PDF columns come out scrambled, so they would not be trustworthy.
Run:  python backfill_reports.py   (pip install openpyxl pypdf). Check the sites' terms first."""
import time, calendar
from datetime import date, timedelta
from update_brain import *

HOSTS = ["https://mondovisione.com/_assets/files/", "https://m.mondovisione.com/_assets/files/"]
ALIAS = {"STNADARD": "STANDARD", "STANDARD": "STANDARD"}
TOK = r"\b([A-Z]{2,10})\s*\(\s*(-?\d+(?:\.\d+)?)\s*%\s*\)"

def parse_report(t):
    t = re.sub(r"\s+", " ", t); moves = {}
    m = re.search(r"price gains? registered by(.{0,1200}?)(?:were|was) (?:not )?enough to offset (?:a )?share price loss(?:es)? (?:registered )?by(.{0,900}?)resulting", t, re.I)
    if m:
        for sign, part in ((1, m.group(1)), (-1, m.group(2))):
            for k, v in re.findall(TOK, part): moves.setdefault(ALIAS.get(k, k), sign * abs(float(v)))   # old reports print losses without a minus
    else:
        for k, v in re.findall(TOK, t): moves.setdefault(ALIAS.get(k, k), float(v))
    ret = re.search(r"return on index of (-?\d+(?:\.\d+)?)\s*%", t); lvl = re.search(r"to ([\d,]+\.\d+) points registered in", t)
    gdp = re.search(r"capitali[sz]ation as a percentage of GDP was at ([\d.]+)\s*%", t)
    info = dict(masi_end=num(lvl.group(1)) if lvl else "", return_pct=float(ret.group(1)) if ret else "", market_cap_pct_gdp=float(gdp.group(1)) if gdp else "",
                summary=t[max(0, ret.start() - 260):ret.end() + 120] if ret else "")
    return moves, info

def parse_weekly(t):
    d = re.search(r"As On Date:\s*(\d{1,2})/(\d{1,2})/(\d{4})", t); g = lambda n: (re.search(n + r"\s+([\d,]+\.\d+)", t) or [None, ""])[1]
    if not d: return None
    return dict(date=date(int(d.group(3)), int(d.group(2)), int(d.group(1))).isoformat(), masi=num(g("Malawi All Share Index")), domestic=num(g("Domestic Share Index")), foreign=num(g("Foreign Share Index")))

def pdf_text(url):
    for h in HOSTS:
        try:
            b = get(h + url)
            if b[:4] == b"%PDF":
                from pypdf import PdfReader; return PdfReader(io.BytesIO(b)).pages and " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(b)).pages), h + url
        except Exception: pass
        time.sleep(0.6)
    return None, None

def candidates():
    today = date.today()
    for y in range(2019, today.year + 1):
        for mth in range(1, 13):
            if date(y, mth, 1) > today: break
            n = calendar.month_name[mth]; yield "monthly", f"{n} {y}", [f"Monthly-Market-Performance-Report-{n}-{y}.pdf", f"MSE_Monthly-Market-Performance-Report-{n}-{y}.pdf"]
        for q, o in enumerate(["1ST", "2ND", "3RD", "4TH"], 1): yield "monthly", f"Q{q} {y}", [f"MSE_{o}-QUARTER-MARKET-PERFORMANCE-REPORT--{y}.pdf"]
        yield "monthly", f"FY {y}", [f"MSE_ANNUAL-MARKET-PERFORMANCE-REPORT--{y}.pdf", f"ANNUAL-MARKET-PERFORMANCE-REPORT--{y}.pdf"]
    d = date(2012, 1, 6)
    while d <= date(2018, 12, 31):
        n = calendar.month_name[d.month]; ds = f"{d.day:02d}"
        yield "weekly", d.isoformat(), [f"MSE_weekly-{ds}-{n}-{d.year}.pdf", f"MSE_weekly-{ds}-{n.lower()}-{d.year}.pdf", f"MSEweekly-{ds}-{n.lower()}-{d.year}.pdf", f"MSE_weekly-{ds}-{n}-{d.year}.pdf".replace("MSE_", "MSE ")]
        d += timedelta(days=7)

if __name__ == "__main__":
    mon, idx, wk = load_csv("mse_monthly.csv", ("period", "ticker")), load_csv("mse_index.csv", ("period",)), load_csv("mse_weekly_index.csv", ("date",))
    got = miss = 0
    for kind, period, names in candidates():
        if (kind == "monthly" and (period,) in idx) or (kind == "weekly" and (period,) in wk): continue
        text, url = None, None
        for nm in names:
            text, url = pdf_text(nm)
            if text: break
        if not text: miss += 1; continue
        if kind == "monthly":
            moves, info = parse_report(text)
            idx[(period,)] = dict(period=period, source=url, **info)
            for k, v in moves.items(): mon[(period, k)] = dict(period=period, ticker=k, change_pct=v, source=url)
        else:
            w = parse_weekly(text)
            if w: wk[(w["date"],)] = {**w, "source": url}
        got += 1; print("ok", kind, period)
        if got % 20 == 0:
            for f, r, c in (("mse_monthly.csv", mon, ["period", "ticker", "change_pct", "source"]), ("mse_index.csv", idx, ["period", "masi_end", "return_pct", "market_cap_pct_gdp", "summary", "source"]), ("mse_weekly_index.csv", wk, ["date", "masi", "domestic", "foreign", "source"])): save_csv(f, r, c)
    for f, r, c in (("mse_monthly.csv", mon, ["period", "ticker", "change_pct", "source"]), ("mse_index.csv", idx, ["period", "masi_end", "return_pct", "market_cap_pct_gdp", "summary", "source"]), ("mse_weekly_index.csv", wk, ["date", "masi", "domestic", "foreign", "source"])): save_csv(f, r, c)
    build_xlsx(load_csv("mse_history.csv", ("date", "ticker")), {k[0]: v for k, v in load_csv("mse_market.csv", ("date",)).items()})
    print(f"reports found {got}, not found {miss}")
