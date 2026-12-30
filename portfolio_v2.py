"""Unlevered cash replay. Orders use only information through the previous close and opening print."""
from collections import Counter, defaultdict
from hashlib import sha256
from math import floor, fsum
from statistics import fmean

from simulation import charges, size

# Arvind's two demerger entitlements. See the issuer documents linked in README.
# The child ISINs are settlement identifiers only. They never enter signal creation.
SPINOFFS = {("2018-11-28","INE034A01011"): (("INE955V01021",5),("INE294Z01018",27))}


def choose(row, cfg):
    if row["excess"] > 0 and row["rvol"] > 1:
        yield "Volume"
        if row["signal"] == "1":
            yield "FLOW-001"
        elif row["ret"] > 0 and row["delivery"] < cfg["flow002_delivery_below"]:
            yield "FLOW-002"


def allocation(cfg, row, nav, same_group):
    return min(cfg["daily_cap"]*nav, cfg["stock_cap"]*nav, cfg["participation"]*row["liquidity"],
               cfg["sector_cap"]*nav-same_group)


def whole(value):
    return floor(value+1e-8)


class Account:
    def __init__(self, cfg, label, delay=1, stress=1, strict=False):
        self.cfg, self.label, self.delay, self.stress = cfg, label, delay, stress
        self.strict = strict
        self.cash = self.peak = self.nav = cfg["capital"]
        self.dividends = self.costs = self.turnover = self.pnl = 0.
        self.pending, self.held, self.due = {}, {}, defaultdict(float)
        self.claims = {}
        self.count = Counter()
        self.curve, self.ledger = [], []

    def record(self, day, key, action, qty=0, price=0., fee=0., signal=""):
        self.count[action] += 1
        self.ledger.append([day, key, action, qty, price, fee, signal])
        self.costs += fee
        if action in ("BUY", "SELL"):
            self.turnover += price*qty

    def group_value(self, group):
        return fsum(p["mark"] for p in self.held.values() if p["group"] == group)

    def step(self, i, day, bars, candidates):
        cfg = self.cfg
        self.cash += self.due.pop(i,0.)
        order = self.pending.pop(i, None)
        if order:
            row, scheduled, cap = order
            key, group = row["id"], row["sector"]
            b = bars.get(key)
            budget = min(cap, self.cash, allocation(cfg, row, self.nav, self.group_value(group)))
            if key in self.held or not b or b.blocked & (5 if self.strict else 1):
                self.record(day,key,"MISS",signal=row["day"])
            else:
                qty = size(cfg,day,budget,b.open,self.stress)
                gross = qty*b.open
                if qty == 0 or gross < cfg["minimum_ticket"]:
                    self.record(day,key,"SMALL",signal=row["day"])
                else:
                    fee = charges(cfg,day,gross,False,self.stress)
                    self.cash -= gross+fee
                    self.held[key] = dict(qty=qty,basis=gross+fee,group=group,opened=i,
                                          mark=gross,exit=scheduled,signal=row["day"])
                    self.record(day,key,"BUY",qty,b.open,fee,row["day"])
        for key,claim in list(self.claims.items()):
            if key in bars:
                if key in self.held:
                    raise ValueError("Overlapping successor lots")
                self.held[key] = self.claims.pop(key)
                self.record(day,key,"DELIVERED",claim["qty"],signal=claim["signal"])
        for key, p in list(self.held.items()):
            b = bars.get(key)
            if b and (day,key) in SPINOFFS and not cfg.get("reserve_all"):
                if p["opened"] < i:
                    for child,ratio in SPINOFFS[day,key]:
                        count,remainder = divmod(p["qty"],ratio)
                        if remainder:
                            self.record(day,child,"FRACTION",remainder/ratio,signal=p["signal"])
                        if count:
                            self.claims[child] = dict(p,qty=count,basis=0.,mark=0.)
                            self.record(day,child,"CLAIM",count,signal=p["signal"])
            elif b and b.event == 2 and (day,b.symbol) in cfg.get("rights",()):
                # Plain rights offer. The original stock continues to trade. Never exercise
                # or sell the entitlement, keep the factor label quarantined independently.
                self.record(day,key,"RIGHTS_UNUSED",p["qty"],signal=p["signal"])
            elif not b or b.event == 2:
                # A separate, zero-valued claim. No imaginary sale or recovery proceeds.
                self.record(day,key,"RESERVE",p["qty"],signal=p["signal"])
                self.pnl -= p["basis"]
                del self.held[key]
                continue
            if i > p["opened"]:
                raw = p["qty"]*b.split
                p["qty"] = whole(raw)
                if raw-p["qty"] > 1e-8:
                    self.record(day,key,"FRACTION",raw-p["qty"],signal=p["signal"])
                if b.dividend:
                    self.dividends += b.dividend*p["qty"]
                    self.record(day,key,"ACCRUE",p["qty"],b.dividend,signal=p["signal"])
            p["mark"] = b.close*p["qty"]
            if i >= p["exit"]:
                if b.blocked & 2:
                    self.record(day,key,"CARRY",p["qty"],b.close,signal=p["signal"])
                    continue
                fee = charges(cfg,day,p["mark"],True,self.stress) if p["qty"] else 0.
                self.due[i+cfg["settlement_days"]] += p["mark"]-fee
                self.pnl += p["mark"]-fee-p["basis"]
                self.record(day,key,"SELL",p["qty"],b.close,fee,p["signal"])
                del self.held[key]
        held = fsum(p["mark"] for p in self.held.values())
        self.nav = self.cash+fsum(self.due.values())+held+self.dividends
        check = cfg["capital"]+self.pnl+self.dividends+fsum(p["mark"]-p["basis"] for p in self.held.values())
        if abs(self.nav-check) > .001 or self.cash < -.001:
            raise ArithmeticError((day, self.label, self.cash, self.nav, check))
        self.peak = max(self.nav,self.peak)
        self.curve.append(dict(day=day,nav=self.nav,cash=self.cash,unsettled=fsum(self.due.values()),
                               stocks=held,dividends=self.dividends,drawdown=self.nav/self.peak-1))
        # Candidates already have a common, reproducible order for all scenarios.
        for row in candidates:
            if row["id"] in self.held or any(o[0]["id"] == row["id"] for o in self.pending.values()):
                continue
            cap = allocation(cfg,row,self.nav,self.group_value(row["sector"]))
            if cap > 0 and cap >= cfg["minimum_ticket"]:
                self.pending[i+self.delay] = (row,i+cfg["hold"],cap)
                break

    def summary(self):
        last_buy = next((r[0] for r in reversed(self.ledger) if r[2]=="BUY"),None)
        return dict(end_nav=self.nav,net_return=self.nav/self.cfg["capital"]-1,last_buy=last_buy,
                    pending_claims=len(self.claims),
                    worst_drawdown=min(r["drawdown"] for r in self.curve),
                    costs=self.costs, turnover_rupees=self.turnover,
                    mean_invested=fmean(r["stocks"]/r["nav"] for r in self.curve),
                    orders=dict(self.count),last=self.curve[-1])


