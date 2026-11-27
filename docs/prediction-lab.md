# Prediction Lab

Implemented 2026-11-24. Open **Prediction Lab** in the workspace sidebar (`/research`).
This release adds a complete research workflow beside the existing Chart Model and Final Prediction.
The research output is experimental; it does not replace production model records or send broker orders.

## Run it

The workspace owner chooses 15m, 1h or daily, maximum history in market days, and assumed round-trip
costs for each pair, then presses **Run comparison**. Any signed-in workspace member can read and download
reports. Jobs run in a background thread. Leaving the page does not discard the run. Only one job runs at
a time, including across server and CLI processes. A failed run preserves previous completed results.

The CLI uses the same engine and journal:

```powershell
.venv\Scripts\python -m app.research --interval 1h
.venv\Scripts\python -m app.research --interval 15m
.venv\Scripts\python -m app.research --interval 1d
```

Stored candles are read with SQLite `mode=ro`. Outputs are under `models/research/<run-id>/` (or
`CANDLECAST_MODELS_DIR/research`), excluded from Git:

- `report.json`: progress/failure or the complete reproducible result.
- `direction.txt`: exact binary LightGBM model evaluated on the holdout.
- `q10.txt`, `q50.txt`, `q90.txt`: exact return-quantile models evaluated on the holdout.

No external service, new dependency, paid subscription or model API key is required. Existing MT5 candle
history for all three pairs is required. The database may use WAL; the runtime needs access to its shared
memory files even though the connection queries are read-only.

## What gets compared

Two fixed candidates use the same rows and outcome:

1. The existing 16 candle features.
2. Those features plus explicit pair identity, London/New York session flags using local DST rules,
   cyclical time, 24/96-bar returns, longer volatility, volatility ratio, ATR fraction and scaled trend.

The outcome is next-close return. Probability means **up versus not-up**, including flat closes; it is not
the probability of hitting a take-profit before a stop. No-trade screening uses a predeclared 55%/45%
threshold. This threshold is not optimized using the holdout. Forecast quality and trade economics are
reported separately; calibrated near-50% probabilities may generate few or no qualifying signals.

## Time integrity

- OHLC must be finite, positive and internally consistent. Duplicate timestamps and invalid prices fail the run.
- Intraday candles become available at their close. Daily candles follow the app's next-weekday 09:45 IST
  finalization, including Friday-to-Monday handling.
- Forming candles are excluded. No interpolation or forward-filling is performed.
- A missing next interval is not silently interpreted as a one-bar return. Daily gaps use the existing
  weekday calendar; exchange-specific holidays are not modeled and may be excluded conservatively.
- Trailing features never use centered windows, backward-filled values or future prices.
- All pairs share chronological boundaries. Every earlier block drops labels whose outcome would only
  become available at or after the following block's first decision.

Usable days are divided into **55% fitting / 15% selection / 15% calibration / 15% holdout**. At least
200 usable days and all three pairs in every block are required. Selection uses Brier loss. The chosen
direction model is refitted on fitting + selection rows; monotone regularized Platt calibration uses its
own later block. Only then is the final holdout evaluated. Quantile models also fit before calibration
and holdout. No tuning uses holdout results.

This is one purged chronological experiment, not nested walk-forward cross-validation or proof of
stationarity. Broader rolling evaluation and forward monitoring remain roadmap work.

## What the report means

- **Brier skill:** reduction in squared probability error compared with the fixed training up-rate.
  Positive is better; zero means no improvement over this baseline.
- **Net mean bps:** average signed next-close move on qualifying signals minus the configured round-trip
  cost. Defaults are assumptions: Gold 3, EURUSD 2, GBPUSD 2.5 bps. They are not observed broker quotes.
- **Cost stress:** the same signals evaluated at twice those assumed costs.
- **Simulated return/drawdown:** unleveraged, equally weighted available pairs at each timestamp;
  unselected signals hold cash. These are hypothetical close-to-close fills, not a broker ledger.
