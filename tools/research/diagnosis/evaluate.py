"""Step 4/5 of docs/prediction-diagnosis.md: does the CURRENT Chart Model recipe beat simple baselines, is "the
opposite works" real, and does calibration + a frozen WAIT threshold help?

RECONSTRUCTED historical walk-forward evidence (not forward evidence): the serving recipe (features, the active
model's LightGBM settings, 300 rounds) is refitted on all rows whose outcome was known before each quarterly test
block and predicts that block. Every comparison uses the same eligible rows: legacy-trainable, exact next bar
(no gap), final target, rollover band excluded, flat closes excluded (legacy meaning of a flat: no direction).

Calibration: Platt scaling fitted ONLY on the out-of-sample forecasts of earlier blocks, applied to the next block.
WAIT threshold: chosen on the first half of the test blocks (validation), frozen, then reported on the second half.

Usage: .venv\\Scripts\\python tools/research/diagnosis/evaluate.py 15m 1h 1d
Writes docs/diagnosis/evaluate_<interval>.json; the forecasts go to models/research/diagnosis/oos_<interval>.csv.gz.
"""
import json
import sys
import time
from datetime import datetime, timezone

import lightgbm as lgb
import numpy as np
import pandas as pd

from common import (COSTS_BPS, FEATURES, OUT, TICKERS, active_params, block_ci, classification, fingerprint, load,
                    log_loss, platt_apply, platt_fit, reliability)

TEST_FROM = {"15m": "2024-07-01", "1h": "2020-01-01", "1d": "2016-01-01"}
ROUNDS = 300
MIN_CAL_ROWS = 2000
MARGINS = [0.0, 0.01, 0.02, 0.03, 0.04, 0.05]
OOS_DIR = OUT.parents[1] / "models" / "research" / "diagnosis"


def quarter_blocks(dates: pd.Series, start: str) -> list[tuple[str, str]]:
    days = sorted(d for d in dates.unique() if str(d) >= start)
    q = pd.PeriodIndex(pd.to_datetime(days), freq="Q")
    out = []
    for period in q.unique():
        member = [str(d) for d, p in zip(days, q) if p == period]
        out.append((member[0], member[-1]))
    return out


def walk_forward(df: pd.DataFrame, interval: str, params: dict, log=print) -> pd.DataFrame:
    params = {**params, "seed": 1729, "deterministic": True, "force_col_wise": True, "num_threads": 6, "verbose": -1}
    train_rows = df[df.legacy]  # exactly what the legacy loader trains on (including its gap/unfinished labels)
    df = df.assign(date_s=df.date.astype(str))
    train_rows = train_rows.assign(date_s=train_rows.date.astype(str))
    preds = []
    for i, (first, last) in enumerate(quarter_blocks(df[df.eligible].date_s, TEST_FROM[interval])):
        test = df[df.eligible & (df.date_s >= first) & (df.date_s <= last)]
        if test.empty:
            continue
        start = int(test.available_ts.min())
        # Purge: only rows whose label was already final when the block's first decision was made.
        train = train_rows[(train_rows.target_avail < start) & (train_rows.date_s < first)]
        t0 = time.time()
        model = lgb.train(params, lgb.Dataset(train[FEATURES], train.label), ROUNDS)
        p = model.predict(test[FEATURES])
        out = test[["symbol", "ts", "available_ts", "date_s", "label", "next_ret", "ret_1"]].copy()
        out["p"] = p
        out["block"] = i
        # Baselines estimated from the same training rows only.
        prior = train.groupby("symbol").label.mean()
        out["base_rate"] = out.symbol.map(prior)
        sign = np.sign(train.ret_1)
        cond = train.assign(s=sign).groupby(["symbol", "s"]).label.mean()
        out["cond_rate"] = [cond.get((s, np.sign(r)), prior[s]) for s, r in zip(out.symbol, out.ret_1)]
        preds.append(out)
        log(f"  {interval} block {i:>2} {first}..{last}: train {len(train):>7,} test {len(test):>6,} "
            f"({time.time() - t0:.1f}s)")
    oos = pd.concat(preds, ignore_index=True)
    # Calibration from earlier blocks' OOS forecasts only.
    cal = np.full(len(oos), np.nan)
    params_used = {}
    for b in sorted(oos.block.unique()):
        earlier = oos[oos.block < b]
        mask = (oos.block == b).to_numpy()
        if len(earlier) >= MIN_CAL_ROWS:
            c = platt_fit(earlier.label.to_numpy(), earlier.p.to_numpy())
            cal[mask] = platt_apply(oos.p[mask], c)
            params_used[int(b)] = c
    oos["p_cal"] = cal
    return oos, params_used


