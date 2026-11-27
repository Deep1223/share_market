"""Prospective BUY/SELL/WAIT comparison on frozen decisions and observed MT5 quote paths."""
import json
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

from . import autopilot_store as store, market_evidence, profit_filter as model, research, review_workers, trade_shadow
from .config import MEMORY_DB_PATH

# Every method a call can be settled with. A call's AI methods are its review policy's reviewers and "both":
# claude/codex for dual-v1 reviews, gemini/sonnet for agy-v1 (app/review_workers.py).
METHODS = ("legacy", "profit", "context", "cash", "claude", "codex", "gemini", "sonnet", "both")
PER_CALL = 4 + max(len(r) for r in review_workers.POLICIES.values()) + 1  # results that settle one call
AGE = market_evidence.MAX_QUOTE_AGE
EXECUTION = "mt5-sampled-stop-paper-v1"


def record(conn, report, scores, now, ai_enabled):
    for item in scores:
        row = item["row"]
        symbol, source, available = row["symbol"], int(row["ts"]), int(row["available_ts"])
        if (available != source + model.HOUR or available < max(report["ready_at"], report["last_label_end"])
                or not 0 <= now - available <= trade_shadow.DEADLINE):
            continue
        receipt = conn.execute("SELECT close FROM price_receipts WHERE symbol=? AND interval='1h' AND ts=? "
                               "AND available_ts=? AND observed_at BETWEEN ? AND ?",
                               (symbol, source, available, available, now)).fetchone()
        legacy = conn.execute("SELECT side,action,selected FROM trade_filter_calls WHERE model_id=? AND symbol=? "
                              "AND source_ts=? AND issued_at<=?", (report["baseline_id"], symbol, source, now)).fetchone()
        if receipt is None or receipt[0] != row["close"] or legacy is None:
            continue
        context = trade_shadow.context(conn, symbol, source, now)
        context.update(execution_policy=EXECUTION, range_bps=row["range_bps"],
                       commission_basis="assumed", slippage_basis="assumed", venue="MT5 spot quotes")
        costs = [context.get(k) for k in ("spread_bps", "slippage_bps", "commission_bps")]
        valid_costs = all(v is not None and np.isfinite(v) and v >= 0 for v in costs)
        cost = sum(costs) if valid_costs else row["cost_bps"]
        if not valid_costs:
            context["reasons"].append("execution_cost_unavailable")
        side = "buy" if legacy["side"] == 1 else "sell"
        legacy_stop = row[side + "_stop_bps"]
        common = {"side": side, "stop_bps": legacy_stop, "weight": float(model.weight(legacy_stop))}
        methods = {"legacy": {**common, "action": side.upper() if legacy["action"] == "SHADOW_TRADE" else "WAIT",
                               "reasons": list(context["reasons"])},
                   "cash": {**common, "action": "WAIT", "reasons": []}}
        forecasts = {}
        for variant in model.VARIANTS:
            pick = model.proposal(row, item["predictions"][variant], cost)
            reasons = list(context["reasons"])
            if not pick["selected"]:
                reasons.append("insufficient_expected_profit_after_stress_costs")
            if symbol not in report["policies"][variant]["allowed_pairs"]:
                reasons.append("no_positive_selection_evidence")
            forecasts[variant] = pick
            methods[variant] = {**pick, "action": pick["side"].upper() if not reasons else "WAIT", "reasons": reasons}
        context["ai_review_expected"] = bool(legacy["selected"] and not context["reasons"])
        conn.execute("INSERT OR IGNORE INTO profit_calls(run_id,baseline_id,symbol,source_ts,available_ts,issued_at,"
                     "target_end,close,context_json,forecasts_json,methods_json,ai_enabled) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (report["id"], report["baseline_id"], symbol, source, available, now, available + model.HOUR,
                      row["close"], json.dumps(context, allow_nan=False), json.dumps(forecasts, allow_nan=False),
                      json.dumps(methods, allow_nan=False), int(ai_enabled)))


