"""Event studies and long-only, cash-limited session replay. All prices are proxies."""
import csv
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import NamedTuple


class Bar(NamedTuple):
    symbol: str
    sector: str
    open: float
    close: float
    benchmark: float
    split: float
    dividend: float
    blocked: int
    event: int = 0


def load(path, days):
    market = {day: {} for day in days}
    with path.open() as source:
        for line in source:
            day, key, symbol, sector, op, _, _, close, _, _, _, index, split, div, block, event = line.split()
            if day in market:
                market[day][key] = Bar(symbol, sector, float(op), float(close), float(index),
                                       float(split), float(div), int(block), int(event))
    for day, bars in market.items():
        if not bars:
            raise ValueError("Missing market " + day)
    return market


def features(path):
    result = defaultdict(dict)
    with path.open() as source:
        for row in csv.DictReader(source, delimiter="\t"):
            for name in ("rvol", "rdel", "excess", "vol", "liquidity"):
                row[name] = float(row[name])
            result[row["day"]][row["id"]] = row
    return result


def charges(cfg, day, gross, sell, stress=1):
    f = next((x for x in reversed(cfg["fees"]) if x["from"] <= day), None)
    if not f:
        raise ValueError(f"No fee schedule for {day}")
    stamp = f.get("stamp_sell_bps", 0) if sell else f["stamp_buy_bps"]
    taxes = gross * (f["stt_bps"] + stamp) / 10000
    services = f["brokerage_rupees"] + gross * f["exchange_bps"] / 10000
    sebi = gross * f["sebi_bps"] / 10000
    if day >= "2022-07-18":
        services += sebi
    else:
        taxes += sebi
    execution = gross * (f["half_spread_bps"] + f["slippage_bps"]) * stress / 10000
    return taxes + services * (1 + f["gst"]) + execution + (f["dp_rupees"] if sell else 0)


def size(cfg, day, budget, price, stress):
    fixed = charges(cfg, day, 0, False, stress)
    unit = price + charges(cfg, day, price, False, stress) - fixed
    return max(0, math.floor((budget - fixed) / unit))


def groups(row):
    if row["excess"] <= 0:
        return
    yield "Strength"
    if row["rvol"] > 1:
        yield "Volume"
    if row["rdel"] > 1:
        yield "Delivery"
    if row["signal"] == "1":
        yield "Flow"


def outcome(cfg, market, days, i, key, stress=1):
    """A fixed cash ticket, including unspent cash. A missed buy stays in cash."""
    ticket = cfg["capital"] * cfg["stock_cap"]
    target = i + cfg["hold"]
    entry = days[i + 1]
    first = market[entry].get(key)
    if first is None or first.blocked & 1:
        return 0., None, "miss", target
    qty = size(cfg, entry, ticket, first.open, stress)
    if not qty:
        return 0., None, "unaffordable", target
    gap = first.open * first.split / market[days[i]][key].close - 1
    cost = first.open * qty
    paid = cost + charges(cfg, entry, cost, False, stress)
    dividends = 0.
    for j in range(i + 1, len(days)):
        day = days[j]
        bar = market[day].get(key)
        if bar is None:
            continue
        if j > i + 1:
            qty *= bar.split
            dividends += qty * bar.dividend
        if j >= target and not bar.blocked & 2:
            gross = qty * bar.close
            net = gross + dividends - paid - charges(cfg, day, gross, True, stress)
            return net / ticket, gap, "closed" if j == target else "late", j
    return None, gap, "pending", len(days)


def fold(day, cfg):
    return "holdout" if day >= cfg["holdout"] else day[:4]


def study(cfg, market, days, signals, stress=1):
    records = []
    index = [next(iter(market[d].values())).benchmark for d in days]
    for i, day in enumerate(days[:-cfg["hold"]]):
        if day < cfg["start"] or fold(day, cfg) != fold(days[i + cfg["hold"]], cfg):
            continue
        for key, row in signals[day].items():
            if row["control"] == "-":
                continue
            control = row["control"]
            net, gap, status, end = outcome(cfg, market, days, i, key, stress)
            peer, _, other, peer_end = outcome(cfg, market, days, i, control, stress)
            last = max(end, peer_end)
            valid = last < len(days) and fold(days[last], cfg) == fold(day, cfg)
            regime = "early" if i < 20 else ("up" if index[i] > index[i-20] else "flat/down")
            records.append(dict(day=day, fold=fold(day, cfg), regime=regime, symbol=row["symbol"],
                                control=signals[day][control]["symbol"], overnight=gap,
                                flow=net if valid else None, peer=peer if valid else None,
                                lift=net - peer if valid else None, status=status, peer_status=other,
                                event=max((market[d][k].event for k in (key,control)
                                           for d in days[i:last+1] if k in market[d]),
                                          default=0)))
    return records


