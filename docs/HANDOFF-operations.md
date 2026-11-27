# Operations work — Codex

Implementation, release validation and runtime activation completed, 2026-11-24. Prediction regions claimed in
`HANDOFF-prediction-diagnosis.md` are left to Claude; the only server change here mounts `operations_api` next to
FastAPI construction. Research page adds an independent OperationsPanel.

Owned changes: app/autopilot*.py, app/forecast_audit.py, app/autopilot_feed.py, app/operations*.py,
app/independent_verification.py, app/recovery.py, app/local_backup.py, app/cloud.py backup packaging,
tests/test_operations.py, tests/test_autopilot.py, release tooling, deployment backup mounts and operations docs/UI.

Observed six older scored Autopilot rows disagree with current target closes. Exact cause is not proven because
the original final-price receipt was not recorded. New settlement now requires a candle observed after finalization
and snapshots that close/time immutably; historical scores without receipts remain stored but excluded from promotion.

Independent reconstruction of available diagnosis exports: Brier/log loss/accuracy/sample/coverage values match
the 15m, 1h and 1d reports after respecting the declared p=0.5 abstention and output rounding. This verifies arithmetic
only, not independence of the training process or a future edge. The full results live under
models/autopilot/operations/independent-oos.json. Claude's completed handoff has been read. The reviewer supports
the limited conclusion that exported arithmetic matches; no future predictive edge has been established.
The moved exports in models/research/diagnosis are now covered by both automatic verification and backup.

Local full backup/isolated extraction check passed: 4 databases and 151 artifacts in the first archive.
An actual isolated restore also recovered 6 candidate bundles and 35 registered Chart models, rebased their paths
and left restored automation disabled. The temporary restored copy was cleaned up; the archive is retained.
Failure/recovery tests include tampered archives, path traversal, WAL snapshots, SQLite write failures, stale
target candles, slow requests, missing quotes and model corruption. Source candles now also require a matching
finalized provider receipt before inference; unavailable/mismatched receipts produce an audited wait.
Both source and target receipts are frozen with each forecast. Legacy pending forecasts cannot become qualified
evidence merely by settling after this upgrade. This closes the issue-side A2b item in Claude's final handoff.

Final release check passed at 2026-11-24 21:58 IST: 139 backend tests, TypeScript and production build. Source fingerprint
was unchanged across the check (see models/autopilot/operations/release-check.json). Remote CI is configured, not run.

Runtime: localhost:8000 restarted, health and UI return 200, unauthenticated operations API returns 401.
Supervisor recovery was exercised: stopped worker was automatically respawned after its 30-second retry;
the new leader records finalized receipts and successful cycles at all three horizons. Startup shortcut remains installed.
Latest complete backup: candlecast-20261124T162708188107Z.zip, 4 databases / 181 artifacts, isolated verification passed.
The Research page now includes reliability status and downloadable IST daily reports. Historical gaps without
telemetry remain explicitly unknown; reported coverage is for observed research candidate/candle opportunities.

Final live evidence: the next 15-minute source candle produced 3 forecasts with 3 immutable source snapshots,
zero observed misses and no feed/cycle errors. This is a functional check, not a performance sample.
The final archive was also fully restored into an isolated new directory: 3 eligible research bundles and all
3 active Chart model files loaded successfully; automation was paused. See restore-verification.json and
runtime-verification.json under models/autopilot/operations/. No temporary restored installation was left running.

## Shared promotion update, 2026-11-25

Added the background `start.bat` launcher, the common Chart/Research promotion gate, same-candle reference and
baseline comparison, cost-exceeding auxiliary heads, and timestamped market evidence. New Chart training stages
a shadow candidate and preserves the active legacy pointer. Virtual execution requires a common observed entry
after forecast issuance and observed exit bid/ask; missing or pre-issuance prices cannot qualify a candidate.
Legacy historical results and original source/settlement evidence remain intact.

The MT5 read-only calendar exporter compiled with zero errors/warnings and was installed under
`MQL5/Experts/CandleCast`. One-time attachment to an MT5 chart is still required; collection correctly reports
`awaiting_bridge`. Calendar vintages are stored by local receipt and are not yet predictive model inputs.
The 1h cost-aware Research challenger has been trained and registered in shadow; it has not earned promotion.

Release checks passed at 2026-11-25 19:43 IST: 150 backend tests, TypeScript and production build, unchanged source
fingerprint throughout. Detailed rules, startup instructions and remaining limitations: [model-promotion.md](model-promotion.md).

Runtime activation verified: localhost health and Research page return 200; unauthenticated gate access returns 401.
Repeating `start.bat -NoBrowser` retained server PID 9776. Automation is enabled with fresh bid/ask receipts and
no current worker/operations errors. The next live candle recorded 12 forecasts against 3 frozen decision contexts,
including 3 cost-aware forecasts. Active legacy Chart IDs remain 39 (15m), 37 (1h), 38 (1d); no candidate is promoted.
Evidence: `models/autopilot/operations/runtime-verification-20261125.json`.

Updated backup `candlecast-20261125T141641182513Z.zip` passed isolated extraction, hash, row-count and bundle-reference
verification: 4 databases, 246 artifacts, zero problems. This checks recovery integrity; it does not establish prediction improvement.

## Historical replay, 2026-11-25

Added `app/historical_replay.py` and three protocol tests. The CLI fits and calibrates exclusively before a declared
IST boundary, saves frozen artifacts, then opens the later database snapshot for historical evaluation. Reports
include all-hours and predeclared evening-session views. No live registry, promotion pointer or forecast evidence
is modified. Project exposure to 2025-2026 is disclosed explicitly; these results are not an untouched holdout.

Actual pre-2025 1h replay completed in 88 seconds: 29,452 outcomes, 49.96% overall accuracy, 48.30% at 20:00-23:00
and 47.86% at 20:00-24:00 IST, zero cost-qualified signals. Arithmetic and cutoff/artifact integrity were independently
verified from saved predictions. See [historical-replay.md](historical-replay.md); this is a completed experiment
with no established improvement, not evidence to promote the model.

## Controlled training change, 2026-11-26

Added optional validated sample weights to `research._fit`/`cost_target.fit` and the isolated
`app.recency_experiment` runner. One mechanism changes: exponential recency weighting, chosen from 126/252/504
observed training dates exclusively on the pre-2025 selection block. Features, parameters, boundaries, calibration
method, costs and thresholds stay fixed. Plans are persisted before fitting; challengers freeze before later prices
are queried. Frozen old artifacts reproduce original predictions before exact paired comparisons are accepted.

Three experiments completed on the saved baseline periods. 15m: 50.17% to 50.16%; 1h: 49.96% to 50.11%;
1d: 51.58% unchanged. None passed pre-cutoff selection improvement or the full historical acceptance rules;
zero cost-qualified signals in every horizon. No live model was promoted. Full decisions and artifact IDs:
[controlled-training.md](controlled-training.md). Independent saved-CSV arithmetic, block intervals, matching
observations, cutoff constraints and file hashes were verified for all three runs.

Release checks passed: 159 backend tests, TypeScript and production build, unchanged source fingerprint.
