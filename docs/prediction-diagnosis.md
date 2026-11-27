# Prediction diagnosis: "UP calls followed by DOWN moves"

Date: 2026-11-24 (IST). Author: Claude (diagnosis and fixes). Reader: whoever maintains CandleCast's prediction path
next, including Codex. Everything below can be reproduced with the commands in section 9. No accuracy level is
promised anywhere in this document.

## 0. Answer in brief

- **No reliable predictive improvement was found.** The serving Chart Model's direction calls are right about 51% of
  the time out of sample (15m and 1h; daily is indistinguishable from 50%). That is measurably above 50% at 15m and 1h,
  but below the assumed trading costs at every horizon, and the daily model's probabilities are worse than a constant.
  So roughly every second call going the other way is the expected behaviour of this model, not a malfunction.
- **"The opposite works" is not real.** Inverting the model gives 48.9% (15m), 48.9% (1h), 49.2% (1d) on the same
  rows: worse than the original and worse than a constant 50%.
- **What made it look worse than it is** were verified defects in timing, targets, scoring and display (section 2):
  calls recorded after their candle had closed, calls made on half-built candles, a Saturday target for the daily
  call, scoring against the next available candle, raw overconfident percentages (a shown "61%" was right about 53%
  of the time), and indicator scores shown in the same "UP 72%" button as model calls. All are fixed and tested.
- **Calibration and a frozen WAIT rule now decide what is shown.** On validation data no confidence margin beat a
  coin flip after costs at any horizon, so every horizon is currently **NO EDGE / WAIT**; the calibrated lean is
  shown in small print, the indicator readings are labelled as readings, not probabilities.
- **Three preregistered alternatives (regularised logistic regression, recency weighting, fewer features) did not
  improve on the serving recipe** at any horizon (9 comparisons, none passed; two were significantly worse at 1h).

## 1. What actually produces the displayed prediction

| Display | Producer (code) | Data -> features | Probability | Recorded | Scored |
|---|---|---|---|---|---|
| Chart page button (15m/1h/1d) | `POST /api/predict` -> `server.chart_call` | MT5 bid candles in `trading.db` -> `features.build` (16 features, 300-bar warm-up) | Chart Model LightGBM (`models` row `active=1`), **raw until 2026-11-24**, now Platt-calibrated | `trading.db.predictions` | `/api/history` (chart drawer) |
| ... if an Autopilot model is promoted | `autopilot.promoted_prediction` | `research_features.prepare` | calibrated bundle | `models/autopilot/automation.db.forecasts` | `autopilot.settle` |
| ... if the model does not answer | `web/src/utils/prediction.ts predictNext` | the browser's candles | **none**: a 51-84 scaled indicator score | nothing | nothing |
| Daily calls (Final Prediction page) | `chart_model.publish` (Chart Model 1d), `pair_model` (Pair Moves), `ai_analyst` (pasted AI answers), `final_prediction.combine` | daily 09:30-09:30 IST candles | Chart: raw until now, calibrated now; Pair Moves / AI / Final: uncalibrated | `memory.db.signals` | `scorekeeper.score` -> `memory.db.scores` |

State of the running system on 2026-11-24 ~21:00 IST (read-only inspection):

- Research Autopilot is installed and running, but **no candidate is `active`** (3 shadow, 3 quarantined). So it serves
  nothing; every chart call came from the legacy Chart Model. Autopilot had 6 forecasts (3 scored, 3 pending).
- Serving Chart Models: `lgbm_forex_15m_20261124_083608`, `..._1h_..._084000`, `..._1d_..._082750` (ids 31/32/30),
  replaced during this session by ids 33-35 (`..._211645`, `..._211957`, `..._212113`) when a server started at 21:09.
  Their walk-forward accuracy as stored: 51.04% / 51.28% / 50.47% (1d below its 51.14% majority baseline);
  Brier 0.2499 / 0.2502 / 0.2529 (a constant 50% scores 0.25).
- `memory.db.scores` is empty; there are 3 Chart Model daily signals (as_of 2026-11-20) and nothing from Pair Moves,
  AI Analyst or Final Prediction yet. **Those three cannot be evaluated: no scored record exists.**
- A running uvicorn keeps old code until restarted: the fixes below take effect only after a server restart.

## 2. Audit: direction, timing and target correctness

Status legend: CONFIRMED = concrete failing example found and fixed; OK = verified correct; OPEN = not resolved.

