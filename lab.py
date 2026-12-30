"""FLOW-001 command line. Run from the project root in Ubuntu."""
import argparse
import csv
import fcntl
import hashlib
import json
import os
from datetime import datetime, date
from calendar import monthrange
from pathlib import Path
import shutil
import subprocess
import tempfile

import market
from research import analyse
from setup import ZIG, CLICKHOUSE, setup
from simulation import LEDGER, features, load, replay
from warehouse import prepare


def digest(file):
    with Path(file).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build():
    if not CLICKHOUSE.exists() or not ZIG.exists():
        setup()
    binary = Path("flow")
    if not binary.exists() or binary.stat().st_mtime < Path("engine.cpp").stat().st_mtime:
        subprocess.run([ZIG, "c++", "-std=c++20", "-O2", "-Wall", "-Wextra",
                        "engine.cpp", "-o", "flow.new"], check=True)
        Path("flow.new").replace(binary)


def write_csv(path, rows, header=None):
    with path.open("w") as f:
        if header:
            out = csv.writer(f)
            out.writerow(header)
            out.writerows(rows)
        elif rows:
            out = csv.DictWriter(f, fieldnames=rows[0].keys())
            out.writeheader()
            out.writerows(rows)


def save(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False))


def signature(cfg):
    files = ["engine.cpp", "warehouse.py", "simulation.py", "market.py", "research.py", "lab.py", "setup.py"]
    return dict(rules=cfg, code={name: digest(name) for name in files})


def snapshot(days, cfg, folder):
    data = prepare(days, folder)
    with tempfile.TemporaryFile() as source, (folder / "features.tsv").open("wb") as target:
        with data.open("rb") as f:
            shutil.copyfileobj(f, source)
        source.seek(0)
        subprocess.run(["./flow", str(cfg["warmup"]), str(cfg["universe"])],
                       stdin=source, stdout=target, check=True)
    signals = features(folder / "features.tsv")
    dates = [d for d in days[cfg["warmup"]:] if d >= cfg["start"]]
    if not dates or not signals:
        raise ValueError("Insufficient sessions after history and start filters")
    bars = load(data, dates)
    save(folder / "manifest.json", dict(signature=signature(cfg), calendar=days,
         reference=digest("reference.csv"), bars=digest(data), signals=digest(folder / "features.tsv"),
         created=datetime.now(market.IST).isoformat()))
    return dates, bars, signals


