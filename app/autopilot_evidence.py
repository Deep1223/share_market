"""Predeclared forward screening. Approximate block intervals are evidence checks, not profitability guarantees."""
import numpy as np
import pandas as pd

from . import cost_target
from .research import block_interval
from .train import calibration

MIN_DAYS = 30
MIN_SIGNALS = 100
REVIEW_NEW_DAYS = 30
MAX_DRAWDOWN = 8.0


def _joint_summary(rows):
    """Forward proper-score checks for a joint DOWN/NEUTRAL/UP cost model, or None for legacy candidates."""
    if "cost_model_kind" not in rows or not rows.cost_model_kind.eq(cost_target.JOINT_KIND).any():
        return None
    needed = ["prob_down_after_cost", "prob_neutral_after_cost", "prob_up_after_cost",
              "prior_down_after_cost", "prior_neutral_after_cost", "prior_up_after_cost"]
    present = rows[needed].notna().all(axis=1)
    probability = rows[["prob_down_after_cost", "prob_neutral_after_cost", "prob_up_after_cost"]].to_numpy(float)
    simplex = bool(present.all() and np.isfinite(probability).all() and (probability >= 0).all()
                   and (probability <= 1).all() and np.allclose(probability.sum(axis=1), 1., atol=1e-6))
    if not simplex:
        return {"n": int(present.sum()), "simplex_valid": False, "checks": {
            "joint_simplex": False, "joint_class_support": False, "joint_probability_edge": False,
            "joint_calibration": False, "joint_all_pairs": False}}
    move = rows.outcome.to_numpy(float) * 10000
    cost = rows.cost_bps.to_numpy(float)
    y = np.where(move < -cost, 0, np.where(move > cost, 2, 1)).astype(int)
    one_hot = np.eye(3)[y]
    prior = rows[["prior_down_after_cost", "prior_neutral_after_cost", "prior_up_after_cost"]].to_numpy(float)
    loss = np.sum((probability - one_hot) ** 2, axis=1)
    baseline = np.sum((prior - one_hot) ** 2, axis=1)
    gain = pd.Series(baseline - loss, index=rows.index)
    probability_ci = block_interval(gain.groupby(rows.date).mean())
    class_counts = {name: int(np.sum(y == i)) for i, name in enumerate(cost_target.CLASS_ORDER)}
    per_class_calibration = {}
    for i, name in enumerate(cost_target.CLASS_ORDER):
        per_class_calibration[name] = calibration((y == i).astype(float), probability[:, i])["calibration_error_pct"]
    per_pair = {}
    for symbol, part in rows.groupby("symbol"):
        indexes = rows.index.get_indexer(part.index)
        per_pair[str(symbol)] = {"n": int(len(part)), "brier_gain": float(gain.loc[part.index].mean()),
                                 "class_counts": {name: int(np.sum(y[indexes] == i))
                                                  for i, name in enumerate(cost_target.CLASS_ORDER)}}
    checks = {
        "joint_simplex": simplex,
        "joint_class_support": all(value >= 30 for value in class_counts.values()),
        "joint_probability_edge": probability_ci is not None and probability_ci[0] > 0,
        "joint_calibration": max(per_class_calibration.values()) <= 5,
        "joint_all_pairs": len(per_pair) == 3 and all(
            value["n"] >= 50 and value["brier_gain"] > 0 and all(count >= 10 for count in value["class_counts"].values())
            for value in per_pair.values()),
    }
    return {"n": int(len(rows)), "simplex_valid": simplex, "brier": float(loss.mean()),
            "baseline_brier": float(baseline.mean()), "brier_gain_ci": probability_ci,
            "accuracy": float(100 * np.mean(probability.argmax(axis=1) == y)),
            "class_counts": class_counts, "per_class_calibration_error_pct": per_class_calibration,
            "per_pair": per_pair, "checks": checks}


