"""Leak-free rolling development screen for the 1h DOWN/NEUTRAL/UP cost target.

This is historical development evidence only. A passing screen may create a shadow candidate; production still needs
immutable prospective qualification through the shared model gate.
"""
import argparse
import json

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import cost_target, research

EMBARGO_MS = 24 * 3_600_000
THRESHOLD = cost_target.JOINT_GATE
POLICY = (f"TRADE only when max(P(up), P(down)) >= {THRESHOLD:.2f} and beats both NEUTRAL and the other side; "
          "otherwise a LEAN (P(up) vs P(down)) is shown but not traded")


def _session(rows):
    """Decision-time session from the point-in-time session flags (DST-aware in research_features)."""
    london = rows.get("london_session", pd.Series(0, index=rows.index)).fillna(0).astype(int).to_numpy()
    new_york = rows.get("new_york_session", pd.Series(0, index=rows.index)).fillna(0).astype(int).to_numpy()
    return np.where(london & new_york, "overlap", np.where(london, "london", np.where(new_york, "new_york", "asia")))


def block_interval(values, samples=1000, width=10):
    """Non-circular moving-block interval; the sample end never wraps beside its beginning."""
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if len(values) < 20:
        return None
    width = min(int(width), len(values))
    starts = np.arange(0, len(values) - width + 1)
    rng = np.random.default_rng(1729)
    estimates = np.empty(samples)
    blocks_needed = int(np.ceil(len(values) / width))
    for i in range(samples):
        chosen = rng.choice(starts, size=blocks_needed, replace=True)
        draw = np.concatenate([values[start:start + width] for start in chosen])[:len(values)]
        estimates[i] = draw.mean()
    return [float(v) for v in np.quantile(estimates, [.025, .975])]


def _fit(rows, features, costs):
    labelled = cost_target.joint_labels(rows, costs)
    if set(labelled.label.unique()) != {0, 1, 2}:
        raise ValueError("Every rolling training block needs all three cost classes")
    params = {**research.PARAMS, "objective": "multiclass", "num_class": 3, "metric": "multi_logloss"}
    return lgb.train(params, lgb.Dataset(labelled[features], label=labelled.label), num_boost_round=research.ROUNDS)


def _policy(rows):
    probability = rows[["p_down", "p_neutral", "p_up"]].to_numpy(float)
    directional = np.maximum(probability[:, 0], probability[:, 2])
    side = np.where(probability[:, 2] >= probability[:, 0], 1, -1)
    opposite_or_neutral = np.maximum(probability[:, 1], np.where(side == 1, probability[:, 0], probability[:, 2]))
    selected = (directional >= THRESHOLD) & (directional > opposite_or_neutral)
    move = rows.next_ret.to_numpy(float) * 10000
    cost = rows.symbol.map(rows.attrs["costs"]).to_numpy(float)
    net = np.where(selected, side * move - cost, 0.)
    stress = np.where(selected, side * move - 2 * cost, 0.)
    return selected, side, net, stress


def _summary(rows, costs, priors):
    p = rows[["p_down", "p_neutral", "p_up"]].to_numpy(float)
    y = rows.klass.to_numpy(int)
    truth = np.eye(3)[y]
    baseline = rows[["prior_down", "prior_neutral", "prior_up"]].to_numpy(float)
    loss = np.sum((p - truth) ** 2, axis=1)
    baseline_loss = np.sum((baseline - truth) ** 2, axis=1)
    selected, side, net, stress = _policy(rows)
    dates = rows.date.astype(str)
    daily_gain = pd.Series(baseline_loss - loss).groupby(dates.to_numpy()).mean()
    # Three fixed pair slots per timestamp; abstention is zero and never reallocates capital.
    path_rows = pd.DataFrame({"available_ts": rows.available_ts.to_numpy(), "date": dates.to_numpy(), "net": net})
    path = path_rows.groupby("available_ts").net.sum().div(3)
    daily_net = path_rows.groupby("date").net.sum().div(3)
    equity = np.r_[1., np.cumprod(1 + path.to_numpy() / 10000)]
    drawdown = 1 - equity / np.maximum.accumulate(equity)
    pred = p.argmax(axis=1)
    recalls = [float(np.mean(pred[y == i] == i)) for i in range(3) if np.any(y == i)]
    trades = int(selected.sum())
    move = rows.next_ret.to_numpy(float)
    # Every-bar LEAN: UP when P(up) >= P(down). Scored on direction only; exactly flat closes are left out.
    lean = np.where(p[:, 2] >= p[:, 0], 1, -1)
    moved = move != 0
    return {"n": int(len(rows)), "days": int(pd.Series(dates).nunique()),
            "class_counts": {name: int(np.sum(y == i)) for i, name in enumerate(cost_target.CLASS_ORDER)},
            "accuracy": float(100 * np.mean(pred == y)),
            "balanced_accuracy": float(100 * np.mean(recalls)) if len(recalls) == 3 else None,
            "lean_accuracy": float(100 * np.mean(lean[moved] == np.sign(move[moved]))) if moved.any() else None,
            "brier": float(loss.mean()), "baseline_brier": float(baseline_loss.mean()),
            "brier_gain_ci": block_interval(daily_gain.to_numpy()),
            "log_loss": float(-np.mean(np.log(np.clip(p[np.arange(len(y)), y], 1e-12, 1)))),
            "coverage": float(100 * selected.mean()), "trades": trades,
            "win_rate": float(100 * np.mean((side[selected] * move[selected]) > 0)) if trades else None,
            "win_after_cost_pct": float(100 * np.mean(net[selected] > 0)) if trades else None,
            "net_mean_bps": float(net[selected].mean()) if trades else None,
            "net_daily_mean_ci_bps": block_interval(daily_net.to_numpy()),
            "double_cost_mean_bps": float(stress[selected].mean()) if trades else None,
            "net_return_pct": float(100 * (equity[-1] - 1)),
            "max_drawdown_pct": float(100 * drawdown.max())}


