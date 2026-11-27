"""The preregistered improvement batch (docs/diagnosis/preregistration.md): baseline B vs H1/H2/H3.

Every attempted configuration, including failures, is appended to docs/diagnosis/experiments.jsonl.
Usage: .venv\\Scripts\\python tools/research/diagnosis/hypotheses.py 15m 1h 1d
"""
import json
import sys
import time
import traceback
from datetime import datetime, timezone

import lightgbm as lgb
import numpy as np
import pandas as pd

from common import OUT, active_params, classification, fingerprint, log_loss, platt_apply, platt_fit, reliability, ro
from evaluate import choose_margin, signal_stats

from app.features import FEATURES
from app.train import load_dataset

ROUNDS = 300
COMPACT = [f for f in FEATURES if f not in ("minute_of_day", "dow", "vol_ratio", "body", "upper_wick", "lower_wick")]
HALF_LIFE_DAYS = 365
L2 = 0.1
JOURNAL = OUT / "experiments.jsonl"


def split(df: pd.DataFrame):
    days = sorted(df.date.unique())
    d_cal, d_test = days[int(len(days) * .60)], days[int(len(days) * .75)]
    train, cal, test = df[df.date < d_cal], df[(df.date >= d_cal) & (df.date < d_test)], df[df.date >= d_test]
    train = train[train.target_avail < cal.available_ts.min()]
    cal = cal[cal.target_avail < test.available_ts.min()]
    return train, cal, test


def lgbm(params, features, weights=None):
    params = {**params, "seed": 1729, "deterministic": True, "force_col_wise": True, "num_threads": 6, "verbose": -1}

    def fit(train):
        w = weights(train) if weights else None
        model = lgb.train(params, lgb.Dataset(train[features], train.label, weight=w), ROUNDS)
        return lambda rows: model.predict(rows[features])
    return fit


def logistic(features, l2=L2):
    def fit(train):
        x = train[features].to_numpy(dtype=float)
        mu, sd = np.nanmean(x, axis=0), np.nanstd(x, axis=0)
        sd[sd == 0] = 1

        def design(rows):
            z = np.clip((rows[features].to_numpy(dtype=float) - mu) / sd, -5, 5)
            return np.column_stack([np.nan_to_num(z), np.ones(len(z))])
        X, y = design(train), train.label.to_numpy(dtype=float)
        beta = np.zeros(X.shape[1])
        penalty = np.r_[np.full(X.shape[1] - 1, l2), 0.0]
        for _ in range(50):
            p = 1 / (1 + np.exp(-np.clip(X @ beta, -30, 30)))
            grad = X.T @ (p - y) / len(y) + penalty * beta
            hess = (X.T * (p * (1 - p))) @ X / len(y) + np.diag(penalty + 1e-9)
            step = np.linalg.solve(hess, grad)
            beta -= step
            if np.abs(step).max() < 1e-8:
                break
        return lambda rows: 1 / (1 + np.exp(-np.clip(design(rows) @ beta, -30, 30)))
    return fit


def decay(train):
    age = (train.available_ts.max() - train.available_ts) / 86_400_000
    return 0.5 ** (age / HALF_LIFE_DAYS)


def interval_ci(daily: pd.Series, levels=(.95, .9944), block=10, samples=1000, seed=1729):
    v = daily.dropna().to_numpy(dtype=float)
    rng = np.random.default_rng(seed)
    width = min(block, len(v))
    starts = rng.integers(0, len(v) - width + 1, size=(samples, int(np.ceil(len(v) / width))))
    means = v[(starts[:, :, None] + np.arange(width)).reshape(samples, -1)[:, :len(v)]].mean(axis=1)
    return {str(lv): [float(np.quantile(means, (1 - lv) / 2)), float(np.quantile(means, 1 - (1 - lv) / 2))]
            for lv in levels}


