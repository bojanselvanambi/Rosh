"""Ten-year retrospective. No broker or paper-trial promotion path."""
import csv
import json
import shutil
import subprocess
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import fmean

from history import STAGE, calendar, SECTORS
from decade_report import report
from lab import build, digest, save, signature, validate_config, write_csv
from market import IST
from research import summarize
from simulation import LEDGER, features, load, replay, study
from warehouse import query, SCHEMA


def index_file(out):
    with (STAGE/"indices.tsv").open() as f, out.open("w") as dest:
        print("Market", *(x.replace(" ", "_") for x in SECTORS), file=dest)
        for line in f:
            day, previous, close, *prices = line.split()
            if len(prices) != len(SECTORS):
                raise ValueError(f"Missing factor on {day}")
            print(day, close, *prices, file=dest)


def make_features(cfg, folder, days):
    source = STAGE/"bars.tsv"
    with source.open("rb") as f:
        query(f"SELECT * FROM file('stdin', TSV, '{SCHEMA}') ORDER BY day,id FORMAT Parquet",
              folder/"market.parquet", f)
    with (folder/"market.parquet").open("rb") as f:
        query("""SELECT day, count() AS equities, uniqExact(id) AS ids,
              countIf(delivery < 0) AS bad_delivery, countIf(split != 1) AS splits_and_bonuses,
              countIf(dividend > 0) AS distributions, any(benchmark) AS nifty500
              FROM file('stdin', Parquet) GROUP BY day ORDER BY day FORMAT CSVWithNames""",
              folder/"coverage.csv", f)
    with (folder/"coverage.csv").open() as f:
        coverage = list(csv.DictReader(f))
    if [r["day"] for r in coverage] != days or any(r["ids"] != r["equities"] for r in coverage):
        raise ValueError("Check calendar and duplicate observations")
    index_file(folder/"factors.txt")
    with tempfile.TemporaryDirectory() as temp:
        local = Path(temp)/"market.tsv"
        with (folder/"market.parquet").open("rb") as f:
            query("SELECT * FROM file('stdin', Parquet) ORDER BY day,id FORMAT TSV", local, f)
        for label in ("base","proxy"):
            print("Building",label,"features",flush=True)
            args = ["./flow", str(cfg["warmup"]), str(cfg["universe"])]
            if label == "proxy":
                args.append(folder/"factors.txt")
            with local.open("rb") as inp, (Path(temp)/"signals").open("wb") as out:
                subprocess.run(args,stdin=inp,stdout=out,check=True)
            shutil.copyfile(Path(temp)/"signals", folder/(label+".tsv"))


def metrics(curve, ledger, positions, cfg, bars):
    initial = cfg["capital"]
    last = curve[-1]
    costs = sum(x[6] for x in ledger)
    held = sum(p.qty*p.mark for p in positions.values())
    stale = sum(p.qty*p.mark for k,p in positions.items() if k not in bars[last["day"]])
    realized = sum(x[7] for x in ledger if x[3]=="SELL")
    open_gain = sum(p.qty*p.mark + p.dividends - p.basis for p in positions.values())
    if abs(initial + realized + open_gain - last["nav"]) > .01:
        raise ValueError("Cash and trade records disagree")
    counts = Counter(x[3] for x in ledger)
    return dict(end_nav=last["nav"], net_return=last["nav"]/initial-1,
                worst_drawdown=min(r["drawdown"] for r in curve), costs=costs, orders=counts,
                open_value=held, stale_value=stale, stale_dates=sum(r["stale"]>0 for r in curve),
                mean_invested=fmean(1-r["cash"]/r["nav"] for r in curve), index_return=last["benchmark"])


def years(cfg, paths, pairs):
    rows = []
    prev = dict.fromkeys(paths, cfg["capital"])
    prior_index = 1.
    for year in sorted({r["day"][:4] for r in paths["Flow"]}):
        out = dict(year=year)
        for name, path in paths.items():
            last = next(r for r in reversed(path) if r["day"].startswith(year))
            out[name] = last["nav"]/prev[name]-1
            prev[name] = last["nav"]
        out["Nifty500"] = (1+last["benchmark"])/prior_index-1
        prior_index = 1+last["benchmark"]
        events = [r for r in pairs if r["day"].startswith(year)]
        report = summarize(events,cfg)
        out.update(dates=report["days"], pairs=report["pairs"], lift=report["lift"])
        rows.append(out)
    return rows


