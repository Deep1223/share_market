"""Separate MCX gold model: next 15m / 1h bar direction for GOLD, GOLDM and GOLDPETAL front-month futures.

Inputs are the contract's own candles (from Kotak depth snapshots, mcx_candles), MCX-only information (exchange
volume, open-interest change, order-book imbalance and pressure, spread) and spot context from MT5 XAUUSD (the spot
move over the same bar and the last hour, and the MCX premium over spot relative to its own recent level).

Protocol fixed before any MCX data existed (2026-11-28):
- Stages like the depth test: collecting (< 20 usable trading days), preliminary (20-39), final (40+). A usable day
  has at least 60% of the session's bars.
- Walk-forward by trading day: a ridge logistic model refitted on all earlier days, scored on the next day only,
  from day 16. Trades at p >= 0.55 or <= 0.45; costs = median spread + Zerodha-schedule charges for one lot.
  Bonferroni over 3 contracts x 2 bar sizes. "Edge proven" needs the final stage, 300+ trades, the hit-rate and
  after-cost intervals above 50% / 0, and both halves positive.
- From the preliminary stage on, the model refitted on all usable days records a shadow forecast for every closed
  bar during market hours (files under data/ticks/forecasts); they are scored the next day. Nothing trades.
"""
import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import depth_research as dr, mcx_candles, tick_store
from .days import IST
from .features import FEATURES, build

BASES = ("GOLD", "GOLDM", "GOLDPETAL")
INTERVALS = ("15m", "1h")
SESSION_BARS = {"15m": 58, "1h": 15}  # 09:00-23:30 IST
MIN_DAYS, FULL_DAYS, FIRST_TRAIN_DAYS = 20, 40, 15
TRADE_MARGIN, MIN_TRADES = .05, 300
MCX_FEATURES = ["oi_change", "real_volume_ratio", "imbalance_5", "book_pressure", "spread_bps"]
SPOT_FEATURES = ["spot_ret_bar", "spot_ret_1h", "premium_z"]
COLUMNS = [f for f in FEATURES if f not in ("minute_of_day", "dow")] + MCX_FEATURES + SPOT_FEATURES + \
    ["minute_of_day"]


def folder(name: str) -> Path:
    return tick_store.directory() / name


def _spot_feature(bars: pd.DataFrame, spot: pd.Series) -> pd.DataFrame:
    """Spot close at each bar's end (the last MT5 15m close ending at or before it), never a later one."""
    out = bars.copy()
    if spot.empty:
        out["spot"] = np.nan
        return out
    ends = np.sort(spot.index.to_numpy(np.int64))
    values = spot.sort_index().to_numpy(float)

    def at(times):
        i = np.searchsorted(ends, np.asarray(times, dtype=np.int64), side="right") - 1
        return np.where(i >= 0, values[np.clip(i, 0, None)], np.nan)
    out["spot"] = at(out.end_ts)
    out["spot_prev_bar"] = at(out.ts)
    out["spot_prev_1h"] = at(out.end_ts - 3_600_000)
    return out


def dataset(base: str, interval: str, raw_bars: pd.DataFrame | None = None, spot: pd.Series | None = None) -> pd.DataFrame:
    bars = mcx_candles.bars(base, interval) if raw_bars is None else raw_bars
    if bars.empty:
        return bars
    if spot is None:
        spot = mcx_candles.spot_closes(int(bars.ts.min()) - 86_400_000, int(bars.end_ts.max()))
    step = mcx_candles.MINUTES[interval] * 60_000
    parts = []
    for symbol, part in bars.groupby("symbol", sort=False):  # one contract at a time: no feature crosses a roll
        part = _spot_feature(part.sort_values("ts").reset_index(drop=True), spot)
        df = build(part[["ts", "open", "high", "low", "close", "volume"]], interval)
        for column in ("symbol", "date", "end_ts", "oi", "imbalance_5", "book_pressure", "spread_bps", "spot",
                       "spot_prev_bar", "spot_prev_1h"):
            df[column] = part[column].to_numpy()
        df["oi_change"] = df.oi.pct_change(fill_method=None)
        df["real_volume_ratio"] = df.volume / df.volume.rolling(20, min_periods=5).mean().replace(0, np.nan)
        df["spot_ret_bar"] = np.log(df.spot / df.spot_prev_bar)
        df["spot_ret_1h"] = np.log(df.spot / df.spot_prev_1h)
        premium = np.log(df.close / df.spot)
        df["premium_z"] = (premium - premium.rolling(96, min_periods=20).mean()) / \
            premium.rolling(96, min_periods=20).std().replace(0, np.nan)
        contiguous = (df.ts.shift(-1) - df.ts == step) & (df.date.shift(-1) == df.date)
        df["next_ret"] = (df.close.shift(-1) / df.close - 1).where(contiguous)
        df["label"] = (df.next_ret > 0).astype(float).where(df.next_ret.notna() & (df.next_ret != 0))
        parts.append(df)
    data = pd.concat(parts, ignore_index=True).sort_values("ts").reset_index(drop=True)
    data[COLUMNS] = data[COLUMNS].replace([np.inf, -np.inf], np.nan).astype(float)
    return data


