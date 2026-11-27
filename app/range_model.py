"""Range Model: how big the next bar will be, and an 80% band for its close.

Direction stays near a coin flip (docs/prediction-diagnosis.md), but the size of the next move is predictable.
This model answers three questions for the bar after the last closed one:
  - expected range (high - low) of the next bar,
  - the chance that it is bigger than the median of the last 96 bars ("big move"),
  - a 10%-90% band for the next close (quantile regression), so about 8 in 10 closes land inside it.
Features come from research_features.prepare (point-in-time, rollover band removed) plus past-only range history.
"""
import json
import sys
from datetime import datetime, timezone

import lightgbm as lgb
import numpy as np
import pandas as pd

from .config import MODELS_DIR, TICKERS
from .features import FEATURES
from .research_features import CONTEXT, MINUTES, prepare

VERSION = "range-v2-ny-slots"
DIRECTORY = MODELS_DIR / "range"
INTERVALS = ("15m", "1h")
HISTORY_DAYS = {"15m": 1500, "1h": 2200}  # about 4 and 6 years of bars
RANGE = ["rng", "absr", "rng_m4", "rng_m24", "rng_m96", "rng_med96", "next_season"]
COLUMNS = [*FEATURES, *CONTEXT, *RANGE]
PARAMS = dict(learning_rate=.03, num_leaves=31, min_data_in_leaf=200, feature_fraction=.8, bagging_fraction=.8,
              bagging_freq=1, seed=7, deterministic=True, verbose=-1)
ROUNDS = 400
BAND = (.10, .90)
HOLDOUT = .30
SERVE_DAYS = 200


def add_range_features(rows: pd.DataFrame, interval: str) -> pd.DataFrame:
    """Past-only range history per pair. `next_season` is the mean range of the coming bar's weekly time slot over its
    last 20 occurrences, all at least a week old, so the coming bar itself never feeds it."""
    step = MINUTES[interval] * 60_000
    out = []
    for _, df in rows.sort_values(["symbol", "ts"]).groupby("symbol", sort=True):
        df = df.copy()
        df["rng"] = np.log((df.high - df.low) / df.close + 1e-6)
        df["absr"] = np.log(df.ret_1.abs() + 1e-6)
        for w in (4, 24, 96):
            df[f"rng_m{w}"] = df.rng.rolling(w).mean()
        df["rng_med96"] = df.rng.rolling(96).median()
        # Weekly slots in New York time: sessions and the 17:00 rollover band stay on the same slots across DST.
        when = pd.to_datetime(df.ts, unit="ms", utc=True).dt.tz_convert("America/New_York")
        df["slot"] = when.dt.dayofweek * 1440 + when.dt.hour * 60 + when.dt.minute
        df["season_incl"] = df.groupby("slot").rng.transform(lambda s: s.rolling(20, min_periods=5).mean())
        coming = pd.to_datetime(df.ts + step, unit="ms", utc=True).dt.tz_convert("America/New_York")
        df["next_slot"] = coming.dt.dayofweek * 1440 + coming.dt.hour * 60 + coming.dt.minute
        left = df[["ts", "next_slot"]].reset_index().sort_values("ts")
        right = df[["ts", "slot", "season_incl"]].rename(columns={"slot": "next_slot"}).sort_values("ts")
        # Latest same-slot value at or before the decision bar: last week's slot or older, never the coming bar.
        merged = pd.merge_asof(left, right, on="ts", by="next_slot", direction="backward").set_index("index")
        df["next_season"] = merged.season_incl.reindex(df.index)
        df["next_rng"] = np.log((df.high.shift(-1) - df.low.shift(-1)) / df.close + 1e-6)
        df.loc[df.next_ret.isna(), "next_rng"] = np.nan  # same contiguity rule as the direction label
        out.append(df.drop(columns=["season_incl", "slot", "next_slot"]))
    result = pd.concat(out).sort_values(["available_ts", "symbol"])
    result["big"] = (result.next_rng > result.rng_med96).astype(float).where(result.next_rng.notna() & result.rng_med96.notna())
    return result


def load_rows(interval: str, raw: pd.DataFrame | None = None, now_ms: int | None = None, days: int | None = None) -> pd.DataFrame:
    if interval not in INTERVALS:
        raise ValueError("Range Model supports 15m and 1h")
    if raw is None:
        from .research import read_candles
        raw = read_candles(interval)
        since = (now_ms or int(datetime.now(timezone.utc).timestamp() * 1000)) - (days or HISTORY_DAYS[interval]) * 86_400_000
        raw = raw[raw.ts >= since]
    rows, _ = prepare(raw, interval, now_ms)
    return add_range_features(rows, interval)


def _train(rows: pd.DataFrame, rounds: int = ROUNDS) -> dict[str, lgb.Booster]:
    rows = rows[rows.next_rng.notna() & rows.big.notna()]
    data = rows[COLUMNS]

    def booster(target, objective, **extra):
        return lgb.train(dict(PARAMS, objective=objective, **extra), lgb.Dataset(data, rows[target]), rounds)

    return {"range": booster("next_rng", "regression"), "big": booster("big", "binary"),
            "low": booster("next_ret", "quantile", alpha=BAND[0]), "high": booster("next_ret", "quantile", alpha=BAND[1])}


def _predict(models: dict, rows: pd.DataFrame) -> pd.DataFrame:
    x = rows[COLUMNS]
    low, high = models["low"].predict(x), models["high"].predict(x)
    return pd.DataFrame({"range": models["range"].predict(x), "p_big": models["big"].predict(x),
                         "low": np.minimum(low, high), "high": np.maximum(low, high)}, index=rows.index)


def _r2(y, p):
    y, p = np.asarray(y), np.asarray(p)
    return float(1 - np.sum((y - p) ** 2) / np.sum((y - y.mean()) ** 2))