@dataclass
class Position:
    qty: float
    basis: float
    mark: float
    sector: str
    due: int
    symbol: str
    dividends: float = 0.


def replay(cfg, market, days, signals, strategy="Flow", stress=1):
    positions = {}
    cash = peak = cfg["capital"]
    curve, ledger = [], []
    index_start = None
    for i, day in enumerate(days):
        if day < cfg["start"]:
            continue
        bars = market[day]
        index = next(iter(bars.values())).benchmark
        if index_start is None:
            index_start = index
        old_equity = cash + sum(p.qty * p.mark for p in positions.values())
        exposure = defaultdict(float)
        for key, p in positions.items():
            bar = bars.get(key)
            if bar:
                p.qty *= bar.split
                p.mark = bar.open
                p.symbol = bar.symbol
                p.dividends += p.qty * bar.dividend
                cash += p.qty * bar.dividend
            exposure[p.sector] += p.qty * p.mark
        equity = cash + sum(exposure.values())
        # Freeze candidates at t-1. No same-session closing data determines buy size.
        prior = days[i-1] if i else None
        picks = [r for r in signals.get(prior, {}).values()
                 if strategy in groups(r) and r["id"] not in positions] if prior and prior >= cfg["start"] else []
        allowance = min(cash, cfg["daily_cap"] * equity)
        ticket = min(cfg["stock_cap"] * equity, allowance / max(1, len(picks)))
        for row in picks:
            key, sector = row["id"], row["sector"]
            bar = bars.get(key)
            reason = ""
            if not bar or bar.blocked & 1:
                reason = "missing" if not bar else "blocked"
            else:
                budget = min(ticket, cash, cfg["sector_cap"] * equity - exposure[sector],
                             row["liquidity"] * cfg["participation"])
                qty = size(cfg, day, budget, bar.open, stress)
                if not qty:
                    reason = "cap/cash"
            if reason:
                ledger.append((day, key, row["symbol"], "MISS", 0, "", 0, "", reason))
                continue
            gross = qty * bar.open
            fees = charges(cfg, day, gross, False, stress)
            positions[key] = Position(qty, gross + fees, bar.open, sector, i + cfg["hold"] - 1, bar.symbol)
            exposure[sector] += gross
            cash -= gross + fees
            ledger.append((day, key, bar.symbol, "BUY", qty, bar.open, fees, "", "open proxy"))
        for key, p in list(positions.items()):
            bar = bars.get(key)
            if bar:
                p.mark = bar.close
            if i < p.due:
                continue
            if not bar or bar.blocked & 2:
                ledger.append((day, key, p.symbol, "CARRY", p.qty, "", 0, "", "exit unavailable"))
                continue
            gross = p.qty * bar.close
            fees = charges(cfg, day, gross, True, stress)
            cash += gross - fees
            ledger.append((day, key, p.symbol, "SELL", p.qty, bar.close, fees,
                           gross - fees - p.basis + p.dividends, "late" if i > p.due else "close proxy"))
            del positions[key]
        if cash < -.001:
            raise ArithmeticError("Negative cash")
        nav = cash + sum(p.qty * p.mark for p in positions.values())
        peak = max(nav, peak)
        curve.append(dict(day=day, nav=nav, cash=cash, holdings=len(positions),
                          change=nav / old_equity - 1, drawdown=nav / peak - 1,
                          benchmark=index / index_start - 1, stale=sum(k not in bars for k in positions)))
    return curve, ledger, positions


LEDGER = ["day", "id", "symbol", "side", "shares", "proxy_price", "charges_with_friction", "realized_pnl", "reason"]
