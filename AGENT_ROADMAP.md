# Automated trading agent roadmap

**Status updated 2026-12-10.** The first pyPSX paper runtime has been merged
to `main` as PR #12. No paper account/key is configured, no symbol has been
selected, no local agent state has been initialized, and no paper order has
been observed. The current setup environment has an empty private credential
file only; no secret is stored in this repository.

This document tracks the transition from the existing research and paper
portfolio tools toward an automated trading agent. It does not promise or
imply profitable trading. No strategy can be made “100% trained” against
future market conditions; evaluation can only measure behavior on specified
data and conditions.

## Current baseline

- The repository is a deterministic, long-only moving-average strategy and
  paper portfolio system, not a machine-learning model or live trader.
- The active paper baseline is `sma-crossover-paper-v1` (SMA 5/20).
- The checked-in BTCUSDT historical holdout (2024-03-14 to 2024-12-31)
  returned `-0.82%`; buy-and-hold returned `+27.68%` over that period. That
  run used SMA 10/30, the windows selected by its validation step, not the
  active 5/20 baseline. In the separate strategy comparison, no family
  champion passed the preregistered criteria. These results are not evidence
  about PSX equities.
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

**Status: implementation merged, with offline hardening tests; configuration
and end-to-end paper observation are pending.**
`psx_paper_agent.py` and `deploy/trading-bot-psx-paper.service` implement a
single-symbol unattended paper loop for the pyPSX paper API. It uses a local
PKR 500 ledger, fixed SMA 5/20 signals (other windows are rejected), fresh-quote
checks, a 3% close-to-close daily-loss block on new buys, LIMIT paper orders,
durable order intents, restart reconciliation,
checksummed state, a process lock, and fail-closed behavior. The API host is
hard-coded to the paper host and only `PK_` credentials are accepted. README
documents local setup.

Offline unit tests in `tests/test_psx_paper_agent.py` now cover initialization
guards, checksum/mode/strategy validation, locking, buy/sell ledger accounting,
partial fills, stale or missing quotes, cost-blocked buys, ambiguous POST
reconciliation with no duplicate retry, missing/ambiguous provider orders,
position mismatches, revised/missing history, missed-session and stale-decision
halts, terminal no-fill alerts, bounded status output, provider response
validation, and optional webhook alerts. The runtime also halts instead of
skipping missed sessions and sets state files owner-only via the service
`UMask`. These tests use a fake provider; they are not evidence from a real
paper account.

This is not a live-trading agent or evidence of a profitable strategy. It has
not yet been operated against the user's configured account or evaluated on
permitted PSX data. Provider behavior, fee fields, fills, and recovery still
need end-to-end paper observation. The bot cannot ensure profit and a PKR 500
budget may still be too small for some shares after transaction costs.

Remaining work is to configure and observe the PSX paper runtime. Once
configured, it should check the
provider's market status, refresh quotes/bars, evaluate the selected strategy,
apply the account and risk limits, submit paper orders, reconcile pending
orders/fills/positions, persist checkpoints, restart safely, and alert when it
cannot continue. It should handle PSX sessions in Pakistan Standard Time,
weekends, holidays, partial fills, stale/missing data, rate limits, network
outages, and process restarts. There should be no daily `COMMIT` prompt or
manual candle download in this mode.

The documented order API does not show a client-supplied idempotency key.
Therefore persist every order intent before submission, reconcile the
provider's order list after timeouts/restarts, and never blindly retry an
ambiguous submission. If the provider cannot confirm whether an order exists,
stop new orders and alert instead of risking a duplicate trade. Automation
must fail closed when data, account state, or order state cannot be verified.

pyPSX is the first paper adapter. Its docs specify that a paper key (`PK_`)
uses the paper API and its virtual paper account has PKR 1,000,000. The agent
enforces the user's separate PKR 500 capital ceiling internally and abstains
whenever estimated order value plus costs does not fit. The provider's paper
balance must never be mistaken for the user's money. Credentials belong in
environment/service secrets, never in the repo. Before initialization, the
owner must create the paper account/key, choose one symbol, and let the agent
load its completed historical warm-up window; the runtime does not choose
securities automatically.

Compare results with cash and cost-matched buy-and-hold on unseen PSX data.
The approved method and pass marks are in [PSX_TEST_PLAN.md](PSX_TEST_PLAN.md).
`psx_backtest.py` implements it and has run on synthetic data only. Real data
waits for documented permission; no PSX downloader exists yet.

**Done when:** the process starts at boot, runs unattended through trading
sessions, and remains stable through restarts, duplicate data, missing/stale
data, malformed input, partial fills, rate limits, and simulated execution
failures. It sends paper orders only, enforces the PKR 500 cap, and has
verified state recovery plus operator alerts.

### Stage 3 — Broker/provider selection and sandbox adapter

For PSX, live trading access is through an active TREC holder/broker licensed
by SECP. The user must select their broker/account and authorize a compatible
API or vendor. [PSX says](https://www.psx.com.pk/psx/resources-and-tools/investors/select-your-stock-broker)
investors should compare online trading access and broker charges. PSX
regular-market orders use [one-share lots](https://www.psx.com.pk/psx/files/?file=234308-1.pdf).
A possible live/API provider is [pyPSX](https://docs.pypsx.com/trading-api/):
its docs describe paper orders and live orders through a partner broker. The
current paper adapter does not validate live brokerage, broker authorization,
or live fee/reconciliation behavior. Confirm terms, data rights, fees, account
eligibility, and the actual broker before considering a separate live adapter.
Never store credentials in source, docs, logs, or checked-in configuration.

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
  requested starting amount is PKR 500 (raised from PKR 100 by the owner on
  2026-12-17). This is still a very small PSX account. PSX regular-market lots
  are one share, but broker account minimums and costs still apply. As one
  provider-specific example, [pyPSX documents](https://docs.pypsx.com/fees/)
  a PKR 5 minimum CDC fee on each paper order; a buy and sell would therefore
  incur at least PKR 10 in those minimum fees alone, before commission, tax,
  and other live broker charges.
  This rate is not universal: use the selected broker's actual schedule.
- Hosting and alert destination for an always-on process.

The immediate next step is owner setup of the pyPSX paper account/key and
selection of one symbol. The code can then initialize and exercise the
paper-only PSX runtime. Live execution must remain disabled.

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
