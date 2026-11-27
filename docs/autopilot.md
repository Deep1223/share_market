# Research Autopilot

For coverage telemetry, daily reports, independent verification and complete backups, see [Operations](operations.md).

Autopilot runs CandleCast's local research and forward evaluation without daily button clicks or pasted AI answers.
It does not create unlimited new strategies or rewrite its own code. It continuously evaluates predefined recipes
on new data, and only switches the prediction source when forward screening passes.

## What runs automatically

- Refresh MT5 candles for XAUUSD, EURUSD and GBPUSD; rebuild the custom daily candles.
- Compare the registered feature recipes using chronological training, selection, calibration and holdout blocks.
  Alternate 1,260-day and 504-day history windows, at most one new candidate per horizon per day.
- Refit the selected recipe on current known outcomes with a separate final calibration block. Every refit starts
  with zero forward evidence. Model files, feature rules, checksums and lineage are recorded.
- Keep at most two shadow candidates per horizon, plus the active model and one standby. A full shadow pool waits
  for evidence rather than repeatedly fitting the same history.
- Record forecasts within three minutes of source-candle availability, before the target outcome. Record an
  issue-time bid quote when it is at most 90 seconds old. Never backfill missed forecasts after downtime.
- Score the exact target close after finalization. Missing candles never substitute a later close. Database triggers
  prevent editing recorded probabilities, entries or resolved outcomes. Rollover decisions/targets are excluded.
- Review after each 30 new scored days. Promote, monitor deterioration, suspend and use a qualified standby when
  available. Otherwise existing Chart/Pair/AI behavior remains the fallback. No broker order is sent by this worker.

## Selection policy

All gates must pass: at least 30 distinct scored days, 300 forecasts, 100 signals at confidence ≥55%, fresh entry
quotes on ≥90% of forecasts, positive block-bootstrap lower bounds for Brier improvement against a frozen
pair-specific training prior and mean net return, positive mean at double assumed costs, calibration error ≤5
percentage points, virtual equal-weight drawdown ≤8%, and positive results with sufficient samples on every pair.
A challenger also needs a paired comparison against an existing Autopilot champion at matching source timestamps.
Missing quotes cannot count as a zero-return comparison trade.

These are operational screening rules, not a formal guarantee or a correction for all repeated strategy selection.
The first champion is compared with a frozen probability baseline, not a complete simultaneous record of all
legacy models. Passing does not prove it beats every existing model or establish executable broker profit.
Cost estimates use bid prices plus fixed round-trip assumptions, not actual fills, commissions or slippage.

Intraday evidence uses the latest 120 calendar days; unqualified shadow models retire after 120 days. Daily models
use 365 days of evidence and get up to 540 days to accumulate it. Thirty days is a minimum, never a promised
promotion date. A model may never qualify. Feature-rule changes quarantine incompatible candidates and schedule
fresh fitting; previously stored evidence stays in the audit record.

## Runtime and recovery

The app starts a worker automatically. The per-user Windows sign-in launcher also starts a hidden supervisor:

```powershell
powershell -NoProfile -File tools/install_autopilot.ps1 -Action Install
powershell -NoProfile -File tools/install_autopilot.ps1 -Action Status
```

The launcher lives in the current user's Startup folder as `CandleCast Research Autopilot.lnk`; no administrator
service or system-wide task is installed. The supervisor restarts a crashed child with bounded retry delays and
rotates its logs. An OS-held leader lock prevents the standalone worker and app server from doing duplicate work.
Feed and training failures persist their retry times; training stops admitting new work below 2 GB free disk space.
Heavy fitting and terminal downloads each run separately from the forecasting loop. One slow MT5 request cannot
block the main heartbeat or scoring; quote age is checked again when a forecast is issued.

The PC must be awake and signed in, the project drive mounted at its installed path, and MT5 connected with
fresh data. Startup occurs at sign-in, not before login; the supervisor does not wake a sleeping or powered-off PC.
If the project moves, reinstall the launcher. If data/login/network access fails, the system retries and reports
the failure, but cannot repair unavailable accounts or hardware. It does not invent predictions for that outage.

Open **Research → Research Autopilot** for heartbeat, retry errors, candidate evidence, forecasts and event history.
The owner can Pause/Resume there; pause persists across restarts and disables new automated forecasts/promotion/
serving. Already-issued outcomes can still be scored, and a running experiment may finish writing its artifact.

```powershell
.venv\Scripts\python -m app.autopilot --status
.venv\Scripts\python -m app.autopilot --once
```

`--once` runs one feed/scoring/forecast cycle, not the training scheduler. State and bundles live in
`models/autopilot/`, or under `CANDLECAST_MODELS_DIR` when overridden. Copy that directory with consistent SQLite
backup tooling if moving the evidence record; do not copy only a live WAL database file. The research journal lives
in `models/research/`. Logs/artifacts are ignored by Git.

To remove future Windows sign-in startup:

```powershell
powershell -NoProfile -File tools/install_autopilot.ps1 -Action Uninstall
```

Uninstall removes that one shortcut; it does not stop an already running worker. Pause first to stop new work.

## Lessons and actual learning

Markdown lessons are retrieved into the optional AI Analyst prompt. Importing them is not LightGBM training,
LLM fine-tuning, fact checking or evidence of improvement. The numerical models learn from candles and implemented
features/targets. A written idea only becomes an evaluated model change when it has an available-at timestamp,
an implementation, and a controlled comparison followed by prospective validation. There is currently no automatic
live-news input. Research status and measured predictive benefit are different things.

## Verification

`python -m unittest discover -s tests -v` covers immutable forecasts, exact targets, inference latency, rollover,
costs, stale/missing quotes, artifact corruption, feature-version changes, promotion checkpoints, paired comparisons,
rollback, pause persistence, retry backoff, daily observation time and API permissions. Frontend checks use
`node node_modules/typescript/bin/tsc --noEmit` and `npm run build` from `web/`.