def summarize(rows):
    if rows.empty:
        return {"n": 0, "days": 0, "trades": 0, "eligible": False, "checks": {}, "reason": "Waiting for forward outcomes"}
    rows = rows.copy()
    rows["date"] = pd.to_datetime(rows.issued_at, unit="ms", utc=True).dt.strftime("%Y-%m-%d")
    y = (rows.outcome > 0).astype(float)
    gain = (rows.prior_up - y) ** 2 - (rows.prob_up - y) ** 2
    probability_ci = block_interval(gain.groupby(rows.date).mean())
    trades = rows.net_bps.notna()
    # Every eligible day remains in the path. Abstention contributes zero rather than disappearing.
    all_dates = pd.Index(sorted(rows.date.unique()))
    daily_net = rows.assign(net=rows.net_bps.fillna(0)).groupby("date").net.mean().reindex(all_dates, fill_value=0.)
    cost_ci = block_interval(daily_net)
    path = rows.assign(net=rows.net_bps.fillna(0)).groupby("available_ts").net.mean().div(10000).clip(lower=-.999)
    equity = np.r_[1., np.cumprod(1 + path.to_numpy())]
    dd = float(100 * np.max(1 - equity / np.maximum.accumulate(equity)))
    reliability = calibration(y, rows.prob_up)
    per_pair = {}
    for symbol, part in rows.groupby("symbol"):
        mask = part.net_bps.notna()
        per_pair[symbol] = {"n": len(part), "trades": int(mask.sum()),
                            "brier_gain": float(gain.loc[part.index].mean()),
                            "net_mean_bps": float(part.net_bps.mean()) if mask.any() else None}
    stress = float(rows.loc[trades, "stress_net_bps"].mean()) if trades.any() and "stress_net_bps" in rows else None
    checks = {
        "forward_days": rows.date.nunique() >= MIN_DAYS,
        "sample_size": len(rows) >= 300 and int(trades.sum()) >= MIN_SIGNALS,
        "quote_coverage": "entry_price" in rows and float(rows.entry_price.notna().mean()) >= .9,
        "observed_execution": "execution_verified" in rows and float(rows.execution_verified.mean()) >= .9,
        "probability_edge": probability_ci is not None and probability_ci[0] > 0,
        "net_edge": cost_ci is not None and cost_ci[0] > 0,
        "cost_stress": stress is not None and stress > 0,
        "calibration": reliability["calibration_error_pct"] <= 5,
        "drawdown": dd <= MAX_DRAWDOWN,
        "all_pairs": len(per_pair) == 3 and all(p["n"] >= 50 and p["trades"] >= 10 and p["brier_gain"] > 0
                                                 and (p["net_mean_bps"] or 0) > 0 for p in per_pair.values()),
    }
    joint = _joint_summary(rows)
    if joint is not None:
        checks.update(joint["checks"])
    return {"n": len(rows), "days": int(rows.date.nunique()), "trades": int(trades.sum()),
            "accuracy": float(100 * np.mean((rows.prob_up >= .5) == y)), "brier": float(np.mean((rows.prob_up - y) ** 2)),
            "brier_gain_ci": probability_ci, "net_mean_ci_bps": cost_ci,
            "net_mean_bps": float(rows.net_bps.mean()) if trades.any() else None, "stress_mean_bps": stress,
            "drawdown_pct": dd, "calibration_error_pct": reliability["calibration_error_pct"],
            "net_return_pct": float(100 * (equity[-1] - 1)), "per_pair": per_pair, "joint_cost": joint,
            "checks": checks, "eligible": bool(all(checks.values())),
            "reason": "Forward criteria met" if all(checks.values()) else "More or better forward evidence needed"}


def beats_champion(challenger, champion):
    """Paired comparison on precisely the same future timestamps, not different market periods."""
    joined = challenger.merge(champion, on=["symbol", "source_ts"], suffixes=("_new", "_old"))
    if len(joined) < 300:
        return False
    days = pd.to_datetime(joined.issued_at_new, unit="ms", utc=True).dt.strftime("%Y-%m-%d")
    if days.nunique() < MIN_DAYS:
        return False
    y = (joined.outcome_new > 0).astype(float)
    gain = (joined.prob_up_old - y) ** 2 - (joined.prob_up_new - y) ** 2
    ci = block_interval(gain.groupby(days).mean())
    priced = joined.entry_price_new.notna() & joined.entry_price_old.notna()
    if int(priced.sum()) < 300 or days[priced].nunique() < MIN_DAYS:
        return False
    net = joined.loc[priced, "net_bps_new"].fillna(0) - joined.loc[priced, "net_bps_old"].fillna(0)
    net_ci = block_interval(net.groupby(days[priced]).mean())
    return ci is not None and ci[0] > 0 and net_ci is not None and net_ci[0] >= 0


def deteriorated(summary):
    if summary.get("trades", 0) >= 20 and summary.get("drawdown_pct", 0) > MAX_DRAWDOWN:
        return True
    if summary.get("days", 0) < MIN_DAYS:
        return False
    probability, cost = summary.get("brier_gain_ci"), summary.get("net_mean_ci_bps")
    return bool((probability and probability[1] < 0) or (cost and cost[1] < 0)
                or summary.get("calibration_error_pct", 0) > 10)
