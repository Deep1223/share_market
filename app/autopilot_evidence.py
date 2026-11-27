"""Predeclared forward screening. Approximate block intervals are evidence checks, not profitability guarantees."""
import numpy as np
import pandas as pd

from .research import block_interval
from .train import calibration

MIN_DAYS = 30
MIN_SIGNALS = 100
REVIEW_NEW_DAYS = 30
MAX_DRAWDOWN = 8.0


def summarize(rows):
    if rows.empty:
        return {"n": 0, "days": 0, "trades": 0, "eligible": False, "checks": {}, "reason": "Waiting for forward outcomes"}
    rows = rows.copy()
    rows["date"] = pd.to_datetime(rows.issued_at, unit="ms", utc=True).dt.strftime("%Y-%m-%d")
    y = (rows.outcome > 0).astype(float)
    gain = (rows.prior_up - y) ** 2 - (rows.prob_up - y) ** 2
    probability_ci = block_interval(gain.groupby(rows.date).mean())
    trades = rows.net_bps.notna()
    daily_net = rows[trades].groupby("date").net_bps.mean()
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
    stress = float(rows.loc[trades,'stress_net_bps'].mean()) if trades.any() and 'stress_net_bps' in rows else None
    checks = {
        "forward_days": rows.date.nunique() >= MIN_DAYS,
        "sample_size": len(rows) >= 300 and int(trades.sum()) >= MIN_SIGNALS,
        "quote_coverage": "entry_price" in rows and float(rows.entry_price.notna().mean()) >= .9,
        "observed_execution": 'execution_verified' in rows and float(rows.execution_verified.mean()) >= .9,
        "probability_edge": probability_ci is not None and probability_ci[0] > 0,
        "net_edge": cost_ci is not None and cost_ci[0] > 0,
        "cost_stress": stress is not None and stress > 0,
        "calibration": reliability["calibration_error_pct"] <= 5,
        "drawdown": dd <= MAX_DRAWDOWN,
        "all_pairs": len(per_pair) == 3 and all(p["n"] >= 50 and p["trades"] >= 10 and p["brier_gain"] > 0
                                                 and (p["net_mean_bps"] or 0) > 0 for p in per_pair.values()),
    }
    return {"n": len(rows), "days": int(rows.date.nunique()), "trades": int(trades.sum()),
            "accuracy": float(100 * np.mean((rows.prob_up >= .5) == y)), "brier": float(np.mean((rows.prob_up - y) ** 2)),
            "brier_gain_ci": probability_ci, "net_mean_ci_bps": cost_ci,
            "net_mean_bps": float(rows.net_bps.mean()) if trades.any() else None, "stress_mean_bps": stress,
            "drawdown_pct": dd, "calibration_error_pct": reliability["calibration_error_pct"],
            "net_return_pct": float(100 * (equity[-1] - 1)), "per_pair": per_pair,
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
