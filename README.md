# Trading agent: research and paper trading

**Project status updated 2026-12-10:** PSX paper runtime implementation is
merged to `main` (PR #12). It is not configured or running yet: the current
environment has no pyPSX paper credentials, selected account, or initialized
agent state. A blank credentials file with owner-only permissions is prepared
at `~/.config/trading-bot/psx-paper.env`. Setup continues after the owner
creates a pyPSX paper account/key and chooses a symbol.

This repository currently provides historical walk-forward research and persistent forward paper portfolios. It does **not** place live orders. The requested target is an unattended PSX paper agent that fetches data, evaluates signals, applies risk limits, simulates/submits paper orders, reconciles results, and recovers or alerts without daily manual commands. Its implementation stages are tracked in [AGENT_ROADMAP.md](AGENT_ROADMAP.md). No trading system can guarantee profits or be fully trained for future market conditions.

The current active strategy is a fixed SMA 5/20 rule, not a machine-learning model. The initial venue-neutral decision core is in `trading_agent.py`; it produces strategy and risk decisions consumed by the paper engine, and has no broker or live-order capability. The checked-in BTCUSDT holdout (2024-03-14 to 2024-12-31) lost 0.82% versus +27.68% for buy-and-hold. That run used the 10/30 windows selected by its validation step, not the active 5/20 rule, so it is not a 5/20 result. Neither it nor any other crypto result here says anything about PSX equities. The user's target is now PSX listed shares traded in PKR; the existing BTCUSDT workflow remains a separate historical paper record.

The requested starting amount is PKR 500 (raised from PKR 100 by the owner on 2026-12-17). PSX regular-market share lots are one share, but the stock price, broker account minimum, commission, and transaction charges still determine whether an order is possible ([PSX one-share lot notice](https://www.psx.com.pk/psx/files/?file=234308-1.pdf)). One PSX provider's paper schedule lists a PKR 5 minimum CDC fee per order, so even a PKR 100 buy followed by a sell would incur at least PKR 10 in that fee alone before other costs; live charges depend on the selected broker ([pyPSX fee schedule](https://docs.pypsx.com/fees/)). Real PSX candles and portfolio state are absent from this checkout. See [AGENT_ROADMAP.md](AGENT_ROADMAP.md) for the constraints and next gates.

## PSX automated paper agent (first implementation)

`psx_paper_agent.py` is an unattended, single-symbol paper trader connected only to the pyPSX paper API. It uses the existing fixed SMA 5/20 rule with completed daily candles (other window values are rejected at initialization), checks for fresh quotes during PSX sessions, submits LIMIT paper orders, records order intent before submission, reconciles fills after restarts, and halts if order, data, or position state cannot be verified. It has a hard local PKR 500 portfolio cap and reserves estimated costs before buys. At each new completed close it compares its ledger equity with the previous evaluated close; if equity fell by more than 3%, a new buy signal from that candle is recorded as `BUY_BLOCKED`. Exits are never blocked. This is not a stop-loss: it does not sell a held position or cap a loss, and because the agent holds one stock and only buys when flat, it will rarely trigger. The provider's virtual paper balance is not your capital. This is a systems prototype, not a trained or proven profitable model; the SMA rule may lose money, including in paper trading.

The account must be dedicated to this agent. Do not manually place orders or hold positions in it after initialization. Only one symbol is supported; choose it yourself based on your own research. If the share price and estimated fees do not fit the PKR 500 cap, the agent will skip the buy. Unfilled orders remain pending for reconciliation; inspect `status` and service logs if it stops progressing. It halts instead of guessing when a pending decision becomes stale, multiple completed trading sessions were missed, a provider order match is missing or ambiguous, fill totals move backwards or exceed the PKR 500 ledger, or the provider position differs from the local ledger. A halted state refuses further trading; inspect it with `status`, review the logs/state, and restore a known-good copy or initialize a reviewed replacement. Do not hand-edit the state file. This implementation cannot place live orders: the host is fixed to the paper endpoint and it rejects credentials without the `PK_` paper-key prefix.

### Configure and start

1. Create a pyPSX paper account and paper API key. Keep the secret on your machine; never paste it into chat or commit it to Git. pyPSX documents paper keys and authentication in its [authentication guide](https://docs.pypsx.com/authentication/).
2. The current setup already has an empty environment file with owner-only permissions. On that machine, edit it with:

   ```bash
   nano ~/.config/trading-bot/psx-paper.env
   ```

   If setting up on another machine, create the private file first:

   ```bash
   mkdir -p ~/.config/trading-bot
   chmod 700 ~/.config/trading-bot
   install -m 600 /dev/null ~/.config/trading-bot/psx-paper.env
   ```

   Put these two lines in that file, using your paper credentials:

   ```text
   PYPSX_API_KEY_ID=PK_your_paper_key_id
   PYPSX_API_SECRET_KEY=your_paper_secret
   ```

   Optionally add `PSX_AGENT_ALERT_WEBHOOK_URL=https://...` to that same private file. The agent POSTs JSON alerts (`source`, `event`, `message`, `at`, `text`, and event details) to that URL when it halts, rejects or ambiguously submits an order, or a paper order ends without a fill. In continuous `run` mode it also alerts after 3 consecutive failed cycles for any reason (for example a rejected key, a provider outage, or revised price history), reminds you every 6 hours while the failures continue, and reports recovery. Alert delivery is best-effort: failures are logged to stderr and never change trading state. Keep the URL private if it embeds a token; never commit it or paste it into chat.

3. List paper accounts and copy the intended account ID. This command reads the local environment file if you run it in a shell that has sourced it:

   ```bash
   set -a
   . ~/.config/trading-bot/psx-paper.env
   set +a
   python3 psx_paper_agent.py accounts
   ```

4. Initialize one symbol (replace `SYMBOL` and `ACCOUNT_ID` with your choice):

   ```bash
   python3 psx_paper_agent.py init --symbol SYMBOL --account-id ACCOUNT_ID --state ~/.local/state/trading-bot/psx-paper-agent.json
   ```

   Initialization requires at least 20 completed daily candles, an empty position book, and no open orders in that paper account. It starts a separate local PKR 500 ledger; it does not move or deposit money.

5. Run interactively first, then install the user service for unattended operation:

   ```bash
   python3 psx_paper_agent.py run --state ~/.local/state/trading-bot/psx-paper-agent.json --once
   mkdir -p ~/.config/systemd/user
   cp deploy/trading-bot-psx-paper.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now trading-bot-psx-paper.service
   ```

   The service file assumes this checkout is at `~/Desktop/trading-bot`; edit its `WorkingDirectory` and `ExecStart` paths if yours differs. Enable lingering with `loginctl enable-linger "$USER"` if it should continue after logout. Check status with `python3 psx_paper_agent.py status --state ~/.local/state/trading-bot/psx-paper-agent.json --events 10` (the default is the 10 most recent events; `--events 0` hides them) and logs with `journalctl --user -u trading-bot-psx-paper.service -f`.

   The offline regression tests for the PSX paper runtime use a fake provider and make no network calls:

   ```bash
   python3 -m unittest tests.test_psx_paper_agent -v
   ```

No PSX-specific out-of-sample evaluation has been completed. This paper runtime is a software milestone only; it does not establish edge or profitability and does not unlock live trading.

### PSX historical test

`psx_backtest.py` runs the test frozen in [PSX_TEST_PLAN.md](PSX_TEST_PLAN.md). It is offline: it reads a local folder, never downloads data, and never places orders. It has only been run on synthetic data. Do not load real PSX history until permission to store and use it is documented.

Try it with fake data (results are never evidence):

```bash
python3 make_psx_demo.py /tmp/psx-demo
python3 psx_backtest.py check --data /tmp/psx-demo --out /tmp/psx-demo-results
python3 psx_backtest.py develop --data /tmp/psx-demo --out /tmp/psx-demo-results
python3 psx_backtest.py confirm --data /tmp/psx-demo --out /tmp/psx-demo-results
```

The last stage is `holdout`. It runs only rules that passed `confirm`, and only once: if it is interrupted, it stays locked and needs a documented review. `develop` and `confirm` also refuse to overwrite a result, and every stage discards later prices before calculating anything. Do not delete result files to rerun a stage.

The dataset folder (`data/psx/` by default, ignored by Git) contains:

| File | Columns or content |
|---|---|
| `manifest.json` | `kind`, `provider`, `permission`, `retrieved_on`, optional `excluded` (symbol to data-quality reason), and `files` (path to SHA-256) |
| `symbols.csv` | `symbol,ordinary` (`1` for ordinary shares, delisted ones included) |
| `prices/SYMBOL.csv` | `date,open,high,low,close,volume,factor`: split-adjusted prices, raw share volume, and `factor` = adjusted price / raw price |
| `dividends.csv` | `symbol,ex_date,amount`: raw cash per share, not used to adjust prices |
| `price_limits.csv` | `date,percent,rupees`: daily price limit in force from each date |
| `tbills.csv` | `date,annual_percent`: Treasury bill yield known from each date |

The price-limit history and Treasury bill yields must come from verified sources; the program refuses to guess them.

Mechanics the plan leaves open, fixed before any real data was seen: each buy uses 1/30 of the portfolio (or 1/N if fewer shares qualify), limited by cash; continuing holdings are not rebalanced at year end; a share must have traded in the last 10 sessions to enter a yearly list; one that stops trading for good is written off after 30 sessions; positions still open at the end are valued at the last close.

> **Official forward record:** the GitHub Actions portfolio is the official record. The earlier laptop portfolio is separate and does not count toward the 90-observation gate. Current official counts require access to the Actions state; run `python3 daily_paper.py progress --state-root paper_portfolios` or read the `Show gate progress` step of the latest successful workflow run. Counts change over time.

## Forward paper portfolios

Forward mode watches a daily OHLCV CSV that you update by appending completed candles. It never sends an order anywhere. Stock and crypto state is separated under:

```text
paper_portfolios/<market>/<SYMBOL>.json
paper_portfolios/<market>/<SYMBOL>.events.jsonl
paper_portfolios/<market>/<SYMBOL>.transaction.json  # exists only during a commit/recovery
paper_portfolios/<market>/<SYMBOL>.lock              # local advisory lock
```

The JSON state stores cash, units, pending signal, fills, settings, current equity, and an exact normalized copy of every processed candle. The JSONL file is an append-only event history containing initialization, accepted or blocked signals, simulated fills, and processed-candle equity. Events have contiguous sequence numbers and a SHA-256 hash chain; state has its own checksum and records the committed event count and head hash. Startup rejects malformed JSON, altered checksums, broken event chains, and state/history checkpoint mismatches. `paper_portfolios/` is ignored by Git because it is runtime state, not a backtest report.

Forward mode requires `date,open,high,low,close,volume`, including for synthetic demonstrations. Initialization treats every existing row as observation/warm-up history: it does not pretend to trade through the past. It may create one pending signal from the final completed candle. If there is no later candle, that signal remains pending without a fill.

Every `init` and `run` must include `--completed-through YYYY-MM-DD`. This is the latest row date that you have independently confirmed is a complete daily candle according to your data provider's documented session-close rule. The tool does not monitor clocks, venues, or provider feeds. If the CSV contains a row later than `--completed-through`, the command fails before changing files. A metadata template for documenting the session-close rule is provided at `data/real/metadata.template.json`.

Mutating portfolio commands use a per-portfolio local advisory lock file. `init`, `run`, and `recover` take an exclusive non-blocking `fcntl.flock` on `paper_portfolios/<market>/<SYMBOL>.lock`; if another process already holds it, the command fails safely before state changes. The OS releases the lock when the owning process exits or is interrupted. The lock prevents two local processes from committing or recovering the same portfolio at once, but it is not a distributed lock and should not be shared across machines or unreliable network filesystems.

### Synthetic demonstration

The bundled samples are synthetic and close-only. Create deterministic, explicitly synthetic OHLCV prefixes for a safe demo:

```bash
python3 make_demo_ohlcv.py crypto_sample.csv /tmp/crypto_demo_initial.csv --rows 159
python3 make_demo_ohlcv.py crypto_sample.csv /tmp/crypto_demo_updated.csv --rows 160
```

Create matching metadata for the synthetic demo:

```bash
printf '%s\n' '{"provider":"bundled synthetic sample","usage_permission":"local repository demo only","symbol":"BTC_USD","market":"crypto","quote_currency":"USD","timezone":"UTC","session_close":"synthetic daily rows are treated as complete after the listed date","retrieval_date":"2026-09-23","adjustment_policy":"not applicable to synthetic demo data"}' > /tmp/crypto_demo_metadata.json
```

Preview initialization without creating state, then initialize:

```bash
python3 paper.py --state-root /tmp/trading-agent-paper init --market crypto --symbol BTC_USD --strategy-version sma-crossover-paper-v1 --dataset-kind synthetic --csv /tmp/crypto_demo_initial.csv --metadata /tmp/crypto_demo_metadata.json --data-source "bundled synthetic sample converted to demo OHLCV" --quote-currency USD --capital-currency USD --completed-through 2025-06-08 --initial 5000 --fee 0.002 --slippage 0.001 --allocation 0.20 --max-daily-loss 0.03 --quantity-step 0.00000001 --min-quantity 0.00000001 --min-notional 10 --preview

python3 paper.py --state-root /tmp/trading-agent-paper init --market crypto --symbol BTC_USD --strategy-version sma-crossover-paper-v1 --dataset-kind synthetic --csv /tmp/crypto_demo_initial.csv --metadata /tmp/crypto_demo_metadata.json --data-source "bundled synthetic sample converted to demo OHLCV" --quote-currency USD --capital-currency USD --completed-through 2025-06-08 --initial 5000 --fee 0.002 --slippage 0.001 --allocation 0.20 --max-daily-loss 0.03 --quantity-step 0.00000001 --min-quantity 0.00000001 --min-notional 10
```

Preview and then process the one newly appended row:

```bash
python3 paper.py --state-root /tmp/trading-agent-paper run --market crypto --symbol BTC_USD --csv /tmp/crypto_demo_updated.csv --completed-through 2025-06-09 --preview
python3 paper.py --state-root /tmp/trading-agent-paper run --market crypto --symbol BTC_USD --csv /tmp/crypto_demo_updated.csv --completed-through 2025-06-09
python3 paper.py --state-root /tmp/trading-agent-paper status --market crypto --symbol BTC_USD --events 20
```

Use `--market stock` and a distinct symbol to create an independent stock portfolio. The market is part of the state path, so identical stock and crypto symbols cannot share state. `--preview` performs full validation and calculation but creates no directories or files and changes no file contents or timestamps. A preview refuses to proceed when an interrupted transaction exists; recovery is always explicit.

### Decision and fill timing

After a completed candle is processed, its close is added to the moving-average history. A resulting buy or sell becomes pending. It can fill only on a later dated candle, using that next candle's **open** adjusted adversely for configured slippage:

- Buy fill: `next open * (1 + slippage)`.
- Sell fill: `next open * (1 - slippage)`.
- Buy budget includes fees. Raw units are `budget / (fill price * (1 + fee))`, then rounded down to the configured quantity step. The actual fee is `rounded units * fill price * fee`, so gross plus fee cannot exceed the budget or available cash.
- Sell fee: `units * fill price * fee`; the long position is sold in full.

A buy's budget is capped at `allocation * signal-close equity` and available cash. The event records the accepted budget and allocation limit. Stock portfolios default to `--quantity-step 1 --min-quantity 1`, so fractional shares are never silently assumed. Crypto defaults to eight decimal places and a minimum of `0.00000001`; set `--quantity-step`, `--min-quantity`, and `--min-notional` at initialization to match the intended venue's paper assumptions. Quantities always round down. A buy that cannot meet minimums is recorded as blocked and is not filled. Sells use exactly the held quantity; invalid zero-unit sells are rejected.

At each new completed close, the daily circuit breaker compares equity with the previous processed close. If the decline exceeds `max_daily_loss`, a newly proposed buy is recorded as `BUY_BLOCKED`; exits remain allowed. It does not liquidate positions, does not cancel a buy accepted on the prior candle, and is not a guaranteed loss cap.

### Updates and recovery

Only append complete rows with dates later than the last processed date, and pass a `--completed-through` date that is at least the CSV's latest date. Before processing anything, forward mode compares every old OHLCV value with its stored history. An unchanged rerun produces no events, fills, directory creation, or file writes. A shortened file, corrected old candle, inserted/backdated row, duplicate date, malformed value, incomplete final row, or unconfirmed final row is rejected before state changes.

Missing calendar dates and weekends are permitted: markets do not all trade every day. A pending signal fills at the open of the next **available later row**, and each candle event records the calendar-day gap. The tool cannot determine whether an absent session is expected; confirm completeness with your data provider before running.

Each commit follows this recoverable procedure:

1. Write and sync a checksummed transaction journal containing the exact new events and target state.
2. Append and sync the hash-chained events.
3. Atomically replace and sync the checksummed state.
4. Remove the transaction journal only after both checkpoints agree.

Normal `run` and `status` commands stop when a transaction journal exists; they never guess whether to keep or discard a fill. Inspect/back up all three files, then complete the exact recorded transaction with:

```bash
python3 paper.py recover --market crypto --symbol BTC_USD
```

Include the same `--state-root` before `recover` when using a non-default root. Recovery verifies the journal checksum and its common event-history prefix, appends only the missing recorded suffix, writes the recorded target state, verifies the final checkpoint, and then removes the journal. If any history diverges, recovery refuses and requires a matching backup.

When history legitimately needs correction:

1. Keep the rejected state and event files unchanged as an audit record.
2. Restore a CSV whose processed prefix exactly matches the portfolio and continue appending, or initialize a new portfolio using a different `--state-root` or symbol identifier.
3. Do not hand-edit state, history, or transaction files. Back up all files together before moving or archiving them.

Paper-state format version 2 is not silently compatible with earlier unverified state. Archive version-1 files and initialize a new portfolio baseline. The journal handles tested process interruptions, but filesystem or hardware failure can still damage multiple files; checks detect that condition, while recovery may require a known-consistent backup.

### Readiness check

Run `readiness` before initializing or updating a forward paper portfolio. It is read-only: it validates inputs and existing portfolio files without writing, recovering, initializing, creating a lock, or changing timestamps. For an existing portfolio it takes a shared lock; if portfolio artifacts exist without their expected lock file, readiness fails with a lock-integrity error rather than repairing anything.

```bash
python3 paper.py --state-root /tmp/trading-agent-paper readiness --market crypto --symbol BTC_USD --dataset-kind synthetic --csv /tmp/crypto_demo_updated.csv --metadata /tmp/crypto_demo_metadata.json --quote-currency USD --capital-currency USD --completed-through 2025-06-09
```

For real data, copy `data/real/metadata.template.json` beside your CSV and fill every field yourself:

```json
{
  "provider": "",
  "usage_permission": "",
  "symbol": "",
  "market": "",
  "quote_currency": "",
  "timezone": "",
  "session_close": "",
  "retrieval_date": "",
  "adjustment_policy": ""
}
```

The readiness command checks CSV validity, currency consistency, metadata completeness and identity, existing portfolio integrity, pending transaction journals, quantity settings, candle completeness, and whether enough rows exist for the configured slow moving-average window. It exits `0` only when all checks pass and exits `2` with actionable errors when any check fails.

## Quick start with the synthetic samples

```bash
python3 agent.py --market stock --symbol SAMPLE --dataset-kind synthetic --csv stock_sample.csv --data-source "bundled synthetic sample" --quote-currency PKR --capital-currency PKR --initial 5000
python3 agent.py --market crypto --symbol BTC_USD --dataset-kind synthetic --csv crypto_sample.csv --data-source "bundled synthetic sample" --quote-currency USD --capital-currency USD --initial 5000
```

These generated samples test the workflow only. Their returns are not evidence that the strategy is profitable.

## Real historical CSV data

Export daily data that you are permitted to download and use, then normalize it to this exact, case-sensitive header and order:

```csv
date,open,high,low,close,volume
2024-01-02,100.00,104.00,99.00,103.00,125000
```

Requirements:

- At least 80 rows, oldest first, with one unique ISO `YYYY-MM-DD` date per row.
- No blank, nonnumeric, or non-finite values.
- Open, high, low, and close must be positive; volume may be zero but not negative.
- High must be at least open and close; low must be no greater than open and close.
- One consistent quote currency and one consistent daily-session convention throughout the file.

The older `date,close` format remains accepted for the bundled synthetic samples and simple regression fixtures. Use OHLCV for real-data research. The strategy currently makes decisions from close prices only; preserving OHLCV allows validation and later execution-model improvements.

Example with a CSV you supplied:

```bash
python3 agent.py --market stock --symbol YOUR_SYMBOL --dataset-kind real --csv data/real/permitted_stock_daily.csv --data-source "provider and export description" --quote-currency PKR --capital-currency PKR --initial 500000 --fee 0.002 --slippage 0.001 --folds 3

python3 agent.py --market crypto --symbol BTC_USD --dataset-kind real --csv data/real/permitted_btc_usd_daily.csv --data-source "provider and export description" --quote-currency USD --capital-currency USD --initial 5000 --fee 0.002 --slippage 0.001 --folds 3
```

`--data-source` is a report label, not a downloader. `--dataset-kind real` requires six-column OHLCV and rejects the bundled sample filenames; `--dataset-kind synthetic` is required for the samples. The report records this classification with the market, symbol, source, quote currency, capital currency, complete input date range, row count, fees, slippage, and period boundaries. Capital and quote currencies must match exactly after case normalization. The program rejects mismatches and never performs implicit FX or stablecoin conversion.

### Obtaining data lawfully

- Prefer a CSV export from your broker, exchange account, or data vendor when its terms grant you the intended personal research use. Keep the provider name in `--data-source` and retain its license/terms with your research records.
- Public download availability does not automatically grant redistribution rights. Do not commit or republish downloaded market data unless its license expressly permits that.
- Do **not** scrape the Pakistan Stock Exchange website or redistribute PSX market data. Obtain PSX data through a broker or vendor whose agreement permits your use, and provide the resulting local CSV yourself.
- Crypto exchanges and market-data vendors may require an account, a paid plan, acceptance of API terms, or availability in your country. Check fees, retention limits, redistribution terms, and Pakistan eligibility before obtaining data.

Place licensed or personally exported files in `data/real/`. CSVs in that directory are ignored by Git by default, keeping provider data separate from the bundled samples and reducing accidental redistribution. Copy `data/real/metadata.template.json` and fill in the provider, usage permission, symbol, market, quote currency, timezone, session close, retrieval date, and split/dividend adjustment policy from your source records. Do not place credentials in this project.

### Verified source review and first real dataset (checked 2026-09-23)

#### Crypto

[Binance Public Data](https://github.com/binance/binance-public-data/) is currently the usable free source for this project. Binance describes the archive as public market data that anyone can download, documents direct `curl`/`wget` and programmatic retrieval, publishes daily files the next day and monthly files on the first Monday of the month, and provides SHA-256 checksums. Its official [market-data guide](https://www.binance.com/en/academy/articles/how-to-retrieve-binance-spot-market-data-efficiently) specifically presents historical data for analysis and programmatic retrieval. The archive needs no account, API key, or payment. Pair history varies; inspect the archive for the exact symbol and interval. Pakistan users can reach the public archive without creating or funding an exchange account, but provider availability and terms can change.

The current real dataset is `data/real/binance_btcusdt_daily_2021-01-01_2024-12-31.csv`: 1,461 completed UTC daily BTCUSDT spot candles spanning four complete calendar years. It includes the 2021 rise, the 2022 decline, the 2023 consolidation and recovery, and the 2024 rise. Its companion `data/real/binance_btcusdt_daily_2021-01-01_2024-12-31.metadata.json` records all 48 source URLs and published archive checksums, the normalized-file checksum, retrieval date, session rule, and transformation. Every archive checksum was verified. The local copy is for personal research only; do not commit or redistribute it. No downloader, exchange connection, account, credential, or API key was added to the project.

Reproduce the fixed archive download and checksum verification outside the application:

```bash
PROJECT_ROOT="$(pwd)"
mkdir -p /tmp/trading-agent-binance-2021-2024
cd /tmp/trading-agent-binance-2021-2024
for year in 2021 2022 2023 2024; do
  for month in 01 02 03 04 05 06 07 08 09 10 11 12; do
    file="BTCUSDT-1d-${year}-${month}.zip"
    curl --fail --location --output "$file" "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/$file"
    curl --fail --location --output "$file.CHECKSUM" "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/$file.CHECKSUM"
  done
done
sha256sum -c *.CHECKSUM
```

Normalize the six required columns. Binance spot timestamps before 2025 are milliseconds; the conditional also handles the documented microsecond format introduced in 2025:

```bash
awk -F, 'BEGIN { OFS=","; print "date,open,high,low,close,volume" }
  { divisor = ($1 > 9999999999999 ? 1000000 : 1000);
    print strftime("%Y-%m-%d", $1 / divisor, 1), $2, $3, $4, $5, $6 }' \
  < <(for archive in $(find . -maxdepth 1 -name 'BTCUSDT-1d-*.zip' -printf '%f\n' | sort); do unzip -p "$archive"; done) \
  > "$PROJECT_ROOT/data/real/binance_btcusdt_daily_2021-01-01_2024-12-31.csv"
```

Reproduce validation and the historical walk-forward run:

```bash
python3 paper.py --state-root /tmp/trading-agent-real-check readiness --market crypto --symbol BTCUSDT --dataset-kind real --csv data/real/binance_btcusdt_daily_2021-01-01_2024-12-31.csv --metadata data/real/binance_btcusdt_daily_2021-01-01_2024-12-31.metadata.json --quote-currency USDT --capital-currency USDT --completed-through 2024-12-31

python3 agent.py --market crypto --symbol BTCUSDT --dataset-kind real --csv data/real/binance_btcusdt_daily_2021-01-01_2024-12-31.csv --data-source "Binance Public Data monthly spot 1d archives, 2021-01 through 2024-12" --quote-currency USDT --capital-currency USDT --initial 5000 --fee 0.002 --slippage 0.001 --folds 3
```

The `5000` in this command means **5,000 USDT**, not PKR 5,000. BTCUSDT prices and all reported portfolio values remain in USDT. No reliable historical PKR/USDT conversion series was supplied or used, and the program performs no currency conversion. A PKR budget cannot be compared directly with this simulation.

Other official crypto sources reviewed were not used. [Kraken's OHLC endpoint](https://docs.kraken.com/api-reference/market-data/get-ohlc-data) is public and requires no key, but returns at most 720 recent candles and always includes the current incomplete candle; Kraken's general terms do not give sufficiently clear permission for automated extraction for this use. [Coinbase Market Data Terms](https://www.coinbase.com/legal/market_data) allow some personal/research use but prohibit using the data to validate or benchmark algorithms, which directly conflicts with this project. Access without credentials is not by itself permission.

#### Pakistan stocks

The official [PSX historical-data portal](https://dps.psx.com.pk/historical) is accessible in Pakistan without an account or payment and exposes equity history and daily downloads. Its terms allow one unaltered copy for personal, non-commercial use, but also prohibit editing, adapting, compiling, creating derivatives, and systematic retrieval without prior written permission. Because this project must combine and normalize rows into its OHLCV schema, the free portal is **not treated as permission** for a project-ready CSV.

PSX's official [Data Services & Vending](https://www.psx.com.pk/psx/product-and-services/data-services-vending) page says end-of-day data contains open, high, low, close, and volume, and that historical data is available from all past trading sessions for strategy backtests. It requires a PSX license or authorization; no public price is stated. Email `marketdatarequest@psx.com.pk` and request written permission for personal, local, non-commercial algorithm backtesting and forward paper trading, including permission to download, store, combine, and normalize daily rows. Ask for the available date range, delivery format, corporate-action policy, fee, and whether an individual account is required. Alternatively use a PSX-authorized vendor only after its agreement expressly grants the same uses. Do not send credentials or paid data to this repository.

Once permission is documented, place the provider's file at `data/real/permitted_stock_daily.csv`, normalize it to the required header, and fill a copy of `data/real/metadata.template.json`. Record the provider and exact permission, symbol, `stock`, `PKR`, `Asia/Karachi`, the provider's documented session close/finalization rule, retrieval date, and its split/dividend adjustment policy. This project does not scrape PSX pages or assume that displayed/downloadable data may be transformed.

## Historical backtest method and reports

The first 40% of rows is initial training history. The next 40% is divided into chronological validation folds. Each validation fold chooses a moving-average pair using only rows before that fold. All candidate pairs are also compared across the completed validation folds, and the pair with the best mean validation return is locked before the final 20% holdout is run. The holdout is never used for selection, retuning, or cost-scenario settings. Each period starts with the configured initial cash and is independent, so returns are not compounded across periods.

A signal observed after a daily close executes at the next available row's open. Adverse slippage is applied to that open: buys use `open * (1 + slippage)` and sells use `open * (1 - slippage)`. Fees apply on both sides. Close-only synthetic fixtures retain a close fallback for regression compatibility; real datasets require OHLCV and therefore use the open.

Each period reports dates, selected windows, fee and slippage rates, strategy return, cash return, cost-matched buy-and-hold return, maximum drawdowns, trade counts, trades, and daily equity. Buy-and-hold commits all capital at the first period open with the same entry fee and slippage and is marked at the final close; the strategy allocates only 20% per entry, so their risk exposure is intentionally different. Cash remains at 0% because interest and stablecoin yield are not modeled. Backtest results are written as `results/<market>_<symbol>_<dataset-kind>.json`.

### BTCUSDT 2021-2024 evaluation

Base assumptions are 5,000 USDT initial capital, 0.20% fee per side, 0.10% adverse slippage, 20% allocation per entry, and no interest on cash. These are paper assumptions, not a quote from a particular account or venue.

| Role | Dates | Windows | Fee/slip | Strategy | Cash | Buy and hold | Strategy drawdown | Trades |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Validation 1 | 2022-08-08 to 2023-02-18 | 15/40 | 0.20%/0.10% | -1.05% | 0.00% | 5.97% | -7.81% | 7 |
| Validation 2 | 2023-02-19 to 2023-09-01 | 15/40 | 0.20%/0.10% | -3.16% | 0.00% | 4.45% | -3.27% | 6 |
| Validation 3 | 2023-09-02 to 2024-03-13 | 15/40 | 0.20%/0.10% | 22.25% | 0.00% | 182.32% | -4.85% | 3 |
| Then-sealed holdout (now consumed) | 2024-03-14 to 2024-12-31 | 10/30 locked | 0.20%/0.10% | -0.82% | 0.00% | 27.68% | -8.66% | 12 |

The worst strategy return was validation period 2 at -3.16%; the largest strategy drawdown was the final holdout at -8.66%. Holdout sensitivity with the same locked 10/30 windows was -1.29% at 0.30% fee and 0.20% slippage, and -1.99% at 0.50% fee and 0.30% slippage. The strategy lost to cash in three of four reported periods and lost badly to buy-and-hold in every period. The positive validation result occurred during a strong rise and captured only a small part of it.

This is not convincing evidence that the strategy works. Continue forward paper testing; do not use these results as a reason to trade live or expect profit.

### Preregistered strategy comparison

The comparison protocol was frozen in `RESEARCH_PLAN.md` before retrieving or evaluating the new holdout. It keeps the SMA crossover baseline and adds only two alternatives: a price/SMA trend filter and a Donchian breakout. The plan fixes every parameter, cost, boundary, selection rule, and success criterion.

The later dataset is `data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.csv`, with 608 completed UTC candles. Its metadata records all 20 source archive URLs and verified SHA-256 values. Calendar year 2025 is confirmation data; `2026-01-01` through `2026-08-31` was the preregistered sealed holdout, was opened once after the plan and boundary tests were frozen, and is now consumed.

Download and verify the fixed later archives:

```bash
PROJECT_ROOT="$(pwd)"
mkdir -p /tmp/trading-agent-binance-2025-2026
cd /tmp/trading-agent-binance-2025-2026
for year_month in 2025-01 2025-02 2025-03 2025-04 2025-05 2025-06 2025-07 2025-08 2025-09 2025-10 2025-11 2025-12 2026-01 2026-02 2026-03 2026-04 2026-05 2026-06 2026-07 2026-08; do
  file="BTCUSDT-1d-${year_month}.zip"
  curl --fail --location --output "$file" "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/$file"
  curl --fail --location --output "$file.CHECKSUM" "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/$file.CHECKSUM"
done
sha256sum -c *.CHECKSUM
```

Normalize the later archives:

```bash
awk -F, 'BEGIN { OFS=","; print "date,open,high,low,close,volume" }
  { divisor = ($1 > 9999999999999 ? 1000000 : 1000);
    print strftime("%Y-%m-%d", $1 / divisor, 1), $2, $3, $4, $5, $6 }' \
  < <(for archive in $(find . -maxdepth 1 -name 'BTCUSDT-1d-*.zip' -printf '%f\n' | sort); do unzip -p "$archive"; done) \
  > "$PROJECT_ROOT/data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.csv"
```

Then reproduce readiness and comparison:

```bash
python3 paper.py --state-root /tmp/trading-agent-later-readiness readiness --market crypto --symbol BTCUSDT --dataset-kind real --csv data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.csv --metadata data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.metadata.json --quote-currency USDT --capital-currency USDT --completed-through 2026-08-31

python3 compare_strategies.py --development-csv data/real/binance_btcusdt_daily_2021-01-01_2024-12-31.csv --development-metadata data/real/binance_btcusdt_daily_2021-01-01_2024-12-31.metadata.json --later-csv data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.csv --later-metadata data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.metadata.json
```

Every development candidate, including failures:

| Strategy | Parameters | 2022 | 2023 | 2024 | Mean | Trades | Champion |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| SMA crossover | 5/20 | -14.39% | 13.23% | 11.49% | 3.44% | 64 | No |
| SMA crossover | 10/30 | -11.34% | 14.18% | 11.29% | 4.71% | 47 | No |
| SMA crossover | 15/40 | -8.25% | 14.56% | 10.85% | 5.72% | 27 | Yes |
| Price/SMA | 100 | -4.71% | 14.49% | 12.26% | 7.35% | 40 | No |
| Price/SMA | 150 | -1.65% | 15.84% | 16.50% | 10.23% | 24 | Yes |
| Price/SMA | 200 | 0.00% | 16.28% | 14.17% | 10.15% | 16 | No |
| Donchian | 20/10 | -10.25% | 15.47% | 13.54% | 6.25% | 48 | No |
| Donchian | 55/20 | -5.84% | 13.66% | 13.05% | 6.96% | 21 | Yes |
| Donchian | 100/40 | 0.00% | 3.54% | 11.05% | 4.86% | 12 | No |

Champion confirmation and then-sealed holdout results (now consumed) at the base 0.20% fee and 0.10% slippage:

| Champion | 2025 confirmation | 2026 holdout | Cash | Buy and hold | Holdout drawdown | Trades | Moderate costs | Higher costs | Passed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| SMA 15/40 | -0.71% | -0.21% | 0.00% | -10.61% | -4.27% | 9 | -0.57% | -1.09% | No |
| Price/SMA 150 | -2.25% | 0.97% | 0.00% | -10.61% | -2.40% | 7 | 0.69% | 0.27% | No |
| Donchian 55/20 | -4.67% | 0.59% | 0.00% | -10.61% | -2.61% | 5 | 0.39% | 0.09% | No |

All champions failed the preregistered requirement for a positive 2025 confirmation year. The positive 2026 results for price/SMA and Donchian are small and do not override that failure. No strategy earned further forward paper testing under the frozen criteria. Keep this as paper research; do not progress to live trading.

The comparison report is `results/crypto_BTCUSDT_strategy_comparison.json`. All figures are USDT results from a 5,000 USDT simulation. They are not results for PKR 5,000, and no PKR/USDT conversion was attempted.

## Controlled paper research loop

`research_registry.json` records every governed strategy version, its exact rules and parameters, development sources, periods already viewed, decisions, proposals, and fresh-data status. The 2024 and 2026 holdouts are marked `consumed_holdout`; they must never again be called untouched. The current status is deliberately conservative:

- Active paper baseline: `sma-crossover-paper-v1`, fixed at `5/20`.
- Evaluated failures: SMA `15/40`, price/SMA `150`, and Donchian `55/20` comparison champions.
- Proposals: none.
- Forward market data processed: the registry's forward-data fields were last written for the earlier laptop trial (36 completed real rows from `2026-09-01` through `2026-10-06`; 6 verified contemporaneous observations, 28 catch-up, 2 unknown timing). They are **stale** relative to the official GitHub Actions record, whose current status comes from `daily_paper.py progress`; see the note at the top of this README.
- Fresh registered but unviewed data: the registry says none after `2026-10-06`, which also predates the official record.
- Overall status: `paper_research_only_no_strategy_passed`.

Show the read-only research status:

```bash
python3 research.py status
```

New forward portfolios must identify the registered active version. The registry rejects failed or proposed versions and rejects parameters that differ from the fixed version:

```bash
python3 paper.py init ... --strategy-version sma-crossover-paper-v1 --fast 5 --slow 20
```

Report forward performance without changing portfolio or registry files:

```bash
python3 research.py performance --state-root paper_portfolios --market crypto --symbol BTCUSDT
```

The report uses the exact candles stored in checksummed portfolio state and identifies the latest CSV path, source metadata, strategy version, rules, parameters, fee, and slippage. Over the same first-forward-row through last-forward-row dates it reports:

- Strategy return, maximum drawdown, fees paid, and simulated fill count.
- Cash return and drawdown, both zero because interest is not modeled.
- Buy-and-hold return, maximum drawdown, entry fee, and trade count using the same fee and slippage.

Performance labels prevent overstatement:

- `demo_only_synthetic`: fixture output is a workflow demonstration, never evidence.
- `insufficient_no_forward_rows`: no rows arrived after initialization.
- `insufficient_short_forward_period`: fewer than 90 verified contemporaneous observations.
- `insufficient_trade_count`: fewer than two simulated fills.
- `reused_period_exploratory_only`: dates overlap a consumed holdout.
- `unversioned_legacy_state`: the portfolio predates strategy-version tracking.
- `fresh_forward_evidence_not_profit_claim`: minimum bookkeeping gates passed on real, newly registered dates; this still does not promise profit or justify live trading.

### Recording a proposal

Record a proposed change before evaluating it. This command changes only the local registry; it does not edit strategy code, alter the active version, touch a portfolio, or deploy anything:

```bash
python3 research.py propose \
  --id example-volatility-filter-v1 \
  --base-version sma-crossover-paper-v1 \
  --rules "Keep the registered SMA rule, but permit entry only when the preregistered volatility condition is met." \
  --parameters '{"fast":5,"slow":20,"volatility_window":30,"maximum_volatility":0.04}' \
  --reasoning "Test whether a fixed volatility gate reduces whipsaw without using already viewed periods for selection." \
  --criteria '{"minimum_new_rows":180,"positive_periods_required":2,"maximum_drawdown_pct":-15,"positive_under_moderate_costs":true}' \
  --future-data-start 2026-09-25
```

Proposal IDs are unique. Their future data must begin after the latest registered/viewed date, criteria must be predefined, and the base must be the active paper strategy. Proposals remain `proposed_not_active` with `automatic_deployment_allowed: false`. There is intentionally no automatic promotion command.

### Synthetic reporting demo

The synthetic demonstration earlier in this README can be followed by:

```bash
python3 research.py performance --state-root /tmp/trading-agent-paper --market crypto --symbol BTC_USD
```

After its single appended synthetic row, the report is labeled `demo_only_synthetic`, `eligible_for_performance_claim: false`, and also records that one row is below the 90-row minimum and one fill is below the two-fill minimum. Its calculated returns are useful only for checking arithmetic and command wiring.

For genuinely new evidence, supply complete permitted real candles after `2026-08-31`, preregister the question before inspecting outcomes, collect at least 90 verified contemporaneous observations and two fills, and compare with cash and cost-matched buy-and-hold. Catch-up accounting remains useful but does not earn observation credit. These are minimum reporting gates, not guarantees. No amount of automated learning can eliminate market losses.

## Daily BTCUSDT paper checklist

This workflow is manual, local, and paper-only. It never downloads data or submits an order. Run it only after the Binance UTC daily candle has closed and the permitted public archive plus its published `.CHECKSUM` are available. Obtain those two files manually using the verified Binance Public Data process above. Never use an in-progress API response or the current UTC day's candle.

### Beginner daily command

1. Manually download the next `BTCUSDT-1d-YYYY-MM-DD.zip` and its exact `.CHECKSUM` companion from the official Binance Public Data daily directory. Do not download through this application.
2. From the project directory, check what date is next:

```bash
python3 daily_paper.py progress
```

3. Substitute your two downloaded paths and today's local retrieval date, then run:

```bash
python3 daily_paper.py update \
  --archive /path/to/BTCUSDT-1d-YYYY-MM-DD.zip \
  --checksum /path/to/BTCUSDT-1d-YYYY-MM-DD.zip.CHECKSUM \
  --retrieval-date YYYY-MM-DD
```

The command verifies the published SHA-256, ZIP structure, exact UTC open/close timestamps, strict next date, prior CSV and metadata, and provenance. It creates candidate CSV/metadata in a temporary directory, runs read-only readiness and preview, and prints every proposed event. Read that output. Type exactly `COMMIT` only when the date, hashes, one proposed `CANDLE_PROCESSED` event, and any prior-signal fill are correct. Any other response cancels without creating a dataset version or changing portfolio state. After confirmation it installs the immutable version, commits under the portfolio lock, verifies the event chain, reruns the same input, and requires that rerun to make no changes.

Finally inspect the paper-only bookkeeping:

```bash
python3 paper.py --state-root paper_portfolios status --market crypto --symbol BTCUSDT --events 10
python3 research.py performance --state-root paper_portfolios --market crypto --symbol BTCUSDT
python3 daily_paper.py progress
```

`progress` is read-only and reports separate completed-market, verified-contemporaneous, catch-up, and unknown-timing counts, plus the remaining gate count and dynamic earliest possible gate candle. It does not say the strategy is profitable. The current real portfolio remains `insufficient_short_forward_period` until the minimum gate is actually reached and reviewed.

**Observation rule:** a candle is contemporaneously observed only when its checksum-verified archive is committed during the first UTC calendar day after that candle's UTC close. This full next-day window allows for Binance's documented publication delay. A later commit is catch-up. New paper events record the actual UTC commit timestamp and classification. An old event without a reliable timestamp receives no gate credit unless independent immutable provenance proves its classification; uncertainty is labeled `unknown`, never guessed.

The focused synthetic rehearsal is also the operator regression test. It builds an isolated synthetic BTCUSDT portfolio, supplies a locally generated Binance-shaped ZIP and checksum, cancels once to prove byte-for-byte non-mutation, then confirms once and checks the chain and idempotent rerun:

```bash
python3 -m unittest tests.test_daily_paper -v
```

Its output and `synthetic_demo_not_real_evidence` status are workflow checks only. They are never added to the real portfolio or research evidence.

### Automating the daily steps (optional)

Everything above can also be run unattended, instead of by hand every day. This only automates the *manual labor* of fetching and typing commands; it does not change what gets checked or how a candle earns `contemporaneous` vs `catch_up` credit, which is still decided purely by the real wall-clock time the update is actually committed (see `paper.observation_classification`). It still never connects to a broker, exchange account, wallet, or order-submission API.

`daily_paper.py auto-update` fetches the next required `BTCUSDT-1d-YYYY-MM-DD.zip` and its `.CHECKSUM` itself from the same public, documented Binance Public Data endpoint the manual steps use, verifies the checksum, runs readiness and preview, and (because it is meant to run unattended) skips the interactive `COMMIT` prompt and auto-confirms the exact proposed update after those checks pass:

```bash
python3 daily_paper.py auto-update --state-root paper_portfolios
```

If Binance has not published the next archive yet, this is a normal, non-error no-op (`"fetched": false`, exit code `0`) — run it again later or on the next scheduled run. Any other download failure (for example a timeout, or an HTTP 403 or 503) exits `1` without changing the portfolio, so the scheduled workflow raises its failure issue; the next successful run closes it. The manual `update` subcommand also accepts `--yes` to skip the prompt if you already have the archive and checksum files and just want to script the confirmation step yourself.

A ready-to-use GitHub Actions workflow is included at `.github/workflows/daily-btcusdt-paper-update.yml`: it runs five times a day (06:17, 10:43, 13:29, 16:51 and 19:37 UTC; GitHub often starts scheduled runs many hours late or drops them, so the extra runs are backups that change nothing if the candle is already committed), calls `daily_paper.py auto-update --yes`, and persists `paper_portfolios/` and `data/real/` between runs with `actions/cache` (not by committing them — both remain git-ignored runtime state and licensed market data, same as in manual operation). Before it can do anything, complete the existing one-time local `init` from "Advanced manual reference" below and seed that cache once; the workflow file's header comment explains how. Review every run's `progress` output periodically — automating the daily step does not automate reading the result or deciding what to do with it.

The workflow also has four operational safeguards. None of them change the strategy, parameters, costs, registry, or observation classification:

- **Encrypted state backup.** After every successful run, `paper_portfolios/` and `data/real/` are packed into `btcusdt-paper-state.tar.gz`, encrypted with AES-256 (`gpg --symmetric`) using the repository secret `PAPER_STATE_BACKUP_PASSPHRASE`, and uploaded as the `btcusdt-paper-state-backup` artifact with 90-day retention. This repository is public and any signed-in GitHub user can download a public repository's artifacts, so the backup is only uploaded encrypted (the CSVs are licensed market data). **One-time setup:** add the secret under *Settings → Secrets and variables → Actions*, and keep a copy of the passphrase somewhere you control. Without the secret, runs still succeed but log a `State backup skipped` warning.
- **Keep-alive.** GitHub disables scheduled workflows in public repositories after 60 days without repository activity. The `keepalive` job calls the "enable workflow" API on this (already enabled) workflow on every run. That resets the inactivity timer without commits, branches, or other history.
- **Failure alert.** If the update fails or is cancelled, the `notify` job opens one issue titled "Daily BTCUSDT paper update failed" with the `daily-run-failure` label, or comments on it if it is already open. The next successful run comments and closes it. Watch the repository (or at least its issues) to get these notifications.
- **Late-run guard.** The first step logs the run's UTC start time. A run that starts at or after 22:00 UTC and commits nothing (the normal no-op case) only logs a warning. A run that actually **commits a new candle** at or after 22:00 UTC is marked failed with a `Late daily run` error, which also triggers the failure issue, because that commit is at risk of missing the first-UTC-day window. The update itself is always attempted first.
- **Serialized runs.** A workflow-level `concurrency` group (`cancel-in-progress: false`) means two runs never update the state at the same time. GitHub keeps at most one pending run per group, so an extra queued backup run may show as cancelled; that is harmless.

#### Restoring state from the encrypted Actions artifact

Use this if the Actions cache was evicted or expired (the daily run fails with "No cached paper_portfolios/data state found"), or the cached state is damaged. Pick the **most recent successful** run that has a `btcusdt-paper-state-backup` artifact (see the run's *Artifacts* section). Restoring an older backup rolls the portfolio back, and candles between that backup and now are then reprocessed as `catch_up`.

In GitHub Actions: open *Actions → Daily BTCUSDT forward paper update → Run workflow*, and set `restore_from_run_id` to that run's numeric ID (the number at the end of its URL). That run downloads and decrypts the artifact instead of reading the cache. It then runs the normal update and saves the result as the new cache entry, so later scheduled runs continue from it. It will not overwrite existing state on the runner. Or from the command line:

```bash
gh workflow run daily-btcusdt-paper-update.yml -f restore_from_run_id=RUN_ID
```

To inspect or restore a backup locally (for example, to compare it with your own backups), download it, then decrypt it into an empty directory:

```bash
gh run download RUN_ID -n btcusdt-paper-state-backup -D restore-RUN_ID
```

```bash
gpg --decrypt restore-RUN_ID/btcusdt-paper-state.tar.gz.gpg | tar -xzf - -C restore-RUN_ID
```

Then follow "Backup and restore" below to swap it into your working copy and verify it with `paper.py status` and `daily_paper.py progress` before any update. Never hand-edit the restored state or event files.

### Catching up

Run the guided `update` command once per missed date, oldest first. Confirm each date separately. Never skip an unavailable archive: stop at that gap until both its ZIP and CHECKSUM exist and verify. Decisions, signals, and fills reconstructed for a late candle retain normal simulated accounting but are stamped `catch_up` in every newly emitted event and do not count toward 90. If catch-up reaches a candle still inside its next-UTC-day window, that candle is independently stamped `contemporaneous`; this is a mixed sequence, not retroactive credit for earlier rows. Re-run `progress` after each update. Do not combine archive rows, use the current UTC day, or inspect later strategy outcomes to revise the fixed rules.

### Backup and restore

Do not run an update while backing up. Create a dated local backup outside the working files:

```bash
mkdir -p backups/2026-10-15
cp -a paper_portfolios research_registry.json data/real backups/2026-10-15/
sha256sum paper_portfolios/crypto/BTCUSDT.json paper_portfolios/crypto/BTCUSDT.events.jsonl research_registry.json > backups/2026-10-15/MANIFEST.sha256
```

The backup includes portfolio state, append-only event log, any transaction journal, lock file, registry, all local versioned CSVs, and metadata. Keep at least one additional copy on storage you control; market data permissions still prohibit redistribution. To validate a backup without restoring it:

```bash
cd backups/2026-10-15 && sha256sum -c MANIFEST.sha256
```

Restore only while no paper command is running. First rename the damaged working paths for audit, copy the selected backup paths back, then verify before any update:

```bash
mv paper_portfolios paper_portfolios.damaged-YYYY-MM-DD
mv research_registry.json research_registry.damaged-YYYY-MM-DD.json
mv data/real data/real.damaged-YYYY-MM-DD
cp -a backups/2026-10-15/paper_portfolios .
cp -a backups/2026-10-15/research_registry.json .
cp -a backups/2026-10-15/real data/real
python3 paper.py --state-root paper_portfolios status --market crypto --symbol BTCUSDT --events 10
python3 daily_paper.py progress
```

If a failed commit leaves `paper_portfolios/crypto/BTCUSDT.transaction.json`, do not restore over it first. Preserve it and run the exact `paper.py recover` command printed by the operator. If verification still fails, stop and restore a known-consistent backup; never hand-edit state or event JSON.

### Advanced manual reference

The steps below expose the components used by `daily_paper.py`. They are retained for diagnosis and audit, but routine operation should use the guided command above.

The first time only, initialize the fixed baseline from the verified data through `2026-08-31`:

```bash
python3 paper.py --state-root paper_portfolios init --market crypto --symbol BTCUSDT --strategy-version sma-crossover-paper-v1 --dataset-kind real --csv data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.csv --metadata data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.metadata.json --data-source "Binance Public Data, manually verified archives" --quote-currency USDT --capital-currency USDT --completed-through 2026-08-31 --initial 5000 --fast 5 --slow 20 --fee 0.002 --slippage 0.001 --allocation 0.20 --max-daily-loss 0.03 --quantity-step 0.00000001 --min-quantity 0.00000001 --min-notional 10
```

For each day, set these values from the manually obtained, completed Binance archive. `ARCHIVE_SHA256` must equal the official `.CHECKSUM`; all OHLCV values come from that archive. This example date is the first possible date after the current dataset, not a claim that its archive is available:

```bash
export CANDLE_DATE=2026-09-01
export RETRIEVAL_DATE=YYYY-MM-DD
export ARCHIVE_URL=https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1d/BTCUSDT-1d-2026-09-01.zip
export ARCHIVE_FILE=/path/to/BTCUSDT-1d-2026-09-01.zip
export CHECKSUM_FILE=/path/to/BTCUSDT-1d-2026-09-01.zip.CHECKSUM
export ARCHIVE_SHA256=REPLACE_WITH_PUBLISHED_SHA256
export OPEN=REPLACE_FROM_ARCHIVE
export HIGH=REPLACE_FROM_ARCHIVE
export LOW=REPLACE_FROM_ARCHIVE
export CLOSE=REPLACE_FROM_ARCHIVE
export VOLUME=REPLACE_FROM_ARCHIVE
export SOURCE_CSV=data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.csv
export SOURCE_METADATA=data/real/binance_btcusdt_daily_2025-01-01_2026-08-31.metadata.json
export NEXT_CSV=data/forward/binance_btcusdt_daily_2025-01-01_${CANDLE_DATE}.csv
export NEXT_METADATA=data/forward/binance_btcusdt_daily_2025-01-01_${CANDLE_DATE}.metadata.json
```

Verify the archive against the separately obtained published checksum. Do not continue unless the hashes printed by these commands are exactly equal:

```bash
cat "$CHECKSUM_FILE"
sha256sum "$ARCHIVE_FILE"
```

Create a new immutable dataset version, then inspect its last rows and provenance. This synchronous helper does not download, trade, tune, or schedule anything. It requires explicit completion, rejects duplicates and date gaps, validates OHLCV, refuses to overwrite outputs, and records source and parent hashes:

```bash
python3 append_daily_candle.py --source-csv "$SOURCE_CSV" --source-metadata "$SOURCE_METADATA" --output-csv "$NEXT_CSV" --output-metadata "$NEXT_METADATA" --date "$CANDLE_DATE" --open "$OPEN" --high "$HIGH" --low "$LOW" --close "$CLOSE" --volume "$VOLUME" --source-url "$ARCHIVE_URL" --source-sha256 "$ARCHIVE_SHA256" --retrieval-date "$RETRIEVAL_DATE" --confirmed-complete
tail -n 2 "$NEXT_CSV"
python3 -m json.tool "$NEXT_METADATA"
```

Run readiness and preview with the exact confirmed date:

```bash
python3 paper.py --state-root paper_portfolios readiness --market crypto --symbol BTCUSDT --dataset-kind real --csv "$NEXT_CSV" --metadata "$NEXT_METADATA" --quote-currency USDT --capital-currency USDT --completed-through "$CANDLE_DATE" --fast 5 --slow 20 --quantity-step 0.00000001 --min-quantity 0.00000001 --min-notional 10
python3 paper.py --state-root paper_portfolios run --market crypto --symbol BTCUSDT --csv "$NEXT_CSV" --metadata "$NEXT_METADATA" --completed-through "$CANDLE_DATE" --preview
```

Continue only if readiness says `"ready": true`, preview contains exactly one new `CANDLE_PROCESSED` event, and any fill follows a signal from the prior completed close. Commit once, then inspect the append-only history and read-only comparison:

```bash
python3 paper.py --state-root paper_portfolios run --market crypto --symbol BTCUSDT --csv "$NEXT_CSV" --metadata "$NEXT_METADATA" --completed-through "$CANDLE_DATE"
python3 paper.py --state-root paper_portfolios status --market crypto --symbol BTCUSDT --events 10
python3 research.py performance --state-root paper_portfolios --market crypto --symbol BTCUSDT
```

Rerunning the same committed command is idempotent and creates no duplicate fill. A row after `--completed-through`, changed or shortened history, malformed OHLCV, duplicate date, pending transaction, or lock conflict fails before a normal commit. Real portfolios remain `dataset_kind: real`; synthetic output is always `demo_only_synthetic` and cannot support a performance claim.

### Missed days, corrections, and failures

- **Missed day:** add every completed calendar day in order, producing a new CSV/metadata pair at each step. Run readiness and preview on the final version. One commit can process the accumulated rows chronologically, but inspect every proposed event first.
- **Correction before processing:** retain the incorrect version for audit, return to its last correct parent, and create a separately named corrected version with verified provenance. Never overwrite a versioned file.
- **Correction after processing:** do not edit portfolio state, events, or processed data. The immutable-prefix check rejects the correction by design. Preserve the old portfolio, document the correction, and initialize a new clearly named state root from corrected data. Never combine both lineages as one uninterrupted record.
- **Readiness or preview failure:** stop and do not commit. Fix inputs by creating another versioned pair. If interruption leaves a `.transaction.json`, preserve it and run `python3 paper.py --state-root paper_portfolios recover --market crypto --symbol BTCUSDT`; inspect status before retrying. Never delete or hand-edit state, event, lock, or transaction files.

The gate counts only verified contemporaneous observations, not merely completed or processed candles. (Figures in this paragraph describe the earlier laptop trial after its October 11 update: 7 qualifying observations, 83 remaining, earliest possible 90th qualifying candle `2027-01-02`. They do not describe the official GitHub Actions record; use `daily_paper.py progress` for that.)  Any missed window moves this date later. This is a conditional calendar calculation, not a claim those archives exist. Reaching 90 still does not establish profitability.

### Laptop trial record through 2026-10-11 (earlier separate trial, not the official record)

This and the following historical sections document the earlier portfolio run by hand on the owner's laptop. They are kept for audit. That portfolio is stopped, does not count toward the 90 observations, and is not the official forward-test record (see the note at the top of this README).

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

### Historical forward paper record through 2026-10-05 (laptop trial)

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

### Historical forward paper record through 2026-10-01 (laptop trial)

On October 2, the October 1 official ZIP and companion CHECKSUM verified. Guided readiness and preview passed before exactly one candle was committed at `2026-10-02T05:51:35.624149Z` (event recorded at `2026-10-02T05:51:35.626399+00:00`), qualifying as contemporaneous. Archive SHA-256: `544d2565f54cb6347dde9c65301ecd6a5bc9128a95deacad1b86d0d36ca6c1cc`. The 639-row version `data/real/binance_btcusdt_daily_2025-01-01_2026-10-01.csv` and companion metadata preserve the prior prefix; CSV SHA-256: `9d60a0ee3c31811fe6ce9a1fc2e4d596a5ff2f2a849a5f23c11870974dc76c0d`. No fill occurred (3 total). Cash is `3974.84865521` USDT, holdings `0.01220450` BTC, and equity `5010.76722543` USDT at close `84880.05`. All 38 events verify; the identical rerun produced no events or file changes. Counts are 31 completed, 4 contemporaneous, 25 catch-up, and 2 unknown, leaving 86 qualifying observations. The earliest review remains December 27 UTC after the December 26 candle, conditional on every remaining window being met. SMA 5/20 and all paper settings remain fixed; October 2 was not processed.

On `2026-09-24`, the official Binance Public Data daily BTCUSDT spot `1d` ZIPs for `2026-09-01` through `2026-09-23` were retrieved outside the application. Every ZIP matched its separately published `.CHECKSUM`; no date was skipped. Exact daily URLs and SHA-256 values are recorded in `data/real/binance_btcusdt_daily_2025-01-01_2026-09-23.metadata.json`. The normalized 631-row CSV is `data/real/binance_btcusdt_daily_2025-01-01_2026-09-23.csv`, SHA-256 `6cde223d010133351a12552969dc76384f8b61dc9b7f1b798c39173c419cb046`.

No prior BTCUSDT paper state existed, so `paper_portfolios/crypto/BTCUSDT.*` was initialized at the completed `2026-08-31` boundary with 5,000 USDT, registered strategy `sma-crossover-paper-v1` (`5/20`), 0.20% fee, 0.10% adverse slippage, 20% allocation, 3% buy-entry loss gate, `0.00000001` quantity step/minimum, and 10 USDT minimum notional. Readiness and preview passed before initialization and before the forward update.

The chronological paper record now contains 24 candles through `2026-09-24` and three fills: buy `0.01268758` BTC on `2026-09-01`, sell it on `2026-09-11`, and buy `0.01220450` BTC on `2026-09-21`. The September 24 update added one candle event and no fill. At its close, paper cash was `3974.84865521` USDT, open paper units were `0.01220450` BTC, and marked equity was `5005.03342929` USDT. The September 24 ZIP SHA-256 is `c0328be51672faadf3e3abfd7d657946ae48abbc2d5b894e9d92fa94e21006c3`; the versioned CSV SHA-256 is `44957ebba4c267f2332d966f6306badad5189d6d1a57638f9846afcbfeba1580`. Its metadata is `data/real/binance_btcusdt_daily_2025-01-01_2026-09-24.metadata.json`. The event chain verified, and an identical rerun made no file changes.

The immutable legacy events contain no observation timestamps. Aggregate metadata proves the September 1–23 archives were retrieved on September 24. Therefore September 1–22 are definitely catch-up. September 23 could have met the next-day rule, and the separate September 24 archive was retrieved September 25, but neither event has a reliable commit timestamp; both are conservatively `unknown`. No historical event was rewritten. The audited gate count is consequently 0 contemporaneous, 22 catch-up, and 2 unknown out of 24 completed market candles.

On September 28, 2026, the official Binance Public Data ZIPs and companion checksums for September 25, 26, and 27 were available and verified in strict order. Their archive SHA-256 values are `8c88b43e2482f784476446811b1a093301829a89445ac490c32e69d205b35326`, `6e06c8ba3358f3ae6e2d15bcd6cb4af83e499a317488e90e4533e9e4a3ee4e22`, and `8a6c15e42edba469def5c65903da02c99c2686c4f5f952b4ca69984ab20c67be`. Each guided update created a new immutable CSV/metadata version, passed readiness and preview, committed one candle, verified the chain, and passed an identical rerun. September 25 and 26 were catch-up; September 27 was recorded contemporaneous because its actual commit occurred during the first UTC day after its close. No September 28 candle was processed because it was incomplete.

The three updates added no fills. Cash ended at `3974.84865521` USDT, open paper units at `0.01220450` BTC, and marked equity at `5005.78717921` USDT. The record now has 27 completed candles, 3 fills total, 1 contemporaneous observation, 24 catch-up candles, and 2 unknown-timing candles. The earliest possible gate date is `2026-12-25`; the status remains `insufficient_short_forward_period`.

On October 1, 2026, the official Binance Public Data ZIP and companion checksum for September 30 were available and verified. The archive SHA-256 is `4a96f9e80009b8f23e7bdf1775a5ab26016e116086e0b1602fa8637d47e4300c`; the versioned CSV `data/real/binance_btcusdt_daily_2025-01-01_2026-09-30.csv` SHA-256 is `ee4a3d3416077935e9e8112e4d80231b6e708387ae458ba2c9e3de4c93e7f8b1`. Readiness and preview passed, one candle was committed at `2026-10-01T06:35:46.856854Z`, and the event was contemporaneous. No fill occurred. The final record is 30 completed candles: 3 contemporaneous, 25 catch-up, and 2 unknown. Cash is `3974.84865521` USDT, units are `0.01220450` BTC, and marked equity is `4995.43288141` USDT. The event chain and identical-rerun checks passed; the earliest possible 90-observation review candle is `2026-12-26`. This paper result is not evidence of profitability.

On September 30, 2026, the official Binance Public Data daily ZIPs and companion checksums for September 28 and 29 were available and verified in strict order. Their archive SHA-256 values are `4a45990fcf57433d4128372e0c6a945f13f7e0e27016f0a3cb05f5170b26e8b5` and `d8933f5b283d27f2749d316c414018e7e7892536582862174bf9ef8d06830b8b`. Each guided update created an immutable CSV/metadata version, passed readiness and preview, committed one candle, verified the event chain, and passed an identical rerun. September 28 was catch-up; September 29 was contemporaneous because it was committed during September 30 UTC. No September 30 candle was processed because it was incomplete.

These two updates added no fills. Cash ended at `3974.84865521` USDT, open paper units at `0.01220450` BTC, and marked equity at `4995.92179368` USDT. The record now has 29 completed candles, 3 fills total, 2 contemporaneous observations, 25 catch-up candles, and 2 unknown-timing candles. The earliest possible gate date is `2026-12-26`; the status remains `insufficient_short_forward_period`.

`--max-daily-loss 0.03` only blocks a new buy on a row after the close-based equity drop is observed. It does not liquidate a held position and cannot guarantee a maximum loss. Gaps, slippage, held positions, market closures, sparse data, and delayed execution can produce larger losses.

## Verification

Run the complete standard-library test suite:

```bash
python3 -m unittest discover -v
```

This remains a small research baseline. Forward runs require your explicit completed-through date and cannot independently verify market closure, provider finalization, or missing sessions. They do not monitor time or fetch missing sessions. Neither mode models spreads beyond configured slippage, intraday fills, liquidity, partial fills, taxes, dividends, splits, delistings, funding, staking, borrow costs, exchange outages, or survivorship bias. Verify corporate-action adjustment and timezone/session definitions with your data provider. Historical, forward-paper, and synthetic results do not establish future or real-world profitability.
