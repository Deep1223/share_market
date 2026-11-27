"""Prediction-quality audit: walk-forward model tests, real-outcome integrity and paper-ledger reconciliation.

`python -m app.quality` recomputes leakage-safe out-of-sample metrics for the active 15m/1h/1d Chart Models and
the Pair Moves Model using only stored candles. The Scores page reads the saved audit plus live Scorekeeper and
Paper Trading evidence; it never invents trades when the ledger is empty.
"""
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .config import INTERVALS, TICKERS
from .days import IST, day_of
from .db import connect as connect_app, get_meta, set_meta
from .memory_db import connect as connect_memory

PAIR_AUDIT_KEY = "quality_pair_moves"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _model_row(kind: str, interval: str, metrics: dict, model_id: int | None = None,
               created_at: str | None = None) -> dict:
    keys = (
        "n", "accuracy", "majority_accuracy", "edge_vs_majority_pp", "brier_score", "confident_share",
        "confident_accuracy", "strategy_trades", "win_rate", "gross_return_pct", "max_drawdown_pct",
        "calibration_error_pct", "max_calibration_gap_pct", "calibration", "per_symbol",
    )
    edge, win, calibration_error = (metrics.get("edge_vs_majority_pp"), metrics.get("win_rate"),
                                    metrics.get("calibration_error_pct"))
    if metrics.get("quality_audited_at") is None:
        state = "needs_audit"
    elif edge is None or win is None:
        state = "waiting"
    elif edge <= 0 or win <= 50:
        state = "weak"
    elif calibration_error is not None and calibration_error > 5:
        state = "uncalibrated"
    else:
        state = "positive"
    return {
        "kind": kind, "interval": interval, "model_id": model_id, "created_at": created_at,
        "audited_at": metrics.get("quality_audited_at"), "state": state,
        **{key: metrics.get(key) for key in keys},
    }


def model_audits(app) -> list[dict]:
    rows = []
    for model_id, interval, created_at, raw in app.execute(
            "SELECT id, interval, created_at, metrics FROM models WHERE market = 'forex' AND active = 1 "
            "ORDER BY CASE interval WHEN '15m' THEN 1 WHEN '1h' THEN 2 ELSE 3 END"):
        rows.append(_model_row("chart", interval, json.loads(raw or "{}"), model_id, created_at + "Z"))
    pair = get_meta(app, PAIR_AUDIT_KEY, {}) or {}
    if pair:
        rows.append(_model_row("pairs", "1d", pair))
    return rows


def outcome_audit(app, mem) -> dict:
    """Recompute every stored Scorekeeper outcome from the two actual daily closes it references."""
    closes: dict[str, dict[str, float]] = {}
    for symbol, ts, close in app.execute(
            f"SELECT symbol, ts, close FROM candles WHERE interval = '1d' AND symbol IN "
            f"({','.join('?' * len(TICKERS))})", tuple(TICKERS)):
        closes.setdefault(symbol, {})[day_of(int(ts))] = float(close)
    rows = mem.execute(
        f"SELECT model, ref, symbol, session, said, move, outcome, hit FROM scores WHERE symbol IN "
        f"({','.join('?' * len(TICKERS))}) ORDER BY session, model, symbol", tuple(TICKERS)).fetchall()
    verified = mismatched = missing = 0
    by_model: dict[str, dict[str, int]] = {}
    details = []
    for model, ref, symbol, session, said, move, outcome, hit in rows:
        counts = by_model.setdefault(model, {"total": 0, "verified": 0, "mismatched": 0, "missing_prices": 0})
        counts["total"] += 1
        as_of = ref.removeprefix("signal:") if ref.startswith("signal:") else None
        prices = closes.get(symbol, {})
        if as_of is None or as_of not in prices or session not in prices or not prices[as_of]:
            missing += 1
            counts["missing_prices"] += 1
            continue
        actual = prices[session] / prices[as_of] - 1
        expected_hit = None if said == 0 or actual == 0 else int((said > 0) == (actual > 0))
        ok = (abs(float(move) - actual) <= 1e-10 and abs(float(outcome) - actual) <= 1e-10
              and hit == expected_hit)
        if ok:
            verified += 1
            counts["verified"] += 1
        else:
            mismatched += 1
            counts["mismatched"] += 1
            if len(details) < 20:
                details.append({"model": model, "symbol": symbol, "session": session,
                                "stored_move": move, "actual_move": actual, "stored_hit": hit,
                                "expected_hit": expected_hit})
    return {
        "total": len(rows), "verified": verified, "mismatched": mismatched, "missing_prices": missing,
        "status": "waiting" if not rows else "verified" if not mismatched and not missing else "problem",
        "by_model": [{"model": model, **counts} for model, counts in sorted(by_model.items())],
        "details": details,
    }


