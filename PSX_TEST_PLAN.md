# PSX historical test plan

**Status: approved by the owner on 2026-12-24 and frozen on merge to `main`.**
No PSX price history had been downloaded or evaluated at that point. No rule,
period, cost or pass mark may change in response to results.

## Question

Would the PSX agent's fixed SMA 5/20 rule have made money on PSX shares after
costs, and more than simply holding the same shares or keeping cash in
Treasury bills?

This is offline research. It places no orders, changes no agent setting, and
is separate from the BTCUSDT record. A pass is not a promise of profit.

## Gates before any download

1. **Permission.** Read pyPSX's terms, or get written confirmation, that
   personal, local, non-commercial backtesting may download, store and combine
   daily history. The terms have not been found yet. Record the answer in the
   dataset metadata. Without permission, use another licensed source or stop.
2. **Owner approval** of this plan.
3. **Tested code.** The backtest and its tests are finished on synthetic data
   before real data is opened.

Raw data and credentials stay on the owner's machine and are never committed.

## Data

- Daily OHLCV, split-adjusted, plus cash dividends, for current **and
  delisted** ordinary shares. pyPSX advertises daily history from 1998,
  delisted symbols, and a dividend-reinvested series; verify each claim.
- Save the raw responses once, with SHA-256 hashes and retrieval dates.
- Check for duplicates, impossible prices, unexplained jumps over the daily
  price limit, and missing sessions. Compare 10 stocks with a second permitted
  source. Exclusions are decided from data quality only, before any result.

## Stocks

At the start of each calendar year, take the 30 ordinary shares with the
highest median daily traded value over the previous 12 months, using only
information available then. Never pick stocks by how they later performed.

## Periods

| Period | Use |
|---|---|
| 2001-2002 | Warm-up and first stock selection only |
| 2003-2014 | Development: choose one alternative rule |
| 2015-2019 | Confirmation |
| 2020 to 2026-12-31 | Sealed holdout, opened once, at the end |

If usable data starts later than 2001, move the development start only, and
record that before calculating any return.

## Rules tested

- **Primary:** SMA 5/20, exactly as the agent uses it. Nothing is tuned.
- **One alternative:** the best mean yearly net return in development among
  SMA 10/30 and 15/40, price/SMA 100, 150 and 200, and Donchian 20/10, 55/20
  and 100/40. Ties go to fewer trades. It is then locked.

No other rule or parameter is added after development data is opened. Only a
rule that passes confirmation is run on the holdout. If neither passes, the
holdout stays sealed.

## Simulation

- Long or cash, with an equal share of capital for each stock. Signal after a
  completed close; fill at the next session's open.
- No fill on a zero-volume day, for a buy when the open is at the upper price
  limit, or for a sell when it is at the lower limit. Use the limit in force on
  that date. The order waits; it is cancelled if the signal reverses.
- Treat the 2008 price-floor period (about 27 August to 12 December) as
  untradeable.
- If a held share is delisted or stops trading for good, exit at 50% of its
  last price.
- Shares leaving the yearly list are sold at the next possible open.
- Apply the agent's 3% daily-loss block per stock.
- Dividends are credited only while a share is held. Cash earns 0% in the base
  case.

| Cost per side | Fees | Slippage |
|---|---:|---:|
| Base | 0.25% | 0.20% |
| Moderate | 0.35% | 0.35% |
| High | 0.50% | 0.50% |

These are planning assumptions. Before freezing they were compared only with
secondary fee guides (0.15% minimum broker commission for shares of PKR 20 and
above, 0.0036% CDC fee, plus smaller charges); the official schedules could not
be opened. Also report results after 15% capital gains
tax.

## Comparisons

1. Buy and hold the same yearly stock list, with the same costs and dividends.
2. Cash in Pakistani Treasury bills. This matters: PKR interest rates have often
   been high, so beating 0% is not enough.
3. 1,000 random-timing runs with the same number of trades and time invested,
   to show whether the signals beat luck.

## Pass marks

A rule passes confirmation, and later the holdout, only if **all** hold for that
period at base costs unless stated:

1. Net return is positive and above Treasury bills.
2. Net return is above buy and hold.
3. Maximum drawdown is no worse than buy and hold.
4. It beats at least 95% of the random-timing runs.
5. Net return stays positive at moderate costs.
6. Net return stays positive without its five best stocks.

**Separate PKR 500 check:** replay every rule that passes with whole shares, one
stock at a time, a PKR 500 cap, and the PKR 5 minimum CDC fee per order. If the
median affordable stock loses money, the rule fails at that budget even if it
passed above.

## What each outcome means

| Result | Next step |
|---|---|
| 5/20 fails | Do not use it with real money. The paper agent is only a software test |
| Only the alternative passes | Owner decides whether to propose it for paper trading |
| 5/20 passes, PKR 500 check fails | The budget is too small for this approach |
| Everything passes | Continue several months of paper trading; still no live trading |

A failed test is reported in full and is not rerun with adjusted settings.

## Known limits

- pyPSX may be missing delisted companies or have adjustment errors.
- Daily bars cannot show whether an order would really have filled at the open.
- The agent uses limit orders on live quotes, so its fills will differ.
- The general history of the PSX is public knowledge, so even a sealed holdout
  is weaker evidence than future data.

## Record keeping

`research_registry.json` currently covers BTCUSDT only and is not changed by
this plan. Whether to register PSX periods there is the owner's decision. Until
then, this file and the final report record which periods have been used.
