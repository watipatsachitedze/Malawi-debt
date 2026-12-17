"""Lightweight validation for the Malawi-debt data pipeline.
Run: python tests/test_validation.py
"""
import os, sys, json, csv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

def load_json(name):
    path = os.path.join(ROOT, name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def load_csv_rows(rel):
    path = os.path.join(ROOT, rel)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))

def test_mse_json_has_stocks():
    mse = load_json("mse.json")
    assert mse is not None, "mse.json missing"
    stocks = mse.get("stocks") or []
    assert len(stocks) >= 10, f"expected >=10 stocks, got {len(stocks)}"
    for s in stocks[:5]:
        assert "t" in s and "price" in s, "stock missing ticker or price"

def test_live_json_structure():
    live = load_json("live.json")
    assert live is not None, "live.json missing"
    assert "updated" in live, "live.json missing updated"
    assert isinstance(live.get("values", {}), dict)
    assert isinstance(live.get("signals", []), list)

def test_metrics_json_core():
    met = load_json("metrics.json")
    assert met is not None, "metrics.json missing"
    assert "overview" in met or "debt_stock" in met

def test_mse_history_csv():
    rows = load_csv_rows("data/mse_history.csv")
    if rows:
        assert "date" in rows[0] and "ticker" in rows[0] and "price" in rows[0]
        prices = [float(r["price"]) for r in rows if r.get("price")]
        assert all(p > 0 for p in prices[:50]), "non-positive prices found"

def test_mse_history_schema():
    rows = load_csv_rows("data/mse_history.csv")
    if not rows:
        return
    required = {"date", "ticker", "price"}
    assert required.issubset(set(rows[0].keys())), rows[0].keys()

def test_patterns_compile():
    from update_brain import PATTERNS
    import re
    for k, (rx, bounds, fmt) in PATTERNS.items():
        re.compile(rx)
        assert len(bounds) == 2

def test_parse_mse_official_smoke():
    from update_brain import parse_mse_official
    sample = b"""
    <html><body>
    Updated on: 17/12/26 14:15pm
    <table>
    <tr><th>Symbol</th><th>Open Price</th><th>Close Price</th><th>% Change</th><th>Volume</th></tr>
    <tr><td>AIRTEL</td><td>99.77</td><td>99.73</td><td>-0.04</td><td>458</td></tr>
    <tr><td>NBM</td><td>7999.94</td><td>7999.94</td><td>0</td><td>0</td></tr>
    <tr><td>TNM</td><td>18.06</td><td>18.04</td><td>-0.02</td><td>183088</td></tr>
    </table>
    </body></html>
    """
    out, s = parse_mse_official(sample, "https://www.mse.co.mw/")
    assert len(out) >= 1, f"parser returned nothing: {out}"

if __name__ == "__main__":
    tests = [
        test_mse_json_has_stocks,
        test_live_json_structure,
        test_metrics_json_core,
        test_mse_history_csv,
        test_mse_history_schema,
        test_patterns_compile,
        test_parse_mse_official_smoke,
    ]
    failed = 0
    for t in tests:
        try:
            t()
            print("PASS", t.__name__)
        except Exception as e:
            print("FAIL", t.__name__, "->", e)
            failed += 1
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
