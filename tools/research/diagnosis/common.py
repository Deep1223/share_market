"""Shared, read-only helpers for the prediction diagnosis (docs/prediction-diagnosis.md).

Everything here reads the live candle database with SQLite mode=ro and never writes to it.
"""
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from app.config import DB_PATH, TICKERS  # noqa: E402
from app.days import FINAL_AT, IST, next_weekday  # noqa: E402
from app.features import FEATURES, build  # noqa: E402
from app.research_features import near_rollover  # noqa: E402

STEP = {"15m": 15 * 60_000, "1h": 60 * 60_000, "1d": 1440 * 60_000}
OUT = ROOT / "docs" / "diagnosis"
COSTS_BPS = {"XAUUSD": 3.0, "EURUSD": 2.0, "GBPUSD": 2.5}  # the Prediction Lab's assumed round trips


def ro() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)


def active_params(interval: str) -> tuple[dict, str]:
    """The LightGBM settings of the model the app serves now for this interval, and its name."""
    with ro() as conn:
        name, metrics = conn.execute("SELECT name, metrics FROM models WHERE interval=? AND market='forex' "
                                     "ORDER BY active DESC, id DESC LIMIT 1", (interval,)).fetchone()
    return json.loads(metrics)["params"], name


def available_at(ts: pd.Series, interval: str) -> pd.Series:
    if interval != "1d":
        return ts.astype("int64") + STEP[interval]
    days = pd.to_datetime(ts, unit="ms", utc=True).dt.tz_convert(IST).dt.date
    return days.map(lambda d: int(datetime.combine(next_weekday(d), FINAL_AT, IST).timestamp() * 1000)).astype("int64")


def load(interval: str, now_ms: int | None = None) -> tuple[pd.DataFrame, dict]:
    """The legacy Chart Model's training rows (app.train.load_dataset semantics) plus audit columns.

    Columns added: available_ts (when the source candle is final), target_ts/target_avail (the next stored row),
    exact (the next row is the next bar in time: next 15m/1h slot, or the next weekday for 1d),
    target_final (the next row was final at now_ms), legacy (the row the legacy loader keeps), eligible (legacy AND
    exact AND target_final: the rows on which every comparison is made).
    """
    now_ms = now_ms or int(datetime.now(timezone.utc).timestamp() * 1000)
    with ro() as conn:
        raw = pd.read_sql("SELECT symbol, ts, open, high, low, close, volume FROM candles WHERE interval=? "
                          "AND symbol IN (?,?,?) ORDER BY symbol, ts", conn, params=(interval, *TICKERS))
    raw["available_ts"] = available_at(raw.ts, interval)
    audit = {"interval": interval, "raw_rows": len(raw), "now_utc": datetime.fromtimestamp(now_ms / 1000, timezone.utc)
             .isoformat(timespec="seconds")}
    if interval == "1d":
        # app.train.load_dataset drops daily candles that are not final yet.
        raw = raw[raw.available_ts <= now_ms]
    parts = []
    for symbol, g in raw.groupby("symbol"):
        df = build(g.drop(columns="available_ts").reset_index(drop=True), interval).assign(symbol=symbol)
        df["available_ts"] = g.available_ts.to_numpy()
        df["target_ts"] = df.ts.shift(-1)
        df["target_avail"] = df.available_ts.shift(-1)
        if interval == "1d":
            d = pd.to_datetime(df.ts, unit="ms", utc=True).dt.tz_convert(IST).dt.date
            df["exact"] = d.shift(-1) == d.map(next_weekday)
        else:
            df["exact"] = (df.target_ts - df.ts) == STEP[interval]
        parts.append(df)
    df = pd.concat(parts, ignore_index=True)
    df["target_final"] = df.target_avail <= now_ms
    keep = pd.Series(True, index=df.index)
    if interval != "1d":
        bar = STEP[interval]
        keep &= ~(near_rollover(df.ts + bar) | near_rollover(df.ts + 2 * bar))
    df["legacy"] = keep & df.label.notna() & df[["rsi_14", "volatility_12", "ret_12"]].notna().all(axis=1)
    df["eligible"] = df.legacy & df.exact & df.target_final
    labelled = df.label.notna()
    audit.update({
        "legacy_rows": int(df.legacy.sum()),
        "legacy_labels_across_gap": int((df.legacy & ~df.exact).sum()),
        "legacy_labels_from_unfinished_candle": int((df.legacy & ~df.target_final).sum()),
        "flat_next_close_rows": int((df.next_ret == 0).sum()),
        "flat_share_pct": round(100 * float((df.next_ret == 0).sum()) / max(1, int((labelled | (df.next_ret == 0)).sum())), 3),
        "eligible_rows": int(df.eligible.sum()),
    })
    return df, audit


