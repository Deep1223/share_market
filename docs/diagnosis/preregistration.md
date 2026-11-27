# Preregistered improvement batch (frozen 2026-11-24 21:35 IST, before any candidate was fitted)

Written before running `tools/research/diagnosis/hypotheses.py`. Nothing below is changed after results are seen;
any deviation is reported as a deviation.

## Why these three
Inspected first: docs/knowledge 18/21/23/26/28 and the Prediction Lab journal. Already tested with no edge:
session clocks, regime measures, round numbers, momentum features, chart patterns, ZigZag, cross-pair cues,
higher-timeframe features (small help, not tradable). Explicitly listed as NOT tested yet: regularised logistic
regression vs LightGBM (28-algorithms), recency/time-decay weighting (23-recency), a model with fewer inputs
(26-feature-selection). Those are H1-H3. No new features are added.

## Data and target (identical for every candidate)
- Rows: the legacy Chart Model training rows with the corrected target (exact next bar; no gap; final target;
  rollover band excluded; flat next close excluded). Horizons 15m, 1h, 1d, all three pairs pooled.
- Chronological split on the decision's IST date: first 60% of days = train, next 15% = calibration, last 25% = test.
  Purge: a train row is dropped if its target is final at/after the first calibration decision; a calibration
  row likewise against the first test decision.
- Preprocessing (logistic only): mean/std from the train block only; standardized values clipped to +-5; missing -> 0.
- Every candidate is Platt-calibrated (app.research.fit_calibrator) on the calibration block only, then scored once
  on the test block.

## Candidates
- B (baseline, the serving recipe): LightGBM, the active model's parameters for that horizon, 300 rounds, 16 features,
  equal weights, all train rows.
- H1: L2 logistic regression, same 16 features, penalty 0.1 x ||w||^2 / 2 on the mean log loss (intercept free).
- H2: B with exponential time-decay sample weights, half-life 365 calendar days, newest train row weight 1.
- H3: B with 10 features: drop minute_of_day, dow, vol_ratio, body, upper_wick, lower_wick.

## Primary outcome and decision rule
- Test-block log loss of the calibrated probability, candidate minus B, per horizon (negative = better).
- 95% moving-block bootstrap interval of the daily mean difference (10-day blocks, 1000 resamples, seed 1729).
- "Improvement demonstrated" for a horizon only if the upper bound is < 0 AND it also holds at the
  Bonferroni level for 9 comparisons (99.44% interval) AND no single pair's 95% interval is entirely > 0.
- Secondary (reported, not decisive): Brier, accuracy, balanced accuracy, ECE, and signals at a margin chosen on the
  calibration block by the WAIT rule (smallest of 0-0.05 with accuracy and net-after-cost lower bounds > 0;
  none = no signals), with gross, net (assumed costs XAUUSD 3, EURUSD 2, GBPUSD 2.5 bps) and 2x-cost results.
  These are bid-only close-to-close moves, not executable fills.

## Known reuse
The test blocks overlap the Prediction Lab holdouts and the walk-forward period inspected for B in
docs/diagnosis/evaluate_*.json. B's performance there has been seen; H1-H3 have not. Results are therefore
historical, partly reused evidence and cannot by themselves justify serving a model. Any winner goes to
forward shadow evaluation against the serving model on matching timestamps.
