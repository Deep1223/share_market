"""Reproducible, cost-aware research with chronological selection/calibration/holdout separation.

Run: python -m app.research --interval 1h
Reads stored candles only; reports and model artifacts go to models/research. No broker calls or
production-model activation. Repeated data/configuration returns the existing completed experiment.
"""
import argparse
import hashlib
import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from .config import DB_PATH, MODELS_DIR, TICKERS
from .features import FEATURES
from . import chart_patterns, higher_timeframe, research_features
from .chart_patterns import PATTERNS
from .higher_timeframe import HIGHER
from .research_features import CONTEXT, MICRO, MINUTES, VERSION, prepare
from .train import calibration

DIRECTORY = MODELS_DIR / "research"
PROTOCOL = "chronological-4-block-cost-target-v3-joint-1h"
DEFAULT_COSTS = {"XAUUSD": 3.0, "EURUSD": 2.0, "GBPUSD": 2.5}  # assumed round trip, basis points
PARAMS = dict(objective="binary", learning_rate=.035, num_leaves=15, min_data_in_leaf=100,
              lambda_l2=8., verbosity=-1, seed=1729, deterministic=True, force_col_wise=True, num_threads=2)
ROUNDS = 120
_thread_lock = threading.Lock()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def validate_config(interval="1h", costs=None, max_days=1260) -> dict:
    if interval not in MINUTES:
        raise ValueError("Choose 15m, 1h or 1d")
    costs = DEFAULT_COSTS.copy() if costs is None else costs
    if set(costs) != set(TICKERS) or any(not np.isfinite(v) or v < 0 or v > 100 for v in costs.values()):
        raise ValueError("Supply all three round-trip costs between 0 and 100 basis points.")
    if not 250 <= max_days <= 5000:
        raise ValueError("History must be between 250 and 5000 market days.")
    return {"interval": interval, "costs_bps": {s: float(costs[s]) for s in TICKERS}, "max_days": int(max_days)}


def read_candles(interval: str) -> pd.DataFrame:
    # Unlike the application connection, this does not create/migrate databases or start feeds.
    if not DB_PATH.is_file():
        raise ValueError("No stored market database. Import MetaTrader 5 history first.")
    with sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True, timeout=30) as conn:
        return pd.read_sql("SELECT symbol, ts, open, high, low, close, volume FROM candles "
                           "WHERE interval = ? AND symbol IN (?,?,?) ORDER BY symbol, ts", conn,
                           params=(interval, *TICKERS))


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(value, allow_nan=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def run_lock(lock_path: Path | None = None):
    """OS-held lock also works across CLI/server processes and releases on a crash."""
    lock_path = lock_path or DIRECTORY / "worker.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    try:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("An experiment is already running. Wait for it to finish.") from exc
        yield
    finally:
        handle.close()


def records() -> list[dict]:
    result = []
    for path in DIRECTORY.glob("*/report.json"):
        try:
            result.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(result, key=lambda row: row["created_at"], reverse=True)


def _partition(rows: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], dict]:
    days = np.array(sorted(rows.date.unique()))
    if len(days) < 200:
        raise ValueError(f"Need at least 200 usable market days; found {len(days)}.")
    boundaries = [0, int(len(days) * .55), int(len(days) * .70), int(len(days) * .85), len(days)]
    blocks, summary = {}, {}
    names = ["fit", "selection", "calibration", "holdout"]
    for i, name in enumerate(names):
        selected = rows[rows.date.isin(days[boundaries[i]:boundaries[i + 1]])].copy()
        before = len(selected)
        if i < 3:
            # Purge using outcome availability, not a guessed number of rows. All pairs share cutoffs.
            cutoff = int(rows[rows.date == days[boundaries[i + 1]]].available_ts.min())
            selected = selected[selected.label_end_ts < cutoff]
        if len(selected) < 60 or selected.symbol.nunique() != len(TICKERS):
            raise ValueError(f"Insufficient coverage across all three pairs in {name}.")
        blocks[name] = selected
        summary[name] = {"from": str(selected.date.min()), "until": str(selected.date.max()),
                         "rows": len(selected), "days": int(selected.date.nunique()), "purged": before - len(selected)}
    return blocks, summary


