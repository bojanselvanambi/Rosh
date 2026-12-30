"""Load official NSE files and optional dated reference data into ClickHouse Local."""
import csv
import io
import json
import math
import re
import subprocess
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from market import RAW, unzip, sources, validate
from setup import CLICKHOUSE

SCHEMA = """day Date, id String, symbol String, sector String, open Float64,
high Float64, low Float64, close Float64, volume UInt64, delivery Float64,
turnover Float64, benchmark Float64, split Float64, dividend Float64,
blocked UInt8, event UInt8"""
COLUMNS = [field.strip().split()[0] for field in SCHEMA.split(",")]


def read_csv(data):
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig")), skipinitialspace=True)
    keys = [k.strip() for k in next(rows)]
    for row in rows:
        if row:
            yield dict(zip(keys, (v.strip() for v in row), strict=True))


def overrides(file):
    result = {}
    with Path(file).open() as f:
        for row in csv.DictReader(f):
            key = (row["day"], row["isin"])
            if key in result or date.fromisoformat(row["known"]) > date.fromisoformat(row["day"]):
                raise ValueError(f"Duplicate or future information {key}")
            result[key] = row
    return result


def number(x):
    v = float(x)
    if not math.isfinite(v):
        raise ValueError("Invalid number")
    return v


def adjustment(purpose):
    purpose = purpose.strip().upper().replace("AGM/", "").strip()
    if purpose in {"ANNUAL GENERAL MEETING", "AGM", "EGM", "BUY BACK", "BUYBACK",
                   "EXTRA ORDINARY MEETING", "EXTRAORDINARY MEETING"}:
        return 1, 0
    bonus = re.search(r"BON(?:US)?\s*[-:]?\s*(\d+)\s*:\s*(\d+)", purpose)
    if bonus and int(bonus[2]):
        factor = 1 + int(bonus[1]) / int(bonus[2])
        rest = (purpose[:bonus.start()] + purpose[bonus.end():]).strip(" /-+&")
        if not rest:
            return factor, 0
        other = adjustment(rest)
        if other:
            return factor * other[0], other[1] / factor
        return None
    # "RE .75" is fractional. In "RS.75" the dot terminates the currency abbreviation.
    numeric = re.sub(r"(RS|RE)\.(?=\d)", r"\1 ", purpose)
    parts = [float(x) for x in re.findall(r"\d+(?:\.\d+)?|\.\d+", numeric)]
    if purpose.startswith(("FVSPLT", "FV SPL", "CNSLDATN", "SPLIT", "FV SPLIT", "CONSOL")) and len(parts) == 2 and min(parts)>0:
        return parts[0] / parts[1], 0
    if (("DIV" in purpose or "INTDV" in purpose) and parts and len(parts) <= 3
            and not re.search(r"%|:|SPLIT|SPLT|RIGH|BON|DEMER|MERGER|CAPITAL|20[12]\d", purpose)):
        return 1, sum(parts)
    return None


def press_member(z, prefix, day):
    d = date.fromisoformat(day)
    candidates = {f"{prefix}{d:%d%m%Y}.csv", f"{prefix}{d:%d%m%y}.csv"}
    name, = [n for n in z.namelist() if n.lower() in candidates]
    if z.getinfo(name).file_size > 20_000_000:
        raise ValueError("Oversized press file")
    return z.read(name).decode("latin1")


def action_rows(text, day, issues):
    d = date.fromisoformat(day)
    valid_dates = {day, d.strftime("%d/%m/%Y"), d.strftime("%d-%b-%Y").upper(), d.strftime("%d-%m-%Y")}
    result = {}
    seen = set()
    for row in csv.DictReader(io.StringIO(text)):
        if row["SERIES"].strip() != "EQ" or (row["EX_DT"] or "").strip().upper() not in valid_dates:
            continue
        symbol = row["SYMBOL"].strip()
        purpose = (row["PURPOSE"] or "").strip()
        if (symbol, purpose) in seen:
            continue
        seen.add((symbol, purpose))
        action = adjustment(purpose)
        if action is None:
            issues.append((day, symbol, "review action " + purpose))
            action = (1, 0)
        old = result.get(symbol, (1, 0))
        result[symbol] = old[0] * action[0], old[1] + action[1]
    return result


def daily_inputs(day):
    raw = {}
    folder = RAW / day
    for name in sources(day):
        data = (folder / name).read_bytes()
        meta = json.loads((folder / name).with_suffix(".json").read_text())
        if sha256(data).hexdigest() != meta["sha256"]:
            raise ValueError(f"Changed file {day}/{name}")
        validate(name, data, day)
        raw[name] = data
    index, = (r for r in read_csv(raw["index.csv"]) if r["Index Name"] == "Nifty 500")
    if datetime.strptime(index["Index Date"], "%d-%m-%Y").date().isoformat() != day:
        raise ValueError("Index date mismatch")
    benchmark = number(index["Closing Index Value"])
    delivery = {}
    for r in read_csv(raw["full.csv"]):
        if r["SERIES"] == "EQ":
            if r["SYMBOL"] in delivery or r["DATE1"].lower() != date.fromisoformat(day).strftime("%d-%b-%Y").lower():
                raise ValueError(f"Invalid or duplicate delivery {day} {r['SYMBOL']}")
            delivery[r["SYMBOL"]] = r
    with ZipFile(io.BytesIO(raw["press.zip"])) as z:
        actions = press_member(z, "bc", day)
    return benchmark, delivery, actions, read_csv(unzip(raw["bhav.zip"]))


