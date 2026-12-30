"""Cross-sectional factor diagnostics. Daily equal weighting, no fitted trading parameters."""
from collections import defaultdict, Counter
from math import erfc, sqrt, sumprod, fsum
from statistics import fmean


def hac(series, lags=10):
    n = len(series)
    if not n:
        return dict(n=0,mean=None,low=None,high=None,p=None)
    mu = fmean(series)
    if n <= 2*lags:
        return dict(n=n,mean=mu,low=None,high=None,p=None)
    x = [v-mu for v in series]
    variance = sumprod(x,x)
    for k in range(1,lags+1):
        variance += 2*(1-k/(lags+1))*sumprod(x[k:],x[:-k])
    se = sqrt(max(0.,variance))/n
    return dict(n=n,mean=mu,low=mu-1.96*se,high=mu+1.96*se,
                p=erfc(abs(mu)/se/sqrt(2)) if se else None)


def ranks(values):
    order = sorted(range(len(values)),key=values.__getitem__)
    result = [0.]*len(values)
    i = 0
    while i < len(order):
        j = i+1
        while j < len(order) and values[order[j]] == values[order[i]]:
            j += 1
        for k in range(i,j):
            result[order[k]] = (i+j-1)*.5
        i = j
    return result


def center(values):
    m = fmean(values)
    return [x-m for x in values]


def neutral(values, groups):
    out = values.copy()
    for members in groups.values():
        mean = fmean(values[k] for k in members)
        for k in members:
            out[k] -= mean
    return out


def corr(x,y):
    denom = sqrt(sumprod(x,x)*sumprod(y,y))
    return sumprod(x,y)/denom if denom else None


def partial(x,y,controls):
    # Gram-Schmidt projection on same-date ranks, after proxy fixed effects.
    basis = []
    def residual(v):
        for w,norm in basis:
            beta = sumprod(v,w)/norm
            v = [a-beta*b for a,b in zip(v,w)]
        return v
    for v in controls:
        w = residual(v)
        norm = sumprod(w,w)
        if norm > 1e-9:
            basis.append((w,norm))
    return corr(residual(x),residual(y))


def label_paths(cfg,days,i,market,rows,counters):
    """Forward gross returns. Uncertain execution is left to the cash simulator."""
    horizons = set(h for h in cfg["horizons"] if i+h<len(days) and days[i+h][:4]==days[i][:4])
    if not horizons:
        return {}
    result = defaultdict(list)
    ahead = [market[d] for d in days[i+1:i+1+max(horizons)]]
    for key,row in rows.items():
        qty,div = 1.,0.
        for j,bars in enumerate(ahead,1):
            bar = bars.get(key)
            if bar is None or bar.event == 2:
                break
            if j == 1:
                price = bar.open
            else:
                qty *= bar.split
                div += qty*bar.dividend
            if j in horizons:
                result[j].append((row,(qty*bar.close+div)/price-1))
    for h in horizons:
        counters[h]["eligible"] += len(rows)
        counters[h]["unresolved"] += len(rows)-len(result[h])
    return result


class Panel:
    def __init__(self,cfg):
        self.cfg = cfg
        self.series = defaultdict(list)
        self.coverage = defaultdict(Counter)
        self.previous = {}

    def observe(self,day,rows,labels,benchmark):
        # Churn and capacity use the signal universe before observing future coverage.
        current = list(rows.values())
        for feature in self.cfg["factors"]:
            order = sorted(current,key=lambda r:(r[feature],r["id"]))
            n = len(order)//10
            if not n:
                continue
            top = order[-n:]
            keys = {r["id"] for r in top}
            old = self.previous.get(feature,keys)
            churn = 1-len(old&keys)/max(len(old),len(keys))
            self.previous[feature] = keys
            capacity = n*min(r["liquidity"] for r in top)*self.cfg["participation"]
            self.series[feature,0].append((churn,capacity))
        for h,pairs in labels.items():
            if len(pairs)<100:
                continue
            sample,rets = zip(*pairs)
            groups = defaultdict(list)
            for k,row in enumerate(sample):
                groups[row["sector"]].append(k)
            y = center(rets)
            ry = center(ranks(rets))
            ny = neutral(ry,groups)
            ay = center(ranks([abs(r) for r in rets]))
            across = {f:[row[f] for row in sample] for f in [*self.cfg["factors"],"liquidity"]}
            rx = {f:center(ranks(x)) for f,x in across.items()}
            nx = {f:neutral(x,groups) for f,x in rx.items()}
            for f in self.cfg["factors"]:
                if f == "rdel":
                    controls = [nx[k] for k in ("excess","rvol","liquidity","vol","location","delivery")]
                    self.series["partial",h].append(partial(nx[f],ny,controls))
                order = sorted(range(len(pairs)),key=across[f].__getitem__)
                deciles = [fmean(rets[k] for k in order[d*len(order)//10:(d+1)*len(order)//10]) for d in range(10)]
                self.series[f,h].append([corr(center(across[f]),y),corr(rx[f],ry),corr(nx[f],ny),
                    corr(rx[f],ay),deciles[-1]-deciles[0],deciles[-1]-benchmark[h],*deciles])

    def summarize(self):
        reports = []
        for f in self.cfg["factors"]:
            for h in self.cfg["horizons"]:
                data = self.series[f,h]
                if not data:
                    continue
                columns = [[x for x in col if x is not None] for col in zip(*data)]
                ic,rank,group,amplitude,spread,excess,*deciles = columns
                lag = max(10,h-1)
                info = hac(rank,lag)
                move = hac(spread,lag)
                churn,capacity = zip(*self.series[f,0])
                part = [v for v in self.series["partial",h] if v is not None] if f=="rdel" else []
                reports.append(dict(factor=f,horizon=h,dates=len(rank),ic=fmean(ic) if ic else None,
                    rank_ic=info["mean"],low=info["low"],high=info["high"],p=info["p"],
                    proxy_neutral=fmean(group) if group else None,partial_rank=hac(part,lag)["mean"],
                    abs_move_rank=fmean(amplitude) if amplitude else None,
                    gross_spread=move["mean"],spread_low=move["low"],spread_high=move["high"],
                    top_index=fmean(excess),daily_top_churn=fmean(churn),mean_capacity_inr=fmean(capacity),
                    **{"d"+str(d+1):fmean(col) for d,col in enumerate(deciles)}))
        adjusted = 0.
        for i,row in enumerate(sorted(reports,key=lambda r:1 if r["p"] is None else r["p"])):
            adjusted = min(1.,max(adjusted,(len(reports)-i)*(1 if row["p"] is None else row["p"])))
            row["holm_p"] = adjusted
        return reports
