# Rosh · Flow Lab (archived v1 instructions, run only on the v1.0.0 tag)

Rosh tests whether high delivery participation improves five-session returns among liquid Indian equities that already outperform the Nifty 500 on elevated volume. It uses C++ for screening and matching, ClickHouse Local for historical queries, and Python for ingestion, simulation and inference.

**Start with [the independent review brief](REVIEW.md).** The [archived results](review/results.json), [audit](review/audit.json) and [yearly returns](review/base_annual.csv) are available without downloading NSE data. Open `review/index.html` locally after cloning or extracting the repository. The dashboard works offline.

For a fresh ten-year replay on x86-64 Ubuntu, use Python 3.11 or later with curl and dpkg-deb. Run `python3 lab.py build` before the commands below. In PowerShell, prefix each Linux command with `wsl --exec`. The raw downloads, compiled program and generated run directories stay local.

## Ten-year historical study

Open the latest completed `runs/decade/<timestamp>/index.html` in a browser. The study covers 30 December 2016 through 29 December 2026. It uses 145 earlier sessions for warm-up. It is retrospective. The 2024–25 check starts in cash and excludes 2026 because the pilot had already exposed part of that year.

Run each command from this directory in PowerShell and check for a successful exit before proceeding.

```powershell
wsl --exec python3 archive.py
wsl --exec python3 history.py
wsl --exec python3 decade.py
wsl --exec python3 -m unittest -v
```

The archive scan caches the legacy or UDiFF bhavcopy, security-wise MTO report and PR zip under `data/history`, reusing existing pilot files. It probes calendar dates including weekends so special sessions are eligible. Missing bhavcopies are recorded in `coverage.tsv`. The staging and replay checks compare every Nifty 500 prior close with the preceding observed close. Non-404 collection errors and absent companion files must be reconciled. An archive cannot establish first-release timestamps or guarantee the completeness of historical revisions.

The importer reads both two- and four-digit years, checks delivery denominators and uses ex-date notices from the current and immediately preceding press files. A same-day record supersedes a previous notice. The 2 January 2018 press archive contained 2019 files. Its index comes from the separate NSE index report and its notices from 1 January. The reference CSV records manually researched corrections. Some retrospective issuer confirmations postdate the action. Its `known` column refers to the underlying announced action or effective date. The archive lacks verified announcement times for every event.

The full-period runs use the original entry, exit, universe, risk limits and matching rules. Since historical sectors are missing, the original unknown-sector cap acts as a portfolio-wide 25% cap. The sensitivity run groups shares by the highest correlation of their prior 60 stock returns less the market with each of 11 sector-index returns less the market. It uses only prior sessions, with no industry labels inferred. A missing daily factor return is treated as zero. The grouping affects matching and capital limits. Both versions stay in research mode.

The standalone dashboard shows independent cost scenarios, matched returns, yearly and validation results. `base.tsv` and `proxy.tsv` contain screening results. `*_pairs.csv` records five-session comparisons, and `*_orders.csv` lists portfolio events. A pair needs a comparable exit in the same fold. Pairs with delayed sales can have longer exposure. The extra review filter keeps on-time pairs with neither name flagged for an unusual move or a complex action between signal and target exit. This post-event filter is a diagnostic. Stale holdings remain marked at the last observable close. Delisting proceeds, merger exchanges, rights and demerger distributions still need individual reconciliation. See `*_exposure_reviews.csv` and `*_open.csv`. A zero-value sensitivity on final missing quotes measures the direct impact on final NAV only.

### Historical expense assumptions

The dated estimates in `decade.json` include STT, stamp, exchange and IPFT, SEBI, service tax or GST, DP, spread and slippage. Assumptions include a zero-delivery-brokerage account, 1 bp stamp on each side before July 2020 because the residence is unspecified, and 1.5 bp buy-side thereafter. The model estimates the historical DP fee at ₹13 plus tax per sale and SEBI at ₹10/crore throughout. It uses exchange plus IPFT estimates of 0.325, 0.345, 0.335, 0.332 and 0.307 bp per side across fee regimes. The fixed 3 bp half-spread and 5 bp slippage are scenarios. There is no account-specific rounding, tax-lot calculation, personal capital-gains tax or cash interest. The matched ticket is ₹50,000. The portfolio divides its daily allocation among all qualifying candidates, so the same fixed DP cost can be much larger relative to a position.