def scored_quality(mem) -> list[dict]:
    """Calibration/drawdown of calls that were genuinely made and later scored, grouped by model."""
    from .train import quality_metrics

    rows = mem.execute(
        f"SELECT model, symbol, session, said, move FROM scores WHERE hit IS NOT NULL AND symbol IN "
        f"({','.join('?' * len(TICKERS))}) ORDER BY session, symbol", tuple(TICKERS)).fetchall()
    if not rows:
        return []
    frame = pd.DataFrame(rows, columns=["model", "symbol", "session", "said", "next_ret"])
    frame["prob_up"] = (frame["said"] + 1) / 2
    frame["label"] = (frame["next_ret"] > 0).astype(int)
    frame["date"] = pd.to_datetime(frame["session"])
    frame["ts"] = frame["date"].astype("int64") // 1_000_000
    return [{"model": str(model), **quality_metrics(group)}
            for model, group in frame.groupby("model", observed=True)]


def _drawdown(pnl: list[float], start: float) -> float:
    curve = peak = float(start)
    largest = 0.0
    for result in pnl:
        curve += result
        peak = max(peak, curve)
        largest = max(largest, (peak - curve) / peak if peak > 0 else 0.0)
    return 100 * largest


def paper_audit(app, mem) -> dict:
    """Verify stored paper P&L and link every closed auto trade to its Final Prediction's real outcome."""
    from .paper import per_point

    cols = ("id", "symbol", "contract", "side", "lots", "mode", "call_day", "prob_up", "usdinr", "open_price",
            "open_charges", "close_price", "close_charges", "pnl", "closed_at")
    closed = [dict(zip(cols, row)) for row in app.execute(
        f"SELECT {', '.join(cols)} FROM paper_trades WHERE closed_at IS NOT NULL ORDER BY closed_at, id")]
    settings = get_meta(app, "paper", {}) or {}
    start = float(settings.get("start_balance", 100_000.0))
    pnl_mismatches = 0
    for trade in closed:
        expected = ((trade["close_price"] - trade["open_price"]) * trade["side"]
                    * per_point(trade["contract"], trade["usdinr"]) * trade["lots"]
                    - trade["open_charges"] - trade["close_charges"])
        if abs(expected - trade["pnl"]) > 0.01:
            pnl_mismatches += 1

    score_map = {(symbol, session): (said, hit) for symbol, session, said, hit in mem.execute(
        "SELECT symbol, session, said, hit FROM scores WHERE model = 'final' AND hit IS NOT NULL")}
    auto = [trade for trade in closed if trade["mode"] == "auto"]
    linked = side_mismatches = probability_mismatches = agreements = 0
    for trade in auto:
        score = score_map.get((trade["symbol"], trade["call_day"]))
        if score is None:
            continue
        linked += 1
        said, hit = score
        if trade["side"] != (1 if said > 0 else -1):
            side_mismatches += 1
        if trade["prob_up"] is None or abs((2 * trade["prob_up"] - 1) - said) > 0.00011:
            probability_mismatches += 1
        agreements += int((trade["pnl"] > 0) == bool(hit))
    pnl = [float(trade["pnl"]) for trade in closed]
    if not closed:
        status = "waiting"
    elif pnl_mismatches or side_mismatches or probability_mismatches or linked < len(auto):
        status = "problem"
    else:
        status = "verified"
    return {
        "status": status, "closed_trades": len(closed), "manual_trades": len(closed) - len(auto),
        "auto_trades": len(auto), "wins": sum(result > 0 for result in pnl),
        "win_rate": round(100 * sum(result > 0 for result in pnl) / len(pnl), 2) if pnl else None,
        "net_pnl": round(sum(pnl), 2), "max_drawdown_pct": round(_drawdown(pnl, start), 2) if pnl else None,
        "pnl_verified": len(closed) - pnl_mismatches, "pnl_mismatches": pnl_mismatches,
        "auto_linked": linked, "auto_unlinked": len(auto) - linked, "side_mismatches": side_mismatches,
        "probability_mismatches": probability_mismatches,
        "pnl_vs_daily_outcome_agreement_pct": round(100 * agreements / linked, 2) if linked else None,
    }


