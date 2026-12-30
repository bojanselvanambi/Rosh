"""Verify and adapt NSE's historical bhavcopy, MTO and PR formats."""
import csv
import hashlib
import io
import json
import sys
import time
from datetime import date
from pathlib import Path
from zipfile import ZipFile

from archive import ROOT, RAW, unzip, candidates, download, sources
from warehouse import read_csv, press_member, normalize, overrides

STAGE = Path("data/rosh2")
SECTORS = ["Nifty IT", "Nifty Bank", "Nifty Realty", "Nifty Infra", "Nifty Energy",
           "Nifty FMCG", "Nifty Pharma", "Nifty Auto", "Nifty Metal", "Nifty Media",
           "Nifty Fin Service"]


def verified(day, name):
    p = ROOT / day / name
    if not p.exists():
        p = RAW / day / name
    b = p.read_bytes()
    meta = json.loads(p.with_suffix(".json").read_text())
    if hashlib.sha256(b).hexdigest() != meta["sha256"]:
        raise ValueError(f"Checksum failed on {p}")
    return b


def quotes(day, data):
    rows = read_csv(unzip(data))
    if day >= "2024-07-08":
        yield from rows
        return
    stamps = {date.fromisoformat(day).strftime(fmt).upper() for fmt in ("%d-%b-%Y", "%d-%b-%y")}
    for r in rows:
        if r["TIMESTAMP"].upper() not in stamps:
            raise ValueError(f"Wrong date in legacy bhavcopy for {day}")
        if r["SERIES"] == "EQ":
            yield dict(TckrSymb=r["SYMBOL"], ISIN=r["ISIN"], SctySrs=r["SERIES"],
                       TradDt=day, OpnPric=r["OPEN"], HghPric=r["HIGH"], LwPric=r["LOW"],
                       ClsPric=r["CLOSE"], PrvsClsgPric=r["PREVCLOSE"],
                       TtlTradgVol=r["TOTTRDQTY"], TtlTrfVal=r["TOTTRDVAL"])


def deliveries(day, data):
    lines = data.decode("latin1").splitlines()
    if lines[1].split(",")[2].strip() != date.fromisoformat(day).strftime("%d%m%Y"):
        raise ValueError("Wrong MTO date")
    result = {}
    for row in csv.reader(lines[4:]):
        if not row or row[0] != "20" or row[3].strip() != "EQ":
            continue
        symbol = row[2].strip()
        if symbol in result:
            raise ValueError(f"Duplicate in MTO {symbol}")
        result[symbol] = dict(TTL_TRD_QNTY=row[4], DELIV_QTY=row[5], DELIV_PER=row[6].strip())
    if len(result) < 500:
        raise ValueError(f"Short MTO {len(result)}")
    return result


def recover_press(day, prior):
    error = download(day, "index.csv", sources(day)["index.csv"])
    if error:
        raise ValueError(error)
    stamp = date.fromisoformat(day).strftime("%d-%m-%Y")
    idx = {r["Index Name"].upper(): r for r in read_csv(verified(day, "index.csv")) if r["Index Date"] == stamp}
    market = idx["NIFTY 500"]
    close = float(market["Closing Index Value"])
    levels = [close - float(market["Points Change"]), close]
    levels.extend(float(idx.get(n.upper(), {}).get("Closing Index Value", 0)) for n in SECTORS)
    with ZipFile(io.BytesIO(verified(prior, "press.zip"))) as z:
        return press_member(z,"bc",prior), levels, float(market["Open Index Value"])


def press(day):
    with ZipFile(io.BytesIO(verified(day, "press.zip"))) as z:
        text = press_member(z, "bc", day)
        idx = {}
        for r in csv.reader(io.StringIO(press_member(z, "pd", day))):
            if r and r[0].strip() == "Y":
                idx[r[3].strip().upper()] = r
    market = idx["NIFTY 500"]
    levels = [float(market[4]), float(market[8])]
    for name in SECTORS:
        r = idx.get(name.upper())
        levels.append(float(r[8]) if r else 0)
    return text, levels, float(market[5])


def inputs(day, prior, issues):
    if day == "2018-01-02":
        issues.append((day,"NIFTY500","wrong-year press replaced with index report and prior announcements"))
        text, levels, opening = recover_press(day, prior)
    else:
        text, levels, opening = press(day)
    data = (levels[1], deliveries(day, verified(day, "delivery.dat")), text, quotes(day, verified(day, "bhav.zip")))
    return data, levels, opening


