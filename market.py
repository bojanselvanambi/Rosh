"""NSE archive access. Session lists are explicit so failures cannot remove a session."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen
from hashlib import sha256
from zipfile import ZipFile
import io
import json
import os
import time
import sys

IST = timezone(timedelta(hours=5, minutes=30))
RAW = Path("data/nse")
BASE = "https://archives.nseindia.com/"


def sample_calendar():
    day = date(2026, 5, 4)
    holidays = {"05-28", "06-26", "09-14", "10-02", "10-20", "11-10", "11-24", "12-25"}
    while day <= date(2026, 12, 28):
        if (day.weekday() < 5 and day.strftime("%m-%d") not in holidays) or day == date(2026, 11, 8):
            yield day.isoformat()
        day += timedelta(days=1)


def sources(day):
    d = date.fromisoformat(day)
    return {
        "full.csv": f"products/content/sec_bhavdata_full_{d:%d%m%Y}.csv",
        "index.csv": f"content/indices/ind_close_all_{d:%d%m%Y}.csv",
        "bhav.zip": f"content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip",
        "press.zip": f"archives/equities/bhavcopy/pr/PR{d:%d%m%y}.zip",
    }


def unzip(data):
    with ZipFile(io.BytesIO(data)) as archive:
        names = archive.infolist()
        if len(names) != 1 or names[0].file_size > 30_000_000:
            raise ValueError("Unexpected UDiFF archive")
        return archive.read(names[0])


def validate(name, data, day):
    d = date.fromisoformat(day)
    if name == "press.zip":
        with ZipFile(io.BytesIO(data)) as archive:
            member = archive.getinfo(f"bc{d:%d%m%Y}.csv")
            if member.file_size > 10_000_000 or not archive.read(member).startswith(b"SERIES,SYMBOL"):
                raise ValueError("Unexpected corporate actions file")
        return
    header, marker = {
        "full.csv": (b"SYMBOL", d.strftime("%d-%b-%Y")),
        "index.csv": (b"Index Name", d.strftime("%d-%m-%Y")),
        "bhav.zip": (b"TradDt", day)
    }[name]
    plain = unzip(data) if name.endswith(".zip") else data
    if not plain.startswith(header) or marker.encode() not in plain[:2048]:
        raise ValueError(f"Wrong file or session for {name}")


def fetch_day(day):
    folder = RAW / day
    folder.mkdir(parents=True, exist_ok=True)
    for name, url in sources(day).items():
        path = folder / name
        meta = path.with_suffix(".json")
        if path.exists() and meta.exists():
            continue
        for attempt in range(3):
            try:
                with urlopen(BASE + url, timeout=15) as response:
                    data = response.read(20_000_000)
                validate(name, data, day)
                info = dict(url=BASE + url, sha256=sha256(data).hexdigest(),
                            fetched=datetime.now(IST).isoformat())
                tmp = folder / f"tmp-{os.getpid()}"
                tmp.write_bytes(data)
                tmp.replace(path)
                tmp.write_text(json.dumps(info))
                tmp.replace(meta)
                time.sleep(0.25)
                break
            except Exception as error:
                if attempt == 2:
                    return f"{day} {name} {error}"
                time.sleep(2 ** attempt)


def fetch(days):
    errors = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, error in enumerate(pool.map(fetch_day, days), 1):
            if error:
                print(error, flush=True)
                errors.append(error)
            if i % 10 == 0:
                print(f"{i}/{len(days)} sessions checked", flush=True)
    if errors:
        raise RuntimeError(f"{len(errors)} incomplete sessions. Rerun to resume.")


def sessions(file):
    days = Path(file).read_text().split()
    if not days or days != sorted(set(days)) or any(date.fromisoformat(d).isoformat() != d for d in days):
        raise ValueError("Expected unique, increasing YYYY-MM-DD sessions")
    return days


if __name__ == "__main__":
    if sys.argv[1:] == ["sample"]:
        calendar = Path("sample.txt")
        calendar.write_text("\n".join(sample_calendar()) + "\n")
        fetch(sessions(calendar))
    else:
        fetch(sessions(sys.argv[1]))
