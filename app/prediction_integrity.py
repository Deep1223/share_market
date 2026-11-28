"""When a Chart Model call may be made, which candle it is about, and what it is allowed to say.

Found by the prediction diagnosis (docs/prediction-diagnosis.md, 2026-11-24): the chart's calls were recorded
for candles that had already closed, made from candles still forming, aimed at a Saturday for the daily bar,
scored against the next available candle across gaps, and shown as raw LightGBM percentages. These rules are
the single place that decides each of those:

- the SOURCE candle is the newest stored candle that is final: closed in time AND stored after it closed
  (a later candle is stored, or a refresh finished after its close). A forming candle is never a source;
- the TARGET is the exact next bar: the next 15m/1h slot, or the day starting on the next weekday;
- TIMING: a call issued within MAX_LAG of the source becoming final is "prospective" and counts in the track
  record; a later one is "late" (shown, never scored); one issued after the target has closed is "expired"
  and is not made at all;
- the rollover band (17:00 New York +- 90 min) is excluded from training, so no call is made there;
- the displayed probability is the calibrated one; with no calibrator, or no validated edge (WAIT_MARGIN),
  the forecast may be shown as a directional lean but it is never trade-eligible.
"""
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .days import FINAL_AT, IST, next_weekday
from .research_features import near_rollover

STEP_MS = {"15m": 15 * 60_000, "1h": 60 * 60_000, "1d": 24 * 60 * 60_000}
# A call issued later than this after its source candle became final is "late": shown, not scored. Intraday it is
# the Research Autopilot's own limit (3 minutes); daily calls are made from 09:45 IST, fixed at 11:00 (days.py).
MAX_LAG_MS = {"15m": 180_000, "1h": 180_000, "1d": 75 * 60_000}
# The smallest distance of the calibrated probability from 50% at which a call (not WAIT) is shown. Chosen on
# validation data and frozen (tools/research/diagnosis/evaluate.py, docs/prediction-diagnosis.md): on 2026-11-24
# no margin passed for any horizon, so every horizon is NO EDGE. Change only after a new validated experiment.
WAIT_MARGIN: dict[str, float | None] = {"15m": None, "1h": None, "1d": None}


def now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def daily_final(ts: int) -> int:
    """A daily candle (dated by its 09:30 IST start) is final at 09:45 IST on the next weekday."""
    day = datetime.fromtimestamp(ts / 1000, IST).date()
    return int(datetime.combine(next_weekday(day), FINAL_AT, IST).timestamp() * 1000)


def final_at(ts: int, interval: str) -> int:
    """When the candle starting at ts is final (its close known)."""
    return daily_final(ts) if interval == "1d" else int(ts) + STEP_MS[interval]


def target_of(source_ts: int, interval: str) -> int:
    """The exact candle a call made on source_ts is about: never the next *available* one."""
    if interval != "1d":
        return int(source_ts) + STEP_MS[interval]
    day = next_weekday(datetime.fromtimestamp(source_ts / 1000, IST).date())
    return int(datetime.combine(day, datetime.min.time(), timezone.utc).timestamp() * 1000) + 4 * 3_600_000


def latest_source(times: list[int], interval: str, now: int, refreshed_at: int | None = None) -> int | None:
    """The newest candle (start times, ascending) that is final at `now` and was stored after it closed.

    MT5 stores the forming candle too; a closed candle is only trusted when a later candle exists (the download
    that stored it ran after this one closed) or the last completed refresh (refreshed_at, epoch ms) ran after
    its close."""
    times = [int(t) for t in times]
    for i in range(len(times) - 1, -1, -1):
        ready = final_at(times[i], interval)
        if ready > now:
            continue  # still forming
        if i + 1 < len(times) or (refreshed_at is not None and refreshed_at >= ready):
            return times[i]
        return None  # closed, but its stored values may be from while it was forming: wait for a refresh
    return None


def timing(source_ts: int, interval: str, issued: int) -> str:
    """forming | prospective | late | expired, for a call on source_ts issued at `issued`."""
    ready = final_at(source_ts, interval)
    end = final_at(target_of(source_ts, interval), interval)
    if issued < ready:
        return "forming"
    if issued >= end:
        return "expired"
    return "late" if issued - ready > MAX_LAG_MS[interval] else "prospective"


def in_rollover(source_ts: int, interval: str) -> bool:
    """The training rows leave out decisions or outcomes within 90 min of 17:00 New York (intraday only)."""
    if interval == "1d":
        return False
    ready = final_at(source_ts, interval)
    end = final_at(target_of(source_ts, interval), interval)
    return bool(near_rollover(pd.Series([ready, end])).any())


def calibrate(raw: float, calibrator: dict | None) -> float | None:
    """Platt scaling fitted on the model's own earlier out-of-sample forecasts (train.walk_forward)."""
    if not calibrator or not calibrator.get("fitted"):
        return None
    p = float(np.clip(raw, 1e-6, 1 - 1e-6))
    score = calibrator["slope"] * np.log(p / (1 - p)) + calibrator["intercept"]
    return float(1 / (1 + np.exp(-np.clip(score, -30, 30))))


def decision(prob_cal: float | None, interval: str, margin: float | None = None) -> tuple[str, str]:
    """Return the trade gate state. `wait` still permits a visible model lean; it forbids a trade call."""
    margin = WAIT_MARGIN.get(interval) if margin is None else margin
    if prob_cal is None:
        return "wait", "Uncalibrated model: its percentage is not a probability yet (retraining adds a calibrator)"
    if margin is None:
        return "wait", "No edge: no confidence level beat a coin flip after costs on validation data"
    if abs(prob_cal - .5) < margin:
        return "wait", f"No edge: calibrated {100 * prob_cal:.1f}% up is within {100 * margin:.0f} points of 50%"
    return "call", "Calibrated probability clears the validated margin"


def target_close(candles: dict[int, float], source_ts: int, interval: str) -> tuple[float, float] | None:
    """(source close, exact target close) or None when either candle is missing: never the next available one."""
    target = target_of(source_ts, interval)
    if source_ts not in candles or target not in candles:
        return None
    return candles[source_ts], candles[target]
