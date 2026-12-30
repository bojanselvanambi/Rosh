"""Rebuild daily NSE history across the legacy/UDiFF transition."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import hashlib
import io
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile

from market import IST, RAW, BASE, sources, unzip

ROOT = Path("data/history")
START = date(2016, 6, 1)
END = date(2026, 12, 29)


def paths(day):
    d = date.fromisoformat(day)
    quotes = sources(day)["bhav.zip"]
    if day < "2024-07-08":
        month = d.strftime("%b").upper()
        quotes = f"content/historical/EQUITIES/{d.year}/{month}/cm{d:%d}{month}{d.year}bhav.csv.zip"
    return {"bhav.zip":quotes, "delivery.dat":f"archives/equities/mto/MTO_{d:%d%m%Y}.DAT",
            "press.zip":sources(day)["press.zip"]}


def download(day, name, relative):
    dest = ROOT / day / name
    if dest.exists() and dest.with_suffix(".json").exists():
        return
    if name != "delivery.dat" and (RAW / day / name).exists():
        return
    url = BASE + relative
    for attempt in range(3):
        try:
            with urlopen(url, timeout=12) as response:
                data = response.read(20_000_000)
            if name.endswith(".zip"):
                with ZipFile(io.BytesIO(data)) as z:
                    if not z.namelist():
                        raise ValueError("Empty zip")
            elif name == "bands.csv":
                if b"Band" not in data.splitlines()[0]:
                    raise ValueError("Invalid band file")
            elif name == "index.csv":
                if not data.startswith(b"Index Name"):
                    raise ValueError("Invalid index file")
            elif b"MTO," not in data[:200]:
                raise ValueError("Invalid delivery file")
            info = dict(url=url, fetched=datetime.now(IST).isoformat(),
                        sha256=hashlib.sha256(data).hexdigest())
            dest.parent.mkdir(exist_ok=True, parents=True)
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            tmp.write_text(json.dumps(info))
            tmp.replace(dest.with_suffix(".json"))
            return
        except Exception as e:
            if isinstance(e, HTTPError) and e.code in (403,404,429):
                return str(e.code)
            if attempt == 2:
                return str(e)
            time.sleep(2**attempt)
        finally:
            time.sleep(.15)


def collect(day):
    for name, url in paths(day).items():
        error = download(day, name, url)
        if error:
            return day, name, error
    return day, "ok", ""


def candidates():
    return [(START + timedelta(days=i)).isoformat() for i in range((END-START).days+1)]


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(max_workers=5) as pool, (ROOT / "coverage.tsv").open("w") as out:
        count = 0
        for i, (day, name, error) in enumerate(pool.map(collect, candidates()),1):
            out.write(f"{day}\t{name}\t{error}\n")
            if name == "ok":
                count += 1
            elif name != "bhav.zip" or error != "404":
                print(day, name, error, flush=True)
            if i % 100 == 0:
                out.flush()
                print(day, count, "sessions cached", flush=True)
    print("Complete",count,flush=True)