| # | Check | Status | Concrete evidence (ids are rows in `docs/diagnosis/forecast_reconciliation.csv`) | Fix | Test (`tests/test_prediction_integrity.py`) |
|---|---|---|---|---|---|
| A1 | label=1 means UP; P(up) vs P(selected side) | OK | `features.build`: 1 = next close above; server shows `max(p,1-p)` with the side. Inverted confusion matrices mirror exactly. | - | - |
| A2 | Features use only information at issue time | CONFIRMED | predictions 1-9 (2026-11-23 08:28:46, all pairs and horizons in one second, right after models 1-3 were trained): made on the **still-forming** 08:15 15m, 08:00 1h and Monday daily candle. Source: `app/verify_models.py --record` (run by `update_and_train.bat`) passed the newest stored candle, which MT5 stores while forming; the browser does the same whenever its "market open" guess and the DB disagree. | The server picks the newest candle that is final AND was stored after it closed (`prediction_integrity.latest_source`); the browser's list is ignored. | `test_a_forming_candle_is_never_the_source`, `test_a_closed_candle_stored_while_forming_waits_for_a_refresh` |
| A3 | Training excludes unfinished targets (incl. intraday) | CONFIRMED | `train.load_dataset` filtered forming candles for 1d only. Intraday, one row per pair was labelled by the forming candle (3 rows each for 15m and 1h in the diagnosis snapshot; in a model retrained mid-candle this is part of the move it then calls). | Intraday candles with `ts + bar > now` are dropped before labelling. | `test_no_label_comes_from_a_candle_still_forming` |
| A4 | Train/serve feature consistency and warm-up | OK | Same `features.build`; 300 rows warm-up at serving: EMA-26/RSI-14 residual weight < 1e-9. | - | - |
| A5 | Scored candle is the exact intended target | CONFIRMED | Daily: target = last candle + 1440 min, so Friday's call targeted **Saturday 2026-11-21** (predictions 124, 136), and `/api/history`'s "first candle with ts >= target" scored it on Monday. Intraday history used the same next-available lookup across gaps. `scorekeeper` used "first final day after as_of" (a later day when the next weekday is missing). | `prediction_integrity.target_of` (exact next bar; next weekday's 09:30 IST day) everywhere: serving, history, scorekeeper. Missing exact candle = not scored. | `test_the_daily_call_on_friday_is_for_monday_not_saturday`, `test_a_missing_target_is_not_scored_against_the_next_available_candle`, `test_a_call_is_never_scored_on_a_later_day_when_its_day_is_missing` |
| A6 | Labels never span gaps; daily/IST boundaries agree | CONFIRMED | Legacy labels across a gap: 48 (15m), 35 (1h), 31 (1d). Intraday labels were cut at the IST calendar date (18:30 UTC), which serving and scoring do not use. | Training labels only when the next stored row is the exact next bar (`train.exact_labels`), the rule the Lab and Autopilot already use. `DATASET` bumped to `mt5-exact-target` so the Chart Model retrains. | `test_no_label_spans_a_gap` |
| A7 | Rollover exclusion agrees across train/serve/score | CONFIRMED | Training drops decisions/outcomes within 90 min of 17:00 New York; serving did not: predictions 115, 117, 120 (20:15-20:30 UTC targets). | No call in that band (state WAIT, reason shown). | `test_no_call_in_the_rollover_band_the_model_never_trained_on` |
| A8 | Flat outcomes have one meaning | OK, documented | Legacy (chart, history, scorekeeper): flat = no direction, excluded (1.05% of 15m rows, 0.49% 1h, 0.11% 1d). Research/Autopilot: flat counts as "not up" (label 0). The two are different targets; the diagnosis uses the legacy meaning and never pools the two. | - | - |
| A9 | Recorded before the outcome; reconstructed calls are not forward evidence | CONFIRMED | Of 61 scored legacy calls, 14 were issued **after their target candle had closed** (e.g. prediction 41: EURUSD 16:45 target issued 17:07:38; prediction 125: 1h target 2026-11-20 05:00 issued 2026-11-24) and 21 were issued 5-60 min into the target. The history panel kept the **newest** model's re-call per target (`ORDER BY ts DESC, id DESC`), i.e. preferentially the late ones. | Calls are classified at issue (`prospective` within 3 min intraday / 75 min daily, else `late`; after the target closes: not made). Only `prospective` calls are scored; the first recorded call per target is kept; old rows without issue data show as `unverified`, never scored. `predictions` rows are immutable (trigger). | `test_a_call_whose_target_already_closed_is_not_made`, `test_only_on_time_calls_are_scored_and_the_first_call_per_candle_is_kept`, `test_recorded_calls_cannot_be_rewritten` |
| A10 | Raw vs calibrated probability at serving | CONFIRMED | Legacy served raw LightGBM output. Walk-forward Platt slopes (latest block): 0.10 (15m), 0.15 (1h), 0.10 (1d): raw log-odds are 7-10x too large. Raw 0.60+ band observed up-rate: 53.1% (15m, n=113), 59.6% (1h, n=830), 53.0% (1d, n=434); raw 0.55-0.60: 54.3% / 53.6% / 52.1%. Predictions 12 and 73 were shown as "UP 61%". | Each trained model now carries a Platt calibrator fitted on its walk-forward out-of-sample forecasts (`train.calibrator_metrics`), applied at serving and in the daily signal; without one the state is WAIT. | `test_raw_output_is_calibrated_and_without_an_edge_the_state_is_wait`, `test_walk_forward_carries_a_calibrator_fitted_out_of_sample`, `test_an_uncalibrated_model_never_claims_a_direction` |
| A11 | Frontend fallback cannot look like model confidence | CONFIRMED | `predictNext` turns indicator weights into 51-84 and the main button showed it as "UP 72%" with the same styling, and alerts fired on it, whenever `/api/predict` failed and for the seconds between a candle close and the model's reply. | Indicator result is state `none`: the button shows NO CALL, no levels are drawn, alerts never fire; the drawer says "readings only, not a probability". | TypeScript (`tsc --noEmit`), see 7 |
| A12 | Refreshes never mix symbols/horizons/stale calls | CONFIRMED | The model answer was keyed by candle time only; all pairs share candle times, so switching pair showed the previous pair's call until the new reply arrived (alerts could fire on it). | Answer kept with its pair and bar size, cleared on change, dropped after its target is final. | TypeScript |
| A2b | Same, in the Research Autopilot path (not Claude's files) | CONFIRMED, handed to Codex | Autopilot forecasts 1-3 (15m, source 03:00 UTC, issued 03:15:12) stored source prices 1.09096 / 1.30375 / 3633.07 against final closes 1.09099 / 1.30376 / 3632.97, i.e. made from candles stored before they closed; their stored outcomes were settled on partial target closes too: XAUUSD stored -0.83 bps (scored right for a DOWN call) vs final +3.52 bps (wrong). `prepare()` accepts a bar once its close time passes, not once it was stored after closing. | Codex reports a settlement fix (close observed after finalization, snapshotted); the issue-side check (`latest_source` rule) is still to do in `autopilot.publish`. | Codex: tests/test_operations.py |
| A13 | Serving model has a complete forward record | CONFIRMED gap | Chart calls were recorded only while someone had the chart open, so no challenger could be compared with it on matching timestamps. | `chart_model.record` thread records every pair/horizon's call within ~20-60 s of each close (origin `recorder`). | `test_the_recorder_records_the_serving_chart_model_even_when_an_autopilot_model_serves` |

## 3. Reconciliation of the real recorded forecasts

Exported table: `docs/diagnosis/forecast_reconciliation.csv` (75 rows: 66 legacy chart predictions, 6 Autopilot
forecasts, 3 daily Chart Model signals), with source/model version and file hash, source/issue/target/target-end
times (UTC), reference price, raw and calibrated probability, displayed side and %, exact target close, outcome,
whether the price went against the call inside the target candle, what the old history panel used, and status.
**Missing provenance:** none of the 66 legacy rows stored issue lag, source candle or calibration; issue time comes
from `created_at`, the source is inferred as target minus one bar (which is how the server computed it).

| Source | Horizon | Prospective (counts) | Late, target partly elapsed | Issued after target closed | Made on a forming candle | No exact target / pending |
|---|---|---|---|---|---|---|
| Chart Model (legacy) | 15m | 16 | 19 | 11 | 3 | 0 |
| Chart Model (legacy) | 1h | 4 | 2 | 3 | 3 | 0 |
| Chart Model (legacy) | 1d | 0 | 0 | 2 (Saturday target) | 3 (pending) | 2 / 3 |
| Chart Model daily signal | 1d | 0 | 3 (issued 8.8 h after the 09:45 IST final) | 0 | 0 | 0 |
| Research Autopilot (shadow) | 15m | 6 (3 scored, 3 pending) | 0 | 0 | 0 | 3 pending |

Outcomes on rows that count as forward evidence (prospective, exact target, outside rollover, not flat):

| Source / horizon | n | Right | Exact binomial 95% CI | Distinct decision times |
|---|---|---|---|---|
| Chart Model 15m | 16 | 6 (37.5%) | 15%-65% | 12 |
| Chart Model 1h | 4 | 0 | 0%-60% | 2 |
| Autopilot 15m (shadow) | 3 | 1 | 1%-91% | 1 |

These samples are far too small, and too dependent (EURUSD and GBPUSD move together; several rows share one
timestamp), to tell 37.5% from 51%. All scored legacy rows shown in the old history panel: 54, right 24 (44%), of which
only 19 were prospective. **Temporary vs final:** in 28 of the 30 calls that ended right, the target candle first
traded against the call (low below the reference for UP, high above for DOWN); so watching the live candle almost
always shows the price moving "against" a call, right or wrong. Of all 67 scored rows, 37 ended with the target
close against the call. Wrong target used by the old history panel: 2 rows (the Saturday daily targets); plus 14 rows scored although
issued after the outcome.

Reproducible sample (from the CSV):

| Record | Pair, horizon | Source candle (UTC) | Issued | Shown | Target close vs reference | Status |
|---|---|---|---|---|---|---|
| predictions:111 | XAUUSD 15m | 19:30 | 19:45:16 | UP 58.8% | +6.45 bps, right | prospective |
| predictions:84 | XAUUSD 15m | 18:45 | 19:00:15 | UP 53.7% | +15.70 bps, right | prospective |
| predictions:76 | GBPUSD 15m | 18:00 | 18:15:57 | DOWN 51.6% | -1.46 bps, right | prospective |
| predictions:12 | GBPUSD 15m | 12:45 | 13:01:15 | UP 61.4% | -8.87 bps, wrong | prospective |
| predictions:103 | XAUUSD 15m | 19:15 | 19:30:57 | UP 53.3% | -28.62 bps, wrong | prospective |
| predictions:14 | EURUSD 1h | 12:00 | 13:01:15 | UP 54.8% | -12.06 bps, wrong | prospective |
| predictions:40 | XAUUSD 15m | 16:30 | 17:07:32 | UP 52.7% | +27.28 bps, "right" | issued 7 min after the target closed |
| predictions:136 | XAUUSD 1d | Fri 2026-11-20 | Tue 03:05 | UP 59.7% | target Saturday; history used Monday | wrong target |
| predictions:2 | EURUSD 15m | 08:15 (forming) | 08:28:46 | UP 54.9% | +4.28 bps | made on a forming candle |

## 4. Does "the opposite works"? (reconstructed walk-forward, identical rows)

Method (`tools/research/diagnosis/evaluate.py`): the serving recipe (16 features, the active model's LightGBM
settings, 300 rounds) refitted per calendar quarter on all rows whose outcome was final before the quarter's first
decision, then predicting that quarter. Rows: legacy-trainable, exact next bar, final, rollover excluded, flat
excluded. Baselines from the same training rows only. Intervals: moving-block bootstrap over days (10-day blocks,
1000 resamples) of daily means, which keeps same-day cross-pair and serial dependence. **This is historical
reconstruction, not forward evidence.**

| | 15m (2024-07 to 2026-11) | 1h (2020-01 to 2026-11) | 1d (2016-01 to 2026-11) |
|---|---|---|---|
| Rows / days / quarterly blocks | 149,350 / 752 / 10 | 104,844 / 1,792 / 28 | 8,480 / 2,831 / 44 |
| Up-rate | 50.32% | 50.05% | 51.11% |
| Model raw: accuracy / balanced | 51.09% / 51.03% | 51.06% / 51.06% | 50.76% / 50.68% |
| 95% CI of accuracy - 50% | +0.60 to +1.82 pp | +0.78 to +1.47 pp | -0.30 to +1.83 pp |
| Precision UP / DOWN | 51.18% / 50.96% | 51.15% / 50.97% | 51.75% / 49.62% |
| **Inverted (1-p): accuracy** | **48.91%** | **48.94%** | **49.25%** |
| Brier: raw / inverted / 0.5 / pair base rate / sign-conditional rate | .249994 / .251260 / .25 / .249990 / **.249921** | .250156 / .252465 / .25 / **.249993** / .250003 | .252493 / .254756 / .25 / **.249859** / .250160 |
| Log loss: raw / inverted / base rate | .693137 / .695677 / .693127 | .693466 / .698119 / .693134 | .698287 / .702867 / .692866 |
| 95% CI Brier gain of raw vs base rate | -0.00032 to +0.00043 | -0.00037 to +0.00013 | **-0.0039 to -0.0013 (worse)** |
| ECE raw | 0.84 pp | 1.79 pp | 3.99 pp |
| Momentum sign(ret_1) accuracy | 49.13% | 49.17% | 50.11% |
| Mean reversion -sign(ret_1) accuracy | 50.87% | 50.84% | 49.89% |

Confusion matrices (raw model, called side vs actual), 15m: up/up 45,739, up/down 43,625, down/up 29,418,
down/down 30,568; 1h: 25,801 / 24,639 / 26,673 / 27,731; 1d: 2,338 / 2,180 / 1,996 / 1,966. Per pair and per year
tables are in `docs/diagnosis/evaluate_<interval>.json` (`per_pair`, `per_year`); e.g. 1h accuracy fell from 52.1%
(2020) to 50.2% (2024), and its probabilities lost to the base rate in 2024-2025 (CI entirely below zero).

Conclusions: inversion loses everywhere (it cannot win unless accuracy is below 50%, which it is not). At 15m and
1h the model has a small but statistically clear directional skill of about +1 point, of the same size as a plain
one-bar mean-reversion rule, and its probabilities are no better than the pair's base rate. The daily model's
probabilities are significantly worse than a constant. Nothing here would be deployed: inversion is not even
better on the inspected sample.

## 5. Calibration, NO EDGE / WAIT and coverage

Calibration fitted only on earlier blocks' out-of-sample forecasts (rolling), applied to the next block:

| | 15m | 1h | 1d |
|---|---|---|---|
| Rows with an earlier-fitted calibrator | 133,595 | 101,188 | 6,344 |
| Brier raw -> calibrated (base rate) | .249942 -> .249975 (.249995) | .250190 -> **.249827** (.249993) | .252070 -> .249933 (.249789) |
| ECE raw -> calibrated | 0.78 -> 0.43 pp | 1.81 -> 0.40 pp | 3.84 -> 0.43 pp |
| 95% CI calibrated Brier gain vs base rate | -0.00001 to +0.00010 | **+0.00011 to +0.00024** | -0.00038 to +0.00012 |
| Calibrated range | almost all 50-52% | about 45-56% | almost all 50-52% |

Calibration fixed the overconfidence everywhere but did **not** create discrimination; only at 1h is the calibrated
probability measurably (and very slightly) better than the base rate. Making probabilities closer to 50% is not
evidence of better direction calls.

WAIT rule: choose, on the first half of the calibrated blocks (validation), the smallest margin m in
{0, .01, ..., .05} at which signals `|p_cal - 0.5| >= m` have a positive lower 95% bound for both accuracy-minus-50% and
net mean after assumed costs (XAUUSD 3, EURUSD 2, GBPUSD 2.5 bps round trip), with at least 100 signals. Then freeze.

| Horizon | Validation | Best validation row | Frozen margin | Test coverage |
|---|---|---|---|---|
| 15m | 2024-10 to 2025-09 | m=.01: 20.6% coverage, 50.7% right (CI 52.2-57.4% on daily means), net -2.54 bps (CI -2.58 to -1.61) | **none -> WAIT** | 0% |
| 1h | 2020-04 to 2023-06 | m=.03: 2.2% coverage, 58.7% right (CI 59.6-65.7%), net -1.24 bps (CI -1.83 to +1.14) | **none -> WAIT** | 0% |
| 1d | 2018-10 to 2022-09 | m=0: 49.9% right, net -4.17 bps | **none -> WAIT** | 0% |

For reference only (not chosen, already-inspected test half): the old raw "55%" rule had 4.8% coverage, 54.2% right
and **-2.16 bps net** at 15m (CI -2.57 to -1.04), and 11.9% coverage, 52.7% right, **-2.10 bps net** at 1h. A
validation-selected margin also fails out of sample: in the hypothesis split (section 6) the 1h margin chosen on
calibration data (0.03: 68.2% right, +4.24 bps on 107 signals) gave 56.5% right (CI 48.8-64.5%) and -2.07 bps
(CI -4.97 to +4.85) on 214 test signals. All money figures are bid-only close-to-close moves minus assumed costs,
not executable fills.

Implemented: `prediction_integrity.WAIT_MARGIN = {"15m": None, "1h": None, "1d": None}` (frozen), so the chart shows
WAIT with the calibrated lean (e.g. "WAIT 52.6% up") and the reason; coverage is therefore 0% by design until new
evidence passes this rule. Indicator readings stay in their own drawer, marked as readings.

## 6. Controlled improvement batch (preregistered, at most three hypotheses)

Preregistration: `docs/diagnosis/preregistration.md`, written at 21:35 IST before any candidate was fitted. Only
change made after results: its header time was corrected from an estimate ("~22:00") to the file's actual 21:35.
Chosen because docs/knowledge lists them as not yet tested (23-recency, 26-feature-selection, 28-algorithms); no
new features. Split 60% train / 15% calibration / 25% test of days, purged; all candidates Platt-calibrated on the
calibration block and scored once on the test block. Corrected target (exact next bar). Every attempt (12 configs,
none failed) is in `docs/diagnosis/experiments.jsonl`.

Test-block calibrated log loss (lower is better) and the difference from the serving recipe B with its 95% interval:

| Horizon (test period, rows) | B: LightGBM serving recipe | H1: L2 logistic | H2: recency, half-life 365 d | H3: 10 features |
|---|---|---|---|---|
| 15m (2025-11-05..2026-11-24, 66,345) | 0.69311 (acc 50.0%) | +0.000047 [-0.000161, +0.000101] | +0.000003 [-0.000040, +0.000047] | +0.000049 [-0.000164, +0.000080] |
| 1h (2022-09-02..2026-11-24, 65,287) | 0.69292 (acc 50.9%) | **+0.000126 [+0.000020, +0.000277] worse** | +0.000087 [-0.000014, +0.000216] | **+0.000109 [+0.000020, +0.000248] worse** |
| 1d (2022-09-09..2026-11-20, 3,283) | 0.69252 (acc 51.8% = always UP) | +0.000012 [-0.000030, +0.000059] | -0.000021 [-0.000121, +0.000067] | -0.000004 [-0.000020, +0.000011] |

Decision rule (upper 95% and 99.44% bounds below zero, no pair significantly worse): **0 of 9 passed.** At 1d every
calibrated candidate collapsed to a near-constant (51.3% for every row): there is no daily signal to calibrate.
Reuse: the test blocks overlap the Prediction Lab holdouts and the walk-forward period of section 4, where B had
been inspected; H1-H3 had not. No candidate is promoted or put into shadow, since none beat the serving recipe even
historically.

## 7. Changes implemented vs gains demonstrated

Implemented (correctness, honesty, evidence infrastructure; none is a claimed accuracy gain):

- `app/prediction_integrity.py` (new): final-source rule, exact target, timing classes, rollover check, calibration,
  frozen WAIT rule.
- `app/server.py`: `chart_call` (server-chosen source, exact target, no expired calls, rollover WAIT, calibrated
  probability and state, provenance recorded); `/api/history` (exact target, first call per candle, only on-time
  calls scored, `status` per row); a rate-limited refresh for waiting calls.
- `app/db.py`: provenance columns on `predictions` (added in place, existing rows untouched) and an immutability
  trigger.
- `app/train.py`: no labels from forming candles, labels only for the exact next bar, purged walk-forward folds,
  a Platt calibrator + an honest calibration check in every model's metrics, `DATASET = "mt5-exact-target"`.
- `app/chart_model.py`: calibrated daily signal (raw kept in `detail`), the forward recorder thread, idempotent start.
- `app/scorekeeper.py`: exact next weekday only. `app/verify_models.py`: uses `chart_call`, origin `verify`.
- Web: call states `call | wait | none`; WAIT / NO CALL button; no levels or alerts without a call; answer keyed by
  pair and bar size; history rows labelled scored / late / unverified; market-closed notice corrected.
- Tests: 16 new regression tests; full suite 137 passed (`python -m unittest discover -s tests`), `tsc --noEmit` clean,
  `npm run build` done (web/dist rebuilt).

Gains demonstrated: **none in predictive accuracy.** What changed measurably is calibration of what is shown
(ECE 0.8-4.0 pp -> about 0.4 pp out of sample) and the removal of non-forecasts from the scored record. The chart will
now say WAIT on every horizon, because that is what the evidence supports.

Behaviour changes to expect: the Chart Model retrains at its next cycle (dataset bump); until then the served models
have no calibrator and every chart call is WAIT ("uncalibrated"). The daily Chart Model signal becomes ~51%, so the
Final Prediction average moves towards 50% and Paper Trading's auto mode (58%/42%) will trade less. No broker setting
was changed and no order was sent.

## 8. Limitations and the next highest-value experiment

- Forward evidence is almost nil (20 prospective legacy calls, 3 Autopilot). Everything statistical above is
  historical reconstruction on bid-only MT5 demo data; the 15m history is only ~4 years.
- Pair Moves, AI Analyst and Final Prediction are uncalibrated and have no scored record; Pair Moves still pairs
  consecutive *available* days (`pair_model.dataset`), i.e. labels across gaps. Not changed here.
- The Chart Model still mutates its hyper-parameters hourly and keeps the higher walk-forward accuracy of two trials;
  that selection is mildly optimistic and not addressed.
- The "price went against the call" flag uses the target candle's high/low against the reference close; with bar
  data the intrabar order is unknown.
- The `late`/`prospective` cut-offs (3 min intraday, 75 min daily) are conventions matched to the Autopilot, not
  derived from data.
- The calibration check in each model's metrics fits on the earlier 60% of one walk-forward and scores the later 40%;
  the calibrator actually served is fitted on all walk-forward folds.

Next experiment (highest value): **a preregistered prospective paired test at 1h**, the only horizon where calibrated
probabilities beat the base rate historically. From the restart onward the recorder logs the serving model's call on
every closed 1h bar; Autopilot shadows log theirs on the same `source_ts`. After at least 30 trading days (about 1,500
pair-hours), compare log loss of serving-calibrated vs Autopilot shadow vs pair base rate on matching timestamps with
the same daily block bootstrap, and separately check whether margin 0.02 signals clear costs and 2x costs. Without a
positive lower bound after costs, the model stays at WAIT. Improving direction further with more features is not
recommended by this evidence; a cost-aware target (predicting whether the next move exceeds the round-trip cost) is
the next modelling question, once forward scoring exists to judge it.

## 9. Reproduce

```powershell
# read-only on the live databases; writes only docs/diagnosis/ and models/research/diagnosis/
.venv\Scripts\python tools/research/diagnosis/reconcile.py
cd tools/research/diagnosis
..\..\..\.venv\Scripts\python -W ignore evaluate.py 1d 1h 15m      # ~6 min (1d), ~9 min (1h), ~6 min (15m)
..\..\..\.venv\Scripts\python -W ignore hypotheses.py 1d 1h 15m    # ~3 min
cd ..\..\..
.venv\Scripts\python -m unittest discover -s tests                 # 137 tests
cd web; node node_modules/typescript/bin/tsc --noEmit; npm run build
```

Environment: Python 3.12.3, LightGBM 4.7.0, pandas 3.1.0, numpy 2.5.4; seeds 1729, deterministic LightGBM, 6 threads.
Candle snapshot at the time of the runs: 15m/1h up to 2026-11-24 15:30 UTC, 1d up to the 2026-11-24 day (final days
only). Result fingerprints (sha256 of rows, first 16 hex):

| Artifact | Fingerprint |
|---|---|
| evaluate 15m / 1h / 1d eligible rows | 065b6c1442af4516 / 1c2679c09378fe41 / e7dd38259e74824d |
| hypotheses 15m / 1h / 1d rows | ec620817e7160439 / 54e37f87a0aa4fe8 / af822faa940e7036 |
| serving model files ids 31/32/30 (sha256) | 6527d29f1284e2ad / c51dcdc396fb2edd / 5b4d946b286f661e |
| serving model files ids 33/34/35 (sha256) | 8dd5b9b43686e974 / fd384f126f35edd0 / 12e5d28d8239e7ee |
| scripts common / evaluate / hypotheses / reconcile | 81b31e911329721b / c65b561f05eb1a58 / cdeadc5e83d59c4e / 28324629422fcca2 |

The models are refitted from the live database, so later runs see more candles and will differ slightly; the
out-of-sample forecasts of these runs are kept in `models/research/diagnosis/oos_<interval>.csv.gz` (git-ignored).