def rolling_evaluate(rows, features, costs, outer_folds=8, progress=lambda _: None):
    """Expanding rolling folds with a trailing calibration block, label purge and 24-hour embargo."""
    if not 2 <= outer_folds <= 12:
        raise ValueError("Choose 2 to 12 rolling outer folds")
    rows = rows.sort_values(["available_ts", "symbol"]).copy()
    days = np.array(sorted(rows.date.unique()))
    if len(days) < 200:
        raise ValueError("Rolling three-class evaluation needs at least 200 market days")
    evaluation_days = days[len(days) // 2:]
    blocks = [block for block in np.array_split(evaluation_days, outer_folds) if len(block)]
    predictions, folds = [], []
    for number, outer_days in enumerate(blocks, 1):
        outer = rows[rows.date.isin(outer_days)].copy()
        outer_start = int(outer.available_ts.min())
        prior_days = days[days < outer_days[0]]
        calibration_days = prior_days[-max(30, int(len(prior_days) * .15)):]
        calibration = rows[rows.date.isin(calibration_days) & (rows.label_end_ts < outer_start - EMBARGO_MS)].copy()
        calibration_start = int(calibration.available_ts.min()) if len(calibration) else outer_start
        training = rows[(rows.date < calibration_days[0]) &
                        (rows.label_end_ts < calibration_start - EMBARGO_MS)].copy()
        if min(len(training), len(calibration), len(outer)) < 60:
            raise ValueError("Insufficient rows after rolling purge and embargo")
        progress(f"Rolling joint fold {number}/{len(blocks)}")
        model = _fit(training, features, costs)
        cal_y = cost_target.joint_labels(calibration, costs).label.to_numpy(int)
        calibrator = cost_target.fit_temperature(cal_y, model.predict(calibration[features], raw_score=True))
        probability = cost_target.calibrated_joint(model.predict(outer[features], raw_score=True), calibrator)
        pair_priors, _ = cost_target._priors(training, costs)
        prior = np.vstack([pair_priors[str(symbol)] for symbol in outer.symbol])
        labelled = cost_target.joint_labels(outer, costs)
        forecast = outer[["symbol", "date", "available_ts", "next_ret"]].copy()
        forecast["session"] = _session(outer)
        forecast[["p_down", "p_neutral", "p_up"]] = probability
        forecast[["prior_down", "prior_neutral", "prior_up"]] = prior
        forecast["klass"] = labelled.label.to_numpy(int)
        predictions.append(forecast)
        folds.append({"fold": number, "train_from": str(training.date.min()), "train_until": str(training.date.max()),
                      "calibration_from": str(calibration.date.min()), "calibration_until": str(calibration.date.max()),
                      "outer_from": str(outer.date.min()), "outer_until": str(outer.date.max()),
                      "training_rows": int(len(training)), "calibration_rows": int(len(calibration)),
                      "outer_rows": int(len(outer)), "temperature": calibrator["temperature"],
                      "embargo_hours": 24})
    output = pd.concat(predictions, ignore_index=True)
    output.attrs["costs"] = costs
    overall = _summary(output, costs, None)
    per_pair, per_session = {}, {}
    for symbol, part in output.groupby("symbol", observed=True):
        part = part.copy(); part.attrs["costs"] = costs
        per_pair[str(symbol)] = _summary(part, costs, None)
    for session, part in output.groupby("session"):
        part = part.copy(); part.attrs["costs"] = costs
        per_session[str(session)] = _summary(part, costs, None)
    checks = {"enough_outer_folds": len(folds) >= 4,
              "class_support": all(value >= 200 for value in overall["class_counts"].values()),
              "probability_edge": overall["brier_gain_ci"] is not None and overall["brier_gain_ci"][0] > 0,
              "coverage": 5 <= overall["coverage"] <= 50 and overall["trades"] >= 500,
              "net_edge": overall["net_daily_mean_ci_bps"] is not None and overall["net_daily_mean_ci_bps"][0] > 0,
              "cost_stress": (overall["double_cost_mean_bps"] or 0) > 0,
              "all_pairs": len(per_pair) == 3 and all((value["net_mean_bps"] or 0) > 0 for value in per_pair.values())}
    return {"protocol": "rolling-joint-1h-v1", "evidence_type": "development_only",
            "promotion_evidence": False, "threshold": THRESHOLD, "policy": POLICY, "folds": folds,
            "overall": overall, "per_pair": per_pair, "per_session": per_session, "checks": checks,
            "state": "eligible_for_shadow" if all(checks.values()) else "development_edge_not_established"}


def main():
    from .research_features import CONTEXT, HIGHER, MICRO, prepare
    from .features import FEATURES
    raw = research.read_candles("1h")
    frame, _ = prepare(raw, "1h")
    dates = sorted(frame.date.unique())[-1260:]
    rows = frame[frame.date.isin(dates)].dropna(subset=["label", "label_end_ts", "ret_12", "volatility_12", "ret_96"])
    report = rolling_evaluate(rows, FEATURES + CONTEXT + HIGHER + MICRO, research.DEFAULT_COSTS)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    main()