def _fit(rows, features, objective="binary", alpha=None, sample_weight=None):
    options = {**PARAMS, "objective": objective}
    if alpha is not None:
        options["alpha"] = alpha
    target = rows.label if objective == "binary" else rows.next_ret
    if sample_weight is not None:
        sample_weight = np.asarray(sample_weight, dtype=float)
        if sample_weight.shape != (len(rows),) or not np.isfinite(sample_weight).all() \
                or (sample_weight < 0).any() or sample_weight.sum() <= 0:
            raise ValueError('Training weights must be finite, non-negative, aligned and have positive mass')
    return lgb.train(options, lgb.Dataset(rows[features], label=target, weight=sample_weight), num_boost_round=ROUNDS)


def fit_calibrator(y, probabilities) -> dict:
    """Regularized monotone Platt scaling on its own chronological block; no sklearn dependency."""
    y = np.asarray(y, dtype=float)
    p = np.clip(np.asarray(probabilities, dtype=float), 1e-6, 1 - 1e-6)
    if len(y) < 60 or len(np.unique(y)) < 2:
        return {"slope": 1., "intercept": 0., "fitted": False}
    x = np.column_stack([np.log(p / (1 - p)), np.ones(len(p))])
    beta = np.array([1., 0.])
    for _ in range(60):
        estimated = 1 / (1 + np.exp(-np.clip(x @ beta, -30, 30)))
        penalty = np.array([.01, .001])
        gradient = x.T @ (estimated - y) / len(y) + penalty * beta
        hessian = (x.T * (estimated * (1 - estimated))) @ x / len(y) + np.diag(penalty)
        delta = np.linalg.solve(hessian, gradient)
        beta -= .5 * delta
        beta[0] = np.clip(beta[0], 0, 10)
        beta[1] = np.clip(beta[1], -10, 10)
        if np.linalg.norm(delta) < 1e-7:
            break
    return {"slope": float(beta[0]), "intercept": float(beta[1]), "fitted": True}


def calibrated(probabilities, parameters):
    p = np.clip(np.asarray(probabilities, dtype=float), 1e-6, 1 - 1e-6)
    score = parameters["slope"] * np.log(p / (1 - p)) + parameters["intercept"]
    return 1 / (1 + np.exp(-np.clip(score, -30, 30)))


def block_interval(values: pd.Series, samples=600) -> list[float] | None:
    """Moving-block bootstrap over daily values, retaining within-day cross-pair dependence."""
    values = values.to_numpy(dtype=float)
    if len(values) < 20:
        return None
    rng = np.random.default_rng(1729)
    width = min(5, len(values))
    starts = rng.integers(0, len(values), size=(samples, int(np.ceil(len(values) / width))))
    indices = (starts[:, :, None] + np.arange(width)) % len(values)
    means = values[indices.reshape(samples, -1)[:, :len(values)]].mean(axis=1)
    return [float(x) for x in np.quantile(means, [.025, .975])]


def metrics(rows, p, prior, costs) -> dict:
    y, p = rows.label.to_numpy(), np.asarray(p)
    confident = np.abs(p - .5) >= .05  # fixed before the final test; never tune on holdout
    signed = np.where(p >= .5, 1, -1) * rows.next_ret.to_numpy() * 10000
    cost = rows.symbol.map(costs).to_numpy()
    traded = rows[["date", "available_ts"]].copy()
    traded["net"] = np.where(confident, signed - cost, 0.)
    # Fixed equal capital per pair at each decision timestamp; no leveraged sequential compounding.
    path = traded.groupby("available_ts").net.mean().div(10000).clip(lower=-.999)
    equity = np.r_[1., np.cumprod(1 + path.to_numpy())]
    drawdown = 1 - equity / np.maximum.accumulate(equity)
    daily = traded.assign(cost_trade=np.where(confident, signed - cost, np.nan)).groupby("date").cost_trade.mean().dropna()
    brier = float(np.mean((p - y) ** 2))
    baseline = float(np.mean((prior - y) ** 2))
    loss_gain = pd.Series((prior - y) ** 2 - (p - y) ** 2, index=rows.index).groupby(rows.date).mean()
    return {
        "n": len(rows), "days": int(rows.date.nunique()), "accuracy": float(100 * np.mean((p >= .5) == y)),
        "flat_share": float(100 * np.mean(rows.next_ret == 0)), "brier": brier, "baseline_brier": baseline,
        "brier_skill": float(1 - brier / baseline) if baseline > 0 else 0.,
        "brier_gain_ci": block_interval(loss_gain),
        "log_loss": float(-np.mean(y * np.log(np.clip(p, 1e-8, 1)) + (1 - y) * np.log(np.clip(1 - p, 1e-8, 1)))),
        "trades": int(confident.sum()), "coverage": float(100 * confident.mean()),
        "net_mean_bps": float(np.mean((signed - cost)[confident])) if confident.any() else None,
        "net_daily_mean_ci_bps": block_interval(daily), "net_return_pct": float(100 * (equity[-1] - 1)),
        "max_drawdown_pct": float(100 * drawdown.max()),
        "double_cost_mean_bps": float(np.mean((signed - 2 * cost)[confident])) if confident.any() else None,
        "win_rate": float(100 * np.mean((signed - cost)[confident] > 0)) if confident.any() else None,
        **calibration(y, p),
    }


