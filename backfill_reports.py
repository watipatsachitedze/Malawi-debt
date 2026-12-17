"""Deep history from MSE PDF reports (Mondovisione + official mirrors).
Resumable: safe to re-run.

DEFAULT (fast enough for Actions): monthly + quarterly + annual from 2019 only.
Set INCLUDE_WEEKLY=1 to also crawl weekly index PDFs 2012-2018 (much slower).

Outputs:
  data/mse_monthly.csv      per-counter % moves by month/quarter/year
  data/mse_index.csv        MASI level, return, market-cap % GDP, summary
  data/mse_weekly_index.csv weekly All/Domestic/Foreign index 2012-2018 (if enabled)
  MSE_history.xlsx          multi-sheet workbook

PDF text extraction: pypdf (BSD, pure Python). For speed on large runs you can
optionally `pip install pymupdf` — the script will use it when available.
Do NOT use pdfplumber here (too slow for bulk HTTP+extract).

Run:  python backfill_reports.py
      INCLUDE_WEEKLY=1 python backfill_reports.py
"""
import time, calendar, sys, os
from datetime import date, timedelta
from update_brain import *

HOSTS = [
    "https://mondovisione.com/_assets/files/",
    "https://m.mondovisione.com/_assets/files/",
]
ALIAS = {
    "STNADARD": "STANDARD", "STANDARD": "STANDARD",
    "FDH": "FDHB", "FDH BANK": "FDHB",
}
TOK = r"\b([A-Z]{2,10})\s*\(\s*(-?\d+(?:\.\d+)?)\s*%\s*\)"
INCLUDE_WEEKLY = os.getenv("INCLUDE_WEEKLY", "").strip() in ("1", "true", "yes")

def parse_report(t):
    t = re.sub(r"\s+", " ", t)
    moves = {}
    m = re.search(
        r"price gains? registered by(.{0,1400}?)(?:were|was) (?:not )?enough to offset "
        r"(?:a )?share price loss(?:es)? (?:registered )?by(.{0,1000}?)resulting",
        t, re.I,
    )
    if m:
        for sign, part in ((1, m.group(1)), (-1, m.group(2))):
            for k, v in re.findall(TOK, part):
                moves.setdefault(ALIAS.get(k, k), sign * abs(float(v)))
    else:
        for k, v in re.findall(TOK, t):
            moves.setdefault(ALIAS.get(k, k), float(v))
    ret = re.search(r"return on index of (-?\d+(?:\.\d+)?)\s*%", t)
    lvl = re.search(r"to ([\d,]+\.\d+) points registered in", t)
    gdp = re.search(r"capitali[sz]ation as a percentage of GDP was at ([\d.]+)\s*%", t)
    if not lvl:
        lvl = re.search(r"MASI[^.]{0,40}?([\d,]+\.\d+)\s*points", t, re.I)
    info = dict(
        masi_end=num(lvl.group(1)) if lvl else "",
        return_pct=float(ret.group(1)) if ret else "",
        market_cap_pct_gdp=float(gdp.group(1)) if gdp else "",
        summary=t[max(0, (ret.start() if ret else 0) - 260):(ret.end() if ret else 200) + 120],
    )
    return moves, info

def parse_weekly(t):
    d = re.search(r"As On Date:\s*(\d{1,2})/(\d{1,2})/(\d{4})", t)
    g = lambda n: (re.search(n + r"\s+([\d,]+\.\d+)", t) or [None, ""])[1]
    if not d:
        return None
    return dict(
        date=date(int(d.group(3)), int(d.group(2)), int(d.group(1))).isoformat(),
        masi=num(g("Malawi All Share Index")),
        domestic=num(g("Domestic Share Index")),
        foreign=num(g("Foreign Share Index")),
    )

