# BTCUSDT strategy comparison research plan

Plan frozen on 2026-09-23 before downloading, opening, or evaluating the new 2026 final-holdout candles.

## Scope and safety

This is local, long-only, paper-only research. It does not connect to a broker, exchange account, wallet, live order service, or authenticated API. Results are denominated in USDT and are not a conversion of PKR 5,000. No profit claim or live-trading readiness can follow from this experiment.

## Data and boundaries

- Source: permitted Binance Public Data monthly BTCUSDT spot `1d` archives, with every archive checked against its published SHA-256 file.
- Development data: 2021-01-01 through 2024-12-31. The first year supplies indicator history; 2022, 2023, and 2024 are three chronological validation periods. Each period resets to 5,000 USDT.
- Later confirmation data: 2025-01-01 through 2025-12-31.
- Planned sealed final holdout: 2026-01-01 through 2026-08-31, the latest planned complete monthly boundary. It was unseen when this plan was frozen and is now consumed. No candidate, parameter, cost, or criterion may be changed based on its results.
- All signals use data through a completed UTC close and execute at the next available daily open. Current-row high, low, close, and volume are unavailable to that opening decision.

## Candidate strategies

1. **SMA crossover baseline.** Long when the fast close SMA is above the slow close SMA; otherwise cash. Parameter pairs: `5/20`, `10/30`, `15/40`. This preserves the existing strategy as the baseline.
2. **Price/SMA trend filter.** Long when the latest completed close is above its close SMA; otherwise cash. SMA windows: `100`, `150`, `200`. Reason: test whether a slower, simpler regime filter reduces crossover whipsaw while retaining long-only trend exposure.
3. **Donchian breakout.** Enter when the latest completed close exceeds every prior close in the entry lookback; exit when it falls below every prior close in the exit lookback; otherwise retain the prior position state. Entry/exit pairs: `20/10`, `55/20`, `100/40`. Reason: test a price-range breakout rule that is structurally different from moving-average comparisons.

No additional strategies or parameter values will be introduced after the holdout is viewed.

## Selection rule

Every parameter candidate is evaluated separately in the 2022, 2023, and 2024 validation periods. Within each strategy family, select the candidate with the highest arithmetic mean net validation return. Ties are broken by fewer trades, then by the parameter order written above. The three family champions are frozen before evaluating 2025 or 2026. The 2025 confirmation period and 2026 holdout do not select or revise parameters.

## Portfolio and costs

- Initial capital: 5,000 USDT per independent period.
- Long-only, one position at a time, 20% of signal-close equity allocated per entry.
- Base costs: 0.20% fee per side and 0.10% adverse slippage per side.
- Moderate-cost sensitivity: 0.30% fee and 0.20% slippage.
- Higher-cost sensitivity: 0.50% fee and 0.30% slippage.
- Cash benchmark: 0% return; no interest or stablecoin yield.
- Buy-and-hold benchmark: all capital enters at the period's first open with the same entry fee and slippage, then is marked at the final close. Its exposure is larger than the strategy's 20% allocation and that difference must be stated.
- The existing 3% daily-loss gate only blocks a new entry after an observed completed-close loss. It is not a stop-loss.

## Required reporting

Report every parameter candidate and all validation returns, mean return, drawdown, and trade count. For each frozen family champion, report 2025 confirmation and 2026 holdout return, cash return, cost-matched buy-and-hold return, maximum drawdown, trade count, and both higher-cost sensitivities. Failures remain in the report.

## Success criteria

A family champion earns **further forward paper testing only** if all conditions hold:

1. Mean net return across the three development validation periods is positive, with positive return in at least two of three periods.
2. The 2025 confirmation return is positive.
3. The then-sealed 2026 holdout return is positive, maximum drawdown is no worse than -15%, and trade count is between 2 and 30 sides inclusive. This criterion is retained as a historical record; that period is now consumed.
4. The 2026 holdout remains positive under moderate costs.
5. Execution-timing and boundary tests show no look-ahead or holdout use in selection.

Buy-and-hold performance is always reported but is not a pass/fail threshold because it commits 100% of capital while each strategy entry uses 20%. If no champion passes every criterion, the recommendation remains continued paper research, not live trading.

## Post-run record

The plan above was frozen before later-data retrieval. The 20 planned Binance archives were subsequently downloaded, all published checksums passed, readiness passed, and the final holdout was opened once without changing strategies, parameters, costs, selection, or criteria. The 2024 and 2026 holdouts are now explicitly **consumed** in `research_registry.json`; neither may ever be described or reused as untouched evidence.

