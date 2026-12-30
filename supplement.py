"""Cross-check missing sessions against the index archive and fetch dated price bands."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from archive import candidates, download, ROOT, sources
from history import calendar


def collect(item):
    day, trading = item
    if trading:
        d = date.fromisoformat(day)
        result = download(day, "bands.csv", f"content/equities/sec_list_{d:%d%m%Y}.csv")
    else:
        result = download(day, "index.csv", sources(day)["index.csv"])
    return day, "band" if trading else "index", result or "ok"


if __name__ == "__main__":
    dates = set(calendar())
    target = ROOT / "supplement.tsv"
    with ThreadPoolExecutor(max_workers=2) as pool, target.with_suffix(".tmp").open("w") as f:
        items = [(d,d in dates) for d in candidates()]
        for i, row in enumerate(pool.map(collect, items, buffersize=2),1):
            print(*row,sep="\t",file=f)
            if row[-1] in ("403","429"):
                raise RuntimeError("Archive unavailable. Retaining partial coverage.")
            if i % 500 == 0:
                print(row[0],flush=True)
                f.flush()
    target.with_suffix(".tmp").replace(target)
