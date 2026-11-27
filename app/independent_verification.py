"""Read-only reconstruction of forecast evidence. Does not call production scoring or model evaluation helpers."""
import csv
import gzip
import hashlib
import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import autopilot_store as store
from .config import DB_PATH, ROOT


def readonly(path):
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def metrics(rows):
    if not rows:
        return {"n": 0, "accuracy_pct": None, "brier": None, "log_loss": None, "net_mean_bps": None}
    p = np.clip(np.array([r["prob_up"] for r in rows], dtype=float), 1e-12, 1 - 1e-12)
    y = np.array([r["outcome"] > 0 for r in rows], dtype=float)
    nets = [r["net_bps"] for r in rows if r.get("net_bps") is not None]
    dates = [datetime.fromtimestamp(r["issued_at"] / 1000, timezone.utc).date().isoformat() for r in rows]
    daily = {}
    for day, loss in zip(dates, (p - y) ** 2):
        daily.setdefault(day, []).append(float(loss))
    means = np.array([np.mean(v) for v in daily.values()])
    # Daily-cluster resampling is descriptive. No model selection or promotion uses this interval.
    interval = None
    if len(means) >= 10:
        rng = np.random.default_rng(5841)
        draws = rng.choice(means, (1000, len(means))).mean(axis=1)
        interval = np.quantile(draws, [.025, .975]).tolist()
    reliability = []
    for low in np.arange(0, 1, .1):
        selected = (p >= low) & (p < low + .1)
        if selected.any():
            reliability.append({"from": round(float(low), 1), "n": int(selected.sum()),
                                "predicted": float(p[selected].mean()), "observed": float(y[selected].mean())})
    return {"n": len(rows), "days": len(daily), "accuracy_pct": float(100 * ((p >= .5) == y).mean()),
            "brier": float(((p - y) ** 2).mean()), "log_loss": float(-(y * np.log(p) + (1-y)*np.log(1-p)).mean()),
            "signals": len(nets), "net_mean_bps": float(np.mean(nets)) if nets else None,
            "daily_mean_brier_interval": interval, "reliability": reliability,
            "interval_note": "Daily-cluster bootstrap; descriptive, not a selection-adjusted guarantee"}


