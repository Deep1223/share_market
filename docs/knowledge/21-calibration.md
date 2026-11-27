# Probability calibration
> Why: every rule of the form "trade when the model is above 58%" assumes that 58% means 58%; if the model is overconfident, the threshold selects noise.

## What calibration means
A forecaster is calibrated when, among all the times it says *p*, the event happens a fraction *p* of the time. A
**reliability table** groups forecasts into bands and compares the average forecast with the observed frequency; the
**expected calibration error (ECE)** is the count-weighted average gap. The **Brier score** (mean squared error of the
probability) rewards calibration and sharpness together; a constant 50% forecast scores 0.25 on a balanced up/down
label, so a useful model must score below 0.25.

### Why trees are often miscalibrated
Boosted trees optimise a loss on the training data; with weak signal they fit noise, and their most extreme forecasts
are the ones most often fitted to chance, so they tend to be overconfident exactly where thresholds look.

### Fixing it
Fit a mapping from raw forecast to observed frequency **on earlier, held-out forecasts**, then apply it to later ones:
histogram binning (the observed rate per forecast bin), Platt scaling (a logistic curve) or isotonic regression (a
monotone step function). Calibrating on the same data the model is scored on is look-ahead.

**Q:** What is a calibrated probability?
**A:** One whose stated chance matches reality: of all the times it says 60%, the event happens about 60% of the time.

## Calibration and selective trading
Chow's reject rule and its successors assume accurate probabilities ([18-selectivity.md](18-selectivity.md)); with
miscalibrated ones the threshold picks the wrong calls. Meyer, Barziy and Joubert (2023) treat calibration as a step
before position sizing in meta-labeling ([01-target.md](01-target.md)).

## CandleCast experiment (2026-11-24)
Code: tools/research/calibration.py. 15-minute walk-forward forecasts (16 + higher-timeframe features, rollover window
left out). Calibration: histogram binning (20 quantile bins) fitted on all earlier walk-forward forecasts, applied to
each later fifth.

### Next-candle model: raw reliability
| Forecast band | Bars | Average forecast | Observed up-rate |
|---|---|---|---|
| below 0.42 | 131 | 0.410 | **0.527** |
| 0.42–0.45 | 1,942 | 0.441 | 0.484 |
| 0.45–0.48 | 15,339 | 0.469 | 0.485 |
| 0.48–0.50 | 34,841 | 0.491 | 0.492 |
| 0.50–0.52 | 48,851 | 0.510 | 0.501 |
| 0.52–0.55 | 27,688 | 0.530 | 0.523 |
| 0.55–0.58 | 3,024 | 0.560 | 0.551 |
| above 0.58 | 567 | 0.595 | 0.577 |

ECE 0.76 percentage points; Brier 0.2499 (a constant 50% scores 0.25). The extremes are overconfident; its rare strong
"down" calls were followed by a rise more often than not.

### Barrier model: raw reliability (bars where a barrier was hit)
| Forecast band | Bars | Average forecast | Observed up-first rate |
|---|---|---|---|
| below 0.42 | 2,804 | 0.390 | 0.473 |
| 0.42–0.45 | 4,008 | 0.437 | 0.490 |
| 0.55–0.58 | 4,788 | 0.562 | 0.498 |
| above 0.58 | 2,370 | 0.607 | 0.520 |

ECE 2.54 points; Brier 0.2511, **worse than a constant 50%**. A forecast of 61% was right 52% of the time.

### After calibration on earlier data
| | ECE raw → calibrated | Brier raw → calibrated | Share of forecasts at ≥ 58% or ≤ 42% |
|---|---|---|---|
| Next-candle | 0.79 → 0.58 pp | 0.2498 → 0.2499 | 0.53% → **0%** |
| Barrier | 2.78 → 1.59 pp | 0.2511 → 0.2502 | 7.50% → **0%** |

Calibration removes most of the error, and with it every strong forecast: honestly calibrated, the 15-minute models
never say more than about 55%.

### What it means
1. The models' confident calls are mostly overconfidence, not information; the small real edge is in the 52–55% range.
2. Paper Trading's automatic threshold (58% / 42%) applied to calibrated probabilities would never trade the 15-minute
   models. Applied to raw ones, it trades their overconfident tail.
3. Every model whose probability drives a decision (the Final Prediction, auto trading, alerts) should publish
   calibrated probabilities, fitted on its own past walk-forward forecasts.

**Q:** CandleCast's barrier model said 61% on its most confident calls. How often was it right?
**A:** About 52% of the time; after calibration on earlier data none of its forecasts reached 58%, so its confidence was
mostly overfitting.

## Status
Researched and measured. Recommended change: calibrate published probabilities (the Prediction Lab and the Chart
Model) before thresholds are applied.
