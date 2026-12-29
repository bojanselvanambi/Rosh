"""Render a self-contained decade report from a completed run."""
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import fmean
import sys

from research import interval
from lab import write_csv, save


def rows(path):
    with path.open() as f:
        yield from csv.DictReader(f)


def confidence(day_groups, cfg):
    values = [fmean(v) for v in day_groups.values()]
    if not values:
        return None
    return dict(mean=fmean(values), interval=interval(values,cfg), dates=len(values))


def audit(folder,label,days,issues,cfg):
    by_day = defaultdict(list)
    peers = defaultdict(list)
    clean = defaultdict(list)
    live = defaultdict(list)
    dates = {d:i for i,d in enumerate(days)}
    flagged = set()
    for day, symbol in issues:
        i = dates[day]
        for prior in days[max(0,i-cfg["hold"]):i+1]:
            flagged.add((prior,symbol))
    for p in rows(folder/f"{label}_pairs.csv"):
        if not p["lift"]:
            continue
        d = p["day"]
        by_day[d].append(float(p["flow"]))
        peers[d].append(float(p["peer"]))
        if p["status"]==p["peer_status"]=="closed":
            live[d].append(float(p["lift"]))
            if (d,p["symbol"]) not in flagged and (d,p["control"]) not in flagged:
                clean[d].append(float(p["lift"]))
    fees = cfg["fees"]
    dp = buy_value = sell_value = execution = 0
    open_names = {}
    hits = []
    prior = None
    alerts = defaultdict(dict)
    for (day,name), reason in issues.items():
        alerts[day][name] = reason
    for order in rows(folder/f"{label}_orders.csv"):
        d = order["day"]
        if d != prior:
            for day in days[(dates[prior]+1 if prior else 0):dates[d]+1]:
                for name in open_names.values():
                    if name in alerts[day]:
                        hits.append([day,name,alerts[day][name]])
            prior = d
        if order["side"] not in ("BUY","SELL"):
            continue
        rate = next(f for f in reversed(fees) if f["from"] <= d)
        value = float(order["shares"]) * float(order["proxy_price"])
        execution += value*(rate["half_spread_bps"]+rate["slippage_bps"])/10000
        if order["side"] == "BUY":
            open_names[order["id"]] = order["symbol"]
            buy_value += value
        else:
            del open_names[order["id"]]
            sell_value += value
            dp += rate["dp_rupees"]
    write_csv(folder/f"{label}_exposure_reviews.csv",hits,["day","symbol","reason"])
    return dict(signal_ticket=confidence(by_day,cfg),peer_ticket=confidence(peers,cfg),
                on_time=confidence(live,cfg),filtered=confidence(clean,cfg),
                reviews=len(hits),dp=dp,execution=execution,bought=buy_value,sold=sell_value)


def report(folder):
    obj = json.loads((folder/"results.json").read_text())
    manifest = json.loads((folder/"manifest.json").read_text())
    cfg = manifest["signature"]["rules"]
    issues = {(r["day"],r["symbol"]):r["reason"] for r in rows(folder/"issues.csv")
              if r["reason"].startswith("review")}
    curves = {}
    audits = {}
    for label in ("base","proxy"):
        audits[label] = audit(folder,label,manifest["calendar"],issues,cfg)
        curves[label] = {}
        for name in ("Flow","Volume","Gross","ChargesOnly","DoubleFriction"):
            track = list(rows(folder/f"{label}_{name}.csv"))
            curves[label][name] = [float(r["nav"])/cfg["capital"]-1 for r in track]
        curves[label]["Index"] = [float(r["benchmark"]) for r in track]
    obj.update(audit=audits,dates=[r["day"] for r in track],curves=curves)
    save(folder/"audit.json",audits)
    html = Path("decade.html").read_text()
    payload = json.dumps(obj,allow_nan=False,separators=(",", ":")).replace("<","\\u003c")
    (folder/"index.html").write_text(html.replace("/*RESULTS*/",payload))
    print(folder/"index.html")


if __name__=="__main__":
    report(Path(sys.argv[1]))