def _extract_text(blob: bytes) -> str:
    """Prefer PyMuPDF when installed (fast); else pypdf."""
    try:
        import pymupdf  # optional
        doc = pymupdf.open(stream=blob, filetype="pdf")
        try:
            return " ".join((page.get_text() or "") for page in doc)
        finally:
            doc.close()
    except Exception:
        pass
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(blob))
    return " ".join((p.extract_text() or "") for p in reader.pages)

def pdf_text(name):
    for h in HOSTS:
        try:
            b = get(h + name, timeout=12)
            if not b or b[:4] != b"%PDF":
                continue
            text = _extract_text(b)
            if text and text.strip():
                return text, h + name
        except Exception:
            pass
        time.sleep(0.25)
    return None, None

def candidates():
    today = date.today()
    for y in range(2019, today.year + 1):
        for mth in range(1, 13):
            if date(y, mth, 1) > today:
                break
            n = calendar.month_name[mth]
            yield "monthly", f"{n} {y}", [
                f"Monthly-Market-Performance-Report-{n}-{y}.pdf",
                f"MSE_Monthly-Market-Performance-Report-{n}-{y}.pdf",
                f"MSE-Monthly-Market-Performance-Report-{n}-{y}.pdf",
            ]
        for q, o in enumerate(["1ST", "2ND", "3RD", "4TH"], 1):
            yield "monthly", f"Q{q} {y}", [
                f"MSE_{o}-QUARTER-MARKET-PERFORMANCE-REPORT--{y}.pdf",
                f"MSE_{o}_QUARTER_MARKET_PERFORMANCE_REPORT_{y}.pdf",
            ]
        yield "monthly", f"FY {y}", [
            f"MSE_ANNUAL-MARKET-PERFORMANCE-REPORT--{y}.pdf",
            f"ANNUAL-MARKET-PERFORMANCE-REPORT--{y}.pdf",
        ]
    if not INCLUDE_WEEKLY:
        return
    d = date(2012, 1, 6)
    while d <= date(2018, 12, 31):
        n = calendar.month_name[d.month]
        ds = f"{d.day:02d}"
        yield "weekly", d.isoformat(), [
            f"MSE_weekly-{ds}-{n}-{d.year}.pdf",
            f"MSE_weekly-{ds}-{n.lower()}-{d.year}.pdf",
        ]
        d += timedelta(days=7)