def output(folder, mode, cfg, dates, bars, signals):
    summary, curves, ledger, positions, pairs = analyse(cfg, bars, dates, signals)
    if mode != "holdout":
        summary["reasons"].append("Exploratory replay")
    with (folder / "exclusions.csv").open() as f:
        issues = list(csv.DictReader(f))
    reviews = [x for x in issues if x["reason"].startswith("review action")]
    if reviews:
        summary["reasons"].append(f"{len(reviews)} corporate actions require review")
    summary["quality_flags"] = len(issues)
    summary["mode"] = mode
    summary["signal_count"] = sum(r["signal"] == "1" for d in dates for r in signals[d].values())
    save(folder / "summary.json", summary)
    write_csv(folder / "pairs.csv", pairs, None if pairs else
              ["day","fold","regime","symbol","control","overnight","flow","peer","lift","status","peer_status","event"])
    write_csv(folder / "orders.csv", ledger, LEDGER)
    write_csv(folder / "positions.csv", [dict(id=k, **vars(v)) for k, v in positions.items()])
    for name, path in curves.items():
        write_csv(folder / (name + ".csv"), path)
    data = dict(summary=summary, curves=curves, cfg=cfg, orders=ledger, fields=LEDGER,
                signals={d: list(signals[d].values()) for d in dates})
    html = Path("dashboard.html").read_text()
    payload = json.dumps(data, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    (folder / "index.html").write_text(html.replace("/*REPORT*/", payload))
    print(f"{len(dates)} evaluation sessions, {summary['signal_count']} flags")
    print("Paper gate:", ", ".join(summary["reasons"]) or "eligible for manual review")


def review_date(start):
    d = date.fromisoformat(start)
    year, month = divmod(d.month + 2, 12)
    year += d.year
    return date(year, month + 1, min(d.day, monthrange(year, month + 1)[1])).isoformat()


def paper_day(folder, history, days, cfg, bars, signals, today):
    """Reconstruct only from sealed daily candidate lists. Never fill a backdated order."""
    previous = sorted(p.name for p in history.glob("????-??-??") if p.is_dir())
    if previous and days[days.index(previous[0]):] != previous + [today]:
        raise ValueError("Missing or reordered paper sessions. Review before continuing.")
    frozen = {}
    for d in previous:
        record = json.loads((history / d / "sealed.json").read_text())
        if record["signature"] != signature(cfg):
            raise ValueError("Rules or engine changed during paper trial")
        frozen[d] = record["signals"]
        if record["market"] != day_hash(bars[d]):
            raise ValueError("A past paper bar changed. Review the original snapshot.")
        if record["signals"] != signals[d]:
            raise ValueError("Prior paper candidates changed")
    if any(r["sector"] == "UNKNOWN" for r in signals[today].values()):
        raise ValueError("Missing point-in-time sector records")
    trial = previous + [today]
    paper_cfg = {**cfg, "start": trial[0]}
    curve, ledger, positions = replay(paper_cfg, bars, trial, frozen)
    save(folder / "sealed.json", dict(signature=signature(cfg), signals=signals[today],
         review_after=review_date(trial[0]),
         market=day_hash(bars[today]), timestamp=datetime.now(market.IST).isoformat()))
    write_csv(folder / "paper.csv", ledger, LEDGER)
    write_csv(folder / "nav.csv", curve)
    write_csv(folder / "open.csv", [dict(id=k, **vars(v)) for k,v in positions.items()])
    write_csv(folder / "next.csv", [r for k, r in signals[today].items()
                                   if r["signal"] == "1" and k not in positions])
    print("Paper trial began", trial[0], "| earliest review", review_date(trial[0]),
          "|", len(trial), "sessions | simulated NAV", round(curve[-1]["nav"], 2))


def day_hash(bars):
    return hashlib.sha256(json.dumps(bars, sort_keys=True).encode()).hexdigest()


def validate_config(cfg):
    if cfg["start"] >= cfg["holdout"] or cfg["warmup"] < 60 or cfg["hold"] != 5:
        raise ValueError("Invalid dates, warmup or holding period")
    if any(not 0 < cfg[k] <= 1 for k in ("daily_cap", "sector_cap", "stock_cap", "participation")):
        raise ValueError("Invalid capital limits")
    if min(cfg["block_days"], cfg["bootstrap_draws"], cfg["universe"], cfg["capital"], cfg["minimum_days"]) < 1:
        raise ValueError("Invalid experiment parameters")
    dates = [f["from"] for f in cfg["fees"]]
    if not dates or dates != sorted(set(dates)):
        raise ValueError("Fee schedules must be unique and ascending")
    for d in dates + [cfg["start"], cfg["holdout"]]:
        date.fromisoformat(d)
    for fee in cfg["fees"]:
        if any(v < 0 for k, v in fee.items() if k != "from"):
            raise ValueError("Negative fees")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["sample", "explore", "freeze", "holdout", "paper", "build"])
    parser.add_argument("--calendar", default="sessions.txt")
    parser.add_argument("--rules", default="rules.json")
    parser.add_argument("--name", default="trial")
    args = parser.parse_args()
    if args.mode == "paper":
        parser.error("Paper promotion disabled on the v2 research branch. See PROTOCOL.md")
    if not args.name.replace("-", "").isalnum():
        raise ValueError("Use a short alphanumeric experiment name")
    build()
    if args.mode == "build":
        return
    cfg = json.loads(Path(args.rules).read_text())
    validate_config(cfg)
    days = list(market.sample_calendar()) if args.mode == "sample" else market.sessions(args.calendar)
    experiment_calendar = days
    root = Path("runs") / ("pilot" if args.mode == "sample" else args.name)
    root.mkdir(exist_ok=True, parents=True)
    stamp = datetime.now(market.IST)
    today = stamp.date().isoformat()
    target = root / args.mode
    if args.mode in ("sample", "explore"):
        target = root / stamp.strftime("%Y%m%d-%H%M%S")
    if args.mode == "freeze":
        if not any(cfg["start"] <= d < cfg["holdout"] for d in days) or days[-1] < cfg["holdout"]:
            raise ValueError("Supply the entire calendar including the planned holdout")
        days = [d for d in days if d < cfg["holdout"]]
    if args.mode == "holdout":
        lock = json.loads((root / "freeze" / "manifest.json").read_text())
        if (lock["signature"] != signature(cfg) or days != lock["planned_calendar"]
                or lock["reference"] != digest("reference.csv") or days[-1] < cfg["holdout"]):
            raise ValueError("Frozen configuration, reference data or calendar mismatch")
    if args.mode == "paper":
        result = json.loads((root / "holdout" / "summary.json").read_text())
        lock = json.loads((root / "holdout" / "manifest.json").read_text())
        if result["reasons"] or lock["signature"] != signature(cfg):
            raise ValueError("Paper trial blocked by holdout checks or changed rules")
        if days[:len(lock["calendar"])] != lock["calendar"] or today <= lock["calendar"][-1]:
            raise ValueError("Trial must follow a completed holdout")
        if days[-1] != today or stamp.hour < 16:
            raise ValueError("Paper snapshots require today's completed NSE session after 16:00 IST")
        target = root / "paper" / today
        target.parent.mkdir(exist_ok=True)
    if target.exists():
        raise ValueError(f"Snapshot exists: {target}")
    market.fetch(days)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp) / "result"
        folder.mkdir()
        dates, bars, signals = snapshot(days, cfg, folder)
        if args.mode == "freeze":
            manifest = json.loads((folder / "manifest.json").read_text())
            save(folder / "manifest.json", dict(manifest, planned_calendar=experiment_calendar))
        if args.mode == "paper":
            with (folder / "exclusions.csv").open() as f:
                if any(r["day"] == today and r["reason"].startswith("review action") for r in csv.DictReader(f)):
                    raise ValueError("Resolve today's corporate actions first")
            paper_day(folder, target.parent, dates, cfg, bars, signals, today)
            for name in ("market.parquet", "bars.tsv", "features.tsv"):
                (folder / name).unlink()
        else:
            if args.mode == "holdout":
                with (folder / "bars.tsv").open("rb") as rows:
                    h = hashlib.sha256()
                    for line in rows:
                        if line[:10].decode() >= cfg["holdout"]:
                            break
                        h.update(line)
                    if h.hexdigest() != lock["bars"]:
                        raise ValueError("Development history changed after freeze")
            output(folder, args.mode, cfg, dates, bars, signals)
        folder.rename(target)
    print("Saved", target)


if __name__ == "__main__":
    os.chdir(Path(__file__).parent)
    with Path(".lab.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