def row_loss(y, p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def score(test: pd.DataFrame, p: np.ndarray) -> dict:
    y = test.label.to_numpy(dtype=float)
    rel, ece = reliability(y, p)
    return {"log_loss": round(log_loss(y, p), 6), "brier": round(float(np.mean((p - y) ** 2)), 6),
            "ece_pct": round(100 * ece, 3), "range_pct": [round(100 * float(p.min()), 2), round(100 * float(p.max()), 2)],
            **classification(y, np.where(p > .5, 1, np.where(p < .5, -1, 0)))}


def run(interval: str) -> dict:
    t0 = time.time()
    with ro() as conn:
        df = load_dataset(conn, interval)
    df = df.assign(date=df.date.astype(str)).sort_values(["available_ts", "symbol"]).reset_index(drop=True)
    params, serving = active_params(interval)
    train, cal, test = split(df)
    meta = {"interval": interval, "serving_model": serving, "params": params,
            "data_fingerprint": fingerprint(df, ["symbol", "ts", "close", "label"]),
            "rows": {"train": len(train), "calibration": len(cal), "test": len(test)},
            "periods": {k: [v.date.min(), v.date.max()] for k, v in (("train", train), ("calibration", cal), ("test", test))}}
    print(interval, json.dumps(meta))
    candidates = {"B_lightgbm_serving_recipe": lgbm(params, FEATURES), "H1_l2_logistic": logistic(FEATURES),
                  "H2_recency_halflife_365d": lgbm(params, FEATURES, weights=decay),
                  "H3_compact_10_features": lgbm(params, COMPACT)}
    preds, results = {}, {}
    for name, fit in candidates.items():
        entry = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "interval": interval, "candidate": name,
                 "preregistration": "docs/diagnosis/preregistration.md", **meta}
        try:
            s = time.time()
            model = fit(train)
            raw_cal, raw_test = model(cal), model(test)
            calibrator = platt_fit(cal.label.to_numpy(), raw_cal)
            p_cal, p_test = platt_apply(raw_cal, calibrator), platt_apply(raw_test, calibrator)
            preds[name] = p_test
            frame_cal = cal.assign(p_cal=p_cal, date_s=cal.date)
            frame_test = test.assign(p_cal=p_test, date_s=test.date)
            margin, table = choose_margin(frame_cal)
            entry.update(status="completed", seconds=round(time.time() - s, 1), calibrator=calibrator,
                         test_raw=score(test, raw_test), test_calibrated=score(test, p_test),
                         per_pair={sym: score(g, p_test[(test.symbol == sym).to_numpy()]) for sym, g in test.groupby("symbol")},
                         frozen_margin=margin, margin_table_calibration=table,
                         test_signals=signal_stats(frame_test, "p_cal", margin) if margin is not None else {"signals": 0},
                         test_signals_at_005_reference=signal_stats(frame_test, "p_cal", .05))
        except Exception as exc:
            entry.update(status="failed", error=f"{type(exc).__name__}: {exc}", trace=traceback.format_exc()[-1500:])
        results[name] = entry
        with JOURNAL.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, default=float) + "\n")
        print(f"  {name}: {entry['status']} {entry.get('test_calibrated', entry.get('error'))}")
    base = preds.get("B_lightgbm_serving_recipe")
    comparisons = {}
    if base is not None:
        y = test.label.to_numpy(dtype=float)
        for name, p in preds.items():
            if name.startswith("B_"):
                continue
            diff = pd.Series(row_loss(y, p) - row_loss(y, base), index=test.index)
            per_pair = {sym: interval_ci(diff[test.symbol == sym].groupby(test.date[test.symbol == sym]).mean(), levels=(.95,))["0.95"]
                        for sym in sorted(test.symbol.unique())}
            ci = interval_ci(diff.groupby(test.date).mean())
            comparisons[name] = {"mean_log_loss_diff": float(diff.mean()), "ci": ci, "per_pair_ci95": per_pair,
                                 "improvement_demonstrated": bool(ci["0.95"][1] < 0 and ci["0.9944"][1] < 0
                                                                  and all(v[0] <= 0 for v in per_pair.values()))}
            print(f"  {name} vs B: dlogloss {diff.mean():+.6f} ci95 {ci['0.95']} ci99.44 {ci['0.9944']} -> "
                  f"{comparisons[name]['improvement_demonstrated']}")
    out = {**meta, "candidates": results, "comparisons_vs_B": comparisons, "seconds": round(time.time() - t0, 1)}
    (OUT / f"hypotheses_{interval}.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    return out


if __name__ == "__main__":
    for iv in sys.argv[1:] or ["1d", "1h", "15m"]:
        run(iv)