def build_historical_excel():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    def style_header(ws):
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="D93025")
        ws.freeze_panes = "B2"
        try:
            ws.auto_filter.ref = ws.dimensions
        except Exception:
            pass
    def widths(ws, ws_list):
        for i, w in enumerate(ws_list, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

    mon = load_csv("mse_monthly.csv", ("period", "ticker"))
    ws = wb.active
    ws.title = "Monthly % moves"
    ws.append(["Period", "Ticker", "Change %", "Source"])
    for k in sorted(mon, reverse=True):
        r = mon[k]
        ws.append([r.get("period"), r.get("ticker"), num(r.get("change_pct")), r.get("source", "")])
    style_header(ws)
    widths(ws, [16, 12, 12, 60])

    periods = sorted({r["period"] for r in mon.values()}, reverse=True)
    tickers = sorted({r["ticker"] for r in mon.values()})
    if periods and tickers:
        wp = wb.create_sheet("Monthly pivot")
        wp.append(["Period"] + tickers)
        for p in periods:
            row = [p]
            for t in tickers:
                r = mon.get((p, t))
                row.append(num(r["change_pct"]) if r else None)
            wp.append(row)
        style_header(wp)
        widths(wp, [16] + [11] * len(tickers))

    idx = load_csv("mse_index.csv", ("period",))
    wi = wb.create_sheet("Index (MASI)")
    wi.append(["Period", "MASI end", "Return %", "Mkt cap % GDP", "Summary", "Source"])
    for k in sorted(idx, reverse=True):
        r = idx[k]
        wi.append([
            r.get("period"), num(r.get("masi_end")), num(r.get("return_pct")),
            num(r.get("market_cap_pct_gdp")), (r.get("summary") or "")[:200], r.get("source", ""),
        ])
    style_header(wi)
    widths(wi, [14, 14, 12, 14, 50, 50])

    wk = load_csv("mse_weekly_index.csv", ("date",))
    ww = wb.create_sheet("Weekly index 2012-18")
    ww.append(["Date", "MASI", "Domestic", "Foreign", "Source"])
    for k in sorted(wk):
        r = wk[k]
        ww.append([r.get("date"), num(r.get("masi")), num(r.get("domestic")), num(r.get("foreign")), r.get("source", "")])
    style_header(ww)
    widths(ww, [12, 12, 12, 12, 50])

    prices = load_csv("mse_history.csv", ("date", "ticker"))
    if prices:
        wd = wb.create_sheet("Recent daily closes")
        days = sorted({r["date"] for r in prices.values()}, reverse=True)[:90]
        ticks = sorted({r["ticker"] for r in prices.values()})
        wd.append(["Date"] + ticks)
        for day in days:
            wd.append([day] + [num(prices[(day, t)]["price"]) if (day, t) in prices else None for t in ticks])
        style_header(wd)
        widths(wd, [12] + [11] * len(ticks))

    out = os.path.join(D, "MSE_history.xlsx")
    wb.save(out)
    print(f"Wrote {out} ({len(mon)} monthly rows, {len(idx)} index periods, {len(wk)} weekly points)")
    return out

if __name__ == "__main__":
    print(f"backfill start  INCLUDE_WEEKLY={INCLUDE_WEEKLY}")
    mon = load_csv("mse_monthly.csv", ("period", "ticker"))
    idx = load_csv("mse_index.csv", ("period",))
    wk = load_csv("mse_weekly_index.csv", ("date",))
    got = miss = attempted = 0
    for kind, period, names in candidates():
        if (kind == "monthly" and (period,) in idx) or (kind == "weekly" and (period,) in wk):
            continue
        attempted += 1
        text, url = None, None
        for nm in names:
            text, url = pdf_text(nm)
            if text:
                break
        if not text:
            miss += 1
            if attempted % 25 == 0:
                print(f"… still going  tried={attempted} found={got} miss={miss}  last={period}")
            continue
        if kind == "monthly":
            moves, info = parse_report(text)
            idx[(period,)] = dict(period=period, source=url, **info)
            for k, v in moves.items():
                mon[(period, k)] = dict(period=period, ticker=k, change_pct=v, source=url)
        else:
            w = parse_weekly(text)
            if w:
                wk[(w["date"],)] = {**w, "source": url}
        got += 1
        print("ok", kind, period)
        if got % 10 == 0:
            for f, r, c in (
                ("mse_monthly.csv", mon, ["period", "ticker", "change_pct", "source"]),
                ("mse_index.csv", idx, ["period", "masi_end", "return_pct", "market_cap_pct_gdp", "summary", "source"]),
                ("mse_weekly_index.csv", wk, ["date", "masi", "domestic", "foreign", "source"]),
            ):
                save_csv(f, r, c)
    for f, r, c in (
        ("mse_monthly.csv", mon, ["period", "ticker", "change_pct", "source"]),
        ("mse_index.csv", idx, ["period", "masi_end", "return_pct", "market_cap_pct_gdp", "summary", "source"]),
        ("mse_weekly_index.csv", wk, ["date", "masi", "domestic", "foreign", "source"]),
    ):
        save_csv(f, r, c)
    build_historical_excel()
    try:
        build_xlsx(
            load_csv("mse_history.csv", ("date", "ticker")),
            {k[0]: v for k, v in load_csv("mse_market.csv", ("date",)).items()},
        )
    except Exception as e:
        print("daily xlsx refresh skipped:", e)
    print(f"done  found={got} miss={miss} attempted={attempted}")
    if got == 0 and miss > 40:
        print("WARNING: almost no PDFs found — Mondovisione may be blocking or names changed")
        sys.exit(1)
