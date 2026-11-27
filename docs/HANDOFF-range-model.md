# Handoff: Range Model (Claude), 2026-11-27 00:15 IST

Status: STEP 1 DONE, files released. Full suite: 175 tests OK.
New files (Claude): `app/range_model.py`, `tests/test_range_model.py` (6 tests), trained artifacts in `models/range/{15m,1h}/`
(`range.txt`, `big.txt`, `low.txt`, `high.txt`, `meta.json` with the holdout report). Retrain: `.venv\Scripts\python -m app.range_model`.

Not touched: `server.py`, `chart_model.py`, `research*.py`, `train.py`, `autopilot*`, `paper.py`, web.
Next step (not started, will be claimed separately): serve `range_model.forecast()` from an API and show it next to the
direction call; use the band for paper-trading stop distance.

## What it predicts (bar after the last closed bar, 15m and 1h)
- expected range of the next bar (log-range LightGBM regression),
- `p_big`: chance the next bar is bigger than the median of the last 96 bars,
- 10%-90% band for the next close (two quantile models; ordered so low <= high).
Features: `research_features.prepare` (point-in-time, rollover band removed) + past-only range history; `next_season` is the
mean range of the coming bar's weekly slot in New York time over its last 20 occurrences (never the coming bar itself).
Weekend/after-gap bars have no slot value and are not served. `forecast()` marks `current: false` when the newest usable bar
is old (rollover band).

## Holdout (first 70% of days fit, last 30% scored, purged)
| | test period | big/small right | most confident 30% | 80% band covered | range R2 per pair (naive 24-bar mean) |
|---|---|---|---|---|---|
| 15m | 2025-09-04..2026-11-26 | 73.5% | 90.0% | 80.2% | EUR 0.57 (0.20), GBP 0.58 (0.18), XAU 0.50 (0.27) |
| 1h | 2025-02-17..2026-11-26 | 72.8% | 89.7% | 79.3% | EUR 0.57 (0.26), GBP 0.55 (0.16), XAU 0.41 (0.32) |

## Tested the same day, no edge after costs
- Economic-calendar surprise drift (HF Ehsanrs2/Forex_Factory_Calendar, 2007-2025-04). Its times are unreliable (NFP stored as
  00:00 or 15:30 New York); with the raw times a fake 62.5% appeared at +4 bars. Schedule-aligned events only (15m, 465
  pair-events): reaction inside the release bar agrees with the surprise 67%; after the release bar, +4 bars 53.1% +/-4.5,
  +2.3 bps, net -0.2 bps.
- Kronos (foundation model) zero-shot: not run (needs user permission to execute downloaded code and model weights).
