"""Writes current values into index.html so they show before scripts run."""
import json, re, time, datetime as dt

c = json.load(open("config.json"))
d = c["debt"]
rate = d["annual_borrowing_kwacha"] / 31536000
total = d["base_kwacha"] + (time.time() - dt.datetime.fromisoformat(d["base_date"]).timestamp()) * rate
values = {
    "debtClock": f"{total/1e12:.6f}",
    "baseTn": f"K{d['base_kwacha']/1e12:.2f}tn",
    "perSecond": f"K{round(rate):,}",
    "perDay": f"K{rate*86400/1e9:.1f}bn",
    "perPerson": f"K{total/c['population']/1e6:.3f}m",
    "population": f"{c['population']/1e6:g}m",
    "debtGdp": f"{c['debt_gdp_pct']:g}%",
    "interestShare": f"{c['interest_share_pct']:g}%",
    "borrowingTn": f"K{d['annual_borrowing_kwacha']/1e12:.2f}tn",
}
html = open("index.html", encoding="utf-8").read()
for key, v in values.items():
    html = re.sub(rf'(<(\w+)[^<>]*data-bind="{key}"[^<>]*>)[^<]*(</\2>)', lambda m: m[1] + v + m[3], html)
open("index.html", "w", encoding="utf-8").write(html)