def ledger_audit(market_path=DB_PATH, since=0, until=None):
    until = until or store.now_ms()
    path = store.DIRECTORY / "automation.db"
    if not path.exists() or not Path(market_path).exists():
        return {"status": "waiting", "reason": "Market or forecast database missing"}
    market, ledger = readonly(market_path), readonly(path)
    try:
        snapshots = ledger.execute("SELECT 1 FROM sqlite_master WHERE name='settlement_prices'").fetchone()
        extra = ",s.close AS settlement_close,s.observed_at AS price_observed_at" if snapshots else ",NULL AS settlement_close,NULL AS price_observed_at"
        join = " LEFT JOIN settlement_prices s ON s.forecast_id=f.id " if snapshots else " "
        source_snapshots = ledger.execute("SELECT 1 FROM sqlite_master WHERE name='forecast_sources'").fetchone()
        extra += ",src.close AS frozen_source,src.observed_at AS source_observed_at" if source_snapshots else ",NULL AS frozen_source,NULL AS source_observed_at"
        if source_snapshots:
            join += " LEFT JOIN forecast_sources src ON src.forecast_id=f.id "
        rows = [dict(r) for r in ledger.execute("SELECT f.*,c.ready_at" + extra + " FROM forecasts f JOIN candidates c ON c.id=f.candidate_id " + join +
                "WHERE f.issued_at>=? AND f.issued_at<? ORDER BY f.id", (since, until))]
        issues, verified, groups, missing, revisions, unverified = [], 0, {}, 0, 0, 0
        for row in rows:
            bad = []
            if not row["ready_at"] <= row["issued_at"] < row["target_end"] or row["issued_at"] < row["available_ts"]:
                bad.append("forecast_timing")
            if row["issued_at"] - row["available_ts"] > 180_000:
                bad.append("late_forecast")
            if row["resolution"] == "scored":
                if row["frozen_source"] is None:
                    bad.append("no_final_source_receipt_for_historical_forecast")
                elif row["frozen_source"] != row["source_price"] or not row["available_ts"] <= row["source_observed_at"] <= row["issued_at"]:
                    bad.append("invalid_source_receipt")
                target = market.execute("SELECT close FROM candles WHERE symbol=? AND interval=? AND ts=?",
                                        (row["symbol"], row["interval"], row["target_ts"])).fetchone()
                if row["settlement_close"] is None:
                    unverified += 1
                    bad.append("no_final_price_receipt_for_historical_score")
                if not target:
                    missing += 1
                    bad.append("target_missing_in_current_data")
                else:
                    close = row["settlement_close"] if row["settlement_close"] is not None else target[0]
                    if row["settlement_close"] is not None and not math.isclose(close, target[0], abs_tol=1e-10):
                        revisions += 1
                    if row["price_observed_at"] is not None and not row["target_end"] <= row["price_observed_at"] <= row["scored_at"]:
                        bad.append("invalid_price_receipt_timing")
                    outcome = close / row["source_price"] - 1
                    if row["scored_at"] < row["target_end"]:
                        bad.append("scored_before_finalization")
                    if row["outcome"] is None or not math.isclose(row["outcome"], outcome, abs_tol=1e-10):
                        bad.append("outcome_differs_from_current_price")
                    net = None
                    if row["entry_price"] is not None and abs(row["prob_up"] - .5) >= .05:
                        net = (1 if row["prob_up"] >= .5 else -1) * (close / row["entry_price"] - 1) * 10000 - row["cost_bps"]
                    if (net is None) != (row["net_bps"] is None) or (net is not None and not math.isclose(net, row["net_bps"], abs_tol=1e-8)):
                        bad.append("net_score_mismatch")
                    if not bad:
                        verified += 1
                        key = (row["candidate_id"], row["interval"], row["symbol"])
                        groups.setdefault(key, []).append(row)
            if bad:
                issues.append({"id": row["id"], "reasons": bad})
        fingerprint = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        return {"status": "problem" if issues else "verified" if verified else "waiting_for_outcomes",
                "forecasts": len(rows), "verified": verified, "missing_targets": missing, "issue_count": len(issues),
                "price_revisions": revisions, "historical_scores_without_receipt": unverified,
                "issues": issues[:100], "fingerprint": fingerprint, "from": since, "until": until,
                "metrics": [{"candidate_id": k[0], "interval": k[1], "symbol": k[2], **metrics(v)} for k, v in groups.items()],
                "note": "Price revisions can cause discrepancies; stored forecasts are never rewritten by this audit"}
    finally:
        market.close(); ledger.close()


