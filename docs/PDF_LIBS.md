# PDF parsing for MSE report backfill

## What the job does
Downloads many Market Performance PDFs from Mondovisione, extracts text, regexes
index returns and per-counter % moves, writes CSVs + `MSE_history.xlsx`.

## Why the old run looked “stuck”
The candidate list included **weekly** files for every week 2012–2018
(~350 periods × several filename variants × 2 hosts). Most 404. Each miss still
hits the network. That can run for a long time even when little is found.

**Default is now monthly/quarterly/annual from 2019 only.**  
Enable weeklies with `INCLUDE_WEEKLY=1` or the Actions checkbox.

## Library comparison (for this workload)

| Library | Speed | Tables | Licence | Fit for us |
|---------|-------|--------|---------|------------|
| **pypdf** | Medium | Weak | BSD | Default — fine for prose MSE reports |
| **PyMuPDF** | Fast | OK | AGPL or commercial | Optional speed-up if you accept AGPL |
| **pdfplumber** | Slow | Excellent | MIT | Overkill; too slow for bulk download loop |
| **pdfminer.six** | Slow | No | MIT | Used under pdfplumber |

MSE monthly reports are mostly narrative + a few figures, not dense ruled tables.
Regex on plain text is enough; we do **not** need pdfplumber.

## In this repo
- `backfill_reports.py` uses **pypdf**, and **PyMuPDF if installed**.
- Actions installs `pypdf` always and tries `pymupdf` optionally.
- Timeout on the workflow is 120 minutes (monthly-only should finish much sooner).
