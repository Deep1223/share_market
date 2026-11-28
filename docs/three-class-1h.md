# 1h three-class cost model and point-in-time context (2026-11-28)

## Why
The user asked for 55-60% accuracy on every call with no WAIT. The audit (Kiro session, 2026-11-28) showed that
candle features give about 50-52% direction accuracy out of sample, so that cannot be promised. The agreed plan was:
show a LEAN on every bar (hybrid UI), and allow a TRADE only on a validated edge. This work adds the model and data
pieces of that plan for the 1h horizon. Nothing here promotes a model; promotion still needs the forward gate.

## What changed
- **Joint DOWN / NEUTRAL / UP target** (`app/cost_target.py`): DOWN if the next close moves below `-cost`, UP above
  `+cost`, NEUTRAL otherwise (both boundaries included). Costs are the fixed assumed round trips (XAUUSD 3, EURUSD 2,
  GBPUSD 2.5 bps). One LightGBM multiclass model, calibrated with one temperature on the reserved calibration block,
  so the three probabilities always sum to one. 15m and 1d keep the old two-head cost model.
- **Rolling development screen** (`app/three_class.py`): expanding training window, a trailing calibration block,
  label purge and a 24-hour embargo before every calibration and test block, 8 rolling test blocks over the second
  half of the days. Reports every-bar LEAN accuracy, TRADE coverage and accuracy, after-cost results, three-class
  Brier against each pair's own train-only class mix, and per-pair and per-session results. Its output is marked
  `development_only`, `promotion_evidence: false`.
- **Tick-activity features** (`MICRO` in `app/research_features.py`): tick rate, tick rate vs its 96-bar mean,
  3-bar price speed, range efficiency and tick-weighted body. They use MT5 tick counts of completed bars only, so they
  exist in history. A new 1h family `market_context` competes with the others on the selection period.
- **Live context collected for later** (`app/market_evidence.py`, `app/external_context.py`): every decision record
  now stores sampled bid/ask spread and quote-speed statistics, calendar timing/surprise numbers, and the latest
  locally received FRED values (broad dollar index, 10y real yield, 2y and 10y yields). FRED values are stored as
  immutable vintages at the time this machine received them; they are never joined onto old candles. They become
  model features only after 252 days of real point-in-time history (`ready_for_model`). Switch off with
  `CANDLECAST_EXTERNAL_CONTEXT=0`.
- **Forward gate fixes**: joint forecasts are checked as a valid simplex before anything is stored; joint
  candidates must also beat each pair's class mix on three-class Brier with enough support in every class; days
  without trades count as zero in the daily net interval instead of disappearing; a paired comparison must cover at
  least 90% of the bars both models were running (counted inside the shared window only).
- **UI**: Prediction Lab shows the up/flat/down test for 1h runs; the new feature family has a name.

## Results on real MT5 data
Run `5a320a52d19e42248a6470e907c439ae` (2026-11-28 03:00 IST, 1h, last 1,260 market days, 3.7 min).

| Check | Result |
|---|---|
| Selected feature family | `chart_patterns` (selection Brier 0.250160); `market_context` with tick features 0.250168, not better |
| Binary holdout (189 days, 9,655 bars) | direction 47.74%, Brier 0.25031 vs prior 0.25009: no edge, 0 signals |
| Joint holdout | three-class Brier 0.6295 vs each pair's class mix 0.6493 (skill +3.1%; EURUSD +2.2%, GBPUSD +4.6%, XAUUSD +2.4%); calibration error 2.5-2.8 points per class |
| Rolling screen (8 blocks, 2024-10-03 to 2026-11-27, 33,363 bars) | Brier gain 95% CI +0.0118 to +0.0229: real three-class skill |
| Every-bar LEAN accuracy (rolling) | 50.30% overall; EURUSD 49.57%, GBPUSD 50.53%, XAUUSD 50.80% |
| TRADE calls at >=55% (rolling) | 6 of 33,363 bars (0.02%), 3 right: far too few to mean anything |
| Screen state | `development_edge_not_established` (coverage and daily net edge fail) |

What this means: the joint model knows better than the pair's own history **whether the next hour will move more
than the cost** (the size of the move), which matches the Range Model finding. It does not know the **direction**:
the every-bar lean stays at a coin flip, and a 55% up-or-down probability almost never appears once the model is
calibrated. 55-60% accuracy on every call is still not supported by the data.

A fresh shadow candidate `0a93d41914074084ac45ef60a86b1337` (chart_patterns features + joint head, temperature
0.996) was created from this run. It records forecasts from the next tradable 1h bar (Monday, after the weekend and
rollover window) and can only be promoted by the forward gate: 30+ trading days, 300+ matched outcomes, the
three-class checks above, and a paired win over the reference model.

Not done (left for a later decision): renaming `paper_candidate`, alpha spending across repeated 30-day reviews,
replacing the circular block bootstrap in `research.block_interval`.