def usable_days(data: pd.DataFrame, interval: str) -> list[str]:
    counts = data.groupby("date").size()
    return sorted(counts[counts >= .6 * SESSION_BARS[interval]].index)


def _design(frame, mean, std):
    return np.column_stack([np.ones(len(frame)), ((frame[COLUMNS] - mean) / std).fillna(0).to_numpy(float)])


def fit(train: pd.DataFrame) -> dict:
    train = train.dropna(subset=["label"])
    mean, std = train[COLUMNS].mean(), train[COLUMNS].std().replace(0, 1).fillna(1)
    beta = dr._fit_logistic(_design(train, mean, std), train.label.to_numpy(float))
    return {"columns": COLUMNS, "mean": mean.fillna(0).tolist(), "std": std.tolist(), "beta": beta.tolist(),
            "rows": int(len(train)), "days": int(train.date.nunique())}


def predict(model: dict, frame: pd.DataFrame) -> np.ndarray:
    mean, std = pd.Series(model["mean"], index=model["columns"]), pd.Series(model["std"], index=model["columns"])
    return 1 / (1 + np.exp(-np.clip(_design(frame, mean, std) @ np.asarray(model["beta"]), -30, 30)))


def walk_forward(data: pd.DataFrame, days: list[str]) -> pd.DataFrame:
    rows = data[data.date.isin(days) & data.label.notna()]
    out = []
    for i, day in enumerate(days):
        if i < FIRST_TRAIN_DAYS:
            continue
        train, test = rows[rows.date < day], rows[rows.date == day]  # labels never cross the overnight close
        if test.empty or train.label.nunique() < 2:
            continue
        p = predict(fit(train), test)
        out.append(test[["date", "ts", "symbol", "next_ret", "spread_bps", "close"]].assign(p_up=p, move=test.next_ret * 1e4))
    return pd.concat(out) if out else pd.DataFrame()


def run(now_ms: int | None = None) -> dict:
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    report = {"at": now_ms, "minimum_days": MIN_DAYS, "final_days": FULL_DAYS, "models": {}, "passed": []}
    tests = len(BASES) * len(INTERVALS)
    stages = []
    for base in BASES:
        for interval in INTERVALS:
            data = dataset(base, interval)
            key = f"{base}_{interval}"
            if data.empty:
                report["models"][key] = {"stage": "collecting", "days": 0}
                stages.append("collecting")
                continue
            days = usable_days(data, interval)
            stage = "collecting" if len(days) < MIN_DAYS else "preliminary" if len(days) < FULL_DAYS else "final"
            stages.append(stage)
            entry = {"stage": stage, "days": len(days)}
            if stage != "collecting":
                predictions = walk_forward(data, days)
                cost = float(data.spread_bps.median()) + dr.fee_bps(base, float(data.close.median()))
                entry["walk_forward"] = dr.evaluate(predictions, cost, .05 / tests) if len(predictions) else {"n": 0}
                if entry["walk_forward"].get("passed") and stage == "final":
                    report["passed"].append(f"{base} {interval}")
                model = fit(data[data.date.isin(days)])
                model.update(base=base, interval=interval, trained_at=now_ms, trained_until=days[-1])
                _write(folder("models") / f"mcx-{base}-{interval}.json", model)
                entry["forward"] = score_forward(base, interval, data)
            report["models"][key] = entry
    report["stage"] = min(stages, key=["collecting", "preliminary", "final"].index) if stages else "collecting"
    report["stage_best"] = max(stages, key=["collecting", "preliminary", "final"].index) if stages else "collecting"
    report["edge_proven"] = bool(report["passed"])
    _write(folder("reports") / "mcx-model.json", report)
    return report


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=1, allow_nan=False, default=dr._json), encoding="utf-8")
    os.replace(temporary, path)


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def forecast_path(interval: str) -> Path:
    return folder("forecasts") / f"mcx-{interval}.jsonl"