def assess(result: dict, reused_holdout: bool) -> dict:
    m = result["holdout"]
    checks = {
        "fresh_holdout": not reused_holdout,
        "enough_days": m["days"] >= 30,
        "enough_trades": m["trades"] >= 100,
        "probability_edge": m["brier_gain_ci"] is not None and m["brier_gain_ci"][0] > 0,
        "cost_edge": m["net_daily_mean_ci_bps"] is not None and m["net_daily_mean_ci_bps"][0] > 0,
        "cost_stress": m["double_cost_mean_bps"] is not None and m["double_cost_mean_bps"] > 0,
        "calibration": m["calibration_error_pct"] is not None and m["calibration_error_pct"] <= 5,
        "all_pairs": all(v["brier_skill"] > 0 and (v["net_mean_bps"] or 0) > 0 for v in result["per_symbol"].values()),
    }
    return {"state": "paper_candidate" if all(checks.values()) else "edge_not_established", "checks": checks,
            "message": "Passed historical screening; forward paper evidence is still required." if all(checks.values())
            else "Historical evidence does not meet every screening criterion. Keep collecting evidence."}


def experiment(raw: pd.DataFrame, config: dict, directory: Path, progress=lambda _: None,
               previous=None, now_ms=None) -> dict:
    progress("Validating candles and building point-in-time features")
    frame, audit = prepare(raw, config["interval"], now_ms)
    if set(frame.symbol.unique()) != set(TICKERS):
        raise ValueError("History is required for XAUUSD, EURUSD and GBPUSD.")
    dates = sorted(frame.date.unique())[-config["max_days"]:]
    frame = frame[frame.date.isin(dates)]
    rows = frame.dropna(subset=["label", "label_end_ts", "ret_12", "volatility_12", "ret_96"])
    blocks, split = _partition(rows)
    environment = {"lightgbm": lgb.__version__, "pandas": pd.__version__, "numpy": np.__version__}
    code_hash = hashlib.sha256(Path(__file__).read_bytes() + Path(research_features.__file__).read_bytes()
                               + Path(chart_patterns.__file__).read_bytes()
                               + Path(higher_timeframe.__file__).read_bytes()
                               + Path(__file__).with_name('cost_target.py').read_bytes()).hexdigest()
    # Include derived features: revisions to warm-up history can change them even outside the capped date range.
    digest = hashlib.sha256(pd.util.hash_pandas_object(frame[["symbol", "ts", "open", "high", "low", "close", "volume",
                                                            "available_ts", "label_end_ts", "next_ret"] + FEATURES + CONTEXT + MICRO + PATTERNS + HIGHER], index=False).values.tobytes())
    digest.update(json.dumps({"config": config, "version": VERSION, "protocol": PROTOCOL,
                              "params": PARAMS, "rounds": ROUNDS, "environment": environment, "code_hash": code_hash}, sort_keys=True).encode())
    fingerprint = digest.hexdigest()
    for record in previous or []:
        if record.get("status") == "completed" and record.get("report", {}).get("fingerprint") == fingerprint:
            return {"reused_run": record["id"]}
    candidates = []
    # Chart patterns and the higher timeframe are kept only when they beat the simpler candidates on the selection
    # period. The daily rows have no higher timeframe, so that candidate is only compared on 15m and 1h.
    families = [("candle_baseline", FEATURES), ("pair_context", FEATURES + CONTEXT),
                ("chart_patterns", FEATURES + CONTEXT + PATTERNS)]
    if config["interval"] != "1d":
        families.append(("higher_timeframe", FEATURES + CONTEXT + HIGHER))
    if config["interval"] == "1h":
        families.append(("market_context", FEATURES + CONTEXT + HIGHER + MICRO))
    for name, features in families:
        progress(f"Comparing {name} on the selection period")
        model = _fit(blocks["fit"], features)
        p = model.predict(blocks["selection"][features])
        candidates.append({"name": name, "features": list(features),
                           "selection_brier": float(np.mean((p - blocks["selection"].label) ** 2))})
    chosen = min(candidates, key=lambda item: item["selection_brier"])
    features = chosen["features"]
    progress("Fitting chosen model and separate probability calibration")
    training = pd.concat([blocks["fit"], blocks["selection"]])
    model = _fit(training, features)
    cal = fit_calibrator(blocks["calibration"].label, model.predict(blocks["calibration"][features]))
    prior = float(training.label.mean())
    test = blocks["holdout"]
    raw_p = model.predict(test[features])
    p = calibrated(raw_p, cal)
    progress("Evaluating locked holdout, costs and uncertainty")
    report = {"protocol": PROTOCOL, "feature_version": VERSION, "fingerprint": fingerprint,
              "environment": environment, "code_hash": code_hash, "training_params": PARAMS, "rounds": ROUNDS,
              "audit": audit, "split": split, "candidates": candidates, "selected": chosen["name"],
              "calibrator": cal, "prior_up": prior, "features": features,
              "holdout": metrics(test, p, prior, config["costs_bps"]),
              "uncalibrated_brier": float(np.mean((raw_p - test.label) ** 2)), "per_symbol": {}}
    for symbol in TICKERS:
        mask = test.symbol == symbol
        report["per_symbol"][symbol] = metrics(test[mask], p[mask.to_numpy()], prior, config["costs_bps"])
    report["per_period"] = []
    for days in np.array_split(sorted(test.date.unique()), 3):
        mask = test.date.isin(days)
        report["per_period"].append({"from": str(days[0]), "until": str(days[-1]),
                                     **metrics(test[mask], p[mask.to_numpy()], prior, config["costs_bps"])})
    overlap = any(r.get("status") == "completed" and r.get("config", {}).get("interval") == config["interval"]
                  and r["report"]["split"]["holdout"]["until"] >= split["holdout"]["from"]
                  and r["report"]["split"]["holdout"]["from"] <= split["holdout"]["until"] for r in previous or [])
    report["screening"] = assess(report, overlap)
    progress("Training and checking downside / median / upside forecasts")
    quantile_models = [_fit(training, features, "quantile", alpha) for alpha in (.1, .5, .9)]
    quantiles = np.sort(np.column_stack([m.predict(test[features]) for m in quantile_models]), axis=1)
    returns = test.next_ret.to_numpy()
    report["range_quality"] = {
        "nominal_coverage": 80., "observed_coverage": float(100 * np.mean((returns >= quantiles[:, 0]) & (returns <= quantiles[:, 2]))),
        "median_absolute_error_bps": float(10000 * np.mean(np.abs(returns - quantiles[:, 1]))),
        "mean_pinball_loss": float(np.mean([np.mean(np.maximum(a * (returns - quantiles[:, i]), (a - 1) * (returns - quantiles[:, i]))) for i, a in enumerate((.1, .5, .9))])),
    }
    directory.mkdir(parents=True, exist_ok=True)
    from . import cost_target
    if config["interval"] == "1h":
        report["cost_target"], _ = cost_target.fit_joint(
            training, blocks["calibration"], features, config["costs_bps"], directory, test)
        progress("Running purged rolling three-class development screen")
        from . import three_class
        report["rolling_joint"] = three_class.rolling_evaluate(
            rows, features, config["costs_bps"], outer_folds=4 if rows.date.nunique() < 500 else 8, progress=progress)
    else:
        report["cost_target"], _ = cost_target.fit(
            training, blocks["calibration"], features, config["costs_bps"], directory, test)
    model.save_model(str(directory / "direction.txt"))
    for name, q in zip(("q10", "q50", "q90"), quantile_models):
        q.save_model(str(directory / f"{name}.txt"))
    report["model_trained_until"] = str(training.date.max())
    report["calibration_until"] = split["calibration"]["until"]
    # The exact tested model is retained. These snapshots are research forecasts, never trade orders.
    latest = frame.groupby("symbol", sort=True).tail(1)
    current_p = calibrated(model.predict(latest[features]), cal)
    current_q = np.sort(np.column_stack([m.predict(latest[features]) for m in quantile_models]), axis=1)
    report["forecasts"] = []
    for i, row in enumerate(latest.itertuples()):
        report["forecasts"].append({"symbol": row.symbol, "as_of": int(row.available_ts), "last_price": float(row.close),
                                    "prob_up": float(current_p[i]), "return_quantiles_pct": (100 * current_q[i]).tolist(),
                                    "price_quantiles": (row.close * (1 + current_q[i])).tolist(),
                                    "status": "research_only"})
    report["limitations"] = [
        "Historical simulation uses close-to-close fills and fixed assumed round-trip costs, not executable bid/ask quotes.",
        "Daily blocks preserve same-day pair dependence; confidence intervals remain approximate under market changes.",
        "Quantile ranges are estimates; the observed holdout coverage above may differ from their nominal 80% coverage.",
        "Saved forecasts use the exact pre-holdout model, not a model refitted on the test. Inspect training and as-of dates.",
        "No model is promoted and no order is sent. Historical screening does not establish live profitability.",
    ]
    return report


