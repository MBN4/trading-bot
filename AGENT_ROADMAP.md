# Automated trading agent roadmap

This document tracks the transition from the existing research and paper
portfolio tools toward an automated trading agent. It does not promise or
imply profitable trading. No strategy can be made “100% trained” against
future market conditions; evaluation can only measure behavior on specified
data and conditions.

## Current baseline

- The repository is a deterministic, long-only moving-average strategy and
  paper portfolio system, not a machine-learning model or live trader.
- The active paper baseline is `sma-crossover-paper-v1` (SMA 5/20).
- The checked-in BTCUSDT historical holdout for that crypto baseline returned
  `-0.82%`; buy-and-hold returned `+27.68%` over that period. The compared
  strategy families did not pass their preregistered criteria. These results
  are not evidence about PSX equities.
- The user's target market is now Pakistan Stock Exchange (PSX) listed
  equities, with PKR-denominated capital. The old BTCUSDT workflow remains a
  separate historical paper record; it is not the PSX agent.
- Do not assume the BTC-developed 5/20 strategy is suitable for PSX. A PSX
  strategy needs PSX data, costs, and a separately preregistered evaluation.
- The current real-data CSVs and portfolio state are ignored runtime files
  and are not present in this checkout. Current official forward-test status
  must therefore be read from the GitHub Actions state.
- The paper engine already has completed-candle checks, next-open simulated
  fills, fee/slippage modeling, quantity rounding, allocation limits, a
  daily-loss entry block, immutable input prefixes, checksummed state,
  hash-chained events, locking, and transaction recovery.

## Delivery stages

### Stage 1 — Agent boundaries and configuration

**Status: foundations added.** `trading_agent.py` now separates the SMA
strategy decision, allocation/daily-loss risk decision, and combined action
plan. `paper.py` consumes those plans and remains the only execution caller;
it still simulates fills. Next work is typed runtime configuration and
explicit market-data/execution interfaces. Keep existing backtest and paper
interfaces working and reject unsafe or incomplete configuration.

**Done when:** a decision can be traced from a completed market observation
through strategy output, risk approval/rejection, simulated order/fill, and a
durable audit record; rerunning the same input cannot duplicate an action.

### Stage 2 — Paper runtime

Run the agent repeatedly against verified data while sending simulated
orders only. Add operational reporting for feed freshness, rejected signals,
simulated orders, current exposure, and daily loss limits. Compare results
with cash and cost-matched buy-and-hold on unseen data.

**Done when:** the runtime remains stable through restarts, duplicate data,
missing data, stale data, malformed input, and simulated execution failures,
with no real-order capability enabled.

### Stage 3 — Broker/provider selection and sandbox adapter

For PSX, trading access is through an active TREC holder/broker licensed by
SECP. The user must select their broker/account and authorize a compatible API
or vendor. [PSX says](https://www.psx.com.pk/psx/resources-and-tools/investors/select-your-stock-broker)
investors should compare online trading access and broker charges. PSX
regular-market orders use [one-share lots](https://www.psx.com.pk/psx/files/?file=234308-1.pdf).
A possible paper/API provider is [pyPSX](https://docs.pypsx.com/trading-api/):
its own docs describe PSX history, paper orders, and live orders through a
partner broker. This is only a candidate, not a selected or independently
validated integration. Confirm terms, data rights, fees, account eligibility,
and the actual broker before adding it. Implement read-only market/account
access first, then paper orders. Never store credentials in source, docs,
logs, or checked-in configuration.

**Done when:** balances, open orders, fills, fees/taxes, share quantities,
and minimum deposits reconcile with the local ledger; retries and timeouts
cannot create duplicate orders; sandbox behavior has been exercised end to
end.

### Stage 4 — Live capability (not implemented)

Live execution remains disabled until a venue is selected and the sandbox,
reconciliation, monitoring, and risk controls are reviewed. Any eventual live
adapter must default to disabled and require an explicit runtime mode. Use
least-privilege credentials (no withdrawals), strict per-order and total
exposure caps, a daily kill switch, idempotent client order IDs, exchange/local
ledger reconciliation, stale-feed rejection, and an immediate stop mechanism.
Start with a user-approved, very small amount only after the user reviews the
exact configuration and operational behavior.

This stage is not authorization to deploy or place an order. It cannot
guarantee profits or prevent losses, outages, slippage, or exchange failures.

## Decisions needed for venue work

- The user's PSX broker and its supported API or authorized vendor.
- Symbols/universe, account type, and whether the selected provider has a
  paper or sandbox mode.
- Maximum capital, per-order notional, total exposure, and daily loss stop. The
  requested starting amount is PKR 100. At the indicative mid-market rate on
  2026-12-10 this is a very small PSX account. PSX regular-market lots are
  one share, but broker account minimums and costs still apply. As one
  provider-specific example, [pyPSX documents](https://docs.pypsx.com/fees/)
  a PKR 5 minimum CDC fee on each
  paper order; a buy and sell at PKR 100 would therefore incur PKR 10 in those
  minimum fees alone, before commission, tax, and other live broker charges.
  This rate is not universal: use the selected broker's actual schedule.
- Hosting and alert destination for an always-on process.

Until these are decided, PSX-specific research can use permitted historical
data and paper accounting, but live execution must remain disabled. Do not
add broker-specific dependencies or request/store API credentials
prematurely.

## Training data availability

No real historical CSVs or local forward portfolio state are present in this
checkout; the bundled CSVs are synthetic fixtures. The comparison reports
are results only and cannot be used as candle-level training data. Do not
label synthetic samples as real or treat a model fit on them as market
training. A strategy research pass needs the permitted candle datasets and
must keep the already-viewed 2025/2026 periods out of fresh confirmation.

## Research and promotion rules

- Do not claim an agent is fully trained or profitable based on a backtest.
- Preserve the consumed-holdout registry and do not use already viewed data as
  fresh confirmation.
- Keep strategy changes preregistered and isolated from the active baseline.
- A paper or sandbox pass is a systems check, not proof of future returns.
- Never automatically promote a candidate strategy to live execution.
