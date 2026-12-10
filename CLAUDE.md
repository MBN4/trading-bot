# Notes for contributors and coding agents

**Project snapshot updated 2026-12-10.** PR #12 merged the pyPSX PSX
paper-only runtime. The current environment has no paper credentials, chosen
account/symbol, initialized local agent state, or paper trading history. A
blank owner-only local credentials file is prepared outside the repository.
See the README setup steps and roadmap for the remaining configuration gates.

Read this first, then `README.md` and `RESEARCH_PLAN.md`. This repository is
**public**: never put secrets, passphrases, tokens or personal data in this
file or anywhere else in the repo.

## What this project is

Today this is a paper-only BTCUSDT forward test of the fixed SMA 5/20
crossover (`sma-crossover-paper-v1`). The user has asked to develop it toward
an automated trader for PSX equities in PKR. Track that transition in
`AGENT_ROADMAP.md`. The BTCUSDT portfolio is a separate historic record, not
the PSX strategy evidence. A pyPSX paper-only runtime now exists in
`psx_paper_agent.py`; its API host is fixed to the provider's paper endpoint
and it accepts only paper-key credentials. No live broker has been selected,
so keep live execution disabled until the user picks an authorized provider
and a sandbox stage is complete. Never claim guaranteed profit or “100%
trained” performance. The current automated agent remains unverified against
the user's account and is not evidence of profitability.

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
- Work on a branch and open a PR. Don't push to `main`, and don't merge,
  without the owner's explicit OK.

## Where things live

| Path | Purpose |
|---|---|
| `trading_agent.py` | Venue-neutral strategy/risk decision core; no execution adapter |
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
