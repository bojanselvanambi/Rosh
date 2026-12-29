"""Frozen-rule walk-forward evaluation. One observation per signal session."""
from collections import defaultdict
from random import Random
from statistics import fmean, quantiles

from simulation import replay, study


def interval(series, cfg):
    n, width = len(series), cfg["block_days"]
    if n < 2 * width:
        return [None, None]
    rng = Random(20261229)
    draws = []
    for _ in range(cfg["bootstrap_draws"]):
        sample = []
        while len(sample) < n:
            start = rng.randrange(n)
            sample.extend(series[(start + k) % n] for k in range(width))
        draws.append(fmean(sample[:n]))
    q = quantiles(draws, n=1000)
    return [q[24], q[974]]


def summarize(rows, cfg):
    grouped = defaultdict(list)
    for row in rows:
        if row["lift"] is not None:
            grouped[row["day"]].append(row["lift"])
    series = [fmean(x) for x in grouped.values()]
    gaps = [x["overnight"] for x in rows if x["overnight"] is not None]
    return dict(pairs=sum(map(len, grouped.values())), days=len(series),
                unresolved=sum(r["lift"] is None for r in rows),
                lift=fmean(series) if series else None, interval=interval(series, cfg),
                gap=fmean(gaps) if gaps else None)


def analyse(cfg, market, days, signals):
    pairs = study(cfg, market, days, signals)
    summary = summarize(pairs, cfg)
    folds = {k: summarize([p for p in pairs if p["fold"] == k], cfg)
             for k in sorted({p["fold"] for p in pairs})}
    regimes = {k: summarize([p for p in pairs if p["regime"] == k], cfg)
               for k in sorted({p["regime"] for p in pairs})}
    held = [d for d in days if d >= cfg["holdout"]]
    stress = {}
    for multiplier in (1, 1.5, 2):
        events = pairs if multiplier == 1 else study(cfg, market, days, signals, multiplier)
        stress[str(multiplier)] = summarize([r for r in events if r["fold"] == "holdout"], cfg)
    paths = {}
    for name in ("Strength", "Volume", "Delivery", "Flow"):
        curve, ledger, positions = replay(cfg, market, days, signals, name)
        paths[name] = curve
    tests = []
    for name in ("Volume", "Flow"):
        track, _, _ = replay(cfg, market, held, signals, name)
        tests.append(track[-1]["nav"] / cfg["capital"] - 1 if track else None)
    hold = stress["1"]
    reasons = []
    if not held or hold["days"] < cfg["minimum_days"]:
        reasons.append("Too few held-out signal dates")
    if hold["interval"][0] is None or hold["interval"][0] <= 0:
        reasons.append("Positive lower confidence bound unconfirmed")
    if hold["lift"] is None or hold["lift"] <= cfg["hurdle_bps"] / 10000:
        reasons.append("After-cost hurdle unmet")
    if any(x["lift"] is None or x["lift"] <= 0 for x in stress.values()):
        reasons.append("Cost stress test inconclusive or negative")
    if None in tests or tests[1] <= max(0, tests[0]):
        reasons.append("Held-out Flow portfolio has yet to beat cash and Volume")
    if summary["unresolved"] or any(x["stale"] for x in paths["Flow"]):
        reasons.append("Unresolved matches or stale marks")
    if any(r["sector"] == "UNKNOWN" for daily in signals.values() for r in daily.values()):
        reasons.append("Sector history incomplete")
    return dict(overall=summary, folds=folds, stress=stress, reasons=reasons, regimes=regimes,
                excluding_tagged=summarize([p for p in pairs if not p["event"]], cfg),
                holdout_volume=tests[0], holdout_flow=tests[1]), paths, ledger, positions, pairs
