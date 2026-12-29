# Rosh · Independent review brief

## Prompt to give another model

> Audit FLOW-001 independently. Can higher delivery participation improve stock selection, and can the long-only portfolio earn a positive return after transaction costs? Keep the existing rules fixed for the first replication. Start with the specification below. Form your own checks before reading the reported results. Independently reconstruct portfolio NAV and the matched comparison from the CSVs, then test for leakage, survivorship bias, matching bias, overstated fill quality and incorrect charges. Rebuild from NSE data if your environment permits. State precisely what you ran, what you inferred from supplied files, and what you could not verify. Report discrepancies with file references, magnitude and direction of likely bias. Give separate verdicts on relative selection, absolute profit and readiness for paper trading. Label new variants exploratory. Use no real orders.

## Research design

The study runs from 30 December 2016 through 29 December 2026. It uses 145 warm-up sessions and 2,477 evaluation sessions. The 2024–25 comparison restarts both portfolios in cash. This is a retrospective check. Part of 2026 had already been inspected and there is no independently sealed prospective sample.

1. For each trading day, take historical NSE EQ shares with INE identifiers and 120 consecutive prior observations. Require valid delivery data today and in the prior 20 sessions. Rank eligible stocks by median rupee turnover over the prior 60 sessions and retain up to 500. Earlier observations are adjusted for share-count changes as they become effective.
2. After the close require all three strict inequalities. Today's volume must exceed its own previous 20-session median, today's delivery percentage must exceed its own previous 20-session median, and the stock's corporate-action-adjusted return must exceed the Nifty 500 price return. Delivery activity gives no direct investor identity or trade direction.
3. For each qualifying stock, find a same-day index outperformer with elevated volume and delivery percentage at or below its median. Match greedily in liquidity order without replacement, using the same group. Minimize summed squared differences normalized by calipers of 2 percentage points in excess return, a 2× relative-volume ratio, a 4× liquidity ratio and 1.5 percentage points in trailing volatility. Reject candidates outside any caliper.
4. **Event study.** Use a fixed ₹50,000 budget per stock. Enter at the following open and target the fifth holding session's close. A missed buy stays in cash. A blocked exit waits. Keep comparable completed pairs within the same fold, average net differences by signal date and equally weight those dates. Use 2,000 circular bootstrap draws with ten consecutive observed dates per block. The signal-close to next-open gap is outside the return.
5. **Portfolio.** Start with ₹10 lakh, long only. Divide up to 20% of opening equity among new qualifying names, including unmatched ones. Skip existing holdings. Cap entries at 5% per name, 25% per group and 0.1% of lagged median turnover. Use whole shares and available cash. Cash earns zero. Positions still held at the end are marked to market. The Volume portfolio omits the delivery condition.
6. **Costs.** See decade.json for dated rates. Model zero delivery brokerage, STT, stamp, exchange and IPFT charges, SEBI fees, service tax or GST, DP charges per sale, 3 bp half-spread and 5 bp slippage on each side. Historical residence, broker tariffs and execution prices are assumptions. Personal income and capital gains taxes are excluded. Gross and higher-cost scenarios rerun sizing independently.

## How to check it

The review directory contains derived outputs of run 20261230-001305. Each base file has a proxy counterpart. The main run treats unknown sectors as one bucket. The proxy uses the highest prior 60-session correlation with a sector index after subtracting market returns. Neither supplies verified historical sector membership.