def fingerprint(df: pd.DataFrame, cols: list[str]) -> str:
    return hashlib.sha256(pd.util.hash_pandas_object(df[cols], index=False).values.tobytes()).hexdigest()[:16]


def log_loss(y, p) -> float:
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def reliability(y, p, edges=(0, .4, .45, .48, .5, .52, .55, .6, 1.0001)) -> tuple[list[dict], float]:
    y, p = np.asarray(y, dtype=float), np.asarray(p, dtype=float)
    band = np.digitize(p, edges[1:-1])
    rows, gap = [], 0.0
    for b in range(len(edges) - 1):
        m = band == b
        if m.any():
            rows.append({"band": f"{edges[b]:.2f}-{min(edges[b + 1], 1):.2f}", "n": int(m.sum()),
                         "mean_forecast": round(float(p[m].mean()), 4), "observed_up": round(float(y[m].mean()), 4)})
            gap += m.sum() * abs(p[m].mean() - y[m].mean())
    return rows, float(gap / max(1, len(y)))


def classification(y, direction) -> dict:
    """direction: +1 call up, -1 call down, 0 no call. y: 1 up, 0 down."""
    y, d = np.asarray(y), np.asarray(direction)
    call = d != 0
    tp = int(((d == 1) & (y == 1)).sum())
    fp = int(((d == 1) & (y == 0)).sum())
    fn = int(((d == -1) & (y == 1)).sum())
    tn = int(((d == -1) & (y == 0)).sum())
    rec_up = tp / (tp + fn) if tp + fn else np.nan
    rec_down = tn / (tn + fp) if tn + fp else np.nan
    return {
        "calls": int(call.sum()), "coverage_pct": round(100 * float(call.mean()), 2),
        "confusion": {"called_up_went_up": tp, "called_up_went_down": fp,
                      "called_down_went_up": fn, "called_down_went_down": tn},
        "accuracy_pct": round(100 * (tp + tn) / max(1, tp + fp + fn + tn), 3),
        "precision_up_pct": round(100 * tp / (tp + fp), 3) if tp + fp else None,
        "precision_down_pct": round(100 * tn / (tn + fn), 3) if tn + fn else None,
        "balanced_accuracy_pct": round(100 * float(np.nanmean([rec_up, rec_down])), 3),
    }


def block_ci(daily: pd.Series, block: int = 10, samples: int = 1000, seed: int = 1729) -> list[float] | None:
    """Moving-block bootstrap 95% interval of the mean of a daily series (keeps serial and same-day dependence)."""
    v = daily.dropna().to_numpy(dtype=float)
    if len(v) < 20:
        return None
    rng = np.random.default_rng(seed)
    width = min(block, len(v))
    starts = rng.integers(0, len(v) - width + 1, size=(samples, int(np.ceil(len(v) / width))))
    idx = (starts[:, :, None] + np.arange(width)).reshape(samples, -1)[:, :len(v)]
    means = v[idx].mean(axis=1)
    return [round(float(x), 6) for x in np.quantile(means, [.025, .975])]


def platt_fit(y, p) -> dict:
    """Same regularized monotone Platt scaling the Prediction Lab uses (app.research.fit_calibrator)."""
    from app.research import fit_calibrator
    return fit_calibrator(y, p)


def platt_apply(p, params) -> np.ndarray:
    from app.research import calibrated
    return calibrated(p, params)
