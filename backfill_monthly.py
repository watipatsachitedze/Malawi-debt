"""Monthly MSE PDF backlog (2019+) — independent of weekly crawl and live tape.

Writes:
  data/mse_monthly.csv
  data/mse_index.csv
  MSE_backlog.xlsx   (does NOT touch MSE_history.xlsx)

Resumable: skips periods already present in mse_index.csv.
Run: python backfill_monthly.py
"""
import time, calendar, sys, os
from datetime import date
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

# Start year for monthly backlog (pre-2019 coverage lives in the weekly path)
START_YEAR = int(os.getenv("BACKLOG_START_YEAR", "2019"))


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


def _extract_text(blob: bytes) -> str:
    try:
        import pymupdf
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


def monthly_candidates():
    """Yield (period_label, list_of_filename_candidates) for monthly/quarterly/annual."""
    today = date.today()
    for y in range(START_YEAR, today.year + 1):
        for mth in range(1, 13):
            if date(y, mth, 1) > today:
                break
            n = calendar.month_name[mth]
            yield f"{n} {y}", [
                f"Monthly-Market-Performance-Report-{n}-{y}.pdf",
                f"MSE_Monthly-Market-Performance-Report-{n}-{y}.pdf",
                f"MSE-Monthly-Market-Performance-Report-{n}-{y}.pdf",
            ]
        for q, o in enumerate(["1ST", "2ND", "3RD", "4TH"], 1):
            yield f"Q{q} {y}", [
                f"MSE_{o}-QUARTER-MARKET-PERFORMANCE-REPORT--{y}.pdf",
                f"MSE_{o}_QUARTER_MARKET_PERFORMANCE_REPORT_{y}.pdf",
            ]
        yield f"FY {y}", [
            f"MSE_ANNUAL-MARKET-PERFORMANCE-REPORT--{y}.pdf",
            f"ANNUAL-MARKET-PERFORMANCE-REPORT--{y}.pdf",
        ]


def build_backlog_excel():
    """Write MSE_backlog.xlsx only — never overwrites live MSE_history.xlsx."""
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
            r.get("period"),
            num(r.get("masi_end")),
            num(r.get("return_pct")),
            num(r.get("market_cap_pct_gdp")),
            (r.get("summary") or "")[:200],
            r.get("source", ""),
        ])
    style_header(wi)
    widths(wi, [14, 14, 12, 14, 50, 50])

    # Coverage summary sheet
    ws_cov = wb.create_sheet("Coverage")
    ws_cov.append(["Metric", "Value"])
    ws_cov.append(["Monthly move rows", len(mon)])
    ws_cov.append(["Index periods", len(idx)])
    ws_cov.append(["Distinct tickers", len(tickers)])
    ws_cov.append(["Start year", START_YEAR])
    ws_cov.append(["Generated (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")])
    style_header(ws_cov)
    widths(ws_cov, [24, 40])

    out = os.path.join(D, "MSE_backlog.xlsx")
    wb.save(out)
    print(f"Wrote {out} ({len(mon)} monthly rows, {len(idx)} index periods)")
    return out


if __name__ == "__main__":
    print(f"monthly backlog start  START_YEAR={START_YEAR}")
    mon = load_csv("mse_monthly.csv", ("period", "ticker"))
    idx = load_csv("mse_index.csv", ("period",))
    got = miss = attempted = 0

    for period, names in monthly_candidates():
        if (period,) in idx:
            continue
        attempted += 1
        text, url = None, None
        for nm in names:
            text, url = pdf_text(nm)
            if text:
                break
        if not text:
            miss += 1
            if attempted % 20 == 0:
                print(f"… still going  tried={attempted} found={got} miss={miss}  last={period}")
            continue

        moves, info = parse_report(text)
        idx[(period,)] = dict(period=period, source=url, **info)
        for k, v in moves.items():
            mon[(period, k)] = dict(period=period, ticker=k, change_pct=v, source=url)
        got += 1
        print("ok", period, f"({len(moves)} tickers)")

        if got % 5 == 0:
            save_csv("mse_monthly.csv", mon, ["period", "ticker", "change_pct", "source"])
            save_csv(
                "mse_index.csv",
                idx,
                ["period", "masi_end", "return_pct", "market_cap_pct_gdp", "summary", "source"],
            )

    save_csv("mse_monthly.csv", mon, ["period", "ticker", "change_pct", "source"])
    save_csv(
        "mse_index.csv",
        idx,
        ["period", "masi_end", "return_pct", "market_cap_pct_gdp", "summary", "source"],
    )
    build_backlog_excel()

    print(f"done  found={got} miss={miss} attempted={attempted}  total_index={len(idx)} total_moves={len(mon)}")
    if got == 0 and miss > 30 and len(idx) == 0:
        print("WARNING: almost no monthly PDFs found — Mondovisione may be blocking or names changed")
        sys.exit(1)
