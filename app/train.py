"""Walk-forward test + final training of a LightGBM next-candle direction model.

Usage: python -m app.train [15m|1h|1d]
"""
import json
import sys
from datetime import datetime, timezone

import lightgbm as lgb
import numpy as np
import pandas as pd

from .config import MARKETS, MODELS_DIR, ROOT
from .days import IST, final_day
from .db import connect
from .features import FEATURES, build
from .prediction_integrity import final_at, target_of
from .research_features import near_rollover

BAR_MS = {"15m": 15 * 60_000, "1h": 60 * 60_000}  # daily rows are decided at 09:45 IST, far from the rollover
# Bumped whenever the rows a model learns from change (not just new candles): a model trained on an older dataset
# is retrained at the Chart Model's next cycle. "mt5-norollover": MT5 candles, rollover band left out (2026-11-24).
# "mt5-exact-target": a row is labelled only by the exact next bar (never across a gap, never by a still-forming
# candle), the same target the chart's calls and their scoring use; models carry a calibrator (2026-11-24).
DATASET = "mt5-exact-target"

PARAMS = dict(
    objective="binary", learning_rate=0.03, num_leaves=15, min_data_in_leaf=200,
    feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=5.0, verbose=-1,
)
ROUNDS = 300
CONF = 0.05  # "confident" = prob_up >= 0.55 or <= 0.45
FOLDS = 5
MIN_ROWS_PER_SYMBOL = {"15m": 1_000, "1h": 1_000, "1d": 300}


