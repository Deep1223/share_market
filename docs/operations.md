# Reliability, recovery and independent checks

The Research page includes **Reliability & daily reports**. These checks report operational coverage and independently
recompute evidence; they do not improve model accuracy by themselves.

## Forecast coverage

The Autopilot ledger now includes `forecast_audit` and `cycle_audit`. For each observed candidate/source candle,
the audit records first observation, deadline, publication or exclusion, and a reason such as late inference,
insufficient history, rollover, paused automation or model failure. Source-bar arrivals after the deadline are
reported as `first_observed_after_deadline_cause_unknown` when no earlier observation exists. This does not assign
blame to MT5 or a worker without supporting telemetry. Coverage begins when the new audit first runs; candles that
never reached storage cannot be counted as observed opportunities. Feed age, errors and cycle durations are shown
separately. A heartbeat alone is not a completeness guarantee.

Finalized price receipts record candles that were already final **before** their provider request started.
New forecasts also require the source close to match a finalized receipt; a stale source produces an audited wait.
Both source and settlement receipts are frozen alongside the forecast. Older pending forecasts cannot acquire
source provenance retroactively by settling under the new code; promotion requires both snapshots.
Settlement requires such a receipt; wall-clock passage alone cannot finalize a stale, formerly forming DB row.
The price and receipt time used to settle a forecast are saved in an immutable `settlement_prices` record. Later
provider corrections are reported as revisions, not silently substituted into historical outcomes. Historical
scores without receipts remain in the ledger but do not count toward Autopilot promotion. After seven days an
unresolvable target is marked `missing_target` or `unverified_target` rather than assigned a guessed outcome.

## Automatic operation

The existing Autopilot leader starts an operations thread, separate from data downloads, inference and fitting.
It checks health every minute, refreshes reports every 15 minutes, creates verified backups every six hours by
default and runs a restore drill at least daily when backup jobs succeed. Failed backup jobs retry after 30 minutes;
report jobs retry after five minutes. SQLite/OS locks prevent duplicate work. Failures persist in status rather
than being silently cleared while waiting for a retry. The same Windows sign-in launcher starts this work.

Reports cover IST calendar days and refresh the latest seven days to include delayed outcomes. Markdown is for
reading; JSON adds event details, timing, evidence fingerprints, reliability bins and descriptive uncertainty.
Published/missed counts are per candidate and source candle, not independent trades. The UI shows the report's
generation time and pending counts; an unfinished day's numbers are not a final performance claim.

## Backup and recovery

Version 2 backups contain consistent SQLite snapshots of trading, memory, knowledge and Autopilot databases,
plus model/calibration files, research artifacts, operations reports and available diagnosis exports. Each file
has a SHA-256 hash. Verification extracts to an isolated directory, checks database integrity and row counts,
then checks every candidate manifest and referenced model checksum. Each DB is individually consistent;
snapshots across different databases are sequential, not a cross-database atomic transaction.

Cloud file packaging now snapshots embedded databases through SQLite's backup API; live WAL/SHM and lock files
are not zipped as ordinary files. WAL changes are included when deciding whether a new cloud copy is necessary.
Cloud upload settings are unchanged. A local backup on the same physical drive does not protect against losing
that drive; off-device copies depend on the user's configured backup storage/cloud service.

```powershell
.venv\Scripts\python -m app.local_backup once
.venv\Scripts\python -m app.local_backup verify
.venv\Scripts\python -m app.local_backup drill
.venv\Scripts\python -m app.local_backup restore backups\candlecast-TIMESTAMP.zip G:\candlecast-restored
```

Restore requires a **new** directory and never replaces a live installation. It checks contents before rebasing
model paths to the restored copy, places the automation DB under `models/autopilot/`, and pauses restored automation.
It does not start workers, restore broker credentials or send orders. To use a restored copy, explicitly configure
`CANDLECAST_MARKET_DIR` to its root and `CANDLECAST_MODELS_DIR` to its `models` folder after reviewing it.
The repository/application code must also be preserved separately. Keep the archive if a failed restore leaves
an isolated directory for inspection; no automatic deletion of an arbitrary requested destination is attempted.

## Independent verification

`app.independent_verification` does not call production scoring/evaluation helpers. It checks exact stored target
prices, frozen settlement receipts, issue/finalization times and net-return arithmetic, then computes Brier score,
log loss, accuracy and reliability from verified outcomes. Missing receipt provenance and discrepancies are visible.
It never rewrites a prediction, score or model.

Claude's `forecast_reconciliation.csv` is checked against exact current market prices and its internal timestamp
claims. Exported timestamps alone are not independent proof of issuance. Available `oos_*.csv.gz` files from
`models/research/diagnosis/` (or the earlier `docs/diagnosis/` location) are used to
recompute sample sizes, Brier, log loss, accuracy and coverage in `evaluate_*.json`, respecting the evaluator's
declared 50%-abstains rule and rounding. This checks arithmetic, not training provenance, leakage freedom, causality
or future profitability. An IN PROGRESS handoff stays marked in progress. No model is promoted by this reviewer.

```powershell
.venv\Scripts\python -m app.operations status
.venv\Scripts\python -m app.operations once
.venv\Scripts\python -m app.operations verify
.venv\Scripts\python -m app.operations report --day 2026-11-24
```

Status and reports live under `models/autopilot/operations/`. Signed-in users can read `/api/operations` and
`/api/operations/report/YYYY-MM-DD` (`?format=json` for data). Recovery stays a local CLI operation.

## Release checks

```powershell
.venv\Scripts\python tools/check_release.py
```

Runs backend/integration/failure-recovery tests against isolated state, TypeScript validation and the production
UI build. It records source fingerprints before/after; changes during the run invalidate that release check.
The report is `models/autopilot/operations/release-check.json`. A GitHub Actions workflow runs the same gates on
push/PR once these files are pushed to GitHub. Adding the workflow locally does not mean remote CI has run.