def ai_methods(call, methods, context):
    """Use original provider receipt times. Missing review infrastructure is unknown, not a profitable skip."""
    out = {}
    base = methods["legacy"]
    waiting = {**base, "action": "WAIT", "reasons": []}
    reviewers = review_workers.REVIEWERS  # the current policy's, until the call's own review says otherwise
    if not call["ai_enabled"]:
        return {m: {**waiting, "unavailable": "ai_review_disabled"} for m in (*reviewers, "both")}
    if not context["ai_review_expected"]:
        return {m: waiting.copy() for m in (*reviewers, "both")}
    try:
        with closing(sqlite3.connect(MEMORY_DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            review = conn.execute("SELECT id,deadline,state,decision,model FROM ai_reviews "
                                  "WHERE model_id=? AND symbol=? AND source_ts=?",
                                  (call["baseline_id"], call["symbol"], call["source_ts"])).fetchone()
            if review is None:
                raise ValueError("missing_review")
            # Reviews from before the policy field were Claude + Codex
            reviewers = review_workers.POLICIES.get(json.loads(review[4] or "{}").get("review_policy"),
                                                    review_workers.POLICIES["dual-v1"])
            replies = dict(conn.execute("SELECT source,received_at FROM ai_review_replies "
                                        "WHERE review_id=? AND decision='TAKE' AND received_at<=? "
                                        f"AND source IN ({','.join('?' * len(reviewers))})",
                                        (review[0], review[1], *reviewers)))
            # A switch-off closes the original combined strategy, including partially received votes.
            for source in reviewers:
                out[source] = ({**base, "action": base["side"].upper(), "start": max(call["issued_at"], replies[source])}
                               if source in replies else waiting.copy())
            out["both"] = ({**base, "action": base["side"].upper(), "start": max(call["issued_at"], *replies.values())}
                           if len(replies) == len(reviewers) and review[3] == "TAKE" else waiting.copy())
    except (OSError, sqlite3.Error, ValueError):
        out = {m: {**waiting, "unavailable": "ai_review_evidence_missing"} for m in (*reviewers, "both")}
    return out


def execute(conn, call, method, context, now):
    """First received quote after decision/approval, adverse executable-side stop, one-hour time exit."""
    if method.get("unavailable"):
        return {"status": "unavailable", "reason": method["unavailable"], "net_bps": None, "stress_bps": None}
    if method["action"] == "WAIT":
        return {"status": "cash", "reason": ", ".join(method.get("reasons", [])), "net_bps": 0., "stress_bps": 0.}
    start, end = method.get("start", call["issued_at"]), call["target_end"]
    quotes = conn.execute("SELECT id,quote_ts,received_at,bid,ask FROM market_quotes WHERE symbol=? "
                          "AND quote_ts>? AND quote_ts<=? AND received_at BETWEEN quote_ts AND ? "
                          "AND received_at-quote_ts<=? ORDER BY quote_ts,id",
                          (call["symbol"], start, end + AGE, now, AGE)).fetchall()
    entry = next((q for q in quotes if q["received_at"] <= start + AGE and q["quote_ts"] < end), None)
    if entry is None:
        return {"status": "unpriced", "reason": "missing_post_decision_entry", "net_bps": None, "stress_bps": None}
    sign = 1 if method["action"] == "BUY" else -1
    price = entry["ask"] if sign == 1 else entry["bid"]
    stop = price * (1 - sign * method["stop_bps"] / 10000)
    previous, exit_quote, why = entry["quote_ts"], None, "missing_exit_quote"
    for quote in quotes:
        if quote["quote_ts"] < entry["quote_ts"]:
            continue
        if quote["quote_ts"] - previous > AGE:
            why = "quote_gap_stop_path_unknown"
            break
        previous = quote["quote_ts"]
        executable = quote["bid"] if sign == 1 else quote["ask"]
        if sign * (executable - stop) <= 0:
            exit_quote, why = quote, "stop"
            break
        if quote["quote_ts"] >= end:
            exit_quote, why = quote, "time_exit"
            break
    if exit_quote is None:
        return {"status": "unpriced", "reason": why, "net_bps": None, "stress_bps": None}
    exited = exit_quote["bid"] if sign == 1 else exit_quote["ask"]
    extra = context["slippage_bps"] + context["commission_bps"]
    net = sign * (exited / price - 1) * 10000 - extra
    # Actual observed entry/exit spreads are paid once above, then once again in stress.
    spread = ((entry["ask"] - entry["bid"]) + (exit_quote["ask"] - exit_quote["bid"])) / (2 * price) * 10000
    return {"status": "priced", "reason": why, "net_bps": net, "stress_bps": net - spread - extra,
            "entry_quote_id": entry["id"], "exit_quote_id": exit_quote["id"], "entry_at": entry["quote_ts"],
            "exit_at": exit_quote["quote_ts"], "entry_price": price, "exit_price": exited,
            "entry_delay_ms": entry["received_at"] - start, "stop_price": stop,
            "execution_basis": "Sampled MT5 bid/ask; modeled stop execution; fees/slippage assumed"}


def settle(conn, now):
    calls = conn.execute("SELECT * FROM profit_calls c WHERE target_end+?<=? AND "
                         "(SELECT COUNT(*) FROM profit_results r WHERE r.call_id=c.id)<?",
                         (AGE, now, PER_CALL)).fetchall()
    for call in calls:
        context, methods = json.loads(call["context_json"]), json.loads(call["methods_json"])
        methods.update(ai_methods(call, methods, context))
        for name, method in methods.items():
            result = execute(conn, call, method, context, now)
            conn.execute("INSERT OR IGNORE INTO profit_results VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (call["id"], name, method["action"], result["status"], result["reason"],
                          result["net_bps"], result["stress_bps"], method["weight"], now,
                          json.dumps(result, allow_nan=False)))


def needs_call(conn, now, report=None):
    report = report or model.latest()
    if report is None:
        return False
    return conn.execute("SELECT 1 FROM trade_filter_calls t WHERE model_id=? AND issued_at>=? "
                               "AND source_ts+? >= ? "
                               "AND NOT EXISTS(SELECT 1 FROM profit_calls p WHERE p.run_id=? "
                               "AND p.symbol=t.symbol AND p.source_ts=t.source_ts) LIMIT 1",
                               (report["baseline_id"], now - trade_shadow.DEADLINE, model.HOUR,
                                max(report["ready_at"], report["last_label_end"]), report["id"])).fetchone() is not None


def cycle(raw, now, ai_enabled=True):
    report = model.latest()
    if report is None or raw.empty:
        return
    with store.connect() as conn:
        pending = needs_call(conn, now, report)
    if pending:
        scores = model.shadow_scores(raw, now, report)
        with store.connect() as conn:
            if store.enabled(conn):
                record(conn, report, scores, store.now_ms(), ai_enabled)


def compare(rows, variant):
    picked = rows[rows.method == variant]
    old = rows[rows.method == "legacy"]
    matched = picked.merge(old, on=["symbol", "available_ts"], suffixes=("_new", "_old"), validate="one_to_one")
    matched = matched.dropna(subset=["net_bps_new", "net_bps_old", "stress_bps_new", "stress_bps_old"])
    if matched.empty:
        return {"status": "collecting", "matched": 0, "days": 0, "passed": False}
    daily = (matched.portfolio_bps_new - matched.portfolio_bps_old).groupby(matched.date_new).sum()
    stress = (matched.stress_bps_new * matched.weight_new).groupby(matched.date_new).sum()
    gain_ci, stress_ci = research.block_interval(daily), research.block_interval(stress)
    trades = int((matched.action_new != "WAIT").sum())
    complete = len(matched) == len(picked)
    enough = len(matched) >= 300 and matched.date_new.nunique() >= 30 and trades >= 100
    drawdown = model.statistics(picked)["max_drawdown_pct"]
    passed = bool(complete and enough and gain_ci and stress_ci and gain_ci[0] > 0 and stress_ci[0] > 0 and drawdown < 5)
    return {"status": "eligible_for_review" if passed else "collecting" if not enough else "not_qualified",
            "matched": len(matched), "days": int(matched.date_new.nunique()), "trades": trades,
            "paired_daily_ci_bps": gain_ci, "stress_daily_ci_bps": stress_ci, "passed": passed,
            "automatic_promotion": False}


def view():
    report = model.latest()
    with store.connect() as conn:
        feed = store.get(conn, "calendar_feed", {"state": "awaiting_bridge"})
        if report is None:
            return {"report": None, "calendar": feed, "forward": [], "calls": [], "qualification": {}}
        rows = pd.read_sql("SELECT c.symbol,c.available_ts,r.method,r.action,r.net_bps,r.stress_bps,r.weight,r.status "
                           "FROM profit_calls c JOIN profit_results r ON r.call_id=c.id WHERE c.run_id=?",
                           conn, params=(report["id"],))
        calls = [dict(r) for r in conn.execute("SELECT symbol,issued_at,methods_json,forecasts_json,context_json "
                                             "FROM profit_calls WHERE run_id=? ORDER BY issued_at DESC,symbol LIMIT 9", (report["id"],))]
        pending = conn.execute("SELECT COUNT(*) FROM profit_calls c WHERE run_id=? AND NOT EXISTS "
                               "(SELECT 1 FROM profit_results r WHERE r.call_id=c.id)", (report["id"],)).fetchone()[0]
    forward, qualification = [], {}
    if not rows.empty:
        rows["date"] = pd.to_datetime(rows.available_ts, unit="ms", utc=True).dt.strftime("%Y-%m-%d")
        rows["portfolio_bps"] = rows.net_bps * rows.weight
        forward = [{"method": m, **model.statistics(rows[rows.method == m])} for m in METHODS
                   if m not in ("claude", "codex", "gemini", "sonnet") or (rows.method == m).any()]
        qualification = {v: compare(rows, v) for v in model.VARIANTS}
    for call in calls:
        for key in ("methods", "forecasts", "context"):
            call[key] = json.loads(call.pop(key + "_json"))
    return {"report": report, "calendar": feed, "forward": forward, "calls": calls, "pending": pending,
            "qualification": qualification, "live_qualified": False,
            "execution_basis": "MT5 spot bid/ask samples. Fees/slippage assumed. Broker fills and charges unverified."}