def view(app=None, mem=None) -> dict:
    own_app, own_mem = app is None, mem is None
    app, mem = app or connect_app(), mem or connect_memory()
    try:
        models = model_audits(app)
        return {"generated_at": _utc_now(), "models": models, "scored": scored_quality(mem),
                "outcomes": outcome_audit(app, mem), "paper": paper_audit(app, mem)}
    finally:
        if own_app:
            app.close()
        if own_mem:
            mem.close()


def refresh(log=print) -> list[dict]:
    """Re-run OOS tests against stored history and save metrics; active models and calls are not changed."""
    from .train import PARAMS, load_dataset, walk_forward

    app = connect_app()
    audited_at = _utc_now()
    refreshed = []
    try:
        for interval in INTERVALS:
            row = app.execute("SELECT id, metrics FROM models WHERE market = 'forex' AND interval = ? "
                              "ORDER BY active DESC, id DESC LIMIT 1", (interval,)).fetchone()
            if row is None:
                continue
            model_id, raw = row
            stored = json.loads(raw or "{}")
            data = load_dataset(app, interval)
            log(f"{interval}: auditing model #{model_id} on {len(data):,} historical rows")
            metrics = walk_forward(data, {**PARAMS, **stored.get("params", {})},
                                   log=lambda message, name=interval: log(f"{name} {message}"))
            merged = {**stored, **metrics, "quality_audited_at": audited_at,
                      "quality": "above_majority_baseline" if metrics["edge_vs_majority_pp"] > 0
                                 else "below_majority_baseline"}
            with app:
                app.execute("UPDATE models SET metrics = ? WHERE id = ?", (json.dumps(merged), model_id))
            refreshed.append(_model_row("chart", interval, merged, model_id))

        from . import pair_model
        from .scorekeeper import closes

        now = datetime.now(IST)
        prices = closes(app)
        calendars = pair_model.calendars(prices, now)
        data = pair_model.dataset(prices, calendars, pair_model.cues(pair_model.all_dates(calendars, now), prices))
        log(f"pair moves: auditing on {len(data):,} historical rows")
        metrics = walk_forward(data, PARAMS, log=lambda message: log(f"pairs {message}"),
                               features=pair_model.FEATURES)
        metrics["quality_audited_at"] = audited_at
        set_meta(app, PAIR_AUDIT_KEY, metrics)
        refreshed.append(_model_row("pairs", "1d", metrics))
        return refreshed
    finally:
        app.close()


if __name__ == "__main__":
    result = refresh()
    print(json.dumps([{"kind": row["kind"], "interval": row["interval"], "n": row["n"],
                       "accuracy": row["accuracy"], "win_rate": row["win_rate"],
                       "max_drawdown_pct": row["max_drawdown_pct"],
                       "calibration_error_pct": row["calibration_error_pct"]} for row in result], indent=2))