def forecasts(interval: str) -> list[dict]:
    path = forecast_path(interval)
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def forecast_closed_bars(now_ms: int | None = None, spot: pd.Series | None = None) -> int:
    """Shadow forecast for the newest CLOSED bar of each trained base/interval, once per bar, issued after it closed."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    today = datetime.fromtimestamp(now_ms / 1000, IST).date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(4)]  # warm-up for the 20-bar features
    written = 0
    for interval in INTERVALS:
        done = {(f["base"], f["bar_ts"]) for f in forecasts(interval)[-200:]}
        for base in BASES:
            model = _read(folder("models") / f"mcx-{base}-{interval}.json")
            if not model:
                continue
            bars = mcx_candles.bars(base, interval, days, now_ms)
            if bars.empty:
                continue
            data = dataset(base, interval, bars, spot)
            last = data.iloc[[-1]]
            bar_ts = int(last.ts.iloc[0])
            if (base, bar_ts) in done or now_ms - int(last.end_ts.iloc[0]) > mcx_candles.MINUTES[interval] * 60_000:
                continue
            p = float(predict(model, last)[0])
            row = {"issued_at": now_ms, "base": base, "symbol": last.symbol.iloc[0], "interval": interval,
                   "bar_ts": bar_ts, "bar_end": int(last.end_ts.iloc[0]), "close": float(last.close.iloc[0]),
                   "p_up": p, "lean": "up" if p >= .5 else "down",
                   "trade": "up" if p >= .5 + TRADE_MARGIN else "down" if p <= .5 - TRADE_MARGIN else None,
                   "model_trained_until": model.get("trained_until"), "status": "shadow"}
            path = forecast_path(interval)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, allow_nan=False) + "\n")
            written += 1
    return written


_last_boundary = {"ms": 0}
FORECAST_DELAY_MS = 90_000  # MT5's 15m spot close for the same bar is normally stored by then


def forecast_if_due(now_ms: int | None = None) -> int:
    """Called from the feed loop every few seconds; works once per 15-minute boundary, 90 s after it."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    boundary = now_ms - now_ms % (15 * 60_000)  # IST is UTC+5:30, so 15-minute boundaries are the same
    if boundary <= _last_boundary["ms"] or now_ms - boundary < FORECAST_DELAY_MS:
        return 0
    _last_boundary["ms"] = boundary
    return forecast_closed_bars(now_ms)


def score_forward(base: str, interval: str, data: pd.DataFrame) -> dict:
    """Shadow forecasts against the bar that followed them (same contract, same day)."""
    rows = [f for f in forecasts(interval) if f["base"] == base]
    if not rows:
        return {"n": 0}
    issued = pd.DataFrame(rows)
    realized = data[["ts", "symbol", "next_ret"]].rename(columns={"ts": "bar_ts"})
    joined = issued.merge(realized, on=["bar_ts", "symbol"], how="inner").dropna(subset=["next_ret"])
    joined = joined[joined.next_ret != 0]
    if joined.empty:
        return {"n": 0, "issued": len(issued)}
    up = joined.next_ret > 0
    lean_right = (joined.lean == "up") == up
    trades = joined[joined.trade.notna()]
    return {"n": int(len(joined)), "issued": int(len(issued)), "lean_accuracy": float(100 * lean_right.mean()),
            "trades": int(len(trades)),
            "trade_hit_rate": float(100 * ((trades.trade == "up") == (trades.next_ret > 0)).mean()) if len(trades) else None}


def maybe_run(now_ms: int | None = None) -> dict | None:
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if not tick_store.symbols("mcx"):
        return None
    previous = _read(folder("reports") / "mcx-model.json")
    today = datetime.fromtimestamp(now_ms / 1000, IST).date()
    if previous and datetime.fromtimestamp(previous["at"] / 1000, IST).date() == today:
        return None
    return run(now_ms)


def view() -> dict:
    report = _read(folder("reports") / "mcx-model.json")
    latest = {}
    for interval in INTERVALS:
        for row in forecasts(interval)[-60:]:
            latest[f"{row['base']}_{interval}"] = row
    return {"report": report, "latest": latest,
            "plan": {"minimum_days": MIN_DAYS, "final_days": FULL_DAYS, "bases": list(BASES), "intervals": list(INTERVALS)}}
