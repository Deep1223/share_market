# Shared promotion and market evidence

Implemented 2026-11-25. This is an evaluation and collection system; improved predictive accuracy is not yet established.

## Start locally

From PowerShell:

```powershell
cd G:\candlecast
.\start.bat
```

The command opens http://127.0.0.1:8000 after the API is ready. The API/UI and supervised research worker run in the background, so closing this terminal does not stop them. Repeating the command reuses a healthy server. Use `.\start.bat -NoBrowser` to skip opening the browser. Logs and the server PID are in `models/autopilot/launcher.json` and the adjacent server log files. It refuses to take over an occupied, unhealthy port.

Live data, Chart recording, bounded research, scoring, recovery checks, backups and daily reports start through the normal application workers. Existing automation pause and broker settings are preserved. The PC must remain awake and MT5 connected for fresh market observations; a startup command cannot collect candles while the PC is off.

## One gate for both model families

The previous active Chart artifact becomes a frozen comparison reference. Newly trained Chart models join the immutable shadow registry; historical accuracy no longer changes the active Chart pointer. Research and Chart challengers must pass the same prospective review before the chart can serve their forecasts. Bootstrap models remain unqualified references and display WAIT.

On identical symbol/source/target candles, comparison requires the same decision context, entry/exit quote timestamps, confirmed source/target receipts and observed bid/ask execution estimates. Baselines are the current qualified model (or frozen Chart reference), constant 50%, and each pair's preceding 1,000 known outcomes. The 1h comparison is shown first on Research.

At least 300 matched outcomes across 30 days are required. Daily-block uncertainty intervals must support a Brier improvement over all three comparators and non-negative paired net improvement. Existing absolute gates also require 100 signals, positive net and stress results, pair coverage, calibration and drawdown checks. Promotion reviews occur after 30 new scored days. These thresholds are screening rules, not a guarantee against false discoveries from repeated experiments.

No historical scores are transferred into prospective qualification. Missing observed execution evidence cannot qualify a model. Existing artifacts and forecasts remain available for audit. The active pointer changes atomically; suspended models fall back to WAIT unless a separately qualified standby passes the current comparison.

## Cost target and virtual execution

New Research bundles include two additional calibrated probabilities: an upward or downward next-close return exceeding the predeclared cost assumption. Flat and small moves remain negative examples for both heads. Training, model selection, calibration and final holdout stay chronologically separate. A direction signal requires at least 55% directional confidence and, for a bundle with cost heads, at least 55% on the matching head. The same rule is applied in forward evaluation and serving.

Historical targets use fixed round-trip bps assumptions, explicitly recorded in the manifest. They do not pretend historical OHLC contains bid/ask spreads. Forward execution instead uses sampled bid and ask: buy at ask/sell at bid for a long, and sell at bid/buy at ask for a short. All compared models enter on the first quote after the last matched forecast was issued, within 90 seconds; a pre-inference price cannot become an entry. Exit uses the first quote within 90 seconds of target close. Missing samples make that execution unverified. Decision-time assumptions are currently 1 bps round-trip slippage and zero commission, with a doubled-friction stress estimate. Broker fills, queueing and actual commission are not measured.

## Economic calendar: one MT5 attachment

`tools/mt5/CandleCastLiveCalendar.mq5` is a read-only timer collector. It has no order, DLL or network operations. It exports USD/EUR/GBP moderate/high importance calendar events every 30 seconds. The Python collector records first local receipt, provider observation time and subsequent changed versions; previously recorded decision contexts never acquire later revisions.

On this PC the compiled collector has been installed under MT5's `MQL5/Experts/CandleCast`. In MT5, open Navigator (Ctrl+N), refresh Expert Advisors and attach `CandleCastLiveCalendar` to one chart. Keep that chart open. This is a one-time terminal attachment; Python's MT5 bridge does not expose chart attachment. Do not enable live trading or DLL imports for this collector.

Until the exporter actually produces fresh data, Research displays **awaiting bridge**, not a healthy calendar. The file is normally `%APPDATA%/MetaQuotes/Terminal/Common/Files/candlecast_calendar_live.csv`; `CANDLECAST_CALENDAR_FILE` can override it. Calendar server timestamps use the configured `MT5_SERVER_TZ`, and the export is published atomically. A stale export remains visibly stale. Historical or revised values first seen today are available only from today's receipt onward.

Calendar data is collected and frozen with decisions, but is not yet an automatically accepted predictive feature. Incremental usefulness needs a separately specified future comparison. Triple-barrier targets, actual fill measurement and a proven profitable model remain future work.

## Review and verification

Open `/research` for model comparisons, quote collection, calendar state, operational checks and daily reports. `GET /api/operations/gate` exposes the cached shared report to authenticated users. All new ledger tables are included in the existing SQLite backup/restore workflow.

Run `.\.venv\Scripts\python.exe tools\check_release.py` from the repository for isolated backend tests, TypeScript checks and the production build. Tests include matched-candle exclusions, post-issuance long/short execution, cost filtering, holdout isolation, immutable contexts and as-of calendar revisions.
