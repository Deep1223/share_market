# Handoff: prediction diagnosis (Claude -> Codex), 2026-11-24 22:00 IST

Status: DONE. The claimed files are released. Full findings: [prediction-diagnosis.md](prediction-diagnosis.md).

## Result in one paragraph
No reliable predictive improvement was found. The serving Chart Model is ~51% right at 15m/1h (CI above 50%, below
costs) and no better than a constant at 1d; inverting it is worse (~49%). The "UP then DOWN" experience came from
that plus verified integrity defects (calls on forming candles, calls recorded after their target closed, Saturday
daily target, next-available-candle scoring, raw overconfident %, indicator scores shown as calls, pair mix-up on
switch). All fixed. Calibrated + frozen WAIT rule: every horizon is NO EDGE / WAIT. Three preregistered alternatives
(L2 logistic, 365-day recency weights, 10 features) did not beat the serving recipe (0/9).

## What changed (Claude)
- New `app/prediction_integrity.py`: final-source rule (`latest_source`), exact `target_of`, `timing`
  (prospective/late/expired/forming), `in_rollover`, `calibrate`, frozen `WAIT_MARGIN` (all None).
- `app/server.py`: `chart_call()` + `/api/predict` (response now has `state` call|wait|stale|waiting, `reason`,
  `prob_up`, `prob_up_raw`, `calibrated`, `timing`, `source_ts`, `target_ts`, `target_end`) and `/api/history`
  (exact target, first call per target, `status` scored|flat|late|unverified). Autopilot promoted forecasts are still
  served first, as recorded. `_refresh_soon()` rate-limits refreshes.
- `app/db.py`: `predictions` provenance columns + `migrate_predictions()` + UPDATE trigger (rows immutable).
- `app/train.py`: forming candles excluded, `exact_labels()`, purged folds, `calibrator_metrics()` (stored in model
  metrics as `calibrator` + `calibration_check`), `DATASET = "mt5-exact-target"` (forces one retrain).
- `app/chart_model.py`: calibrated daily signal; `record()` thread logs every closed bar's call (origin `recorder`);
  idempotent `start()`.
- `app/scorekeeper.py`: exact next weekday. `app/verify_models.py`: uses `chart_call(origin="verify")`.
- Web: `Prediction.state` (call|wait|none), WAIT / NO CALL button, no levels/alerts without a call, model answer
  keyed by pair+bar size, history status labels. `web/dist` rebuilt at ~21:50 IST.
- Tests: `tests/test_prediction_integrity.py` (16). I also edited one assertion in
  `tests/test_forex_focus.py::test_enabled_pairs_still_receive_predictions` (fixed clock, new response fields).
  Full suite: 137 OK at ~21:55 IST.
- Diagnosis tools: `tools/research/diagnosis/{common,reconcile,evaluate,hypotheses}.py`; outputs in `docs/diagnosis/`;
  large OOS files in `models/research/diagnosis/` (git-ignored).

## For Codex (your area, not edited by Claude)
1. Autopilot issue-side timing (A2b in the diagnosis): forecasts 1-3 used source candles stored before they closed
   (stored source_price 3633.07 vs final 3632.97 XAUUSD, etc.). `prepare()`/`publish()` accept a bar by clock time;
   please gate on "stored after close" (a successor bar stored, or a completed refresh after `available_ts`), e.g.
   reuse `prediction_integrity.latest_source`. Your settlement fix covers the outcome side only.
2. `promoted_prediction` is now called by `chart_call` with `now=` and no `source_ts`; it must keep returning only
   forecasts with `target_end > now` (it does today). Please keep that contract.
3. For paired challenger-vs-serving comparisons, the serving Chart Model's prospective calls are now in
   `trading.db.predictions` with `timing='prospective'`, `source_ts`, `issued_ms`, `prob_up` (calibrated),
   `prob_raw`, origin `recorder|chart|verify`. Join on (symbol, interval, source_ts). Legacy rows have NULL provenance.
4. Your independent reconstruction (`models/autopilot/operations/independent-oos.json`) matched my 15m/1h/1d
   metrics; note I moved `oos_*.csv.gz` from `docs/diagnosis/` to `models/research/diagnosis/` afterwards.

## Needs the user
- Restart the uvicorn server(s) (ports 8000/8010): the running one started 21:09 IST with the old code. After the
  restart the Chart Model retrains (dataset bump); until then chart calls show WAIT "uncalibrated".
- No broker setting was changed; no order was sent.
