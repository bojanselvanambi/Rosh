import csv
import json
import subprocess
import tempfile
import unittest
import zipfile
from io import BytesIO
from collections import defaultdict
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from lab import build, paper_day, review_date, validate_config
from research import analyse
from simulation import Bar, charges, replay, study
from warehouse import adjustment, overrides
from history import quotes, deliveries


def setUpModule():
    build()


def dates(n):
    return [(date(2026, 5, 4) + timedelta(days=i)).isoformat() for i in range(n)]


def batch(changed=False, missing=False):
    rows = []
    for i, day in enumerate(dates(63)):
        for key in ("A", "B"):
            volume = 100 if i < 60 else 110
            pct = 50 if i < 60 or key == "B" else 55
            if i == 50 and missing:
                pct = -1
            price = 100 if i < 60 else 102
            if i == 62 and changed:
                price = 200
            rows.append(f"{day} {key} {key} IT 100 205 90 {price} {volume} {pct} 500000000 100 1 0 0 0")
    return "\n".join(rows) + "\n"


def engine(data):
    result = subprocess.run(["./flow", "60", "2"], text=True, input=data, capture_output=True, check=True)
    return list(csv.DictReader(StringIO(result.stdout), delimiter="\t"))


class Lab(unittest.TestCase):
    def setUp(self):
        self.days = dates(9)
        self.cfg = json.loads(Path("rules.json").read_text())
        self.cfg.update(start=self.days[0], holdout=self.days[7])
        self.market = {day: {k: Bar(k, "IT", 100, 100, 100, 1, 0, 0) for k in ("A","B")} for day in self.days}
        self.signals = defaultdict(dict)
        for k in "AB":
            self.signals[self.days[0]][k] = dict(id=k, symbol=k, sector="IT", signal=str(int(k=="A")),
                  control="B" if k=="A" else "-", rvol=2, rdel=2 if k=="A" else 1, excess=.04,
                  liquidity=100000000, event="0")

    def test_cpp_lag_and_match(self):
        rows = engine(batch())
        self.assertEqual(rows[0]["day"], dates(61)[-1])
        self.assertEqual(rows[0]["control"], "B")
        self.assertEqual(float(rows[0]["rvol"]), 1.1)
        self.assertEqual(rows[1]["signal"], "0")
        self.assertEqual(rows[:4], engine(batch(changed=True))[:4])

    def test_quarantine_and_duplicate(self):
        self.assertEqual(engine(batch(missing=True)), [])
        with self.assertRaises(subprocess.CalledProcessError):
            engine(batch() + batch().splitlines()[-1])

    def test_entry_exit_and_cost(self):
        curve, ledger, positions = replay(self.cfg, self.market, self.days, self.signals)
        self.assertEqual([r[0] for r in ledger], [self.days[1], self.days[5]])
        self.assertEqual(positions, {})
        self.assertLessEqual(ledger[0][4] * 100 + ledger[0][6], 50000)
        self.assertAlmostEqual(curve[-1]["nav"], self.cfg["capital"] - sum(r[6] for r in ledger))
        self.assertAlmostEqual(charges(self.cfg, self.days[1], 100000, False), 198.7406)

    def test_split_dividend_and_delayed_exit(self):
        for d in self.days[2:]:
            self.market[d]["A"] = Bar("A","IT",50,50,100,2 if d==self.days[2] else 1,
                                       1 if d==self.days[3] else 0,2 if d==self.days[5] else 0)
        _, ledger, _ = replay(self.cfg, self.market, self.days, self.signals)
        self.assertEqual([r[3] for r in ledger], ["BUY","CARRY","SELL"])
        self.assertEqual(ledger[-1][0], self.days[6])
        self.assertEqual(ledger[-1][4], 2 * ledger[0][4])
        self.assertAlmostEqual(ledger[-1][7], ledger[-1][4] - sum(r[6] for r in ledger))

    def test_miss_and_purged_boundaries(self):
        self.market[self.days[1]]["A"] = self.market[self.days[1]]["A"]._replace(blocked=1)
        self.assertEqual(replay(self.cfg, self.market, self.days, self.signals)[1][0][3], "MISS")
        self.assertEqual(study(self.cfg, self.market, self.days, self.signals)[0]["flow"], 0)
        self.cfg["holdout"] = self.days[5]
        self.assertFalse(study(self.cfg, self.market, self.days, self.signals))

    def test_actions(self):
        self.assertEqual(adjustment("BONUS 1:1"), (2,0))
        self.assertEqual(adjustment("FVSPLT FRM RS 10 TO RE 1"), (10,0))
        self.assertEqual(adjustment("DIV - RS 7 PER SH"), (1,7))
        self.assertIsNone(adjustment("DEMERGER"))
        self.assertEqual(adjustment("AGM/DIV-RE 0.50 PER SHARE "), (1,.5))
        self.assertEqual(adjustment("BON 1:1/SPLIT RS.10TORS.2"), (10,0))
        self.assertIsNone(adjustment("FV SPLT FRM RS 10/- TO RS"))

    def test_legacy_feed(self):
        b = BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("daily.csv","SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN\n"
                       "ABC,EQ,2,3,1,2,2,2,100,200,13-Jul-20,5,INE123A01012\n")
        row, = quotes("2020-07-13", b.getvalue())
        self.assertEqual(row["TtlTrfVal"],"200")
        with self.assertRaises(ValueError):
            list(quotes("2020-07-14", b.getvalue()))
        with self.assertRaisesRegex(ValueError, "Wrong MTO"):
            deliveries("2020-07-13", b"header\n10,MTO,14072020\n")

    def test_early_fees(self):
        cfg = json.loads(Path("decade.json").read_text())
        self.assertAlmostEqual(charges(cfg,"2019-01-01",100000,False,0), 110 + 3.25*1.18 + .1)
        self.assertAlmostEqual(charges(cfg,"2023-08-01",100000,False,0), 115 + 3.45*1.18)

    def test_factor_lag(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"indices"
            def process(last):
                prices = [f"{day} 100 {100+i if i<60 else last} {200-i}" for i,day in enumerate(dates(63))]
                path.write_text("Market SectorA SectorB\n" + "\n".join(prices))
                return subprocess.run(["./flow","60","2",path],text=True,input=batch(),
                                      capture_output=True,check=True).stdout.splitlines()
            self.assertEqual(process(500)[:3],process(1)[:3])

    def test_ledger_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i, day in enumerate(self.days[:6]):
                folder = root / "pending"
                folder.mkdir()
                paper_day(folder, root, self.days[:i+1], self.cfg, self.market, self.signals, day)
                folder.rename(root / day)
            with (root / self.days[5] / "paper.csv").open() as f:
                self.assertEqual([r["side"] for r in csv.DictReader(f)], ["BUY","SELL"])
            self.signals[self.days[0]]["A"]["signal"] = "0"
            with self.assertRaises(ValueError):
                paper_day(root, root, self.days[:7], self.cfg, self.market, self.signals, self.days[6])
        self.assertEqual(review_date("2026-11-30"),"2027-02-28")

    def test_reference_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ref.csv"
            path.write_text("day,isin,known\n2026-06-01,A,2026-06-02\n")
            with self.assertRaises(ValueError):
                overrides(path)

    def test_gate(self):
        validate_config(self.cfg)
        result, *_ = analyse(self.cfg, self.market, self.days, self.signals)
        self.assertTrue(result["reasons"])
        self.assertIsNone(result["overall"]["interval"][0])


if __name__ == "__main__":
    unittest.main()
