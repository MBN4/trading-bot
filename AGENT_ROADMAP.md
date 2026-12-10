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
- The checked-in BTCUSDT historical holdout for the baseline returned
  `-0.82%`; buy-and-hold returned `+27.68%` over that period. The compared
  strategy families did not pass their preregistered criteria.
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

### Stage 3 — Venue selection and sandbox adapter

The user must select the exchange/broker, account type, instruments, and
market (spot, margin, or derivatives). Confirm the selected service is
available to the user and read its current official API documentation.
Implement read-only account/market access first, followed by the venue's
sandbox/testnet order interface if it provides one. Never store credentials
in source, docs, logs, or checked-in configuration.

**Done when:** balances, open orders, fills, fees, quantity steps, and
minimum notionals reconcile with the local ledger; retries and timeouts cannot
create duplicate orders; sandbox behavior has been exercised end to end.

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

- Exchange or broker and the user's account region.
- Instruments and market type; the current working assumption is BTCUSDT spot.
- Whether the selected venue offers a sandbox/testnet for that market.
- Maximum capital, per-order notional, total exposure, and daily loss stop.
- Hosting and alert destination for an always-on process.

Until these are decided, development should remain venue-neutral and
paper-only. Do not add exchange-specific dependencies or request/store API
credentials prematurely.

## Research and promotion rules

- Do not claim an agent is fully trained or profitable based on a backtest.
- Preserve the consumed-holdout registry and do not use already viewed data as
  fresh confirmation.
- Keep strategy changes preregistered and isolated from the active baseline.
- A paper or sandbox pass is a systems check, not proof of future returns.
- Never automatically promote a candidate strategy to live execution.
