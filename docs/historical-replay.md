# Historical replay before waiting for new live outcomes

This runner fits a fresh model using only history available before a specified date, freezes its artifacts,
then evaluates later stored candles. It accelerates model research while prospective collection continues.
It does not add reconstructed predictions to the live ledger or bypass the promotion gate.

```powershell
.\.venv\Scripts\python.exe -m app.historical_replay --interval 1h --train-before 2025-01-01
```

The boundary is 00:00 IST. By default, the test ends at the current time and includes only completed outcomes.
`--test-through 2026-11-25` selects an inclusive end date, capped at the actual current time.
`--max-days 1260` is the default pre-cutoff history window; values from 250 to 5000 are supported.
The same command supports `15m` and `1d`, subject to sufficient stored history.

## Protocol

1. Open the market database read-only and hold a consistent snapshot. Query only pre-cutoff candles initially.
2. Exclude forming candles and all labels whose outcomes reach or cross the training boundary.
3. On the pre-cutoff history only, compare the existing candle, pair-context, chart-pattern and higher-timeframe
   recipes using the existing purged chronological fit/selection blocks. The daily horizon has no higher-timeframe recipe.
4. Refit the selected recipe on the first 85% of pre-cutoff days. Reserve the final 15% for direction and cost-head
   calibration, purging training labels that overlap calibration. Freeze checksummed model files and the manifest.
5. Only then query the later candles. Compute causal features and apply the frozen artifacts, with no fitting,
   threshold changes or recalibration on the replay period. Predictions are vectorized for speed; every row's
   features still use only observations available at its simulated decision time.
6. Report all-hours, 20:00-23:00 IST and 20:00-24:00 IST results, plus pair/month breakdowns. Session views require
   the target to finish with a 90-second observation buffer before shutdown. These are historical eligibility
   filters; this runner does not change the live scheduler.

Reports, `predictions.csv.gz`, model files and `summary.md` are saved under `models/research/replays/<run-id>`.
The output includes training/test data fingerprints, code and artifact hashes, selection/calibration boundaries,
versions, probability scores, pair-prior baselines, assumed-cost signals and uncertainty intervals.
Failed runs retain an explicit failure report. The existing model-artifact backup includes this directory.

## Interpretation

The project has already used 2025-2026 observations in training, selection, calibration and diagnostic tests.
Retraining a fresh model exclusively on older data prevents direct fitting on the replay period, but cannot
erase prior research exposure. Consequently every replay declares `untouched_holdout=false`,
`promotion_evidence=false` and `live_qualified=false`.

The replay uses the stored historical candle snapshot and candle-close execution proxies with fixed assumed
costs. Original historical bid/ask, latency, fills, missed live observations and economic-event vintages are not
reconstructed. Promising results can justify another controlled experiment; they cannot certify live profitability.
Trying more recipes after viewing the same replay is development on that period, not fresh independent evidence.
Live testing continues to evaluate the deployed pipeline, data availability and realized quote-based estimates.

## First measured run, 2026-11-25

The 1h run `9218cf3b588b4a41b9e1362b5d7effb1` completed in 88.0 seconds. Training used 1,071 days
from September 2020 through May 2024; the following 189 pre-cutoff days were reserved for calibration.
The selected recipe was `higher_timeframe`. Every fitting/calibration outcome preceded 2025-01-01 00:00 IST.
The underlying research `date` grouping is UTC, so the first replay date can be 2024-12-31 UTC while its
decision is already 2025-01-01 IST. Timestamp-level cutoff assertions passed.

| View | Outcomes | Direction accuracy | Pair-prior baseline accuracy | Cost-rule signals |
|---|---:|---:|---:|---:|
| All hours | 29,452 | 49.96% | 50.01% | 0 |
| 20:00-23:00 IST | 2,948 | 48.30% | 51.66% | 0 |
| 20:00-24:00 IST | 4,421 | 47.86% | 52.11% | 0 |

These results do not establish an improved model. No candidate was promoted. Accuracy, Brier scores, sample counts,
baseline accuracy, cost-signal counts, cutoff constraints and file checksums were independently recomputed from
the saved CSV and artifacts; the check passed. See `summary.md`, `report.json`, `predictions.csv.gz` and
`independent-check.json` in that run directory. The fast replay is useful for rejecting a weak recipe before
spending weeks collecting additional evidence for it; future live evidence remains a separate requirement.

## Three-horizon baseline, 2026-11-25

After the first 1h result, the model/training code had not changed: its saved code fingerprint matched current
sources. The 15m and 1d replays were then completed with the same pre-2025 protocol, and the existing verified
1h result was retained. This is baseline coverage across horizons, not a before/after improvement claim.
Each run includes completed outcomes available at its own execution-time cutoff on 2026-11-25.

| Horizon | Outcomes | Model accuracy | Pair-prior baseline accuracy | Cost-rule signals | Runtime |
|---|---:|---:|---:|---:|---:|
| 15m | 120,679 | 50.17% | 50.71% | 0 | 69.2 sec |
| 1h | 29,452 | 49.96% | 50.01% | 0 | 88.0 sec |
| 1d | 1,485 | 51.58% | 52.19% | 0 | 16.3 sec |

The daily horizon cannot issue and complete a next-day target within a single evening session; its evening
views therefore contain no eligible rows, not zero-percent accuracy. On 15m, evening direction accuracy was
50.61% (20:00-23:00 IST; 16,216 outcomes) and 50.51% (20:00-24:00 IST; 22,088 outcomes), with zero cost-rule signals.

All three runs' code fingerprints match. Saved prediction arithmetic, artifact hashes and cutoff constraints
have been independently verified. New run IDs: `ce71d8f20e0649b0839f8f667c1fc6b1` (15m) and
`5346c2117bc54646bfd79f540fe173bd` (1d). The consolidated report is
`models/research/replays/baseline-20261125.json`. No model was promoted or live trading setting changed.

A subsequent improvement experiment should declare one recipe change, select/tune it using pre-2025 data,
and compare on identical historical observations and assumptions. Reusing 2025-2026 remains a development
comparison; it does not turn this already-examined period into independent future evidence.