def pools(cfg, rows):
    groups = defaultdict(list)
    for row in rows.values():
        for name in choose(row,cfg):
            groups[name].append(row)
    for group in groups.values():
        group.sort(key=lambda r: sha256((cfg["seed"]+r["day"]+r["id"]).encode()).digest())
    return groups


def ticket(cfg, path, delay, stress=1):
    """Independent opportunity, path[0] is the signal date. Return net, event and status."""
    ticket = cfg["capital"]*cfg["stock_cap"]
    day, b = path[delay]
    event = max((bar.event for _,bar in path[:delay+1] if bar),default=0)
    if not b or b.blocked & 1:
        return 0., event, "miss"
    qty = size(cfg,day,ticket,b.open,stress)
    if qty*b.open < cfg["minimum_ticket"]:
        return 0., event, "small"
    cost = qty*b.open+charges(cfg,day,qty*b.open,False,stress)
    div = 0.
    for j in range(delay,len(path)):
        day, b = path[j]
        if not b or b.event == 2 or event == 2:
            return None, 2, "unresolved"
        event = max(event,b.event)
        if j > delay:
            qty = whole(qty*b.split)
            div += qty*b.dividend
        if j >= cfg["hold"] and not b.blocked & 2:
            value = qty*b.close
            fee = charges(cfg,day,value,True,stress) if qty else 0.
            return (value-fee+div-cost)/ticket, event, "ok" if j == cfg["hold"] else "late"
    return None, event, "censored"
