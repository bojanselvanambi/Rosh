"""Run with v1.0.0 on PYTHONPATH and its original working directory and staged data."""
import json
from pathlib import Path
from sys import argv,path

path.insert(0,str(Path.cwd()))
if 'data/decade' not in Path("history.py").read_text():
    raise SystemExit("Run from a separate checkout of tag v1.0.0")

from simulation import load,features,replay
from decade import metrics
from lab import save,write_csv


def main(source,target):
    target.mkdir(exist_ok=False,parents=True)
    cfg = json.loads(Path("decade.json").read_text())
    cfg["capital"] = 100000
    days = [d for d in json.loads((source/"manifest.json").read_text())["calendar"] if d>=cfg["start"]]
    bars = load(Path("data/decade/bars.tsv"),days)
    signals = features(source/"base.tsv")
    for mode in ("net","gross"):
        if mode=="gross":
            cfg["fees"] = [{k:v if k=="from" else 0 for k,v in f.items()} for f in cfg["fees"]]
        curve,ledger,pos = replay(cfg,bars,days,signals)
        save(target/(mode+".json"),metrics(curve,ledger,pos,cfg,bars))
        write_csv(target/(mode+".csv"),curve)


if __name__=="__main__":
    main(Path(argv[1]),Path(argv[2]))