Sources include [NSE reports](https://www.nseindia.com/all-reports), [NSE levies](https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies), [stamp duty](https://zerodha.com/marketintel/bulletin/259741/uniform-stamp-duty-applicable-from-july-1-2020), [GST on SEBI fees](https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/gst-on-sebi-charges), [NSE IPFT and exchange charges](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/PR%20NSE%20rolls%20back%20increase%20in%20transaction%20charges.pdf), [April 2023](https://zerodha.com/marketintel/bulletin/347967/revision-in-transaction-charges-and-stt-from-1st-april-2023), [April 2024](https://zerodha.com/marketintel/bulletin/373933/revision-in-nse-transaction-charges-from-april-1-2024), [October 2024](https://zerodha.com/marketintel/bulletin/391488/revision-in-transactions-charges-from-1st-october-2024) and the [example broker tariff](https://zerodha.com/charges/).

## Pilot

The project runs under Ubuntu on WSL 2. Open a generated `index.html` directly in a Windows browser. Reports are self-contained. Keep the adjacent CSV and JSON files with the page for downloads.

```mermaid
flowchart TD
  A[After close · four official NSE files] --> B[Cache source files, timestamps and checksums]
  B --> C[Check dates, identities and delivery math]
  C --> D[Apply ex-date actions and dated reference overrides]
  D --> E[ClickHouse Local · ordered Parquet history]
  E --> F[C++ · prior medians, liquid universe, flags and matches]
  F --> G[Python · matched events and cash-limited portfolios]
  G --> H[Development years and final holdout]
  H --> I{All evidence and data checks pass?}
  I -->|No| J[Explore results and log limitations]
  I -->|Yes| K[Start paper trial after manual review]
  K --> L[Seal candidates after close]
  L --> M[Next session open proxy or missed buy]
  M --> N[Carry at most five sessions unless exit blocked]
  N --> O[Review costs, cash, marks and observations]
  O --> L
  O --> P[Review after three calendar months]
```

## Daily use from Windows PowerShell

```powershell
# Run from the cloned repository root.
wsl --exec python3 lab.py explore --name daily
```

`sessions.txt` contains the pilot calendar through 29 December 2026. For each new completed NSE session append its ISO date on a separate line and rerun the command. Include special sessions. Check exchange holidays and unexpected closures before adding dates. A missing file stops the run. Never remove a trading day to make a download succeed. Open the newest `runs/daily/<timestamp>/index.html`.

- **Overview** compares all four portfolios, drawdown and the Nifty 500 price index. Hover for a date.
- **Signal explorer** filters daily securities and shows each control. Turn off “Signals only” to see the ranked universe.
- **Simulated orders** lists buys, skipped entries, delayed exits and realized P&L.
- **Validation** shows out-of-sample checks, cost sensitivity and the data quality log. Download the event table to audit individual cases.

For a repeatable example ending 28 December 2026, run `wsl --exec python3 lab.py sample`. The checked-in sample calendar follows [NSE circular CMTR71775](https://archives.nseindia.com/content/circulars/CMTR71775.pdf) including the Sunday session. Repeated runs write separate snapshots. The sample and daily exploration overlap and count as seen data.

## Setup and tests

Python 3.11+ with the standard library, curl and dpkg-deb are required in x86-64 Ubuntu. The build command downloads checksum-pinned Zig and ClickHouse packages into `~/.cache/flow-lab`. No system service is required.

```powershell
wsl --exec python3 lab.py build
wsl --exec python3 -m unittest -v
```

ClickHouse Local reads and writes `market.parquet`. Use a run's path for SQL inspection inside Ubuntu.

```bash
~/.cache/flow-lab/usr/bin/clickhouse local -q "SELECT day, count(), countIf(delivery < 0) FROM file('runs/decade/<timestamp>/market.parquet', Parquet) GROUP BY day ORDER BY day"
```

## Research protocol

The starting choices in `rules.json` are example assumptions. Freeze a separate rules file for a new study before examining results.

1. Take securities with EQ series and INE ISINs from each day's UDiFF file. Require 120 consecutive prior observations. Rank by median rupee turnover over the previous 60 sessions. Take up to 500 with usable delivery data. A missing bar resets consecutive history. Symbol changes follow the ISIN. Split and bonus ISIN changes use the prior symbol. Other identity changes need dated mappings.
2. Use strictly greater than the previous 20-session medians for volume and delivery percentage. Both must be positive medians. Exclude invalid delivery observations and any 20-day comparison window containing them. Require the ex-date-adjusted stock return to exceed the Nifty 500 close-to-close price return. No screen attributes buying to institutions.
3. Compare each signal with a same-session, same-sector, high-volume outperformer whose delivery is at or below its median. Match greedily in descending lagged liquidity order without replacement. Each difference is divided by its caliper and squared. Minimize the sum within 2 percentage points of excess return, a 2× relative-volume ratio, a 4× liquidity ratio and 1.5 percentage points of trailing 20-session return volatility. Keep unmatched signals in the portfolio. Review the match rate.
4. A matched event uses a fixed ticket of 5% of initial capital per side, whole shares and unspent cash. Report next-open gap separately. Use next open through the close of held session five. Missed buys earn zero. Blocked exits wait. Exclude pairs crossing a year fold or holdout boundary. Report unresolved pairs and block promotion. Aggregate within each signal date first, then average dates equally. The 95% circular bootstrap uses 2,000 draws of blocks of ten observed signal dates. It omits intervals with fewer than two blocks. Diagnostics include the past 20-session index direction and excluding event tags in `summary.json`.
5. Replay four long-only portfolios from ₹10 lakh. Strength requires index outperformance. Volume and Delivery each add their respective screen. Flow adds both. Up to 20% of opening equity is split equally among new candidates, capped at 5% per name, 25% per sector and 0.1% of median prior turnover. Respect available cash and skip held names. Caps apply at entry. The model allows proceeds on the following session, marks missing holdings at their last price and values open inventory at the end. It approximates dividend cash on ex-date and fractional entitlements at face quantity.
6. The portfolio chart runs continuously. The holdout comparison restarts both Flow and Volume in cash. The gate requires at least 120 evaluable held-out dates, mean matched advantage above 10 basis points after costs, a positive lower confidence bound, positive advantage at 1×, 1.5× and 2× execution friction, and a positive held-out portfolio return beating Volume. Stale marks, unresolved pairs, missing sectors or unresolved complex actions block promotion. The gate is a preliminary screen. Inspect drawdowns, concentration, calendar coverage and rejected observations before any trial.

## Freezing a fresh experiment

Choose unseen dates. Prepare a complete session list including the planned final holdout and a new rules file with start and holdout dates. Use a new experiment name. The commands below illustrate the file arguments.

```powershell
wsl --exec python3 lab.py freeze --name study01 --calendar study.txt --rules study.json
wsl --exec python3 lab.py holdout --name study01 --calendar study.txt --rules study.json
```

Freeze reads only pre-holdout prices. The final command checks code, rules, reference hash, session list and development bars, then writes a single result per name. Annual forward folds use identical rules without fitting. A local manifest guards accidental changes. A user can still rerun with a new name, so maintain an honest record of inspected dates.

## Real-market paper test

After an eligible holdout, extend that same calendar through the current session. Start the following routine manually on a completed trading day after 16:00 IST once all official reports are available.

```powershell
wsl --exec python3 lab.py paper --name study01 --calendar study.txt --rules study.json
```

1. Each evening, run the command once. Inspect `runs/study01/paper/YYYY-MM-DD/next.csv` and the sealed signals. The first evening creates candidates. There are no same-day buys. Keep the same configuration throughout.
2. At the next open, independently log the time, symbol, bid, ask, observable size and whether a simulated buy could fill in a broker's market watch. At the intended fifth-session exit, log the same observations on the sell side. Keep unavailable quotes and circuit locks as explicit misses. The software has no broker connection.
3. After the new close, update the calendar and rerun. Compare the simulated `paper.csv` prices and charges with those observations. Review missed entries, delayed exits, open positions, daily cash and NAV. Each snapshot reconstructs the trial from earlier sealed candidates. A gap, changed prior bar or changed prior signal list stops the replay.
4. Continue for at least three calendar months from the first sealed day. The earliest review date appears in `sealed.json`. Compare actual observed spreads and misses with model assumptions, confirm drawdown limits and compare with historical controls. The program has no live execution path.

## Data and limits

- [NSE daily reports](https://www.nseindia.com/all-reports) provide the full delivery CSV, UDiFF equity ZIP, index close CSV and PR ZIP. The importer supports the modern date-stamped PR and UDiFF formats used in the example. Older files may require adapters. The raw cache is local to `data/nse`. Download timestamps describe collection time. Historical first publication times and prior revisions remain unverified.
- The price benchmark excludes dividends. Compare separately with an official [total return series](https://www.niftyindices.com/resources/index-concepts/total-return-index) before evaluating a long-horizon allocation. The pilot has no complete historical sector file. Unknown names share one bucket, which limits aggregate exposure and prevents sector-controlled conclusions.
- `reference.csv` accepts one row per session and ISIN, with `known` no later than the session. Use stable `id`, a sector token without spaces, shares after per share before in `split`, rupees per post-action share in `dividend`, 0/1 `blocked` and 0/1 `event` for additional earnings or deal tags. Empty fields use defaults. Known simple actions come from ex-date PR descriptions. Review all complex actions. A documented override needs both numeric amounts and a source. Leave the flag unresolved if a merger, demerger, rights issue or delisting needs a separate instrument or settlement model. Suspensions, extraordinary exits, complete historical membership and event coverage require reconciliation.
- NSE daily bars cannot reconstruct queues or intraday spreads. The simulator approximates an unavailable buy when the open is within ₹0.05 of a common 2%, 5%, 10% or 20% upper band. Analogous lower closes at the low and flat bars delay sales. Actual price bands and depth may differ.
- The illustrative fee schedule uses [delivery charges](https://zerodha.com/charges/) and [NSE levies](https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies), with 3 bp half-spread and 5 bp slippage per side. It uses proportional estimates and an inclusive sell-side DP amount. Confirm the broker, dates, rounding and applicable rates before freezing a study. Add fee rows in ascending effective date order. Personal income and capital gains taxes are outside this replay.