def exact_labels(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """One pair's built rows, relabelled by the exact next bar only (prediction_integrity.target_of).

    features.build pairs a row with the next STORED row of the same IST date: across a gap (missing bars, a
    holiday) that is a different, longer move than the one the chart calls and scores, and the IST date cut
    (18:30 UTC) is no market boundary for the pairs. Here a label exists only when the next stored row is the
    exact next bar, the same rule the Prediction Lab and the Autopilot use."""
    ts = df["ts"].astype("int64")
    if interval in BAR_MS:
        target, available = ts + BAR_MS[interval], ts + BAR_MS[interval]
    else:
        target = ts.map(lambda t: target_of(int(t), interval))
        available = ts.map(lambda t: final_at(int(t), interval))
    exact = df["ts"].shift(-1) == target
    next_close = df["close"].shift(-1)
    direction = np.where(next_close > df["close"], 1.0, np.where(next_close < df["close"], 0.0, np.nan))
    df["label"] = np.where(exact, direction, np.nan)  # an unchanged close stays unlabelled (no direction)
    df["next_ret"] = np.where(exact, next_close / df["close"] - 1, np.nan)
    df["available_ts"] = available
    df["target_avail"] = df["available_ts"].shift(-1).where(exact)
    return df


def load_dataset(conn, interval: str, market: str = "forex", now: datetime | None = None) -> pd.DataFrame:
    """Every candle of one market's symbols at this interval, with features and labels. A candle still forming
    is left out (MT5 stores it, intraday too): the row before would otherwise be labelled by a close that isn't
    final yet, and in a model retrained mid-candle that is part of the very move it is about to call."""
    if market not in MARKETS:
        raise ValueError(f"Disabled market {market}: only {', '.join(MARKETS)}")
    symbols = list(MARKETS[market])
    raw = pd.read_sql(f"SELECT * FROM candles WHERE interval = ? AND symbol IN ({','.join('?' * len(symbols))}) "
                      "ORDER BY symbol, ts", conn, params=(interval, *symbols))
    now = now or datetime.now(IST)
    if not raw.empty:
        now_ms = int(now.timestamp() * 1000)
        if interval == "1d":
            days = pd.to_datetime(raw["ts"], unit="ms", utc=True).dt.tz_convert("Asia/Kolkata").dt.strftime("%Y-%m-%d")
            raw = raw[[final_day(d, now) for d in days]]
        else:
            raw = raw[raw["ts"] + BAR_MS[interval] <= now_ms]
    parts = [exact_labels(build(g.reset_index(drop=True), interval), interval).assign(symbol=s)
             for s, g in raw.groupby("symbol")]
    if not parts:
        return pd.DataFrame()
    df = pd.concat(parts, ignore_index=True)
    if interval in BAR_MS:
        # MT5 bars are bid prices: around the 17:00 New York rollover the spread widens and narrows again, and the bid
        # "rises" without a tradable move. Rows decided, or labelled, inside that band teach the model the artifact
        # (it held about 80% of the 15m model's most confident calls), so they are neither trained on nor scored.
        bar = BAR_MS[interval]
        df = df[~(near_rollover(df["ts"] + bar) | near_rollover(df["ts"] + 2 * bar))]
    return df.dropna(subset=["label", "rsi_14", "volatility_12", "ret_12"])


def calibration(y: np.ndarray, p: np.ndarray, bins: int = 10) -> dict:
    """Reliability of probability forecasts in fixed bins; errors are probability percentage points."""
    y, p = np.asarray(y, dtype=float), np.asarray(p, dtype=float)
    valid = np.isfinite(y) & np.isfinite(p)
    y, p = y[valid], np.clip(p[valid], 0, 1)
    if not len(y):
        return {"calibration_error_pct": None, "max_calibration_gap_pct": None, "calibration": []}
    bucket = np.minimum((p * bins).astype(int), bins - 1)
    rows, weighted_gap = [], 0.0
    for i in range(bins):
        keep = bucket == i
        if not keep.any():
            continue
        predicted, actual, n = float(p[keep].mean()), float(y[keep].mean()), int(keep.sum())
        gap = abs(predicted - actual)
        weighted_gap += n * gap
        rows.append({
            "from_pct": round(100 * i / bins), "to_pct": round(100 * (i + 1) / bins), "n": n,
            "predicted_up_pct": round(100 * predicted, 2), "actual_up_pct": round(100 * actual, 2),
            "gap_pct": round(100 * gap, 2),
        })
    return {
        "calibration_error_pct": round(100 * weighted_gap / len(y), 2),
        "max_calibration_gap_pct": round(max(row["gap_pct"] for row in rows), 2),
        "calibration": rows,
    }


def strategy_metrics(oos: pd.DataFrame) -> dict:
    """Equal-weight gross path of confident OOS calls. Costs are deliberately excluded and named as such."""
    if oos.empty:
        return {"strategy_trades": 0, "strategy_periods": 0, "win_rate": None,
                "gross_return_pct": None, "max_drawdown_pct": None}
    p = pd.to_numeric(oos["prob_up"], errors="coerce")
    move = pd.to_numeric(oos["next_ret"], errors="coerce")
    keep = p.notna() & move.notna() & ((p - 0.5).abs() >= CONF)
    if not keep.any():
        return {"strategy_trades": 0, "strategy_periods": 0, "win_rate": None,
                "gross_return_pct": None, "max_drawdown_pct": None}
    traded = oos.loc[keep].copy()
    traded["strategy_ret"] = np.where(p[keep] >= 0.5, move[keep], -move[keep])
    # Simultaneous calls on the three pairs are one equal-weight portfolio period, not three sequential bets.
    key = "ts" if "ts" in traded else "date" if "date" in traded else None
    path = traded.groupby(key, sort=True, observed=True)["strategy_ret"].mean() if key else traded["strategy_ret"]
    path = path.sort_index().clip(lower=-0.999999)
    equity = np.r_[1.0, np.cumprod(1 + path.to_numpy(dtype=float))]
    peak = np.maximum.accumulate(equity)
    drawdown = np.divide(peak - equity, peak, out=np.zeros_like(equity), where=peak > 0)
    return {
        "strategy_trades": int(len(traded)),
        "strategy_periods": int(len(path)),
        "win_rate": round(100 * float((traded["strategy_ret"] > 0).mean()), 2),
        "gross_return_pct": round(100 * float(equity[-1] - 1), 2),
        "max_drawdown_pct": round(100 * float(drawdown.max()), 2),
    }


def evaluate(y: np.ndarray, p: np.ndarray, next_ret: np.ndarray) -> dict:
    conf = np.abs(p - 0.5) >= CONF
    pred = (p >= 0.5).astype(int)
    # Gross move captured if we traded every confident signal (before brokerage/charges).
    signed = np.where(pred == 1, next_ret, -next_ret)
    accuracy = float((pred == y).mean()) * 100
    majority = max(float(y.mean()), 1 - float(y.mean())) * 100
    return {
        "n": int(len(y)),
        "accuracy": round(accuracy, 2),
        "baseline_up_rate": round(float(y.mean()) * 100, 2),
        "majority_accuracy": round(majority, 2),
        "edge_vs_majority_pp": round(accuracy - majority, 2),
        "brier_score": round(float(np.mean((p - y) ** 2)), 4),
        "confident_share": round(float(conf.mean()) * 100, 2),
        "confident_accuracy": round(float((pred[conf] == y[conf]).mean()) * 100, 2) if conf.any() else None,
        "confident_avg_move_bps": round(float(signed[conf].mean()) * 1e4, 2) if conf.any() else None,
        **calibration(y, p),
    }


def quality_metrics(oos: pd.DataFrame) -> dict:
    """All OOS classification, calibration and gross strategy-path metrics for a set of prediction rows."""
    return {
        **evaluate(oos["label"].to_numpy(), oos["prob_up"].to_numpy(), oos["next_ret"].to_numpy()),
        **strategy_metrics(oos),
    }


def calibrator_metrics(oos: pd.DataFrame) -> dict:
    """A Platt calibrator for the served model, fitted on the walk-forward's out-of-sample forecasts (each made by a
    model trained only on earlier days), and an honest check of it: fitted on the earlier 60% of those forecasts,
    scored on the later 40% against the raw forecast and the training up-rate."""
    from .research import calibrated, fit_calibrator  # research imports this module

    if oos.empty or "prob_up" not in oos:
        return {"calibrator": {"slope": 1., "intercept": 0., "fitted": False}}
    oos = oos.sort_values("ts") if "ts" in oos else oos
    y, p = oos["label"].to_numpy(dtype=float), oos["prob_up"].to_numpy(dtype=float)
    cut = int(len(oos) * .6)
    check = fit_calibrator(y[:cut], p[:cut])
    later_y, later_p = y[cut:], p[cut:]
    out = {"calibrator": fit_calibrator(y, p)}
    if len(later_y) and check.get("fitted"):
        cal = calibrated(later_p, check)
        prior = float(y[:cut].mean())
        out["calibration_check"] = {
            "rows": int(len(later_y)), "fitted_on_rows": cut,
            "brier_raw": round(float(np.mean((later_p - later_y) ** 2)), 6),
            "brier_calibrated": round(float(np.mean((cal - later_y) ** 2)), 6),
            "brier_up_rate": round(float(np.mean((prior - later_y) ** 2)), 6),
            "calibrated_range_pct": [round(100 * float(cal.min()), 2), round(100 * float(cal.max()), 2)],
            **{f"calibrated_{k}": v for k, v in calibration(later_y, cal).items() if k != "calibration"},
        }
    return out


def walk_forward(df: pd.DataFrame, params: dict, log=print, features: list[str] = FEATURES) -> dict:
    """Out-of-sample metrics: train only on days BEFORE each test block, never on the future."""
    oos = out_of_sample(df, params, log, features)
    metrics = quality_metrics(oos)
    if "symbol" in oos:
        metrics["per_symbol"] = {
            str(symbol): quality_metrics(rows)
            for symbol, rows in oos.groupby("symbol", observed=True)
        }
    metrics.update(calibrator_metrics(oos))
    return metrics


def out_of_sample(df: pd.DataFrame, params: dict, log=print, features: list[str] = FEATURES) -> pd.DataFrame:
    """The rows of the second half of days, each block with the prob_up of a model trained only on days before it."""
    days = np.array(sorted(df["date"].unique()))
    blocks = np.array_split(days[len(days) // 2:], FOLDS)
    preds = []
    for i, test_days in enumerate(blocks, 1):
        train = df[df["date"] < test_days[0]]
        test = df[df["date"].isin(test_days)]
        if "target_avail" in df and "available_ts" in df and not test.empty:
            # Purge: a training label must be known before the block's first decision (a daily row's label is
            # the next day's close, which may sit inside the block).
            train = train[train["target_avail"] < test["available_ts"].min()]
        model = lgb.train(params, lgb.Dataset(train[features], train["label"]), ROUNDS)
        p = model.predict(test[features])
        m = evaluate(test["label"].to_numpy(), p, test["next_ret"].to_numpy())
        log(f"  fold {i}: {test_days[0]}..{test_days[-1]}  acc {m['accuracy']}%  "
            f"confident {m['confident_accuracy']}% on {m['confident_share']}% of candles")
        preds.append(test.assign(prob_up=p))
    return pd.concat(preds)


def save(conn, df: pd.DataFrame, interval: str, params: dict, metrics: dict, market: str = "forex") -> int:
    """Train on ALL rows, write the model file and register it. Returns the model id."""
    final = lgb.train(params, lgb.Dataset(df[FEATURES], df["label"]), ROUNDS)
    name = f"lgbm_{market}_{interval}_{datetime.now():%Y%m%d_%H%M%S}"
    path = MODELS_DIR / f"{name}.txt"
    final.save_model(str(path))
    loaded = lgb.Booster(model_file=str(path))
    if loaded.feature_name() != FEATURES:
        raise RuntimeError(f"Saved model has unexpected features: {loaded.feature_name()}")

    importance = dict(sorted(zip(FEATURES, final.feature_importance("gain").round(1).tolist()),
                             key=lambda kv: -kv[1]))
    metrics = {**metrics, "top_features": dict(list(importance.items())[:6]), "params": params,
               "training_rows": int(len(df)), "training_days": int(df["date"].nunique()),
               "symbols": sorted(str(s) for s in df["symbol"].unique()),
               "data_from": int(df["ts"].min()), "data_until": int(df["ts"].max()),
               "quality_audited_at": metrics.get("quality_audited_at") or
                                     datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
               "quality": "above_majority_baseline" if metrics.get("edge_vs_majority_pp", 0) > 0
                          else "below_majority_baseline"}
    cur = conn.execute("INSERT INTO models (name, interval, path, metrics, market) VALUES (?,?,?,?,?)",
                       (name, interval, str(path.relative_to(ROOT)), json.dumps(metrics), market))
    conn.commit()
    return cur.lastrowid


def main(interval: str, market: str = "forex") -> None:
    if interval not in MIN_ROWS_PER_SYMBOL:
        sys.exit(f"Unsupported interval {interval}: choose {', '.join(MIN_ROWS_PER_SYMBOL)}")
    if market not in MARKETS:
        sys.exit(f"Disabled market {market}: only {', '.join(MARKETS)}")
    conn = connect()
    df = load_dataset(conn, interval, market)
    if df.empty:
        sys.exit(f"No {market} {interval} candles in DB. Run: python -m app.fetch {interval}")
    expected = set(MARKETS[market])
    counts = {str(symbol): int(n) for symbol, n in df.groupby("symbol").size().items()}
    missing = expected - set(counts)
    short = {symbol: counts.get(symbol, 0) for symbol in expected
             if counts.get(symbol, 0) < MIN_ROWS_PER_SYMBOL[interval]}
    if missing or short:
        conn.close()
        sys.exit(f"Training data incomplete for {interval}: missing={sorted(missing)}, short={short}; "
                 f"run python -m app.fetch {interval}")
    print(f"{interval}: {len(df):,} rows, {df['symbol'].nunique()} symbols, {df['date'].nunique()} trading days; "
          + ", ".join(f"{symbol}={counts[symbol]:,}" for symbol in sorted(counts)))

    metrics = walk_forward(df, PARAMS)
    print("Out-of-sample:", json.dumps(metrics))
    model_id = save(conn, df, interval, PARAMS, metrics, market)
    from . import model_gate
    model_gate.bootstrap(conn)
    model_gate.stage(conn, model_id, df)
    conn.close()
    print(f"Saved model #{model_id}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "15m", sys.argv[2] if len(sys.argv) > 2 else "forex")
