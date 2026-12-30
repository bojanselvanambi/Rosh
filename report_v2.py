"""Generate an offline report from the compact research outputs."""
import csv
import json
from pathlib import Path
from html import escape

ROOT = Path("review-v2")


def read(name):
    with (ROOT/(name+".csv")).open() as f:
        return list(csv.DictReader(f))


def amount(x):
    return "₹"+f"{float(x):,.0f}"


def pct(x):
    return f"{float(x):+.2%}"


def bp(x):
    return f"{float(x)*10000:+.1f}"


def table(names, rows):
    return ("<div class=scroll><table><thead><tr>"+"".join("<th>"+n+"</th>" for n in names.split("|"))+
            "</tr></thead><tbody>"+"".join("<tr>"+"".join("<td>"+escape(str(x))+"</td>" for x in row)+
            "</tr>" for row in rows)+"</tbody></table></div>")


def main():
    result = json.loads((ROOT/"results.json").read_text())
    prior = json.loads((ROOT/"legacy.json").read_text())
    portfolio = result["portfolio"]
    names = ["FLOW-001","Volume","FLOW-002","FLOW-002-delay"]
    columns = ["v1 · 001","v2 · 001","Volume","002 · immediate","002 · delayed","Nifty 500"]
    colors = ["#a88ccd","#62d7ca","#7dadff","#f57e72","#f9c466","#ecf0ed"]
    hist = read("nav")
    old = read("legacy-nav")
    if [r["day"] for r in old]!=[r["day"] for r in hist]:
        raise ValueError("Unequal calendars")
    lines = [[round(float(r["net"])) for r in old]]+[[round(float(r[k])) for r in hist] for k in names+["Nifty500"]]
    xdates = [r["day"] for r in hist]
    rows = []
    for k in names:
        v = portfolio[k]
        rows.append([k,amount(v["end_nav"]),pct(v["net_return"]),pct(v["worst_drawdown"]),
                     amount(v["costs"]),v["orders"].get("SELL",0),v["orders"].get("RESERVE",0),
                     amount(portfolio[k+"-gross"]["end_nav"]),amount(portfolio[k+"-stress"]["end_nav"]),
                     amount(portfolio[k+"-strict"]["end_nav"]),v["last_buy"],
                     amount(portfolio[k+"-no-floor"]["end_nav"])])
    comparisons = [[r["test"],r["period"],r["n"],bp(r["mean"]),bp(r["low"]),bp(r["high"])]
                  for r in read("comparisons") if r["period"] in ("all","recent") and r["field"]=="lift"]
    factors = read("factors")
    sections = []
    for h in ("1","5","10","20","60"):
        stats = []
        for r in factors:
            if r["horizon"]==h:
                stats.append([r["factor"],*[f"{float(r[k]):+.4f}" for k in ("rank_ic","proxy_neutral","abs_move_rank")],
                         f"{float(r['holm_p']):.3g}",bp(r["d1"]),bp(r["d10"]),bp(r["gross_spread"]),
                         f"{float(r['daily_top_churn']):.0%}"])
        sections.append(f"<details {'open' if h=='5' else ''}><summary>{h} session{'s' if h!='1' else ''}</summary>"+
                  table("Factor|Rank IC|Proxy neutral|Abs. move IC|Holm p|Bottom bp|Top bp|Gap bp|Churn",stats)+"</details>")
    page = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Rosh 02 • Research notebook</title>