def execute(config: dict, run_id=None) -> dict:
    with run_lock():
        run_id = run_id or uuid.uuid4().hex
        directory = DIRECTORY / run_id
        state = {"id": run_id, "created_at": utc_now(), "status": "running", "config": config, "stage": "Loading stored history"}
        previous = records()
        _write(directory / "report.json", state)
        def progress(stage):
            state["stage"] = stage
            _write(directory / "report.json", state)
        try:
            result = experiment(read_candles(config["interval"]), config, directory, progress, previous)
            state.update(status="reused" if "reused_run" in result else "completed", report=result,
                         finished_at=utc_now(), stage="Finished")
        except Exception as exc:
            state.update(status="failed", error=f"{type(exc).__name__}: {exc}", finished_at=utc_now(), stage="Stopped")
        _write(directory / "report.json", state)
        return state


def start(config: dict) -> dict:
    if not _thread_lock.acquire(blocking=False):
        raise ValueError("An experiment is already running. Wait for it to finish.")
    try:
        run_id = uuid.uuid4().hex
        queued = {"id": run_id, "created_at": utc_now(), "status": "queued", "config": config, "stage": "Queued"}
        with run_lock():
            _write(DIRECTORY / run_id / "report.json", queued)
        def work():
            try:
                execute(config, run_id)
            except Exception as exc:
                _write(DIRECTORY / run_id / "report.json", {**queued, "status": "failed", "stage": "Stopped",
                                                           "error": str(exc), "finished_at": utc_now()})
            finally:
                _thread_lock.release()
        threading.Thread(target=work, daemon=True, name="prediction_lab").start()
        return {"id": run_id, "status": "queued"}
    except Exception:
        _thread_lock.release()
        raise


def view(interval="1h") -> dict:
    history = records()
    running = next((r for r in history if r["status"] in ("running", "queued")), None)
    if running and not _thread_lock.locked():
        try:
            with run_lock():
                running = {**running, "status": "interrupted", "stage": "Worker stopped; start a new experiment"}
                history = [running if r["id"] == running["id"] else r for r in history]
        except ValueError:
            pass
    return {"defaults": validate_config(interval), "running": running if running and running["status"] in ("running", "queued") else None,
            "latest": next((r for r in history if r["status"] == "completed" and r["config"]["interval"] == interval), None),
            "history": [{k: r.get(k) for k in ("id", "created_at", "finished_at", "status", "stage", "config", "error")}
                        for r in history[:20]]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", default="1h", choices=list(MINUTES))
    parser.add_argument("--max-days", type=int, default=1260)
    args = parser.parse_args()
    outcome = execute(validate_config(args.interval, max_days=args.max_days))
    print(json.dumps({k: outcome.get(k) for k in ("id", "status", "error")}, indent=2))
    raise SystemExit(1 if outcome["status"] == "failed" else 0)