def summary(rows: pd.DataFrame, prob_cols: dict, direction_cols: dict) -> dict:
    y = rows.label.to_numpy()
    out = {"n": len(rows), "days": int(rows.date_s.nunique()), "up_rate_pct": round(100 * float(y.mean()), 3)}
    for name, col in prob_cols.items():
        p = rows[col].to_numpy()
        rel, ece = reliability(y, p)
        out[name] = {"brier": round(float(np.mean((p - y) ** 2)), 6), "log_loss": round(log_loss(y, p), 6),
                     "ece_pct": round(100 * ece, 3), "reliability": rel,
                     **classification(y, np.where(p > .5, 1, np.where(p < .5, -1, 0)))}
    for name, values in direction_cols.items():
        out[name] = classification(y, values.loc[rows.index].to_numpy())
    # Dependence-aware intervals of daily means.
    daily = rows.assign(
        hit=((rows.p >= .5) == (rows.label == 1)).astype(float),
        d_brier_base=(rows.base_rate - rows.label) ** 2 - (rows.p - rows.label) ** 2,
        d_brier_half=(.5 - rows.label) ** 2 - (rows.p - rows.label) ** 2,
    ).groupby("date_s")
    out["ci95"] = {
        "accuracy_minus_50pct": block_ci(daily.hit.mean() - .5),
        "brier_gain_vs_base_rate": block_ci(daily.d_brier_base.mean()),
        "brier_gain_vs_constant_50": block_ci(daily.d_brier_half.mean()),
    }
    if rows.p_cal.notna().all():
        cal_daily = rows.assign(g=(rows.base_rate - rows.label) ** 2 - (rows.p_cal - rows.label) ** 2).groupby("date_s").g.mean()
        out["ci95"]["calibrated_brier_gain_vs_base_rate"] = block_ci(cal_daily)
    return out


def signal_stats(rows: pd.DataFrame, col: str, margin: float) -> dict:
    p = rows[col].to_numpy()
    take = np.abs(p - .5) >= margin if margin > 0 else p != .5
    side = np.where(p >= .5, 1, -1)
    gross = side * rows.next_ret.to_numpy() * 1e4
    cost = rows.symbol.map(COSTS_BPS).to_numpy()
    t = rows[take].assign(hit=(side[take] == np.where(rows.label[take] == 1, 1, -1)).astype(float),
                          net=gross[take] - cost[take], gross=gross[take], stress=gross[take] - 2 * cost[take])
    res = {"margin": margin, "signals": int(take.sum()), "coverage_pct": round(100 * float(take.mean()), 3)}
    if len(t):
        daily = t.groupby("date_s")
        res.update({"accuracy_pct": round(100 * float(t.hit.mean()), 3),
                    "accuracy_ci95_daily": block_ci(daily.hit.mean()),
                    "gross_mean_bps": round(float(t.gross.mean()), 3),
                    "net_mean_bps": round(float(t.net.mean()), 3), "stress_mean_bps": round(float(t.stress.mean()), 3),
                    "net_ci95_daily_bps": block_ci(daily.net.mean())})
    return res


def choose_margin(validation: pd.DataFrame) -> tuple[float | None, list[dict]]:
    """The smallest margin whose validation signals show accuracy AND net-after-cost lower 95% bounds above zero.
    None means NO EDGE: the WAIT state for every forecast."""
    table = [signal_stats(validation, "p_cal", m) for m in MARGINS]
    for row in table:
        acc, net = row.get("accuracy_ci95_daily"), row.get("net_ci95_daily_bps")
        if row["signals"] >= 100 and acc and acc[0] > .5 and net and net[0] > 0:
            return row["margin"], table
    return None, table


