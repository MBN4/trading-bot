# Notes for contributors and coding agents

Read this first, then `README.md` and `RESEARCH_PLAN.md`. This repository is
**public**: never put secrets, passphrases, tokens or personal data in this
file or anywhere else in the repo.

## Current status (snapshot 2026-12-24)

This section is the single place for project status; the other docs link here.
Update it when something below changes, and verify live numbers rather than
trusting them.

**The owner's goal:** a bot that trades PSX shares for them automatically,
possibly with AI later. They have been told plainly that this can be built but
that profit is unproven. Agreed order: run the paper bot, test the rule on real
PSX history, try an AI version against the same bar, paper trade the winner for
several months, and only then consider live trading with a licensed broker.

| Part | State |
|---|---|
| PSX paper agent (`psx_paper_agent.py`) | **Running** on the owner's Linux laptop since about 2026-12-18 as the systemd user service `trading-bot-psx-paper.service`. Trades OGDC on a pyPSX paper account with a local PKR 500 ledger. Real API access works; only HOLD decisions so far (last evaluated candle seen: 2026-12-23). No order or fill has been observed yet. |
| PSX alerts | Webhook configured through ntfy; the server accepted a test message. Whether it reached the owner's phone was not confirmed. |
| PSX historical test | [PSX_TEST_PLAN.md](PSX_TEST_PLAN.md) was approved and frozen (PR #19). `psx_backtest.py` implements it (PR #20) and has run on synthetic data only. |
| Real PSX history | **Blocked on permission.** The owner emailed pyPSX on 2026-12-24 asking to download and store history for personal backtesting. No reply yet. Nothing was downloaded, and no downloader exists. |
| BTCUSDT forward test | Healthy in GitHub Actions: 49 of 90 verified observations through the 2026-12-22 candle; earliest possible finish 2027-02-01. Flat since 2026-10-10 because SMA 5 stayed below SMA 20, not because of a bug. |
| Live trading | Does not exist, and the paper agent cannot do it. |

**Next steps**

1. When pyPSX replies, check that it covers downloading, storing and personal
   backtesting. If there is no reply by about 2026-12-31, the owner should try
   pyPSX's X or LinkedIn. Do not download history before permission is given.
2. Meanwhile, find reliable sources for historical Treasury bill yields and PSX
   daily price limits, which `psx_backtest.py` needs. Not started.
3. With permission, build a downloader that writes the dataset format in the
   README. The owner runs it on their laptop so keys stay there.
4. Run `check`, `develop` and `confirm`. `holdout` needs prices through
   2026-12-31, so it cannot run before January 2027.
5. If 5/20 fails, accept it and do not retune. A new idea needs a new plan and
   fresh data.

**Laptop facts**

- Checkout: `~/Desktop/trading-bot` on `main`, last known at PR #18. It does not
  need the test program yet.
- Credentials and the alert URL: `~/.config/trading-bot/psx-paper.env`. Agent
  state: `~/.local/state/trading-bot/psx-paper-agent.json`. Never ask for or
  repeat their contents; account IDs and alert URLs stay out of this repo too.
- New API keys invalidate the old ones: update the env file, then run
  `systemctl --user restart trading-bot-psx-paper.service`. This caused HTTP 401
  errors on 2026-12-24.
- "State already exists" from `init` is expected. Do not delete the state.
- The laptop must be online on every trading day. If two or more completed
  candles pile up, the agent halts by design.
- Cloud sessions cannot see the laptop. Ask the owner to paste command output.
- The owner is not a developer. Give plain-language steps and one copy-paste
  command at a time.

**Known limits**

- PKR 500 buys one share priced up to about PKR 469 after the fee reserve, and
  minimum fees alone cost about 2% of it per round trip.
- The 3% daily-loss block only stops a new buy after a bad exit. It will rarely
  trigger and is not a stop-loss.
- In `daily_paper.py`, a permanent move of Binance's files would still look like
  "not published yet" (HTTP 404) and pass quietly.
- Test-plan fees were compared only with secondary guides, not the official PSX
  or CDC schedules.
- The BTCUSDT `-0.82%` holdout belongs to SMA 10/30, not the active 5/20 rule.

## What this project is

Two separate paper-only systems share the fixed SMA 5/20 rule, which is not
machine learning:

1. **BTCUSDT forward test** (`sma-crossover-paper-v1`), run by GitHub Actions. It
   is a historic research record, not evidence about PSX.
2. **PSX paper agent**, run on the owner's laptop. Its API host is fixed to
   pyPSX's paper endpoint and it accepts only `PK_` paper keys.

No live broker has been selected. Keep live execution disabled until the owner
picks an authorized provider and a sandbox stage is complete. Never claim
guaranteed profit or "100% trained" performance. Stages are tracked in
`AGENT_ROADMAP.md`.

## Hard rules (set by the owner)

- Do **not** change strategy logic, parameters, fees, slippage,
  `research_registry.json`, or the contemporaneous/catch_up counting rules
  unless the user explicitly requests that specific change.
- Do not execute live orders. Venue-specific order handling requires a venue
  decision and sandbox validation; any live mode must remain disabled until
  the user reviews its exact configuration. Never request or commit secrets.
- Never rewrite portfolio events or data lineage. Never hand-edit state or
  event JSON.
- Run `python3 -m unittest discover -s tests` before and after any change;
  all tests must pass.
- Never start a PSX download without documented permission, and never open the
  `holdout` stage without the owner's explicit OK.
- Work on a branch and open a PR. Don't push to `main`, and don't merge,
  without the owner's explicit OK.

## Where things live

| Path | Purpose |
|---|---|
| `psx_paper_agent.py`, `deploy/trading-bot-psx-paper.service` | PSX paper agent and its systemd user service |
| `PSX_TEST_PLAN.md` | Frozen PSX test. Never change its rules, periods, costs or pass marks in response to results |
| `psx_backtest.py`, `make_psx_demo.py` | Offline program for that plan, and its fake-data generator. `develop`, `confirm` and `holdout` run once each; do not delete results to rerun |
| `data/psx/` | Git-ignored PSX dataset folder (does not exist yet) |
| `trading_agent.py` | Venue-neutral strategy/risk decision core used by `paper.py`; the PSX agent does not use it |
| `paper.py`, `daily_paper.py`, `research.py` | Portfolio engine, daily operator (`progress`, `update`, `auto-update`), registry tooling |
| `AGENT_ROADMAP.md` | Staged transition plan, current constraints, and decisions needed before venue work |
| `research_registry.json` | Source of truth for strategy versions, consumed holdouts, viewed-data dates |
| `.github/workflows/daily-btcusdt-paper-update.yml` | The daily run (header comment explains every safeguard) |
| `.github/workflows/bootstrap-forward-portfolio.yml` | One-time bootstrap; already used, refuses to overwrite existing state |
| `paper_portfolios/`, `data/real/*.csv` | Git-ignored runtime state and licensed market data; in CI they live in the Actions cache |

## How the daily workflow is set up (as of 2026-12-08)

- **Schedule:** five UTC slots a day: `17 6`, `43 10`, `29 13`, `51 16` and
  `37 19`. All but the first are backups. A run when the candle is already
  committed (or not yet published) is a no-op (`"fetched": false`) that never
  touches state: `auto_update` only ever looks for `last_processed_date + 1`.
  GitHub has been starting scheduled runs 8–13 hours late (mostly 15:00–19:00
  UTC) and once dropped a whole day (2026-12-01, so that candle became
  catch_up), which is why there are more slots. Check whether the new slots
  reduce missed days.
- **Concurrency:** a workflow-level group with `cancel-in-progress: false`
  means two runs never update state at once. GitHub keeps one pending run per
  group, so an extra queued backup run may show as cancelled; that is harmless.
- **State:** persisted in the Actions cache (`btcusdt-daily-paper-state-<run_id>`).
- **Encrypted backup:** every successful run uploads the
  `btcusdt-paper-state-backup` artifact (AES-256 via gpg, 90-day retention),
  encrypted with the repo secret `PAPER_STATE_BACKUP_PASSPHRASE`. The owner
  keeps the passphrase in their password manager. Never ask them to paste it
  into a chat, a file or a command line. To set it, have them paste it into a
  hidden `read -rs` prompt piped to `gh secret set`. Backups from runs
  `44260836856` and `44260902425` (2026-11-18) were encrypted with a discarded
  passphrase and cannot be decrypted. Run `44261339776` onward use the current one.
- **Restore:** run the workflow manually with `restore_from_run_id=<run id>`
  (README: "Restoring state from the encrypted Actions artifact"). Use only the
  newest successful run's backup.
- **Keep-alive:** the `keepalive` job calls the enable-workflow API every run
  so GitHub's 60-day inactivity rule doesn't disable the schedule.
- **Alerts:** the `notify` job opens or comments on an issue labelled
  `daily-run-failure` when `update` fails, and closes it on the next success.
- **Late-run guard:** a run that starts at or after 22:00 UTC logs a warning
  only. A run that actually commits a new candle at or after 22:00 UTC is
  marked failed (and so raises the failure issue). A no-op run is never failed
  for being late.

## Decisions and open caveats

1. **Official record (decided by the owner, 2026-12-08).** The **GitHub
   Actions portfolio is the official forward-test record.** The owner's laptop
   portfolio (stopped; manual updates through 2026-10-11) is an earlier,
   separate trial that does **not** count toward the 90 observations. The two
   are different event chains and cannot be merged. Its record commits are on
   `main` (PR #4) as laptop-trial history; the branch
   `laptop-records-through-2026-10-11` must not be re-merged, and never run
   `daily_paper.py update` on the laptop portfolio (every new laptop candle
   would be catch_up) or edit any portfolio state or event file.
   For the official record's current numbers, don't trust any figure in this
   repo's docs: run `python3 daily_paper.py progress --state-root paper_portfolios`
   against the Actions state, or use the gh commands below.
2. **`research_registry.json` is stale** (`available_fresh_data.through` still
   reflects the laptop trial, 2026-10-11). Its viewed-data dates are part of
   the anti-overfitting rules and `research.py` has no command that updates
   them, so do not hand-edit it. Whether and how to update it is the owner's
   decision (see the note in the PR that made this change).
3. **Never exercised yet:** restoring from a backup artifact, the new
   late-commit guard failing a real run, and the keep-alive's long-term
   effect. (A real `daily-run-failure` issue has been opened and auto-closed.)

## Checking current status (don't trust the snapshot numbers above)

`gh` must be authenticated. In cloud sessions it may not be; the owner runs
`gh` on their laptop.

```bash
gh run list --repo MBN4/trading-bot --workflow daily-btcusdt-paper-update.yml --limit 10 --json databaseId,event,createdAt,conclusion
```

```bash
gh run view RUN_ID --repo MBN4/trading-bot --log | grep -E '"verified_contemporaneous_observations"|"last_processed_date"|"committed"|"fetched"'
```

```bash
gh issue list --repo MBN4/trading-bot --label daily-run-failure --state all
```

Note on log greps: GitHub prints each step's script before running it, so
grepping for a warning's text (e.g. "State backup skipped") also matches the
script source. Check whether the artifact exists instead.
