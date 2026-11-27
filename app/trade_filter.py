"""Offline 1h trade selection and frozen shadow inference. Run python -m app.trade_filter."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import range_model, research
from .config import MODELS_DIR
from .features import FEATURES

DIRECTORY = MODELS_DIR / "trade_filter"
HOUR = 3_600_000
PROTOCOL = "one-hour-trade-filter-v1"
CHART = ["confidence", "long_side"]
RANGE = CHART + ["range_bps", "p_big", "width_bps", "cost_bps", "session_overlap"]


def ms(date):
    return pd.Timestamp(date, tz="UTC").value // 1_000_000


def block(rows, start, end):
    """No training label can resolve at or beyond the next period's start."""
    return rows[(rows.available_ts >= ms(start)) & (rows.label_end_ts < ms(end))]


def frame(raw, now):
    rows = range_model.load_rows("1h", raw=raw, now_ms=now)
    # prepare() removes rollover rows. Join the exact target, never shift across a removed bar.
    bars = raw.set_index(["symbol", "ts"])
    target = bars.reindex(pd.MultiIndex.from_arrays([rows.symbol, rows.ts + HOUR]))
    relative = (target.high - target.low).to_numpy() / rows.close.to_numpy()
    rows["next_rng"] = np.log(relative + 1e-6)
    rows["big"] = (rows.next_rng > rows.rng_med96).astype(float)
    return rows.dropna(subset=["rng_med96", "next_season", "ret_96"])


def fit(rows, columns, label, objective="binary", **params):
    options = {**research.PARAMS, "objective": objective, **params}
    return lgb.train(options, lgb.Dataset(rows[columns], label=rows[label]), num_boost_round=120)


def fit_base(rows):
    if len(rows) < 1000 or rows.symbol.nunique() != 3:
        raise ValueError("Need 1h candle history across all three instruments before each cutoff")
    return {"chart": fit(rows, FEATURES, "label"),
            "range": fit(rows, range_model.COLUMNS, "next_rng", "regression"),
            "big": fit(rows, range_model.COLUMNS, "big"),
            "low": fit(rows, range_model.COLUMNS, "next_ret", "quantile", alpha=.1),
            "high": fit(rows, range_model.COLUMNS, "next_ret", "quantile", alpha=.9)}


def features(models, rows):
    out = rows[["symbol", "ts", "available_ts", "date", "close", "next_ret", "session_overlap"]].copy()
    for name in ("chart", "range", "big", "low", "high"):
        x = rows[FEATURES if name == "chart" else range_model.COLUMNS]
        out[name] = models[name].predict(x, num_threads=2)
    out["confidence"] = (out.chart - .5).abs()
    out["long_side"] = (out.chart >= .5).astype(int)
    out["p_big"] = out.big
    out["range_bps"] = np.maximum(0, np.exp(out.range) - 1e-6) * 10000
    out["width_bps"] = (out.high - out.low).abs() * 10000
    out["cost_bps"] = out.symbol.map(research.DEFAULT_COSTS)
    out["gross"] = (2 * out.long_side - 1) * out.next_ret * 10000
    out["net"] = out.gross - out.cost_bps
    out["worth"] = (out.net > 0).astype(int)
    return out


def metrics(rows, mask):
    calls = rows.loc[mask]
    daily = rows.net.where(mask, 0).groupby(rows.date).mean()
    return {"eligible": len(rows), "calls": len(calls), "coverage": len(calls) / max(1, len(rows)),
            "direction_accuracy": float((calls.gross > 0).mean()) if len(calls) else None,
            "net_win_rate": float(calls.worth.mean()) if len(calls) else None,
            "mean_net_bps": float(calls.net.mean()) if len(calls) else None,
            "double_cost_net_bps": float((calls.net - calls.cost_bps).mean()) if len(calls) else None,
            "mean_bps_per_opportunity": float(daily.mean()) if len(daily) else None,
            "daily_block_ci": research.block_interval(daily)}


def matched(rows, n):
    # Descriptive equal-count benchmark, never used to set a deployed threshold.
    top = rows.sort_values(["confidence", "ts", "symbol"], ascending=[False, True, True]).head(n)
    return rows.index.isin(top.index)


def cached_kronos(rows, path):
    external = pd.read_csv(path, usecols=["symbol", "ts", "close", "next_close", "pred_close"])
    if external.duplicated(["symbol", "ts"]).any() or not np.isfinite(external[["close", "next_close", "pred_close"]]).all().all():
        raise ValueError("Invalid or duplicate Kronos forecasts")
    shared = rows.merge(external, on=["symbol", "ts"], suffixes=("", "_external"), validate="one_to_one")
    same = np.isclose(shared.close, shared.close_external, rtol=1e-8, atol=0)
    same &= np.isclose(shared.close * (1 + shared.next_ret), shared.next_close, rtol=1e-8, atol=0)
    shared = shared.loc[same].copy()
    agreement = np.sign(shared.pred_close - shared.close) == (2 * shared.long_side - 1)
    both = shared.range_wait & agreement
    return {"source_rows": len(external), "shared_verified": len(shared), "range_only": metrics(shared, shared.range_wait),
            "range_plus_agreement": metrics(shared, both), "chart_at_same_count": metrics(shared, matched(shared, int(both.sum()))),
            "scope": "Exploratory agreement test on saved predictions. Checkpoint revision unknown."}