| Independent check | Files and method |
|---|---|
| Portfolio accounting | Sum realized_pnl on SELL rows in review/base_orders.csv. Add the sum of qty × mark + dividends − basis in review/base_open.csv and initial capital. Reconcile to the final NAV in review/base_Flow.csv. Check cash, holding periods, duplicate positions, exposure and stale marks by date. |
| Incremental selection | From review/base_pairs.csv, recompute flow − peer for valid rows. Average by day before averaging across dates. Check missed buys, delayed exits, unresolved pairs, overlap, sign stability by year, sensitivity to block length and balance across matches. |
| Economic significance | Compare review/base_Gross.csv, base_ChargesOnly.csv, base_Flow.csv, base_DoubleFriction.csv and base_Volume.csv. Reprice a sample of orders independently. Check how DP fees scale with actual ticket size. |
| Data integrity | Inspect review/coverage.csv, issues.csv, base_exposure_reviews.csv, reference.csv and review/manifest.json. Compare dates, checksums, ex-date notices, symbol changes and missing securities. Rebuild raw history to audit the ranking and matches directly. |
| Code paths | archive.py fetches historical files. history.py and warehouse.py normalize them. engine.cpp screens and matches. simulation.py handles fills and cash. research.py computes intervals. decade.py runs the decade study and decade_report.py renders the dashboard. lab.py is the separate pilot and paper workflow. |

### Fresh reproduction

Run from the project root on x86-64 Linux or Ubuntu under WSL. Python 3.11+, curl and dpkg-deb are required. The first build downloads the pinned compiler and ClickHouse Local. A full rebuild needs network access, several GB of disk space and thousands of NSE archive requests. The review bundle excludes raw NSE files, the compiled binary, Parquet bars and full feature tables.

```bash
python3 lab.py build
python3 -m unittest -v
python3 archive.py
python3 history.py
python3 decade.py
```

Use the new runs/decade timestamp printed by the last command. Compare manifest.json first, including the calendar, code, reference and staged data hashes. Then compare results.json, audit.json, yearly tables and individual records. The archived run included targeted restaging of four corrected ex-dates. Check PDSL on 26 August 2022, 360ONE on 2 March 2023, KAMOPAINTS on 1 August 2023 and RPEL on 29 November 2024. A source revision or replay mismatch warrants investigation. If archive access fails, identify the exact failed step and limit claims to what the available inputs permit.

## Results to challenge

| Measure | Archived base result |
|---|---:|
| Gross cumulative return | +22.84% |
| Cumulative return after modeled charges before spread and slippage | −54.87% |
| Net cumulative return | −67.04% |
| Ending portfolio value | ₹3,29,630.97 |
| Maximum drawdown | −67.57% |
| 2024–25 separate portfolio return | −15.46% |
| Completed matched pairs | 105,770 |
| Mean five-session return of matched signals | −23.4 bp |
| Mean five-session return of controls | −53.2 bp |
| Mean difference and 95% block interval | +29.8 bp [22.6, 38.2] |
| 2024–25 mean difference | +27.7 bp |

The project found a positive relative difference and negative absolute profitability. The main portfolio sold 32,258 times with a median sale near ₹1,981. DP charges accounted for about ₹4.94 lakh of ₹7.71 lakh in modeled costs. Test sensitivity to the simulated ticket sizes and fill assumptions.

## Open issues that could change interpretation

- Historical sector classifications are incomplete. The original bucket limits aggregate exposure to 25%. The index-correlation sensitivity changes both the matching pool and portfolio allocation. Average invested exposure differs from the fully invested price index, which also excludes dividends.
- The archive scan recorded 5,403 invalid delivery rows and 523 action descriptions requiring review. Reported timestamps may reflect retrieval instead of initial publication. Some action records use retrospective issuer confirmations. Check rights, demergers, merger exchanges, delistings, extraordinary returns, sales after series changes and the treatment of proceeds.
- Seven positions lacked final-day prices. Their last marks contributed ₹13,357.30. At least one stale holding was present on 2,153 sessions. A last-price carry can distort available capital and later sizing.
- Daily bars cannot establish auction fills or queues. Check the band heuristics, dividend recognition on ex-date, delayed exit tails, settlement timing and whether same-day data affected simulated orders.
- The matched comparison uses larger, fixed tickets and only the matched subset. The portfolio uses all qualifying names and smaller cash-limited positions. A positive difference between two losing baskets does not establish profitability. No live orders or funded deployment are part of this study.