def normalize(day, ref, issues, identities, prior, inputs=None, previous_notice=None, bands=None):
    benchmark, delivery, text, quotes = inputs or daily_inputs(day)
    pending = []
    actions = action_rows(text, day, pending)
    if previous_notice:
        older_issues = []
        earlier = action_rows(previous_notice, day, older_issues)
        pending.extend(r for r in older_issues if r[1] not in actions)
        actions = {**earlier, **actions}
    seen = set()
    current = {}
    for row in quotes:
        isin, symbol = row["ISIN"], row["TckrSymb"]
        if row["SctySrs"] != "EQ" or not isin.startswith("INE"):
            continue
        if row["TradDt"] != day:
            raise ValueError("Wrong trading date")
        extra = ref.get((day, isin), {})
        if extra.get("source") and extra["split"] and extra["dividend"]:
            pending = [r for r in pending if r[1] != symbol]
        factor, distribution = actions.get(symbol, (1, 0))
        split = number(extra.get("split") or factor)
        dividend = number(extra.get("dividend") or distribution)
        # On T+2 the revised ISIN can first appear a session after the split.
        if symbol in prior and (split != 1 or prior[symbol][:8] == isin[:8]):
            identities[isin] = prior[symbol]
        key = extra.get("id") or identities.get(isin, isin)
        identities[isin] = current[symbol] = key
        sector = extra.get("sector") or "UNKNOWN"
        if key in seen or not all(re.fullmatch(r"[^\s\\]+", s) for s in (key, symbol, sector)):
            raise ValueError(f"Invalid identifier {day} {symbol}")
        seen.add(key)
        values = [number(row[k]) for k in ("OpnPric", "HghPric", "LwPric", "ClsPric")]
        op, high, low, close = values
        vol, turnover = int(row["TtlTradgVol"]), number(row["TtlTrfVal"])
        r = delivery.get(symbol)
        if vol == 0:
            issues.append((day, symbol, "no trades"))
            continue
        if not r or r["DELIV_PER"] in ("-", ""):
            issues.append((day, symbol, "missing delivery or no trades"))
            pct = -1
        elif "CLOSE_PRICE" in r and (vol != int(r["TTL_TRD_QNTY"]) or close != number(r["CLOSE_PRICE"])):
            raise ValueError(f"Bhavcopy mismatch {day} {symbol}")
        else:
            pct = number(r["DELIV_PER"])
            if vol != int(r["TTL_TRD_QNTY"]) or not 0 <= pct <= 100 or abs(pct - 100 * int(r["DELIV_QTY"]) / vol) > .011:
                issues.append((day, symbol, "delivery denominator mismatch"))
                pct = -1
        block = int(extra.get("blocked") or 0)
        event = int(extra.get("event") or int(symbol in actions))
        if min(low, benchmark, split, vol, turnover) <= 0 or not low <= min(op, close) <= max(op, close) <= high:
            raise ValueError(f"Invalid price or size {day} {symbol}")
        if block not in (0, 1) or event not in (0, 1) or dividend < 0:
            raise ValueError(f"Invalid reference data {day} {symbol}")
        prev = number(row["PrvsClsgPric"]) / split
        band = (bands or {}).get(symbol)
        # Only opening information can prevent an entry. Unknown bands are stress-tested separately.
        upper = band and op >= prev * (1 + band) - .05
        lower = band and close == low and close <= prev * (1 - band) + .05
        upper = bool(upper)
        uncertain = band is None and any(abs(op-prev*(1+x)) <= .05 for x in (.02,.05,.10,.20))
        if uncertain:
            issues.append((day, symbol, "uncertain opening band"))
        flags = 3 if block else int(upper) + 2 * int(lower or high == low) + 4 * int(uncertain)
        yield (day, key, symbol, sector, *values, vol, pct, turnover, benchmark,
               split, dividend, flags, event)
    if len(seen) < 500:
        raise ValueError(f"Incomplete market {day}")
    prior.clear()
    prior.update(current)
    issues.extend(pending)


def query(sql, out, source=None):
    with out.open("wb") as target:
        subprocess.run([CLICKHOUSE, "local", "--max_threads", "4", "-q", sql],
                       stdin=source, stdout=target, check=True)


def prepare(days, folder, reference="reference.csv"):
    ref = overrides(reference)
    issues = []
    identities, prior = {}, {}
    data = folder / "bars.tsv"
    with data.open("w") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        for day in days:
            rows = list(normalize(day, ref, issues, identities, prior))
            if len(rows) < 500:
                raise ValueError(f"Insufficient coverage {day}")
            writer.writerows(rows)
    with (folder / "exclusions.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerow(["day", "symbol", "reason"])
        writer.writerows(issues)
    archive = folder / "market.parquet"
    with data.open("rb") as source:
        query(f"SELECT * FROM file('stdin', TSV, '{SCHEMA}') ORDER BY day,id FORMAT Parquet", archive, source)
    with archive.open("rb") as source:
        query("SELECT * FROM file('stdin', Parquet) ORDER BY day,id FORMAT TSV", data, source)
    print(f"{len(days)} market sessions, {len(issues)} data quality flags", flush=True)
    return data