def prior_bands(prior):
    if not prior or not (ROOT/prior/"bands.csv").exists():
        return {}
    result = {}
    for row in csv.reader(io.StringIO(verified(prior,"bands.csv").decode("latin1"))):
        if len(row) >= 4 and row[1].strip() == "EQ":
            value = row[3].strip()
            if value == "No Band":
                result[row[0].strip()] = 0.
            elif value in {"2","5","10","20"}:
                result[row[0].strip()] = float(value)/100
    return result


def stage(days):
    STAGE.mkdir(parents=True, exist_ok=True)
    identities, prior, ref = {}, {}, overrides("reference.csv")
    failures = []
    with (STAGE/"bars.tmp").open("w") as bars, (STAGE/"indices.tmp").open("w") as idx, (STAGE/"issues.tmp").open("w") as log, (STAGE/"band_coverage.tmp").open("w") as coverage:
        out = csv.writer(bars, delimiter="\t", lineterminator="\n")
        log_writer = csv.writer(log)
        log_writer.writerow(["day", "symbol", "reason"])
        previous, last_day, previous_notice = None, None, None
        marks = {}
        for i, day in enumerate(days):
            try:
                issues = []
                data, levels, opening = inputs(day, last_day, issues)
                bands = prior_bands(last_day)
                rows = list(normalize(day, ref, issues, identities, prior, data, previous_notice,bands))
                previous_notice = data[2]
                if len(rows) < 500:
                    raise ValueError("Insufficient equity bars")
                if previous and abs(previous-levels[0]) > .01:
                    issues.append((day,"NIFTY500",f"index discontinuity {previous} vs {levels[0]}"))
                previous = levels[1]
                last_day = day
                unresolved = {s for _,s,msg in issues if msg.startswith("review action")}
                print(day, len(rows), sum(r[2] in bands for r in rows), opening, sep="\t", file=coverage)
                for j,row in enumerate(rows):
                    key, close, factor, div = row[1], row[7], row[12], row[13]
                    if key in marks:
                        change = (close + div)*factor/marks[key] - 1
                        if abs(change) > .25:
                            issues.append((day,row[2],f"review move {change:.4f}"))
                    if row[2] in unresolved or (factor != 1 and key in marks and abs(change) > .25):
                        # Unknown economics: break rolling history and tag the holding, never infer a ratio.
                        rows[j] = (*row[:9], -1, *row[10:15], 2)
                marks = {row[1]:row[7] for row in rows}
                out.writerows(rows)
                log_writer.writerows(issues)
                print(day, *levels, file=idx)
                if i % 250 == 0:
                    print("Staged",day,flush=True)
                    bars.flush()
                    idx.flush()
                    log.flush()
            except Exception as exc:
                print("ERROR",day,repr(exc),flush=True)
                failures.append(day)
    if failures:
        raise ValueError(f"Resolve {len(failures)} failures before replay.")
    for name in ("bars", "indices", "issues"):
        (STAGE / (name+".tmp")).replace(STAGE / (name + (".csv" if name=="issues" else ".tsv")))
    (STAGE/"band_coverage.tmp").replace(STAGE/"band_coverage.tsv")


def calendar():
    coverage = [r.rstrip("\n").split("\t") for r in (ROOT / "coverage.tsv").read_text().splitlines()]
    if [r[0] for r in coverage] != candidates():
        raise ValueError("Archive scan is incomplete")
    failed = [row for row in coverage if row[1] != "ok" and row[1:] != ["bhav.zip","404"]]
    if failed:
        raise ValueError(f"Resolve incomplete sources {failed[:8]}")
    return [row[0] for row in coverage if row[1] == "ok"]


def follow():
    offset = 0
    all_days = candidates()
    while offset < len(all_days):
        lines = (ROOT / "coverage.tsv").read_text().splitlines()
        if len(lines) == offset:
            time.sleep(5)
            continue
        for line in lines[offset:]:
            day, name, status = line.split("\t")
            if day != all_days[offset]:
                raise ValueError("Archive order changed")
            offset += 1
            if name == "ok":
                yield day
            elif (name,status) != ("bhav.zip","404"):
                raise ValueError(line)


if __name__ == "__main__":
    stage(follow() if "--follow" in sys.argv else calendar())
