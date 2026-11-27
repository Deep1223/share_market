"""Frozen, cost-aware hourly paper challengers. Never promotes a model or sends an order."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import research, trade_filter
from .config import MODELS_DIR, TICKERS

DIRECTORY = MODELS_DIR / "profit_filter"
PROTOCOL = "hourly-profit-paper-v1"
HOUR = trade_filter.HOUR
BASE = ["chart", "confidence", "range_bps", "p_big", "width_bps", "cost_bps"]
CONTEXT = ["d1_ret_1", "d1_ret_5", "d1_ema_21", "since_d1_close", "london_session",
           "new_york_session", "session_overlap", "volatility_ratio", "trend_strength"]
VARIANTS = {"profit": BASE, "context": BASE + CONTEXT}
BASE_MODELS = ("chart", "range", "big", "low", "high", "range_meta")
SIDES = {"buy": 1, "sell": -1}
RISK_FRACTION = .001  # modeled stop loss: at most 0.1% of capital per pair
MAX_WEIGHT = 1 / len(TICKERS)  # all three correlated dollar pairs together have no leverage
MIN_SELECTION_TRADES = 100
MIN_SELECTION_DAYS = 30
_cache = {}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def weight(stop_bps):
    return np.minimum(MAX_WEIGHT, RISK_FRACTION * 10000 / np.maximum(stop_bps, 1e-6))


def prepare_features(base, rows):
    out = trade_filter.features(base, rows)
    for column in CONTEXT + ["label_end_ts"]:
        out[column] = rows[column]
    # Range estimates determine the loss budget, never the direction of a trade.
    out["buy_stop_bps"] = np.maximum.reduce([out.range_bps.to_numpy() * .5,
                                             -out.low.to_numpy() * 10000, out.cost_bps.to_numpy() * 2])
    out["sell_stop_bps"] = np.maximum.reduce([out.range_bps.to_numpy() * .5,
                                              out.high.to_numpy() * 10000, out.cost_bps.to_numpy() * 2])
    return out


def targets(rows, raw):
    """One-hour exit or adverse stop. OHLC stop fills are estimates, including opening gaps."""
    out = rows.copy()
    future = raw.set_index(["symbol", "ts"]).reindex(
        pd.MultiIndex.from_arrays([out.symbol, out.ts + HOUR]))
    for side, sign in SIDES.items():
        stop = out.close.to_numpy() * (1 - sign * out[side + "_stop_bps"].to_numpy() / 10000)
        hit = future.low.to_numpy() <= stop if sign == 1 else future.high.to_numpy() >= stop
        gap_fill = np.minimum(stop, future.open.to_numpy()) if sign == 1 else np.maximum(stop, future.open.to_numpy())
        exit_price = np.where(hit, gap_fill, future.close.to_numpy())
        out[side + "_gross"] = sign * (exit_price / out.close.to_numpy() - 1) * 10000
    return out


def fit_heads(training, calibration, columns):
    """P(win), conditional average win and conditional average loss, separately for each side."""
    models, scales = {}, {}
    for side in SIDES:
        target = side + "_gross"
        part = training.assign(win=(training[target] > 0).astype(int), magnitude=training[target].abs())
        if min((part.win == 0).sum(), (part.win == 1).sum()) < 100:
            raise ValueError("Too few wins/losses for conditional payoff fitting")
        for head, selected, label, objective in (
                ("p", part, "win", "binary"), ("gain", part[part.win == 1], "magnitude", "regression"),
                ("loss", part[part.win == 0], "magnitude", "regression")):
            models[side + "_" + head] = trade_filter.fit(selected, columns, label, objective,
                                                        num_leaves=5, min_data_in_leaf=250)
        probability = models[side + "_p"].predict(calibration[columns], num_threads=2)
        scales[side] = research.fit_calibrator((calibration[target] > 0).astype(int), probability)
    return models, scales


def predict(models, scales, columns, rows):
    result = {}
    for side in SIDES:
        p = research.calibrated(models[side + "_p"].predict(rows[columns], num_threads=2), scales[side])
        gain = np.maximum(0, models[side + "_gain"].predict(rows[columns], num_threads=2))
        loss = np.maximum(0, models[side + "_loss"].predict(rows[columns], num_threads=2))
        result[side] = {"probability": p, "gain_bps": gain, "loss_bps": loss,
                        "expected_gross_bps": p * gain - (1 - p) * loss}
    return result


def proposal(row, prediction, cost):
    """Fixed positive-expectancy rule with doubled-cost margin; no percentile or trade quota."""
    side = max(SIDES, key=lambda s: prediction[s]["expected_gross_bps"])
    values = {k: float(v) for k, v in prediction[side].items()}
    stop = float(row[side + "_stop_bps"])
    numbers = [cost, stop, row["range_bps"], *values.values()]
    valid = all(np.isfinite(x) for x in numbers) and cost >= 0 and 0 < stop < 10000
    selected = valid and values["expected_gross_bps"] > 2 * cost and row["range_bps"] > 2 * cost
    return {"side": side, **values, "expected_net_bps": values["expected_gross_bps"] - cost,
            "stress_expected_net_bps": values["expected_gross_bps"] - 2 * cost,
            "stop_bps": stop, "weight": float(weight(stop)), "selected": bool(selected)}


def proposals(rows, predictions):
    return pd.DataFrame([proposal(r._asdict(), {s: {k: v[i] for k, v in values.items()}
                                     for s, values in predictions.items()}, r.cost_bps)
                         for i, r in enumerate(rows.itertuples())], index=rows.index)


def statistics(rows):
    """Each pair owns at most one third of capital. Skips retain cash; missing prices stay unknown."""
    taken = rows.action != "WAIT"
    available = rows.net_bps.notna()
    priced = rows.loc[available]
    hourly = priced.groupby("available_ts").portfolio_bps.sum().sort_index()
    equity = (1 + hourly / 10000).cumprod()
    peak = np.maximum.accumulate(np.r_[1., equity.to_numpy()])[1:]
    daily = priced.groupby("date").portfolio_bps.sum()
    trades = rows.loc[taken & available]
    return {"opportunities": len(rows), "trades": int(taken.sum()), "priced": int(available.sum()),
            "unpriced": int((~available).sum()), "mean_net_bps": float(trades.net_bps.mean()) if len(trades) else None,
            "mean_stress_bps": float(trades.stress_bps.mean()) if len(trades) else None,
            "net_win_rate": float((trades.net_bps > 0).mean()) if len(trades) else None,
            "end_inr": float(equity.iloc[-1] * 1000) if len(equity) and available.all() else None,
            "max_drawdown_pct": float(np.max(1 - equity.to_numpy() / peak) * 100) if len(equity) else 0.,
            "daily_mean_ci_bps": research.block_interval(daily) if len(daily) else [None, None],
            "days": int(rows.date.nunique())}


def results(rows, picks, allowed=None):
    out = rows[["symbol", "ts", "available_ts", "date"]].copy()
    take = picks.selected & (rows.symbol.isin(allowed) if allowed is not None else True)
    gross = np.where(picks.side == "buy", rows.buy_gross, rows.sell_gross)
    out["action"] = np.where(take, picks.side.str.upper(), "WAIT")
    out["net_bps"] = np.where(take, gross - rows.cost_bps, 0.)
    out["stress_bps"] = np.where(take, gross - 2 * rows.cost_bps, 0.)
    out["weight"] = picks.weight
    out["portfolio_bps"] = out.net_bps * out.weight
    return out


def selection_policy(rows, picks):
    scored = results(rows, picks)
    pairs, allowed = {}, []
    for symbol in TICKERS:
        part = scored[scored.symbol == symbol]
        trades = part[part.action != "WAIT"]
        daily = (part.stress_bps * part.weight).groupby(part.date).sum()
        ci = research.block_interval(daily) if len(daily) else None
        passed = (len(trades) >= MIN_SELECTION_TRADES and trades.date.nunique() >= MIN_SELECTION_DAYS
                  and ci is not None and ci[0] > 0)
        pairs[symbol] = {"trades": len(trades), "trade_days": int(trades.date.nunique()),
                         "stress_daily_ci_bps": ci, "passed": bool(passed)}
        if passed:
            allowed.append(symbol)
    return {"allowed_pairs": allowed, "pairs": pairs,
            "rule": "Expected gross exceeds doubled costs; positive selection stress lower bound per pair"}


def _load_base(report):
    models = {}
    for name in BASE_MODELS:
        path = trade_filter.DIRECTORY / report["id"] / (name + ".txt")
        if digest(path) != report["checksums"][path.name]:
            raise ValueError("Frozen baseline model checksum mismatch")
        models[name] = lgb.Booster(model_file=str(path))
    return models


def run():
    baseline = trade_filter.latest()
    if baseline is None:
        raise ValueError("Train the existing hourly trade filter first")
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    with research.run_lock(DIRECTORY / "training.lock"):
        raw = research.read_candles("1h")
        now = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)
        raw = raw[(raw.ts >= trade_filter.ms("2017-07-01")) & (raw.ts + HOUR <= now)]
        data_hash = hashlib.sha256(pd.util.hash_pandas_object(raw, index=False).values.tobytes()).hexdigest()
        from . import range_model, research_features, higher_timeframe, chart_patterns, features as candle_features
        source_hash = hashlib.sha256(b"".join(Path(p).read_bytes() for p in
                                    [__file__, trade_filter.__file__, research.__file__, range_model.__file__,
                                     research_features.__file__, higher_timeframe.__file__, chart_patterns.__file__,
                                     candle_features.__file__])).hexdigest()
        ident = hashlib.sha256((data_hash + source_hash + baseline["id"]).encode()).hexdigest()[:24]
        folder = DIRECTORY / ident
        if (folder / "report.json").exists():
            report = load(ident)[0]
            research._write(DIRECTORY / "latest.json", {"id": ident})
            return report
        with TemporaryDirectory(dir=DIRECTORY) as temp:
            staged = Path(temp) / ident
            staged.mkdir()
            plan = {"protocol": PROTOCOL, "baseline_id": baseline["id"], "data_hash": data_hash,
                    "source_hash": source_hash, "training": "2022-2023 earlier-only base predictions",
                    "calibration": "2024-01 through 2024-06", "selection": "2024-07 through 2024-12",
                    "evaluation": "2025+ previously examined history; development comparison only",
                    "variants": VARIANTS, "costs_bps": research.DEFAULT_COSTS,
                    "risk_fraction": RISK_FRACTION, "max_weight": MAX_WEIGHT,
                    "min_selection_trades": MIN_SELECTION_TRADES, "min_selection_days": MIN_SELECTION_DAYS,
                    "forward_min_days": 30, "forward_min_opportunities": 300, "forward_min_trades": 100,
                    "automatic_promotion": False}
            research._write(staged / "plan.json", plan)
            # Persist the preregistration outside temporary staging before any fitting begins.
            research._write(DIRECTORY / "plans" / (ident + ".json"), plan)
            raw.to_csv(staged / "market-snapshot.csv.gz", index=False)
            rows = trade_filter.frame(raw, now).dropna(subset=["next_ret", "label_end_ts", "next_rng"])
            training = []
            for start, end in (("2022-01-01", "2023-01-01"), ("2023-01-01", "2024-01-01")):
                print("Profit experiment: earlier-only base fit", start, flush=True)
                base = trade_filter.fit_base(trade_filter.block(rows, "2018-01-01", start))
                training.append(prepare_features(base, trade_filter.block(rows, start, end)))
            training = targets(pd.concat(training), raw)
            base = _load_base(baseline)
            calibration = targets(prepare_features(base, trade_filter.block(rows, "2024-01-01", "2024-07-01")), raw)
            selection = targets(prepare_features(base, trade_filter.block(rows, "2024-07-01", "2025-01-01")), raw)
            if min(len(p) for p in (training, calibration, selection)) < 500:
                raise ValueError("Insufficient data in the frozen protocol periods")
            for name, model in base.items():
                model.save_model(str(staged / ("base_" + name + ".txt")))
            policies, fitted = {}, {}
            for variant, columns in VARIANTS.items():
                print("Profit experiment: fitting", variant, flush=True)
                models, scales = fit_heads(training, calibration, columns)
                picks = proposals(selection, predict(models, scales, columns, selection))
                policies[variant] = {**selection_policy(selection, picks), "calibrators": scales, "columns": columns}
                fitted[variant] = models
                for name, model in models.items():
                    model.save_model(str(staged / (variant + "_" + name + ".txt")))
            # All fitting and policy decisions have ended before later outcomes are evaluated.
            research._write(staged / "policies.json", policies)
            test = targets(prepare_features(base, rows[rows.available_ts >= trade_filter.ms("2025-01-01")]), raw)
            old = base["range_meta"].predict(test[trade_filter.RANGE], num_threads=2)
            scale = baseline["policies"]["range_meta"]
            probability = research.calibrated(old, scale["calibrator"])
            reference_path = trade_filter.DIRECTORY / baseline["id"] / "predictions.csv.gz"
            if digest(reference_path) != baseline["checksums"][reference_path.name]:
                raise ValueError("Baseline prediction archive checksum mismatch")
            reference = pd.read_csv(reference_path, usecols=["symbol", "ts", "close", "next_ret", "range_meta"])
            matched = reference.merge(test.assign(range_meta=probability), on=["symbol", "ts"],
                                      suffixes=("_old", "_new"), validate="one_to_one")
            if len(matched) != len(reference) or any(not np.allclose(matched[k + "_old"], matched[k + "_new"],
                                                                   atol=1e-8, rtol=1e-7)
                                                   for k in ("close", "next_ret", "range_meta")):
                raise ValueError("Frozen baseline does not reproduce on this market snapshot")
            legacy = pd.DataFrame({"side": np.where(test.long_side == 1, "buy", "sell"),
                                   "selected": probability >= scale["threshold"],
                                   "weight": weight(np.where(test.long_side == 1, test.buy_stop_bps, test.sell_stop_bps))}, index=test.index)
            tables = {"legacy": results(test, legacy), "cash": results(test, legacy.assign(selected=False))}
            diagnostics = {}
            for variant, columns in VARIANTS.items():
                picks = proposals(test, predict(fitted[variant], policies[variant]["calibrators"], columns, test))
                tables[variant] = results(test, picks, policies[variant]["allowed_pairs"])
                diagnostics[variant] = statistics(results(test, picks))
                picks.assign(symbol=test.symbol, ts=test.ts).to_csv(staged / (variant + "-forecasts.csv.gz"), index=False)
            pd.concat([v.assign(method=k) for k, v in tables.items()]).to_csv(staged / "comparison.csv.gz", index=False)
            report = {"id": ident, **plan, "shadow_only": True, "ready_at": now,
                      "last_label_end": int(rows.label_end_ts.max()), "test_from": str(test.date.min()),
                      "test_until": str(test.date.max()), "policies": policies,
                      "legacy_policy": baseline["policies"]["range_meta"],
                      "baseline_matched_rows": len(matched),
                      "results": {k: statistics(v) for k, v in tables.items()},
                      "by_pair": {s: {k: statistics(v[v.symbol == s]) for k, v in tables.items()} for s in TICKERS},
                      "ungated_diagnostics": diagnostics,
                      "execution_basis": "Historical bid OHLC with estimated stop fills and assumed costs; not broker fills",
                      "checksums": {p.name: digest(p) for p in staged.iterdir()}}
            report["ready_at"] = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)
            research._write(staged / "report.json", report)
            os.replace(staged, folder)
        research._write(DIRECTORY / "latest.json", {"id": ident})
        return report


def latest():
    path = DIRECTORY / "latest.json"
    if not path.is_file():
        return None
    ident = json.loads(path.read_text(encoding="utf-8"))["id"]
    return load(ident)[0]


def load(ident):
    if len(ident) != 24 or any(c not in "0123456789abcdef" for c in ident):
        raise ValueError("Invalid profit experiment ID")
    folder = DIRECTORY / ident
    report_path = folder / "report.json"
    stamp = (str(folder.resolve()), report_path.stat().st_mtime_ns)
    cached = _cache.get(stamp)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report["id"] != ident or report["protocol"] != PROTOCOL:
        raise ValueError("Incompatible profit experiment")
    # Check inference files even when boosters are cached, so edits fail closed.
    for name in ["policies.json", *[n for n in report["checksums"] if n.endswith(".txt")]]:
        if Path(name).name != name or digest(folder / name) != report["checksums"][name]:
            raise ValueError("Profit experiment artifact checksum mismatch")
    if json.loads((folder / "policies.json").read_text(encoding="utf-8")) != report["policies"]:
        raise ValueError("Profit experiment policy disagrees with frozen policy artifact")
    if cached:
        return report, cached
    models = {p.stem: lgb.Booster(model_file=str(p)) for p in folder.glob("*.txt")}
    _cache.clear()
    _cache[stamp] = models
    return report, models


def shadow_scores(raw, now, report):
    report, models = load(report["id"])
    rows = trade_filter.frame(raw, now).groupby("symbol", sort=False).tail(1)
    if rows.empty:
        return []
    base = {n: models["base_" + n] for n in BASE_MODELS}
    features = prepare_features(base, rows)
    outputs = {v: predict({n.removeprefix(v + "_"): m for n, m in models.items() if n.startswith(v + "_")},
                           report["policies"][v]["calibrators"], columns, features) for v, columns in VARIANTS.items()}
    return [{"row": r._asdict(), "predictions": {v: {s: {k: float(x[i]) for k, x in values.items()}
                                                     for s, values in p.items()} for v, p in outputs.items()}}
            for i, r in enumerate(features.itertuples(index=False))]


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    report = run()
    print(json.dumps({k: report[k] for k in ("id", "results", "by_pair", "policies")}, indent=2))