Family champions selected from 2022-2024 were SMA crossover `15/40`, price/SMA `150`, and Donchian `55/20`. All three had negative 2025 confirmation returns: -0.71%, -2.25%, and -4.67%, respectively. Their sealed 2026 holdout returns were -0.21%, 0.97%, and 0.59%. Therefore none passed every preregistered criterion, even though the latter two remained slightly positive under moderate and higher costs. That holdout is now consumed. No strategy earned the plan's status of further forward paper testing. The project remains research-only and unsuitable for live trading.

## Strategy catalog expansion (2026-11-05)

Two additional candidate families, `rsi_mean_reversion` (14/21-period RSI,
oversold 25-30, exit 50-55) and `macd_crossover` (12/26/9 and 8/17/9 EMA
settings), were added to `compare_strategies.py`'s `STRATEGY_GRIDS` after
this plan's 2024 and 2026 holdouts were already consumed. Per this plan's
own rule against introducing candidates after a holdout is viewed, these are
exploratory additions to the offline backtesting tool only:

- Selecting among their parameters using the 2022-2024 validation periods is
  not a holdout-reuse problem (validation periods were never sealed), so
  that part follows the original protocol.
- Any figure `compare_strategies.py` computes for them over 2025 or 2026 is
  explicitly marked `confirmation_and_holdout_are_valid_preregistered_tests:
  false` in its report and cannot earn `earned_further_paper_testing`,
  because that data was already viewed before these candidates existed.
- These strategies are not registered in `research_registry.json` and are
  not candidates for the active forward paper portfolio. Doing that would
  require a `research.py propose` entry with a future-data-start date after
  all currently viewed/consumed dates, and a separate human decision, per
  "Controlled follow-up" below.

## Controlled follow-up

`research_registry.json` is now the source of truth for strategy versions, fixed rules and parameters, development data, viewed periods, consumed holdouts, evaluated failures, proposals, and fresh-data status. The active forward-paper baseline is `sma-crossover-paper-v1` with fixed `5/20` windows. The comparison champions remain `evaluated_failed`; they are not active.

Any future change must first be appended with `research.py propose`, including fixed rules, parameters, reasoning, criteria, and a future-data start after the latest registered/viewed date. A proposal is always `proposed_not_active`, has no evaluated periods, cannot deploy automatically, and does not modify `paper.py` settings. Promotion would require a separate explicit human decision after genuinely new data meets the recorded criteria. Automated learning or repeated parameter search cannot eliminate losses.

## Daily operating protocol

The active `sma-crossover-paper-v1` baseline remains fixed at `5/20`. Daily operation uses only permitted, completed BTCUSDT UTC candles. `daily_paper.py update` is the guided operator: it verifies the supplied official archive and companion checksum, checks exact UTC timestamps and the strict next date, stages an immutable CSV/metadata version, runs readiness and preview, shows proposed events, and requires the human to type `COMMIT` (or pass `--yes` to skip that prompt once those checks already passed). `daily_paper.py auto-update` additionally fetches the next required archive and checksum itself from the same official Binance Public Data endpoint, so the whole daily step can run unattended (e.g. the included GitHub Actions workflow). Either way it then verifies the event chain and an idempotent rerun, and performs no strategy change, parameter tuning, or live trading. Automating the fetch-and-commit step changes nothing about observation classification: `contemporaneous` vs `catch_up` is still decided only by the real wall-clock time a candle is actually committed, so running the update promptly and regularly is what earns `contemporaneous` credit instead of accumulating `catch_up` candles — it does not shorten the 90-observation gate itself, which still requires that many real calendar days. `daily_paper.py progress` is the read-only 90-candle counter. Exact commands, backup/restore, and recovery steps are in the README's **Daily BTCUSDT paper checklist** and its **Automating the daily steps** subsection.

Missing days are appended and confirmed one at a time in calendar order; an unavailable or invalid day stops catch-up. A contemporaneous observation is a checksum-verified candle committed during the first UTC calendar day after its UTC close, allowing the provider's next-day publication delay. Later reconstructed decisions and fills remain in simulated accounting but are event-labeled `catch_up` and excluded from the research gate. Unknown legacy timing receives no credit. A provider correction creates a new data lineage; processed history and append-only portfolio events are never rewritten. Readiness failures stop the workflow, interrupted portfolio transactions use explicit `paper.py recover`, and known-consistent local backups cover unrecoverable corruption. Synthetic rehearsals are labeled `synthetic_demo_not_real_evidence` and remain ineligible evidence.