<style>
*{box-sizing:border-box}body{max-width:1140px;padding:4vw 3vw 8vw;margin:auto;background:#101922;color:#ecf0ed;font:16px/1.55 system-ui,sans-serif}
h1{font-size:clamp(30px,5vw,58px);letter-spacing:-.05em;margin:.2em 0}h2{margin:2em 0 .4em;letter-spacing:-.04em}
b,a{color:#62d7ca}p{color:#b9c8d6;max-width:86ch}header{display:flex;justify-content:space-between;font:600 13px monospace;letter-spacing:.11em;color:#f9c466}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}
td,th{padding:.7em;text-align:right;border-bottom:1px solid #304152;white-space:nowrap}
td:first-child,th:first-child{text-align:left}th{font-weight:500;color:#a6bbcf}tr:hover{background:#203044}
figure{margin:1.5em 0 0;background:#16232f;padding:1.3em;border-radius:12px}canvas{display:block;width:100%;height:320px}
label{font-size:14px;white-space:nowrap;margin-right:1em}input{accent-color:currentColor}
output{display:block;min-height:48px;font-size:13px;color:#bccdda;font-variant-numeric:tabular-nums}
details{margin:12px 0;padding:12px;border:1px solid #304152;border-radius:8px}summary{cursor:pointer}footer{margin-top:3em}
</style><header><b>ROSH / 02</b><span>RESEARCH ONLY</span></header>
<h1>What survived trading costs?</h1>
<p>30 Dec 2016 – 29 Dec 2026 · 2,477 sessions · ₹1 lakh each · No leverage</p>"""
    page += f"""<p>Original FLOW-001 finished at <b>{amount(prior['net']['end_nav'])}</b> after modeled costs.
Its separate zero-cost run finished at {amount(prior['gross']['end_nav'])}. Sizing and reinvestment differ between paths.
The Nifty 500 price index reached {amount(result['index_nav'])} on the same starting scale.</p>
<figure><div id=keys></div><canvas id=plot aria-label="Daily account values"></canvas><output id=readout></output></figure>
<h2>Cash portfolios</h2>"""
    page += table("v2 run|End NAV|Return|Drawdown|Fees + friction|Sales|Reserved|Zero cost|2× friction|Strict bands|Final buy|No minimum",rows)
    page += """<p>V2 limits new orders to one daily with a ₹10,000 minimum. Reserved claims are marked at zero when prices or terms are unresolved. Gross, double-friction and stricter opening-band columns show ending NAV from independent replays. Holdings and accrued dividends are included in NAV.</p>
<p><b>Why do lines flatten?</b> The 20% issuer cap and ₹10,000 minimum make orders infeasible near ₹50,000 NAV. The last column removes the minimum as a diagnostic. The matched comparisons below continue independently through the decade.</p>
<h2>Does the rule improve the average trade?</h2>
<p>FLOW-001 compares matched volume winners. FLOW-002 compares delayed with immediate entry in the same low-delivery names. Positive differences favor the rule. Intervals use daily averages and Newey–West errors. Recent starts in 2024.</p>"""
    page += table("Test|Period|Dates|Lift bp|95% low|95% high",comparisons)
    page += """<h2>Factor research</h2><p>Each IC is a daily cross-sectional correlation averaged across dates.
Positive rank IC means higher values tended to precede higher returns. Absolute moves measure magnitude.
Decile gaps are gross, with no short sale or costs simulated. Churn measures daily changes to the top tenth.</p>"""
    page += "".join(sections)
    page += """<h2>Limits</h2><p>The decade was already examined. No historical band coverage, point-in-time industry master, auction fill records or fully verified corporate-action entitlement ledger. Sector groups use lagged correlations. Nifty 500 is a price index. The dated cost model is estimated. No independent future validation.</p>
<footer><a href="results.json">Audit &amp; results</a> · <a href="annual.csv">Annual returns</a> · <a href="factors.csv">Full factor grid</a> · <a href="comparisons.csv">Comparisons</a></footer>
<script>const [dates,series,labels,colors]="""+json.dumps([xdates,lines,columns,colors],separators=(",",":"))+""";
const canvas=document.getElementById('plot'),ctx=canvas.getContext('2d'),n=dates.length;
const switches=labels.map((name,i)=>{
 let label=document.createElement('label'),input=document.createElement('input')
 input.type='checkbox';input.checked=i!==2;label.style.color=colors[i];input.onchange=()=>render(n-1)
 label.append(input,name);document.getElementById('keys').append(label);return input
})
function render(pos){
 let w=canvas.clientWidth,h=canvas.clientHeight,s=devicePixelRatio||1
 canvas.width=w*s;canvas.height=h*s;ctx.scale(s,s)
 let active=series.map((v,i)=>i).filter(i=>switches[i].checked)
 let max=Math.ceil(Math.max(100000,...active.map(i=>Math.max(...series[i])))/40000)*40000
 let x=i=>48+(w-60)*i/(n-1),y=v=>h-30-(h-55)*v/max
 ctx.font='12px system-ui';ctx.fillStyle='#a6bbcf';ctx.strokeStyle='#304152'
 for(let j=0;j<=4;j++){let v=j*max/4;ctx.fillText(v/1000+'k',3,y(v)+4);ctx.beginPath();ctx.moveTo(46,y(v));ctx.lineTo(w,y(v));ctx.stroke()}
 for(let j=0;j<=4;j++){let k=Math.round((n-1)*j/4);ctx.fillText(dates[k].slice(0,4),x(k)-17,h-6)}
 let info=[dates[pos]]
 for(let i of active){ctx.beginPath();ctx.strokeStyle=colors[i];ctx.lineWidth=1.7;series[i].forEach((v,j)=>ctx.lineTo(x(j),y(v)));ctx.stroke();info.push(labels[i]+' ₹'+series[i][pos].toLocaleString('en-IN'))}
 ctx.fillStyle='#a6bbcf';ctx.fillRect(x(pos),15,1,h-44);document.getElementById('readout').textContent=info.join('   ·   ')
}
canvas.onpointermove=e=>render(Math.min(n-1,Math.max(0,Math.round((e.offsetX-48)*(n-1)/(canvas.clientWidth-60)))))
window.onresize=()=>render(n-1);render(n-1)
</script></html>"""
    (ROOT/"index.html").write_text(page,encoding="utf-8")


if __name__=="__main__":
    main()
