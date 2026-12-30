"""Rosh v2 local research entry point. No trading interface."""
import argparse
import csv
import json
from collections import Counter,defaultdict
from itertools import groupby
from pathlib import Path
from statistics import fmean

from decade import make_features
from factor_lab import Panel,hac,label_paths
from history import STAGE, calendar
from lab import build, digest, write_csv
from portfolio_v2 import Account,pools,ticket
from simulation import load

WORK = Path("runs/v2")
OUT = Path("review-v2")


def settings():
    cfg = json.loads(Path("v2.json").read_text())
    cfg["fees"] = json.loads(Path(cfg["fees_source"]).read_text())["fees"]
    return cfg


def save(path,obj):
    path.write_text(json.dumps(obj,indent=2,allow_nan=False)+"\n")


def features():
    with (WORK/"proxy.tsv").open() as f:
        for day,group in groupby(csv.DictReader(f,delimiter="\t"),key=lambda r:r["day"]):
            rows = {}
            for r in group:
                for name in ("rvol","rdel","liquidity","excess","vol","delivery","location","ret"):
                    r[name] = float(r[name])
                rows[r["id"]] = r
            yield day, rows


def aligned(dates,source,coverage):
    """A quarantined cross-section can have no candidates. Always process its cash and exits."""
    stream = iter(source)
    current = next(stream,None)
    while current and current[0]<dates[0]:
        current = next(stream,None)
    for day in dates:
        if current and current[0]==day:
            yield current
            current = next(stream,None)
        else:
            if coverage.get(day,0)<.95:
                raise ValueError("Unexplained missing feature date "+day)
            yield day,{}
    if current:
        raise ValueError("Unexpected or unordered signal day "+current[0])


def series(days):
    openings,closes = {},{}
    covered = total = 0
    for line in (STAGE/"band_coverage.tsv").read_text().splitlines():
        day,n,m,opening = line.split()
        openings[day] = float(opening)
        total += int(n)
        covered += int(m)
    for line in (STAGE/"indices.tsv").read_text().splitlines():
        day,_,close,*rest = line.split()
        closes[day] = float(close)
    if any(openings[d]<=0 or closes[d]<=0 for d in days):
        raise ValueError("Invalid index")
    return openings,closes,dict(bars=total,with_prior_bands=covered)


def book(cfg):
    # Use same-session NSE notices for the portfolio only. Compound actions stay reserved.
    import re
    with (STAGE/"issues.csv").open() as f:
        rights = {(r["day"],r["symbol"]) for r in csv.DictReader(f)
                  if re.fullmatch(r"review action RI?GHTS?\s+\d+\s*:\s*\d+(?:\s*@\s*(?:PREM|PRM)?\s*RS[. ]*[0-9.]+(?:/-)?)?",r["reason"],re.I)}
    cfg = dict(cfg,rights=rights)
    free = dict(cfg,fees=[{k:v if k=="from" else 0 for k,v in f.items()} for f in cfg["fees"]])
    accounts = {}
    for name,delay in [("FLOW-001",1),("Volume",1),("FLOW-002",1),("FLOW-002",2)]:
        label = name+("-delay" if delay==2 else "")
        for suffix,fees,multiplier,strict in [("",cfg,1,False),("-gross",free,1,False),
                                             ("-stress",cfg,2,False),("-strict",cfg,1,True),
                                             ("-no-floor",dict(cfg,minimum_ticket=0),1,False),
                                             ("-reserve",dict(cfg,rights=set(),reserve_all=True),1,False)]:
            accounts[label+suffix] = Account(fees,name,delay,multiplier,strict)
    return accounts


def pairs(cfg,i,days,market,groups,rows,index_move,counters):
    if i+cfg["hold"]>=len(days) or days[i][:4]!=days[i+cfg["hold"]][:4]:
        return
    last = i+cfg["hold"]
    def path(key):
        j = last
        while j+1<len(days) and days[j+1][:4]==days[i][:4]:
            b = market[days[j]].get(key)
            if not b or not b.blocked & 2:
                break
            j += 1
        return [(d,market[d].get(key)) for d in days[i:j+1]]
    for name in ("FLOW-001","FLOW-002"):
        stats = counters[name]
        deltas,clean,left,right,fade = [],[],[],[],[]
        for r in groups[name]:
            stats["candidates"] += 1
            a = path(r["id"])
            if name == "FLOW-001":
                if r["control"] == "-":
                    stats["unmatched"] += 1
                    continue
                b = path(r["control"])
                x,ex,sx = ticket(cfg,a,1)
                y,ey,sy = ticket(cfg,b,1)
            else:
                opening = a[1][1]
                if opening and opening.event!=2:
                    fade.append(opening.close/opening.open-1-index_move)
                x,ex,sx = ticket(cfg,a,2)
                y,ey,sy = ticket(cfg,a,1)
            stats["left_"+sx] += 1
            stats["right_"+sy] += 1
            if x is None or y is None:
                stats["unresolved"] += 1
                continue
            left.append(x)
            right.append(y)
            deltas.append(x-y)
            stats["valid"] += 1
            if max(ex,ey)==0:
                clean.append(x-y)
            else:
                stats["event"] += 1
        if deltas:
            yield dict(day=days[i],test=name,n=len(deltas),left=fmean(left),right=fmean(right),
                       lift=fmean(deltas),clean=fmean(clean) if clean else None,
                       next_intraday_excess=fmean(fade) if fade else None)


