# Handoff: 1h three-class cost model + point-in-time context (Claude), 2026-11-28 03:10 IST

Status: DONE, files released. Full backend suite: 238 tests OK (22 new: tests/test_three_class.py,
tests/test_external_context.py). `tsc` clean, `web/dist` rebuilt. Server and research worker restarted on the final
code at 02:57 IST; `/healthz` ok. Details and results: [three-class-1h.md](three-class-1h.md).

Claude finished the work a Kiro session started at 01:01-01:07 IST and left unfinished (transcript:
C:\Users\Deep\Downloads\Loading.txt, user request "make it all"). Fixes on top of Kiro's code:
- `autopilot.publish`: the cost simplex is validated before any forecast row is written.
- `market_evidence.context` / `status`: microstructure and FRED context failures are recorded as `error` and never
  stop a decision record; NaN is stored as null.
- `model_gate.comparison`: `shared_coverage` is counted inside the window both models ran (a new challenger is no
  longer failed by the reference's older history).
- `operations.tick`: FRED collection has its own try, so it cannot block the model-gate report.
- `three_class`: every-bar LEAN accuracy, after-cost win rate and per-session results; `cost_target.fit_joint`
  holdout uses each pair's own prior.
- `research_features.prepare`: frame de-fragmented (the PerformanceWarning flood in service.log stops).
- Research page: name for `market_context`, new "Up / flat / down test" panel for 1h runs.

Edited files: app/cost_target.py, app/three_class.py (new), app/external_context.py (new), app/research.py,
app/research_features.py, app/autopilot.py, app/autopilot_models.py, app/autopilot_evidence.py,
app/autopilot_store.py, app/model_gate.py, app/market_evidence.py, app/operations.py (tick only),
tests/test_research.py (one test), web/src/pages/Research.tsx, web/src/utils/research.ts.

Seen, not touched: on 2026-11-27 (Black Friday) XAUUSD quotes stopped at 19:45 UTC and the 20:00 UTC 15m
EURUSD/GBPUSD bars were missed as `source_final_price_unconfirmed`; the old worker also lost its heartbeat
20:53-21:08 UTC and was restarted by its supervisor.