The earliest gate date is dynamic. (Clarification, 2026-12-08: the following figures describe the earlier laptop trial only, not the official record: 41 completed market candles: 7 verified contemporaneous observations, 32 catch-up, and 2 unknown-timing candles; 83 remaining; earliest possible 90th qualifying candle `2027-01-02`, review `2027-01-03` UTC. The official record's current figures come from `daily_paper.py progress` on the GitHub Actions state.) The gate date is conditional on every remaining next-day window being met. Eligibility also requires the minimum trade count and all registry rules; it does not establish profit or live-trading readiness.

## Forward observation record

**Which record is official (decided 2026-12-08).** The GitHub Actions portfolio, updated daily by `.github/workflows/daily-btcusdt-paper-update.yml`, is the **official forward-test record**; only its verified contemporaneous observations count toward the 90-observation gate. The tables below document the **earlier, separate laptop trial** (processed by hand through 2026-10-11). That trial does not count toward the 90 observations, and its event chain cannot be merged with the official one. This is a clarification of which record is used; it changes no rule, criterion, holdout date, or anti-overfitting provision. Current official numbers are not copied here because they change daily; run `daily_paper.py progress` or read the latest workflow run's `Show gate progress` step.

On October 12 UTC, the actual portfolio state was verified through October 6 before processing October 7-11 individually in strict calendar order. Each official Binance Public Data daily ZIP and companion CHECKSUM was downloaded over HTTPS, its SHA-256 and BTCUSDT member name verified, and its single complete UTC candle validated. Each guided update passed readiness and preview; proposed events were inspected before one COMMIT per date. No timestamps were backdated.

| Candle | Actual commit timestamp (UTC) | Classification | Ending equity (USDT) |
|---|---|---|---|
| 2026-10-07 | 2026-10-12T06:55:01.696451Z | catch_up | 4991.74968535 |
| 2026-10-08 | 2026-10-12T06:55:27.480368Z | catch_up | 4972.62084023 |
| 2026-10-09 | 2026-10-12T06:55:44.992700Z | catch_up | 4983.37422518 |
| 2026-10-10 | 2026-10-12T06:56:00.761170Z | catch_up | 4980.35078720 |
| 2026-10-11 | 2026-10-12T06:56:20.687826Z | contemporaneous | 4980.35078720 |

| Candle | Archive SHA-256 | Versioned CSV SHA-256 |
|---|---|---|
| 2026-10-07 | `0ddcb0b01671d17e7ee9956fdb19f594f408e6b6b60c632fc29ac4c9dddf05b8` | `8adf4de796d2f5e5eec1518d869618f56e39181b7e33d05ae6fd6e5f34108269` |
| 2026-10-08 | `0478666aeb380f07ada5c94b667188b6d622c3e7c376b42960c0504484965ad9` | `98cddc4209e92aa67823e9c25ab5851d05e451f354cc9b83f9e5f36e770a2793` |
| 2026-10-09 | `abc8f686e5559268bd4fd8cdac4b478f9c0810fe26944fa582282becb33ee2f4` | `e14dbde9a8e49c363783b24a2af412d9bf89cff82922197205f789511130cdf9` |
| 2026-10-10 | `7980c0fc7d3e7ef67fc5b9abb0b6dce5668b8cbf76c4828616aa1c315498a5fa` | `fbda5fcb69f60ef2afd5616d9165c1d3fa3c7f9ce563ed157c496b709a35561c` |
| 2026-10-11 | `6d01694528255af58912b5d72b48bcd0ad70e44afa625960af0bd407efe7ac84` | `ab9ed020b91dfa533a2a9e3c57bf123869f0758699ca23a0cd7f87f5dba73228` |

Each CSV is `data/real/binance_btcusdt_daily_2025-01-01_<candle>.csv`, with companion `.metadata.json` preserving provenance and prior-version hashes. The final CSV has 649 rows; all previous versions remain intact.

October 9 generated a SELL signal. The only new fill was the October 10 simulated sale of `0.01220450` BTC at `82552.92444` USDT (open `82635.56`, adverse slippage 0.10%), with fee `2.01503433` USDT and net cash proceeds `1005.50213200` USDT. It is catch-up accounting, not qualifying evidence. October 7-9 ended with cash `3974.84865521` USDT and `0.01220450` BTC; October 10-11 ended with cash and equity `4980.35078720` USDT and zero BTC. There are four fills total and no pending signal.

All 50 events verify, with exactly one candle per day from September 1 through October 11. The CSV is continuous from January 1, 2025, and preserves the October 6 prefix. Every guided commit passed its idempotent rerun; the final identical rerun emitted no events and preserved hashes, sizes, and modification timestamps of all portfolio and dataset files.

41 completed market candles: 7 verified contemporaneous observations, 32 catch-up, and 2 unknown-timing candles. There are 83 qualifying observations remaining. The earliest possible 90th qualifying candle is `2027-01-02`, with review on `2027-01-03` UTC, conditional on every remaining next-day window being met.

SMA 5/20, initial capital 5000 USDT, fee 0.002, slippage 0.001, allocation 0.20, daily-loss gate 0.03, quantity step/minimum 0.00000001 BTC, and minimum notional 10 USDT remain fixed. No workflow or code changes were needed. October 12 was incomplete and was not processed. Status remains `insufficient_short_forward_period`; all activity is paper-only.

### Historical record through October 6 (laptop trial)

On October 7 UTC, October 5 was confirmed as the last processed date before processing exactly the October 6 candle. The official Binance Public Data ZIP matched its companion CHECKSUM and exact completed UTC timestamps. The guided update staged a new CSV and metadata, passed readiness and preview, and committed one candle at `2026-10-07T06:05:21.581937Z` (event recorded at `2026-10-07T06:05:21.582414+00:00`). This qualifies as contemporaneous because the actual commit occurred during October 7 UTC.

- Archive SHA-256: `a9bfe3f7405ad80ca56d0719faf533dd66a405f7cea562b5afeb4ab220ae6982`.
- CSV: `data/real/binance_btcusdt_daily_2025-01-01_2026-10-06.csv`, 644 rows, SHA-256 `b44a3e47975cf6f6e35418614457934b0cd17e3103d43d35599a9d8029b670d7`; companion `.metadata.json` retains provenance and the prior version is preserved.
- No new simulated fills; 3 total. Cash: `3974.84865521` USDT; holdings: `0.01220450` BTC; equity: `5018.94277589` USDT at close `85549.93`. No pending signal.
- All 43 events verify, with exactly one candle per date from September 1 through October 6. Prior CSV and event prefixes are unchanged. An identical portfolio rerun produced no events and preserved hashes, sizes, and modification timestamps of every portfolio and dataset file.

36 completed market candles: 6 verified contemporaneous observations, 28 catch-up, and 2 unknown-timing candles. There are 84 qualifying observations remaining. The earliest possible 90th qualifying candle is `2026-12-29`, with review on `2026-12-30` UTC, conditional on every remaining next-day window being met.

SMA 5/20 and all paper settings remain unchanged. The guided workflow is unchanged. October 7 is incomplete and was not processed. Status remains `insufficient_short_forward_period`; all activity is paper-only.

### Historical record through October 5 (laptop trial)

On October 6 UTC, the missing October 2, 3, 4, and 5 candles were processed individually in strict order. Each official Binance Public Data ZIP matched its companion CHECKSUM and exact completed UTC timestamps. Each guided update staged a versioned CSV and metadata, passed readiness and preview, then committed exactly once. Actual commit timestamps determine the classifications below.

| Candle | Actual commit timestamp (UTC) | Classification | Archive SHA-256 |
|---|---|---|---|
| 2026-10-02 | 2026-10-06T06:05:58.913390Z | catch_up | `97f00f9530c1ee2f091bb0fd157c2097e676cb4882c568490b2fed9d17d048da` |
| 2026-10-03 | 2026-10-06T06:06:19.596207Z | catch_up | `4fad26c8ad8e581d66200b523a7b0fc723571cfe6c760f30f16497eb920a5d1b` |
| 2026-10-04 | 2026-10-06T06:06:34.678267Z | catch_up | `7fbfe9a84ad5d0c2936b7cb489ea09f620e0813033a7d40043dd989f614175e1` |
| 2026-10-05 | 2026-10-06T06:06:55.234173Z | contemporaneous | `af132ef68300bdb34acbdab1aec6d44d8b0f54d9e6f64f5f11f6b252f67a7ec7` |

No new simulated fills occurred; the existing three fills remain unchanged. Ending cash is `3974.84865521` USDT, holdings `0.01220450` BTC, and equity `5021.59042012` USDT at close `85766.87`. All 42 events verify, with one candle event per date and no gaps or duplicates. Every update passed its identical rerun without events or portfolio file changes. The final 643-row CSV is `data/real/binance_btcusdt_daily_2025-01-01_2026-10-05.csv`, with SHA-256 `e7bfd5ea470c4e91d441a17839312cff69cb09b84e1425ed09cd79a5725a5929` and companion `.metadata.json`; the October 2–4 versions are retained.

35 completed market candles: 5 verified contemporaneous observations, 28 catch-up, and 2 unknown-timing candles. There are 85 qualifying observations remaining. The earliest possible 90th qualifying candle is `2026-12-29`, with review on `2026-12-30` UTC, conditional on every remaining next-day window being met.

The fixed SMA 5/20 strategy, fees, slippage, allocation, quantity limits, and all other paper settings are unchanged. At the October 6 run, October 6 was incomplete and was not processed. Status remains `insufficient_short_forward_period`; this is paper-only bookkeeping and no profitability claim. The guided workflow is unchanged: stop at any unavailable or invalid ZIP/CHECKSUM pair and never skip ahead.