def evaluate(rows: pd.DataFrame, rounds: int = ROUNDS) -> dict:
    """Fit on the first 70% of days, score the last 30%. Training rows whose outcome reaches the test period go."""
    labeled = rows[rows.next_rng.notna() & rows.big.notna()]
    days = np.array(sorted(labeled.date.unique()))
    if len(days) < 50:
        raise ValueError(f"Need at least 50 market days; found {len(days)}")
    cut = days[int(len(days) * (1 - HOLDOUT))]
    test = labeled[labeled.date >= cut]
    train = labeled[(labeled.date < cut) & (labeled.label_end_ts < test.available_ts.min())]
    p = _predict(_train(train, rounds), test)
    inside = (test.next_ret >= p["low"]) & (test.next_ret <= p["high"])
    right = (p.p_big > .5) == (test.big == 1)
    sure = (p.p_big - .5).abs() >= (p.p_big - .5).abs().quantile(.7)
    report = {"train": {"from": str(train.date.min()), "until": str(train.date.max()), "rows": len(train)},
              "test": {"from": str(test.date.min()), "until": str(test.date.max()), "rows": len(test)},
              "big_accuracy": float(right.mean()), "big_base_rate": float(test.big.mean()),
              "big_accuracy_top30": float(right[sure].mean()), "band_coverage": float(inside.mean()),
              "band_target": BAND[1] - BAND[0], "band_median_bps": float(((p.high - p.low) * 1e4).median()), "pairs": {}}
    for symbol in sorted(test.symbol.unique()):
        k = (test.symbol == symbol).values
        report["pairs"][symbol] = {"range_r2": _r2(test.next_rng.values[k], p.range.values[k]),
                                   "naive_r2": _r2(test.next_rng.values[k], test.rng_m24.values[k]),
                                   "big_accuracy": float(right[k].mean()), "band_coverage": float(inside[k].mean()),
                                   "rows": int(k.sum())}
    return report


def _paths(interval: str):
    folder = DIRECTORY / interval
    return folder, {name: folder / f"{name}.txt" for name in ("range", "big", "low", "high")}, folder / "meta.json"


def train(interval: str, raw: pd.DataFrame | None = None, now_ms: int | None = None, rounds: int = ROUNDS) -> dict:
    rows = load_rows(interval, raw, now_ms)
    report = evaluate(rows, rounds)
    models = _train(rows, rounds)  # serve with every labeled bar, after the honest holdout score above
    folder, files, meta = _paths(interval)
    folder.mkdir(parents=True, exist_ok=True)
    for name, path in files.items():
        models[name].save_model(str(path))
    info = {"version": VERSION, "interval": interval, "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rows": int(rows.next_rng.notna().sum()), "columns": COLUMNS, "band": list(BAND), "holdout": report}
    meta.write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def load(interval: str) -> tuple[dict, dict] | None:
    folder, files, meta = _paths(interval)
    if not meta.is_file() or not all(p.is_file() for p in files.values()):
        return None
    info = json.loads(meta.read_text(encoding="utf-8"))
    if info.get("version") != VERSION or info.get("columns") != COLUMNS:
        return None  # stale schema: retrain instead of serving wrong columns
    return {name: lgb.Booster(model_file=str(path)) for name, path in files.items()}, info


def forecast(interval: str, raw: pd.DataFrame | None = None, now_ms: int | None = None) -> dict:
    """Forecast for the bar after each pair's last closed bar."""
    loaded = load(interval)
    if loaded is None:
        return {"state": "untrained", "interval": interval, "pairs": {}}
    models, info = loaded
    now_ms = now_ms or int(datetime.now(timezone.utc).timestamp() * 1000)
    rows = load_rows(interval, raw, now_ms, days=SERVE_DAYS)  # 20 weekly slots + warm-up are enough to serve
    step = MINUTES[interval] * 60_000
    latest = rows.sort_values("ts").groupby("symbol").tail(1)
    latest = latest[latest[RANGE].notna().all(axis=1)]
    p = _predict(models, latest)
    pairs = {}
    for i, row in latest.iterrows():
        close = float(row.close)
        expected = float(np.exp(p.range[i]) - 1e-6) * close
        pairs[row.symbol] = {
            "source_ts": int(row.ts), "target_ts": int(row.ts) + step, "close": close,
            "expected_range": expected, "expected_range_bps": expected / close * 1e4,
            "p_big": float(p.p_big[i]), "band_low": close * (1 + float(p.low[i])), "band_high": close * (1 + float(p.high[i])),
            # Near the 17:00 New York rollover no bar is served, so the newest usable bar can be old.
            "current": int(row.ts) + 2 * step > now_ms,
        }
    holdout = info["holdout"]
    return {"state": "ok", "interval": interval, "version": VERSION, "trained_at": info["trained_at"],
            "band": info["band"], "measured": {"band_coverage": holdout["band_coverage"], "big_accuracy": holdout["big_accuracy"],
                                               "test_from": holdout["test"]["from"], "test_until": holdout["test"]["until"]},
            "pairs": {s: pairs[s] for s in TICKERS if s in pairs}}


if __name__ == "__main__":
    for iv in (sys.argv[1:] or INTERVALS):
        result = train(iv)
        h = result["holdout"]
        print(f"{iv}: big/small {h['big_accuracy']:.3f} (top 30% {h['big_accuracy_top30']:.3f}), "
              f"band coverage {h['band_coverage']:.3f}, test {h['test']['from']}..{h['test']['until']}")
        for s, v in h["pairs"].items():
            print(f"  {s}: range R2 {v['range_r2']:.3f} (naive {v['naive_r2']:.3f}) big/small {v['big_accuracy']:.3f} band {v['band_coverage']:.3f}")