def run(interval: str) -> dict:
    t0 = time.time()
    df, audit = load(interval)
    params, name = active_params(interval)
    print(f"{interval}: serving model {name}; params {params}")
    print("audit", audit)
    oos, calibrators = walk_forward(df, interval, params)
    oos = oos[~(oos.next_ret == 0)]  # flats already excluded by the legacy label; kept explicit
    oos["p_inv"] = 1 - oos.p
    oos["half"] = .5
    probs = {"model_raw": "p", "inverted_raw_diagnostic": "p_inv", "constant_50": "half",
             "pair_base_rate_prior": "base_rate", "sign_conditional_rate_prior": "cond_rate"}
    dirs = {"momentum_sign_ret1": np.sign(oos.ret_1), "mean_reversion_sign_ret1": -np.sign(oos.ret_1)}
    calibrated = oos[oos.p_cal.notna()]
    probs_cal = {**probs, "model_calibrated": "p_cal"}
    result = {
        "interval": interval, "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "serving_model": name, "params": params, "rounds": ROUNDS, "audit": audit,
        "data_fingerprint": fingerprint(df[df.eligible], ["symbol", "ts", "open", "high", "low", "close", "label"]),
        "evidence_type": "reconstructed walk-forward (historical; NOT prospective forward evidence)",
        "test_from": TEST_FROM[interval], "blocks": int(oos.block.nunique()),
        "overall": summary(oos, probs, dirs),
        "calibrated_rows": summary(calibrated, probs_cal, dirs) if len(calibrated) else None,
        "per_pair": {s: summary(g, probs, dirs) for s, g in oos.groupby("symbol")},
        "per_year": {str(y): summary(g, probs, dirs) for y, g in oos.groupby(oos.date_s.str[:4])},
        "calibrators": {str(k): v for k, v in calibrators.items()},
    }
    # WAIT threshold: choose on validation (first half of calibrated blocks), freeze, test on the second half.
    blocks = sorted(calibrated.block.unique())
    split = blocks[len(blocks) // 2]
    validation, test = calibrated[calibrated.block < split], calibrated[calibrated.block >= split]
    margin, table = choose_margin(validation)
    result["wait_rule"] = {
        "validation": {"from": validation.date_s.min(), "until": validation.date_s.max(), "table": table},
        "frozen_margin": margin,
        "decision": "NO EDGE: WAIT on every forecast" if margin is None else f"signal when |p_cal-0.5| >= {margin}",
        "test": {"from": test.date_s.min(), "until": test.date_s.max(),
                 "at_frozen_margin": signal_stats(test, "p_cal", margin) if margin is not None else
                 {"signals": 0, "coverage_pct": 0.0},
                 "raw_model_055_rule_for_reference": signal_stats(test, "p", .05),
                 "calibrated_by_margin_for_reference": [signal_stats(test, "p_cal", m) for m in MARGINS]},
    }
    # Every out-of-sample forecast (large, git-ignored): models/research/diagnosis/oos_<interval>.csv.gz
    OOS_DIR.mkdir(parents=True, exist_ok=True)
    oos.to_csv(OOS_DIR / f"oos_{interval}.csv.gz", index=False, compression="gzip")
    result["seconds"] = round(time.time() - t0, 1)
    (OUT / f"evaluate_{interval}.json").write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    return result


def brief(r: dict) -> None:
    o = r["overall"]
    print(f"\n== {r['interval']} n={o['n']:,} days={o['days']} up={o['up_rate_pct']}% blocks={r['blocks']}")
    for k in ("model_raw", "inverted_raw_diagnostic", "constant_50", "pair_base_rate_prior", "sign_conditional_rate_prior"):
        m = o[k]
        print(f"  {k:<30} brier {m['brier']:.5f} logloss {m['log_loss']:.5f} ece {m['ece_pct']:.2f} "
              f"acc {m['accuracy_pct']} bal {m['balanced_accuracy_pct']} precUP {m['precision_up_pct']} "
              f"precDN {m['precision_down_pct']} cov {m['coverage_pct']}")
    for k in ("momentum_sign_ret1", "mean_reversion_sign_ret1"):
        m = o[k]
        print(f"  {k:<30} acc {m['accuracy_pct']} bal {m['balanced_accuracy_pct']} precUP {m['precision_up_pct']} "
              f"precDN {m['precision_down_pct']} cov {m['coverage_pct']}")
    print("  ci95", o["ci95"])
    c = r["calibrated_rows"]
    if c:
        print(f"  calibrated rows n={c['n']}: raw brier {c['model_raw']['brier']:.5f} cal {c['model_calibrated']['brier']:.5f} "
              f"base {c['pair_base_rate_prior']['brier']:.5f}; ece raw {c['model_raw']['ece_pct']} cal {c['model_calibrated']['ece_pct']}"
              f"; ci {c['ci95'].get('calibrated_brier_gain_vs_base_rate')}")
    for s, m in r["per_pair"].items():
        print(f"  {s}: acc {m['model_raw']['accuracy_pct']} brier {m['model_raw']['brier']:.5f} base {m['pair_base_rate_prior']['brier']:.5f} ci_acc {m['ci95']['accuracy_minus_50pct']}")
    for y, m in r["per_year"].items():
        print(f"  {y}: n {m['n']} acc {m['model_raw']['accuracy_pct']} ci_acc {m['ci95']['accuracy_minus_50pct']} brier_gain_base {m['ci95']['brier_gain_vs_base_rate']}")
    w = r["wait_rule"]
    print("  WAIT:", w["decision"], "| test:", w["test"]["at_frozen_margin"])
    print("  raw 0.55 rule on test:", w["test"]["raw_model_055_rule_for_reference"])


if __name__ == "__main__":
    for iv in sys.argv[1:] or ["15m", "1h", "1d"]:
        brief(run(iv))
