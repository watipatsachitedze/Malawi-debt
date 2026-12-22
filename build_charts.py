"""Builds data/charts.json: cleaned workbook history + optional backfill + daily tape, with checks."""
import csv, json, os, statistics
from collections import defaultdict

def month_no(m): return int(m[:4]) * 12 + int(m[5:7])

def daily(path, price_col):
    out = defaultdict(lambda: defaultdict(list))
    if os.path.exists(path):
        for r in csv.DictReader(open(path, encoding='utf-8-sig')):
            try: v = float(r[price_col])
            except (ValueError, KeyError, TypeError): continue
            if v > 0: out[r['ticker']][r['date'][:7]].append((r['date'], v))
    return out

base = json.load(open('data/mse_clean_prices.json'))['series']
extra = daily('data/price_backfill.csv', 'close')   # date,ticker,close
tape = daily('data/mse_history.csv', 'price')
out = {}
for t, series in base.items():
    months = {p['date'][:7]: (p['date'], p['value']) for p in series}
    latest, flag = None, None
    for source in (extra, tape):
        for m in sorted(source.get(t, {})):
            rows = sorted(source[t][m])
            values = [v for _, v in rows]
            mid = statistics.median(values)
            last_m = max(months)
            date, value = rows[-1]
            if m <= last_m: continue
            ratio = mid / months[last_m][1]
            if max(values) / min(values) > 1.4: flag = f'{m}: daily prices disagree ({min(values):g} to {max(values):g})'
            elif not 0.25 < ratio < 4: flag = f'{m}: {mid:g} is far from last checked {months[last_m][1]:g}'
            else:
                latest = [date, value]
                if month_no(m) - month_no(last_m) == 1: months[m] = (date, round(mid, 3))   # extend only without gaps
    out[t] = {'points': [list(months[m]) for m in sorted(months)], 'latest': latest, 'flag': flag}
json.dump({'tickers': out}, open('data/charts.json', 'w'), separators=(',', ':'))
for t, d in out.items():
    if d['flag']: print('HELD', t, d['flag'])