def csv_audit(path, market_path=DB_PATH):
    """Independently check Claude's reconciliation against exact target prices and recorded timestamp claims."""
    path = Path(path)
    if not path.is_file():
        return {"status": "awaiting_artifact", "file": path.name}
    def stamp(value):
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=timezone.utc).timestamp() * 1000)
    checked, uncertain, issues, groups = 0, 0, [], {}
    with closing(readonly(market_path)) as market, path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            bad = []
            try:
                target_ts = stamp(row["target_ts_utc"])
                price = market.execute("SELECT close FROM candles WHERE symbol=? AND interval=? AND ts=?",
                                       (row["symbol"], row["interval"], target_ts)).fetchone()
                if not price or not row.get("exact_target_close"):
                    uncertain += 1; continue
                outcome = price[0] / float(row["reference_price"]) - 1
                if not math.isclose(float(row["exact_target_close"]), price[0], rel_tol=1e-9):
                    bad.append("target_price_mismatch")
                if row.get("outcome_move_bps") and abs(float(row["outcome_move_bps"]) - outcome * 10000) > .011:
                    bad.append("return_mismatch")
                if row.get("actual") and row["actual"] != ("up" if outcome > 0 else "down" if outcome < 0 else "flat"):
                    bad.append("direction_mismatch")
                forward = row.get("counts_as_forward_evidence", "").lower() == "true"
                if forward:
                    if not row.get("issued_utc") or not row.get("source_final_utc") or not row.get("target_end_utc"):
                        bad.append("forward_claim_without_timing")
                    elif not stamp(row["source_final_utc"]) <= stamp(row["issued_utc"]) < stamp(row["target_end_utc"]):
                        bad.append("invalid_forward_claim")
                checked += 1
                key = row.get("source", "unknown") + "/" + row["interval"]
                group = groups.setdefault(key, {"rows": 0, "claimed_forward": 0})
                group["rows"] += 1; group["claimed_forward"] += int(forward)
            except (ValueError, TypeError, KeyError):
                uncertain += 1; bad.append("unverifiable_row")
            if bad:
                issues.append({"record_id": row.get("record_id"), "reasons": bad})
    return {"status": "problem" if issues else "checked", "checked": checked, "unverifiable": uncertain,
            "issue_count": len(issues), "issues": issues[:100], "groups": groups,
            "artifact_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "scope": "Exact current prices, return/direction arithmetic and internal timing claims. CSV timestamps are not independent proof of issuance."}


def oos_audit(folder, predictions_folder=None):
    """Recompute published historical model metrics directly from the prediction exports, without their evaluator."""
    results = []
    for report_path in sorted(Path(folder).glob("evaluate_*.json")):
        interval = report_path.stem.removeprefix("evaluate_")
        data_path = report_path.with_name("oos_" + interval + ".csv.gz")
        if not data_path.is_file() and predictions_folder is not None:
            data_path = Path(predictions_folder) / data_path.name
        if not data_path.is_file():
            results.append({"interval": interval, "status": "awaiting_artifact", "file": data_path.name})
            continue
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            with gzip.open(data_path, "rt", encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            y = np.array([float(r["label"]) for r in rows])
            if not len(y) or not np.isfinite(y).all() or not np.isin(y, [0, 1]).all():
                raise ValueError("Outcome labels must be binary and finite")
            columns = {name: np.array([float(r[name]) if r[name] else np.nan for r in rows])
                       for name in ("p", "p_cal", "p_inv", "half", "base_rate", "cond_rate")}
            mapping = {"model_raw": "p", "inverted_raw_diagnostic": "p_inv", "constant_50": "half",
                       "pair_base_rate_prior": "base_rate", "sign_conditional_rate_prior": "cond_rate", "model_calibrated": "p_cal"}
            checks, comparisons = [], []
            for group, selected in (("overall", np.ones(len(rows), dtype=bool)), ("calibrated_rows", np.isfinite(columns["p_cal"]))):
                declared = report.get(group)
                if not declared:
                    continue
                if int(selected.sum()) != declared["n"]:
                    checks.append(group + ": sample count mismatch")
                for name, column in mapping.items():
                    if name not in declared:
                        continue
                    p, actual = columns[column][selected], y[selected]
                    if not len(p) or not np.isfinite(p).all() or not ((p >= 0) & (p <= 1)).all():
                        checks.append(group + "/" + name + ": invalid probability export"); continue
                    clipped = np.clip(p, 1e-6, 1 - 1e-6)
                    signals = p != .5  # The supplied evaluator explicitly abstains at exactly 50%.
                    computed = {"brier": float(np.mean((p - actual) ** 2)),
                                "log_loss": float(-np.mean(actual*np.log(clipped) + (1-actual)*np.log(1-clipped))),
                                "accuracy_pct": float(100 * np.mean((p[signals] > .5) == actual[signals])) if signals.any() else 0.,
                                "calls": int(signals.sum()), "coverage_pct": float(100 * signals.mean())}
                    for metric, value in computed.items():
                        tolerance = .0051 if metric == "coverage_pct" else .00051 if metric.endswith("pct") else .00000051
                        if metric in declared[name] and abs(value - declared[name][metric]) > tolerance:
                            checks.append(f"{group}/{name}/{metric} differs")
                    comparisons.append({"group": group, "model": name, "n": len(p), **computed,
                                        "accuracy_applicable": bool(signals.any()), "tie_policy": "50% abstains"})
            results.append({"interval": interval, "status": "problem" if checks else "verified", "issues": checks,
                            "comparisons": comparisons, "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
                            "predictions_sha256": hashlib.sha256(data_path.read_bytes()).hexdigest(),
                            "scope": "Historical exported predictions: sample sizes, Brier, log loss and accuracy. Does not certify training provenance, leakage freedom or future improvement."})
        except (OSError, ValueError, KeyError, EOFError) as exc:
            results.append({"interval": interval, "status": "artifact_incomplete_or_invalid", "error": type(exc).__name__})
    return results
