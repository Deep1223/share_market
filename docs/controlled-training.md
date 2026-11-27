# Controlled training change: recency weighting

Implemented 2026-11-26. This experiment tests one hypothesis: giving more weight to newer training observations
may improve the existing model's future probabilities. It is a hypothesis to measure, not a claim of improvement.

## What changes

The challenger applies exponentially decaying weights to the existing direction model and the two cost-target
models. The half-life is selected from **126, 252 or 504 observed training dates**, using only the pre-2025 selection
block. All rows on a date have the same weight. Mean weight is normalized to one so total training weight is
preserved. The selected weights apply during fitting only; the calibration block retains its original weights.

The baseline feature family, LightGBM parameters, training/calibration boundaries, targets, probability baselines,
cost assumptions and 55% signal thresholds stay fixed. The baseline model files are copied unchanged. No
parameters or thresholds are selected using 2025-2026 outcomes.

LightGBM accepts non-negative instance weights through its
[Dataset interface](https://lightgbm.readthedocs.io/en/stable/pythonapi/lightgbm.Dataset.html).
That capability alone does not establish whether recency weighting helps this dataset.

## Reproducible comparison

For the existing 1h baseline:

```powershell
.\.venv\Scripts\python.exe -m app.recency_experiment --baseline-run 9218cf3b588b4a41b9e1362b5d7effb1
```

Use `ce71d8f20e0649b0839f8f667c1fc6b1` for the 15m baseline or
`5346c2117bc54646bfd79f540fe173bd` for the daily baseline. Runs share the research process lock and should run
sequentially. Output lives under `models/research/comparisons/<run-id>`:

- `plan.json`: declared change, fixed choices, primary/secondary comparisons and acceptance rules, saved before fitting.
- `baseline/` and `challenger/`: frozen model files, manifests and complete prediction exports.
- `market-snapshot.csv.gz`: the consistent market snapshot supplied to both variants.
- `report.json` and `summary.md`: paired metrics, uncertainty intervals, cost signals and the resulting decision.

The runner checks the pre-cutoff data fingerprint against the baseline, rejects changed training boundaries and
parameters, and freezes the challenger before querying later prices. It reproduces the baseline's original
predictions on its original end timestamp. Changed prices/probabilities, missing or duplicate observations, mismatched
targets, invalid probabilities and corrupt artifacts fail the comparison instead of silently shrinking the sample.
Completed and failed runs retain reports; no existing artifacts or live forecasts are overwritten.

## Acceptance

The primary view is all eligible hours; the evening windows are predeclared secondary results. The primary measure
is improvement in paired Brier loss, with daily-block uncertainty intervals. Accuracy changes are reported in
percentage points. Costs use the same existing candle-close proxies and fixed assumptions in both models.

A research candidate must improve pre-cutoff selection and pass all screening criteria: sufficient matched days
and observations, positive probability evidence against the old model and both simple baselines, at least 100
cost-qualified signals, positive cost/stress results, and per-pair support. With zero signals, the result cannot
establish positive tradable performance. A positive accuracy change alone does not satisfy these criteria.

These intervals are per comparison; they do not give a family-wise guarantee over multiple horizons and repeated
experiments. The project already examined 2025-2026, so these are development comparisons, not untouched holdouts.
Even a passed historical screen needs a separate prospective experiment before live promotion. This runner never
changes the serving pointer, the live promotion gate or broker settings.

## Tests

Protocol tests cover weighting and invalid inputs, future-data invariance of selected weights/calibration/artifacts,
unchanged baseline settings, exact observation matching, probability/cost gates, artifact corruption, read-only
market access and freezing the challenger before the later-price query. The full release check also exercises
existing unweighted research, recovery and frontend behavior.

## Measured results, 2026-11-26

Each challenger was fitted and calibrated exclusively before 2025, then compared with the saved baseline on
exactly its original 2025-2026 observations (ending on 2026-11-25). The baseline predictions were reproduced
before each comparison; no observation was silently dropped or substituted.

| Horizon | Matched outcomes | Selected half-life | Old accuracy | New accuracy | Old/new cost signals |
|---|---:|---:|---:|---:|---:|
| 15m | 120,679 | 504 observed days | 50.17% | 50.16% | 0 / 0 |
| 1h | 29,452 | 252 observed days | 49.96% | 50.11% | 0 / 0 |
| 1d | 1,485 | 504 observed days | 51.58% | 51.58% | 0 / 0 |

None of the selected weighted variants improved the original pre-cutoff selection Brier score. They were still
evaluated as the predeclared diagnostic challengers, not selected over the baseline because of later results.
The 1h accuracy change was +0.146 percentage points; its daily-block interval was approximately -0.583 to +0.736
points and its overall Brier loss worsened. The tiny Brier changes at other horizons do not establish an executable
edge. All three failed the declared acceptance rules and produced zero cost-qualified signals. No serving model
was replaced. This experiment rejects automatic adoption of this recency recipe; it does not prove that every
possible recency method must fail.

The evening-window results are also in each report. For 1h, accuracy was 48.30% to 48.58% at 20:00-23:00 IST and
47.86% to 48.29% at 20:00-24:00 IST; both produced zero qualifying signals. Daily targets do not fit within a
single evening, so the daily evening views correctly have no eligible observations.

Run IDs:

- 15m: `0b8fee34adc1458cb531aa6d703e2aee` (130.8 seconds).
- 1h: `a93c6ae087954c85ba661733cb00f226` (95.5 seconds).
- 1d: `cf22c0e1d66e4dd2809c04a0a0b0e267` (16.7 seconds).

`models/research/comparisons/recency-20261126.json` combines the results. Each run also has `independent-check.json`:
accuracy, Brier, signal counts and daily-block intervals were recomputed directly from saved CSVs using separate
arithmetic; matching keys/outcomes, cutoff constraints and snapshot/artifact hashes were verified. All checks passed.
Release validation passed with 159 backend tests, TypeScript and the production build; the source fingerprint
remained unchanged during checks. The weighted fitting capability is available explicitly; existing default
unweighted training and the live promotion gate retain their behavior.