def run_portfolios(folder, cfg, dates, bars, signals, label):
    summary = {}
    tracks = {}
    zero = {**cfg, "fees":[{k: v if k=="from" else 0 for k,v in fee.items()} for fee in cfg["fees"]]}
    scenarios = [("Flow",cfg,1), ("Volume",cfg,1), ("Gross",zero,1),
                 ("ChargesOnly",cfg,0), ("DoubleFriction",cfg,2)]
    for name, settings, stress in scenarios:
        strategy = "Volume" if name=="Volume" else "Flow"
        curve, ledger, positions = replay(settings,bars,dates,signals,strategy,stress)
        tracks[name] = curve
        summary[name] = metrics(curve,ledger,positions,cfg,bars)
        if name == "Flow":
            write_csv(folder/f"{label}_orders.csv",ledger,LEDGER)
            write_csv(folder/f"{label}_open.csv",[dict(id=k,**vars(p)) for k,p in positions.items()])
        write_csv(folder/f"{label}_{name}.csv",curve)
        print(label, name, round(curve[-1]["nav"],2),flush=True)
    return summary, tracks


def evaluate(folder, cfg, dates, bars, label):
    signals = features(folder/f"{label}.tsv")
    validation = [day for day in dates if cfg["holdout"] <= day <= cfg["validation_end"]]
    # End the second fold before data already seen in the original pilot.
    folds = [d for d in dates if d <= cfg["validation_end"]]
    later = [d for d in dates if d > cfg["validation_end"]]
    pairs = study(cfg,bars,folds,signals) + study(cfg,bars,later,signals)
    for p in pairs:
        if p["day"] > cfg["validation_end"]:
            p["fold"] = "seen-year"
    write_csv(folder/f"{label}_pairs.csv",pairs)
    summary, paths = run_portfolios(folder,cfg,dates,bars,signals,label)
    summary["matched"] = summarize(pairs,cfg)
    summary["annual"] = years(cfg,paths,pairs)
    write_csv(folder/f"{label}_annual.csv",summary["annual"])
    summary["signals"] = sum(r["signal"]=="1" for d in dates for r in signals[d].values())
    summary["empty_dates"] = [d for d in dates if not signals[d]]
    summary["regimes"] = {g:summarize([r for r in pairs if r["regime"]==g],cfg)
                          for g in ("up","flat/down")}
    summary["validation"] = summarize([r for r in pairs if r["fold"]=="holdout"],cfg)
    for name in ("Flow","Volume"):
        curve, ledger, positions = replay(cfg,bars,validation,signals,name)
        summary["validation"][name] = metrics(curve, ledger, positions, cfg,bars)
    summary["validation"]["double"] = summarize(study(cfg,bars,validation,signals,2),cfg)
    return summary


def run(folder):
    cfg = json.loads(Path("decade.json").read_text())
    validate_config(cfg)
    days = calendar()
    if days[-1] != cfg["end"]:
        raise ValueError("Archive ends on unexpected session")
    dates = [day for day in days if day >= cfg["start"]]
    with (STAGE/"issues.csv").open() as f:
        issues = list(csv.DictReader(f))
    if any(x["reason"].startswith("index discontinuity") for x in issues):
        raise ValueError("Reconcile index history before evaluating")
    manifest = dict(signature=signature(cfg),calendar=days,reference=digest("reference.csv"),
                    inputs={str(p):digest(p) for p in (STAGE/"bars.tsv", STAGE/"indices.tsv",
                             Path("decade.py"),Path("archive.py"),Path("history.py"))})
    save(folder/"manifest.json",manifest)
    shutil.copyfile(STAGE/"issues.csv",folder/"issues.csv")
    make_features(cfg,folder,days)
    bars = load(STAGE/"bars.tsv",dates)
    result = dict(start=dates[0],end=dates[-1],sessions=len(dates),warmup=len(days)-len(dates),
                  reviews=sum(r["reason"].startswith("review action") for r in issues),
                  missing_delivery=sum("delivery" in r["reason"] for r in issues))
    for label in ("base","proxy"):
        result[label] = evaluate(folder,cfg,dates,bars,label)
        save(folder/"results.json",result)
    report(folder)


if __name__ == "__main__":
    build()
    root = Path("runs/decade")
    root.mkdir(parents=True,exist_ok=True)
    folder = root/datetime.now(IST).strftime("%Y%m%d-%H%M%S")
    folder.mkdir()
    print(folder,flush=True)
    run(folder)