def run(kronos_csv=None):
    now = pd.Timestamp.now(tz="UTC").value // 1_000_000
    raw = research.read_candles("1h")
    raw = raw[(raw.ts >= ms("2017-07-01")) & (raw.ts + HOUR <= now)]
    digest = hashlib.sha256(pd.util.hash_pandas_object(raw, index=False).values.tobytes())
    for module in (__file__, range_model.__file__, research.__file__):
        digest.update(Path(module).read_bytes())
    from . import research_features, chart_patterns, higher_timeframe, features as candle_features
    for module in (research_features, chart_patterns, higher_timeframe, candle_features):
        digest.update(Path(module.__file__).read_bytes())
    if kronos_csv:
        digest.update(Path(kronos_csv).read_bytes())
    ident = digest.hexdigest()[:24]
    folder = DIRECTORY / ident
    with research.run_lock(DIRECTORY / "training.lock"):
        if (folder / "report.json").is_file():
            report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
            research._write(DIRECTORY / "latest.json", {"id": ident})
            return report
        rows = frame(raw, now).dropna(subset=["next_ret", "label", "next_rng", "label_end_ts"])
        folds = []
        for start, end in [("2022-01-01", "2023-01-01"), ("2023-01-01", "2024-01-01")]:
            print("Earlier-only base fit for", start, flush=True)
            base = fit_base(block(rows, "2018-01-01", start))
            folds.append(features(base, block(rows, start, end)))
        training = pd.concat(folds)
        base = fit_base(block(rows, "2018-01-01", "2024-01-01"))
        calibration = features(base, block(rows, "2024-01-01", "2024-07-01"))
        selection = features(base, block(rows, "2024-07-01", "2025-01-01"))
        test = features(base, rows[rows.available_ts >= ms("2025-01-01")]).copy()
        if min(map(len, [training, calibration, selection, test])) < 500:
            raise ValueError("Insufficient observations across protocol periods")
        result = {"no_trade": metrics(test, test.confidence < 0), "chart_55": metrics(test, test.confidence >= .05)}
        policies = {}
        for name, columns in [("chart_meta", CHART), ("range_meta", RANGE)]:
            base[name] = fit(training, columns, "worth", num_leaves=5, min_data_in_leaf=250)
            def scores(part):
                return base[name].predict(part[columns], num_threads=2)
            scale = research.fit_calibrator(calibration.worth, scores(calibration))
            # Predeclared operating point: top decile of selection scores; include tied scores.
            threshold = float(np.quantile(research.calibrated(scores(selection), scale), .90))
            p = research.calibrated(scores(test), scale)
            mask = p >= threshold
            policies[name] = {"calibrator": scale, "threshold": threshold, "columns": columns}
            test[name] = p
            result[name] = metrics(test, mask)
            result[name]["brier_net_win"] = float(np.mean((p - test.worth) ** 2))
            result[name + "_matched_chart"] = metrics(test, matched(test, int(mask.sum())))
        test["range_wait"] = test.range_meta >= policies["range_meta"]["threshold"]
        delta = test.net * (test.range_wait.astype(int) - matched(test, int(test.range_wait.sum())).astype(int))
        with TemporaryDirectory(dir=DIRECTORY) as temp:
            staged = Path(temp) / ident
            staged.mkdir()
            for name, model in base.items():
                model.save_model(str(staged / (name + ".txt")))
            test.to_csv(staged / "predictions.csv.gz", index=False)
            report = {"id": ident, "protocol": PROTOCOL, "interval": "1h", "shadow_only": True,
                      "ready_at": int(pd.Timestamp.now(tz="UTC").timestamp() * 1000),
                      "last_label_end": int(rows.label_end_ts.max()), "test_from": test.date.min(), "test_until": test.date.max(),
                      "evaluation": "Previously examined 2025+ market period. Historical comparison only.",
                      "costs_bps": research.DEFAULT_COSTS, "policies": policies, "results": result,
                      "paired_range_minus_matched_ci": research.block_interval(delta.groupby(test.date).mean()),
                      "kronos": cached_kronos(test, kronos_csv) if kronos_csv else None,
                      "checksums": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in staged.iterdir()}}
            research._write(staged / "report.json", report)
            os.replace(staged, folder)
        research._write(DIRECTORY / "latest.json", {"id": ident})
        return report


def latest():
    pointer = DIRECTORY / "latest.json"
    if not pointer.exists():
        return None
    ident = json.loads(pointer.read_text(encoding="utf-8"))["id"]
    if len(ident) != 24 or any(c not in "0123456789abcdef" for c in ident):
        raise ValueError("Invalid trade filter ID")
    return json.loads((DIRECTORY / ident / "report.json").read_text(encoding="utf-8"))


def shadow_scores(raw, now, report):
    models = {}
    for name in ["chart", "big", "range", "low", "high", "range_meta"]:
        path = DIRECTORY / report["id"] / (name + ".txt")
        if hashlib.sha256(path.read_bytes()).hexdigest() != report["checksums"][path.name]:
            raise ValueError("Trade filter model checksum mismatch")
        models[name] = lgb.Booster(model_file=str(path))
    rows = frame(raw, now).groupby("symbol", sort=False).tail(1)
    if rows.empty:
        return []
    scored = features(models, rows)
    policy = report["policies"]["range_meta"]
    scored["p_trade"] = research.calibrated(models["range_meta"].predict(scored[RANGE], num_threads=2), policy["calibrator"])
    return scored.to_dict("records")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kronos-csv", type=Path)
    report = run(parser.parse_args().kronos_csv)
    print(json.dumps({"id": report["id"], "results": report["results"], "kronos": report["kronos"]}, indent=2))
