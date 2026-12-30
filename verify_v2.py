"""Reconcile the published runs with local ledgers and check promotion criteria."""
import csv
import json
from math import isclose,prod,fsum
from rosh import OUT,WORK,save,settings,digest


def require(check,msg):
    if not check:
        raise ValueError(msg)


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def check():
    cfg = settings()
    for mode in ("portfolios","factors"):
        for path,sha in json.loads((OUT/(mode+"-manifest.json")).read_text()).items():
            require(sha==digest(path),"Stale artifact "+path)
    result = json.loads((OUT/"results.json").read_text())
    portfolios = result["portfolio"]
    history = read(OUT/"nav.csv")
    annual = read(OUT/"annual.csv")
    comparisons = read(OUT/"comparisons.csv")
    factors = read(OUT/"factors.csv")
    require(len(history)==result["audit"]["sessions"],"Session count")
    require(len(factors)==len(cfg["factors"])*len(cfg["horizons"]),"Incomplete factor grid")
    require([r["day"] for r in history]==sorted(set(r["day"] for r in history)),"Calendar order")
    detail = {}
    for name,s in portfolios.items():
        fills = read(WORK/(name+".csv"))
        cash = cfg["capital"]
        dp,accrued,buys = 0.,0.,0.
        for row in fills:
            action,day = row["side"],row["day"]
            qty,price,fee = (float(row[k]) for k in ("qty","price","fee"))
            if action in ("BUY","SELL"):
                require(qty.is_integer() and qty>0 and row["signal"]<day,"Execution timing or quantity")
                cash += qty*price*(1 if action=="SELL" else -1)-fee
                if action=="SELL" and fee:
                    dp += next(f["dp_rupees"] for f in reversed(cfg["fees"]) if f["from"]<=day)
                if action=="BUY":
                    buys += qty*price
            elif action=="ACCRUE":
                accrued += qty*price
        last = s["last"]
        require(isclose(accrued,last["dividends"],abs_tol=.01),"Receivables "+name)
        require(isclose(cash+accrued+last["stocks"],s["end_nav"],abs_tol=.01),"Reconciliation "+name)
        require(isclose(fsum(float(r["fee"]) for r in fills),s["costs"],abs_tol=.01),"Fees "+name)
        require(isclose(prod(1+float(r[name]) for r in annual),s["end_nav"]/cfg["capital"]),"Annual "+name)
        detail[name] = dict(last_purchase=s["last_buy"],dp_inr=dp,buy_notional=buys,
                   mean_ticket=buys/s["orders"]["BUY"],actual_cost_bp=s["costs"]*10000/buys,
                   break_even_cost_bp=(s["end_nav"]-cfg["capital"]+s["costs"])*10000/buys)
    gates = {}
    for test,key in [("FLOW-001","FLOW-001"),("FLOW-002","FLOW-002-delay")]:
        recent = next(r for r in comparisons if r["test"]==test and r["field"]=="lift" and r["period"]=="recent")
        gates[test] = dict(sample=int(recent["n"])>=cfg["minimum_days"],
            mean_hurdle=float(recent["mean"])*10000>cfg["hurdle_bps"],positive_lower=float(recent["low"])>0,
            profitable=portfolios[key]["end_nav"]>cfg["capital"],
            stress_profitable=portfolios[key+"-stress"]["end_nav"]>cfg["capital"],
            beats_index=portfolios[key]["end_nav"]>result["index_nav"],verified_data=False,independent_future=False)
    save(OUT/"checks.json",dict(gates=gates,ledger_checks=detail))
    print(len(portfolios),"portfolios reconciled,",len(factors),"factor tests",gates)


if __name__=="__main__":
    check()
