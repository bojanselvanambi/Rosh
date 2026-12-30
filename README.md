# Rosh v2 · Indian equity factor research

**Research only. Both hypotheses fail the recent after-cost hurdle.** All dates in this study were previously exposed. V1 is preserved at [v1.0.0](https://github.com/bojanselvanambi/Rosh/tree/v1.0.0) and its original results remain in `review/`. This branch has no live execution. Paper promotion is disabled.

[Offline dashboard](review-v2/index.html) · [Frozen protocol](PROTOCOL.md) · [Portfolio results](review-v2/results.json) · [Validation checks](review-v2/checks.json) · [Yearly returns](review-v2/annual.csv) · [Comparisons](review-v2/comparisons.csv) · [Factor grid](review-v2/factors.csv)

Open the HTML file locally after cloning. Tick a series to show or hide it and move the pointer over the plot for daily account values. Data covers 30 December 2016 to 29 December 2026 with 145 earlier sessions for warm-up. Each cash simulation starts with ₹100,000.

| Portfolio | Ending NAV | Last purchase | Ending NAV without ₹10,000 order minimum |
|---|---:|---|---:|
| FLOW-001 v2 | ₹49,581 | 23 Jul 2019 | ₹13,800 |
| Volume | ₹47,754 | 21 Sep 2018 | ₹4,388 |
| FLOW-002 immediate | ₹49,803 | 13 May 2019 | ₹1,268 |
| FLOW-002 delayed | ₹49,995 | 28 Jan 2019 | ₹906 |

The ₹10,000 order minimum and 20% issuer cap prevented continued purchases once capital dropped near ₹50,000. Flat account values after that point show inactivity. Independent fixed-ticket comparisons continue through the full sample. The Nifty 500 price index reached ₹3,38,787 on the same starting scale.

## How the lab works

```mermaid
flowchart LR
    NSE[NSE bhavcopy, MTO, PR] --> Stage[Verify dates, identifiers and actions]
    Stage --> CH[ClickHouse Local and Parquet]
    CH --> CPP[C++20 rolling features]
    CPP --> Labels[Forward labels and deciles]
    CPP --> Tests[Matched and delayed-entry tests]
    CPP --> Cash[Cash, costs, claims and settlement]
    Labels --> Stats[Rank IC, HAC intervals, Holm]
    Tests --> Stats
    Cash --> Check[Reconcile portfolios]
    Stats --> Report[Research report]
    Check --> Report
```

**V1 replay.** The original base strategy, changing only starting capital, finished at ₹1,981 after costs and ₹1,13,899 without costs. The paths executed different trades because costs change future capital. The net replay had 6,153 sales, ₹98,064 of modeled charges and friction, and ₹300 of stale ending marks. See [legacy summary](review-v2/legacy.json).

**FLOW-001.** Price return must beat the Nifty 500 and both volume and delivery percentage must exceed their own previous 20-session medians. Among 125,298 eligible signals on study dates, 38,078 usable one-to-one pairs remained after strict matching and outcome checks. Matched net performance averaged −31.58 bp against −48.17 bp for matched controls. The relative improvement fell from +16.59 bp over the decade to +2.19 bp from 2024 onward. The recent 95% interval spans −10.68 to +15.06 bp. Matching is selective. A separate Volume portfolio includes all relative winners with elevated volume.

**FLOW-002.** For a positive outperformer with elevated volume, delivery below 25% and at or below its own median, test delaying a long entry from T+1 to T+2 open while keeping the T+5 close exit. This definition was selected after external review of the same decade. Across 45,690 valid comparisons, the delayed ticket averaged −70.40 bp against −85.08 bp immediately. The recent improvement was +6.86 bp with a 95% interval of −6.29 to +20.01 bp. Mean next-day intraday excess was −26.54 bp over the decade. No short trade is modeled.

**Factor interpretation.** The six features are relative delivery percentage, absolute delivery percentage, relative volume, stock minus market return, close location in the day's range and trailing volatility. At five sessions the daily average Spearman IC of relative delivery was 0.02705. Its partial rank correlation was 0.00009 after demeaning within proxy groups and projecting out ranks of the other five features and liquidity. This does not show an independent trading edge. Gross return deciles use complete labels. [Missing label counts](review-v2/label_coverage.json) quantify selection risk. Capacity is an equal-ticket estimate from lagged turnover of the least liquid top-decile constituent. It does not predict executable depth.

## Reproduce under WSL or Linux

Use x86-64 Ubuntu with Python 3.14, curl and dpkg-deb. From Windows PowerShell in the repository, prefix these commands with `wsl --exec`. First run uses the pinned compiler and ClickHouse downloads in setup.py. Local runs and raw data are ignored by Git. Run on a fresh checkout to avoid overwriting a prior test report.

```sh
python3 -m unittest -q
python3 archive.py
python3 history.py
python3 rosh.py prepare
python3 rosh.py portfolios
python3 rosh.py factors
python3 verify_v2.py
python3 report_v2.py
```

`archive.py` requires access to NSE archives. Existing complete raw files are cached. The optional `supplement.py` runs before staging if price-band files are available. The published run has zero band coverage. Independent index cross-checks of missing archives were incomplete after access errors. Inspect coverage and re-run staging after any raw or reference change. `rosh.py all` combines the three rosh.py steps. Code and dataset hashes are recorded in the two manifests. Daily local ledgers and comparison records live under `runs/v2/`. To repeat the old replay, start from a separate v1.0.0 checkout with its original staged bars and complete decade run. From that directory invoke `python3 /path/to/rosh-v2/legacy_replay.py runs/decade/TIMESTAMP runs/v1-1lakh` using the appropriate absolute script path and run folder.

## Audit notes and remaining limits

* The engine validates daily identity, OHLC, delivery denominators and the Nifty 500 previous-close chain. The universe uses trading history, including later disappearances. It lacks an official point-in-time equity master and historical issuer classifications. Proxy groups use lagged correlations to sector indices. Archive publication timestamps and calendar completeness remain unverified.
* 5,403 delivery mismatches were quarantined. On 11 September 2026 the engine had no candidates and processed existing holdings normally. There were 523 review-action notices. Histories reset for ambiguous events. Fixed-ticket studies drop unresolved outcomes with counts, tag events through actual exit, purge year-crossing windows and weight each signal date equally. The daily mean uncertainty estimate uses Newey–West lags of at least 10. The factor grid applies Holm adjustment only to the 30 primary rank tests.
* Corrected WELENT's leading decimal and [KRITIKA's ex-date](https://archives.nseindia.com/content/circulars/CML53446.pdf). After the initial replay, the accounting model was refined for [plain rights issues](https://www.southindianbank.com/userfiles/file/corrigendum-notice%20to%20investors_3_17.pdf) and [Arvind's distribution ratios](https://www.arvind.com/sites/default/files/scheme_of_arrngmnt/Apportionment%20of%20Cost%20of%20Acquisition%20of%20Shares__.pdf). The parent's continuing shares are retained. Rights are left unexercised. Arvind Fashions and Anup claims are valued at zero until an EQ record becomes available, with whole shares then sold at an eligible close. This assumes timely delivery. Missing quotes and unsupported conversions are permanently reserved at zero, a conservative stress assumption. The reserve variant retains the earlier treatment. Unresolved mergers, rights value, fractional payouts and other missing entitlements can materially distort NAV.
* Next-open and closing fills are proxies. The strict scenario skips ambiguous openings near common upper limits. A flat daily range can delay exits. No intraday queue, real bid/ask history, auction participation, order impact calibration or assured fills. Nifty 500 is a price benchmark. Dividends accrue in NAV and remain unavailable for purchases. Sale proceeds are restricted for two trading sessions throughout. The dated schedule in decade.json estimates zero brokerage, DP, transaction taxes, stamp, exchange and regulatory fees, applicable service taxes and 8 bp execution friction per side. Personal income taxes and precise historical contract notes are outside the model.
* Deterministic selection, an issuer cap of 20%, group cap of 25%, and one daily purchase change portfolio construction from v1. The ₹10,000 minimum stops most buying around ₹50,000 NAV. The no-floor scenario was added after observing this effect. Zero-cost, 2× friction and other variants are separate paths with different trades. The checks file also shows realized cost and break-even cost in basis points per rupee purchased on each fixed path. A negative break-even value means the same positions lost money before fees. Historical results cannot unlock a paper or live account.