def run(cfg,days,mode):
    dates = [d for d in days if cfg["start"]<=d<=cfg["end"]]
    opening,closing,audit = series(days)
    print("Reading market",len(dates),flush=True)
    market = load(STAGE/"bars.tsv",dates)
    panel = Panel(cfg)
    accounts = book(cfg)
    counters,observations = defaultdict(Counter),[]
    lookup = dict(zip(dates,range(len(dates))))
    seen = []
    with (WORK/"coverage.csv").open() as src:
        coverage = {r["day"]:int(r["bad_delivery"])/int(r["equities"]) for r in csv.DictReader(src)}
    audit["no_candidates"] = []
    for day,rows in aligned(dates,features(),coverage):
        if not rows:
            audit["no_candidates"].append(day)
        i = lookup[day]
        seen.append(day)
        if i%250==0:
            print(day,len(rows),flush=True)
        if mode != "factors":
            groups = pools(cfg,rows)
            for acc in accounts.values():
                acc.step(i,day,market[day],groups[acc.label])
            if i+1<len(dates):
                d = dates[i+1]
                for item in pairs(cfg,i,dates,market,groups,rows,closing[d]/opening[d]-1,counters):
                    item["regime"] = "up" if closing[day]>closing[days[days.index(day)-20]] else "down"
                    observations.append(item)
        if mode != "portfolios":
            labels = label_paths(cfg,dates,i,market,rows,panel.coverage)
            index = {h:closing[dates[i+h]]/opening[dates[i+1]]-1 for h in labels}
            panel.observe(day,rows,labels,index)
    if seen != dates:
        raise ValueError("Signal calendar differs from expected sessions")
    if mode != "factors":
        portfolio_report(cfg,dates,accounts,closing,counters,observations,audit)
    if mode != "portfolios":
        write_csv(OUT/"factors.csv",panel.summarize())
        save(OUT/"label_coverage.json",panel.coverage)


def portfolio_report(cfg,dates,accounts,closing,counters,observations,audit):
    summaries = {k:a.summary() for k,a in accounts.items()}
    for name,a in accounts.items():
        write_csv(WORK/(name+".csv"),a.ledger,["day","id","side","qty","price","fee","signal"])
        write_csv(WORK/(name+"-nav.csv"),a.curve)
    history = [dict(day=d,Nifty500=cfg["capital"]*closing[d]/closing[dates[0]],
                    **{k:a.curve[i]["nav"] for k,a in accounts.items()}) for i,d in enumerate(dates)]
    write_csv(OUT/"nav.csv",history)
    annual = []
    prior = history[0]
    for y,group in groupby(history,key=lambda r:r["day"][:4]):
        last = list(group)[-1]
        annual.append(dict(year=y,**{k:last[k]/prior[k]-1 for k in last if k!="day"}))
        prior = last
    write_csv(OUT/"annual.csv",annual)
    write_csv(WORK/"daily.csv",observations)
    contrasts = []
    for name in counters:
        data = [r for r in observations if r["test"]==name]
        batches = {"all":data,"recent":[r for r in data if r["day"]>=cfg["holdout"]]}
        batches.update({state:[r for r in data if r["regime"]==state] for state in ("up","down")})
        batches.update({y:list(g) for y,g in groupby(data,key=lambda r:r["day"][:4])})
        for period,events in batches.items():
            for field in ("lift","clean","left","right","next_intraday_excess"):
                values = [r[field] for r in events if r[field] is not None]
                if values:
                    contrasts.append(dict(test=name,period=period,field=field,**hac(values)))
    write_csv(OUT/"comparisons.csv",contrasts)
    issues = Counter()
    with (STAGE/"issues.csv").open() as f:
        for r in csv.DictReader(f):
            msg = r["reason"]
            issues[next((prefix for prefix in ("review action","review move","index discontinuity")
                         if msg.startswith(prefix)),msg)] += 1
    audit.update(issues=issues,sessions=len(dates),first=dates[0],last=dates[-1])
    save(OUT/"results.json",dict(status="RESEARCH ONLY",capital=cfg["capital"],audit=audit,
         index_nav=history[-1]["Nifty500"],portfolio=summaries,opportunities=counters))
    print({k:round(v["end_nav"]) for k,v in summaries.items()},flush=True)


def fingerprint():
    paths = [Path(p) for p in ("engine.cpp","reference.csv","history.py","warehouse.py","decade.py","v2.json")]
    paths.extend(STAGE/p for p in ("bars.tsv","indices.tsv","band_coverage.tsv","issues.csv"))
    paths.extend(WORK/p for p in ("proxy.tsv","coverage.csv"))
    return {str(p):digest(p) for p in paths}


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode",choices=["prepare","portfolios","factors","all"])
    args = parser.parse_args()
    cfg = settings()
    days = calendar()
    WORK.mkdir(exist_ok=True,parents=True)
    OUT.mkdir(exist_ok=True)
    if args.mode in ("prepare","all"):
        build()
        make_features(cfg,WORK,days)
        save(WORK/"snapshot.json",fingerprint())
    if args.mode!="prepare":
        snapshot = fingerprint()
        if snapshot!=json.loads((WORK/"snapshot.json").read_text()):
            raise ValueError("Stale features. Run python3 rosh.py prepare")
        run(cfg,days,args.mode)
        for label in (("portfolios","factors") if args.mode=="all" else (args.mode,)):
            save(OUT/(label+"-manifest.json"),snapshot | {p:digest(p) for p in
                 ("rosh.py","portfolio_v2.py","factor_lab.py","simulation.py","decade.json","PROTOCOL.md")})