- **Confidence intervals:** deterministic moving-block bootstrap with five-day blocks, grouping pairs
  within each day. Net intervals summarize daily mean signal returns, so they need not be centered on
  the trade-weighted net mean. They remain approximate under serial dependence and changing regimes.
- **Quantiles:** estimated 10th, 50th and 90th percentiles of next-close return, sorted to prevent crossed
  bounds. An 80% nominal range is not a guarantee; measured holdout coverage is shown prominently.
- **Screening:** predeclared historical heuristics cover probability improvement, net-cost uncertainty,
  sample size, calibration, per-pair results and stress costs. Passing labels a model a *paper candidate*;
  it does not approve live trading. The criteria are not a formal multiple-testing correction.

Saved forecast snapshots use the exact tested model. The training end and each snapshot's as-of time
are shown; they are not continually refreshed live predictions. A research improvement may still fail
the final test, and a failed gate remains visible.

## Reproducibility and repeated testing

The registry records configuration, feature version, code hash, library versions, seed, model parameters,
split dates, purge counts and a fingerprint of inputs/features/targets. A completed run with the same
fingerprint is reused. Every failed or reused attempt remains in the journal.

An overlapping holdout from another completed experiment at the same horizon is marked as reused
evidence and fails the fresh-holdout criterion. This is deliberately conservative: changing settings and
rerunning the same history cannot be presented as an independent confirmation. Cross-horizon research
can still be correlated; the journal is not a substitute for untouched future data.

## Continuous forward evaluation

[Research Autopilot](autopilot.md) now schedules comparisons, refits candidates, records prospective forecasts,
scores outcomes and applies forward promotion/rollback gates. The Lab's historical reports remain historical
evidence; they cannot be relabeled as forward results. No positive trading edge is implied by enabling automation.

`GET /api/autopilot` returns status and evidence; owner-only `POST /api/autopilot` with `{"enabled": false}`
pauses automation persistently (`true` resumes). Sign-in is required for both.

## API

- `GET /api/research?interval=1h`: latest report for the horizon, worker status and recent journal.
- `POST /api/research`: owner-only start; JSON fields `interval`, `max_days`, `costs_bps`.
- `GET /api/research/<run-id>`: downloadable JSON report; IDs are matched through the registry.

The existing sign-in middleware protects all three routes. Invalid configuration fails before training.

## Verification

Initial stored-history experiments on 2026-11-24 each held out 189 days. Under the default assumed costs:

| Horizon | Held-out outcomes | Selected candidate | Qualifying signals | Mean net bps/signal | Measured 80% range coverage | Screening |
| --- | ---: | --- | ---: | ---: | ---: | --- |
| 15m | 43,657 | Pair context | 216 | -1.78 | 80.46% | Edge not established |
| 1h | 10,753 | Pair context | 22 | +0.72 | 80.31% | Edge not established |
| 1d | 567 | Original features | 39 | -15.59 | 73.90% | Edge not established |

The hourly mean came from only 22 qualifying signals, its uncertainty interval included zero, and it was
negative at double costs. These results do not support production promotion. Future runs may differ;
the journal is the source for exact split dates, configuration and reproducibility metadata.

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

Research tests cover future-feature invariance, forming bars, gaps, daily boundaries, pair identity,
sessions, invalid data, purging, holdout independence from selection/calibration, calibration behavior,
cost accounting, abstention, artifact round trips, deduplication, worker locking and API access controls.
From `web/`, run `node node_modules/typescript/bin/tsc --noEmit` and `npm run build` for the dashboard.

Research references: [LightGBM objectives](https://github.com/lightgbm-org/LightGBM/blob/main/docs/Parameters.rst),
[selection bias and backtest overfitting](https://davidhbailey.com/dhbpapers/deflated-sharpe.pdf),
[historical data vintages](https://alfred.stlouisfed.org/).
