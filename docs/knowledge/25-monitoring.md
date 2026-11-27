# Monitoring and auto-stop
> Why: a model that worked can stop working, and data feeds break silently; monitoring catches both before they cost money.

## Two kinds of failure
1. **The pipeline breaks:** stale prices, a frozen data source, a crashed thread. CandleCast hit this on 2026-11-24:
   the MetaTrader5 package held Python's GIL while waiting on a stuck terminal and froze the whole server; later the
   terminal itself stopped answering for hours while other processes pulled bulk history. Fixes: every MT5 call runs in
   a worker process with time limits (app/mt5_feed.py, app/mt5_worker.py); the Health Monitor reports MetaTrader 5 as a
   problem when prices are off.
2. **The model decays:** its record drifts below what testing promised.

## Detecting model decay
### Sequential tests
CUSUM and Page-Hinkley accumulate deviations of a monitored statistic (for example, each call's Brier score minus its
expected value) and signal when the cumulative sum crosses a threshold; Page-Hinkley's weakness is that its threshold
must be tuned by hand ([scikit-multiflow: PageHinkley](https://scikit-multiflow.readthedocs.io/en/stable/api/generated/skmultiflow.drift_detection.PageHinkley.html);
[arXiv 2412.11308](https://arxiv.org/pdf/2412.11308)).

### Rolling records
A rolling hit rate or Brier score over the last N scored calls, compared with the backtest's level and its uncertainty
([19-statistical-proof.md](19-statistical-proof.md)): with 100 calls the hit rate's standard error is about 5 points, so
a drop from 55% to 50% over 100 calls is not yet proof of decay.

### Input drift
Feature distributions moving away from those in training (for example, volatility far outside the training range)
warn before the record does.

## Acting on it
1. **Stop new trades** when the rolling record crosses a pre-set floor; Paper Trading's kill switch and daily loss limit
   are the manual and hard versions.
2. **Retrain or demote:** the Prediction Lab's autopilot keeps a champion and shadows and demotes a model whose forward
   evidence deteriorates (app/autopilot.py).
3. Write down every stop and restart in the journal ([20-journal.md](20-journal.md)).

**Q:** Why can't a drop from 55% to 50% over 100 calls be called model decay right away?
**A:** Over 100 calls the hit rate's standard error is about 5 percentage points, so such a drop is within ordinary
chance; it needs more calls, or a sequential test with a pre-set threshold.

## Status
Pipeline monitoring in place (Health Monitor, MT5 worker time limits). Model-level auto-stop exists in the Prediction
Lab; the Chart Model scores calls (Scorekeeper) but does not stop itself.
