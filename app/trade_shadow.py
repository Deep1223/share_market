"""Prospective 1h experiment journal in the local automation database."""
import json
import math
import sqlite3

import pandas as pd

from . import autopilot_store as store, market_evidence, trade_filter
from .config import DB_PATH, TICKERS
from .research_features import near_rollover

HOUR = trade_filter.HOUR
DEADLINE = 180_000


def context(conn, symbol, source, now):
    row = conn.execute("SELECT * FROM decision_context WHERE symbol=? AND interval='1h' AND source_ts=? "
                       "AND recorded_at<=?", (symbol, source, now)).fetchone()
    reasons = []
    info = {"spread_bps": None, "next_event_minutes": None, "released_events": None,
            "calendar_current": False, "reasons": reasons}
    if row is None:
        reasons.append("missing_decision_context")
        return info
    if not source + HOUR <= row["quote_ts"] <= row["received_at"] <= row["recorded_at"] <= now:
        reasons.append("invalid_quote_clock")
    elif now - row["quote_ts"] > market_evidence.MAX_QUOTE_AGE:
        reasons.append("stale_quote")
    elif 0 < row["bid"] <= row["ask"] and math.isfinite(row["ask"]):
        info["spread_bps"] = 20000 * (row["ask"] - row["bid"]) / (row["ask"] + row["bid"])
    else:
        reasons.append("invalid_quote")
    events = json.loads(row["calendar"])
    feed = events.get("feed", {})
    current = (feed.get("state") == "current" and
               0 <= now - feed.get("provider_observed_at", 0) <= 180_000 and
               0 < feed.get("at", 0) <= row["recorded_at"] and events["as_of"] <= row["recorded_at"])
    info["calendar_current"] = current
    if current:
        upcoming = [e["scheduled_at"] for e in events["upcoming"] if e["importance"] >= 3
                    and e["observed_at"] <= row["recorded_at"] and now <= e["scheduled_at"] <= now + HOUR]
        if upcoming:
            info["next_event_minutes"] = (min(upcoming) - now) / 60000
            reasons.append("high_impact_event_in_horizon")
        info["released_events"] = sum(e["observed_at"] <= row["recorded_at"] and e["actual"] is not None
                                      and now - HOUR <= e["scheduled_at"] <= now for e in events["released"])
    else:
        reasons.append("calendar_unverified")
    info.update(slippage_bps=row["slippage_bps"], commission_bps=row["commission_bps"])
    return info


def record(conn, report, scores, now):
    for r in scores:
        source, sym, available = int(r["ts"]), r["symbol"], int(r["available_ts"])
        end = source + 2 * HOUR
        if (available != source + HOUR or available < max(report["ready_at"], report["last_label_end"])
                or not 0 <= now - available <= DEADLINE or near_rollover(pd.Series([available, end])).any()):
            continue
        receipt = conn.execute("SELECT close FROM price_receipts WHERE symbol=? AND interval='1h' AND ts=? "
                               "AND available_ts=? AND observed_at BETWEEN ? AND ?",
                               (sym, source, available, available, now)).fetchone()
        if receipt is None or receipt[0] != r["close"]:
            continue
        info = context(conn, sym, source, now)
        info.update(range_bps=r["range_bps"], p_big=r["p_big"], band_width_bps=r["width_bps"])
        spread = info["spread_bps"]
        if spread is not None and spread + info["slippage_bps"] + info["commission_bps"] >= r["range_bps"]:
            info["reasons"].append("cost_exceeds_predicted_range")
        selected = r["p_trade"] >= report["policies"]["range_meta"]["threshold"]
        action = "SHADOW_TRADE" if selected and not info["reasons"] else "WAIT"
        conn.execute("INSERT OR IGNORE INTO trade_filter_calls(model_id,symbol,source_ts,issued_at,target_end,close,"
                     "side,chart_score,trade_probability,selected,action,context_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (report["id"], sym, source, now, end, r["close"], 2 * int(r["long_side"]) - 1, r["chart"],
                      r["p_trade"], int(selected), action, json.dumps(info, allow_nan=False)))


def settle(conn, now):
    for r in conn.execute("SELECT rowid,* FROM trade_filter_calls WHERE resolution='pending' AND target_end+?<=?",
                          (market_evidence.MAX_QUOTE_AGE, now)).fetchall():
        end = r["target_end"]
        receipt = conn.execute("SELECT close FROM price_receipts WHERE symbol=? AND interval='1h' AND ts=? "
                               "AND available_ts=? AND observed_at BETWEEN ? AND ?", (r["symbol"], end-HOUR, end, end, now)).fetchone()
        if not receipt and now - end < 7 * 24 * HOUR:
            continue
        def quote(stamp, upper):
            return conn.execute("SELECT bid,ask FROM market_quotes WHERE symbol=? AND quote_ts BETWEEN ? AND ? "
                                "AND received_at BETWEEN quote_ts AND ? ORDER BY quote_ts,id LIMIT 1",
                                (r["symbol"], stamp, min(stamp + market_evidence.MAX_QUOTE_AGE, upper), now)).fetchone()
        entry, exit_q = quote(r["issued_at"] + 1, end - 1), quote(end, now)
        info = json.loads(r["context_json"])
        net = None
        if entry and exit_q and "slippage_bps" in info:
            ratio = exit_q["bid"] / entry["ask"] if r["side"] == 1 else exit_q["ask"] / entry["bid"]
            net = r["side"] * (ratio - 1) * 10000 - info["slippage_bps"] - info["commission_bps"]
        conn.execute("UPDATE trade_filter_calls SET resolution=?,scored_at=?,outcome=?,net_quote_bps=? WHERE rowid=?",
                     ("scored" if receipt else "missing_target", now, receipt[0]/r["close"]-1 if receipt else None, net, r["rowid"]))


def cycle(frame, now):
    from . import profit_shadow
    with store.connect() as conn:
        settle(conn, now)
        profit_shadow.settle(conn, now)
    if frame.empty:
        return
    fresh = frame[(frame.available_ts <= now) & (frame.available_ts >= now - DEADLINE)].groupby("symbol").tail(1)
    if fresh.empty:
        return
    report = trade_filter.latest()
    if report is None:
        return
    with store.connect() as conn:
        missing = any(r.available_ts >= report["ready_at"] and not conn.execute(
            "SELECT 1 FROM trade_filter_calls WHERE model_id=? AND symbol=? AND source_ts=?",
            (report["id"], r.symbol, int(r.ts))).fetchone() for r in fresh.itertuples())
        profit_missing = profit_shadow.needs_call(conn, now)
    if not missing and not profit_missing:
        return
    with sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        raw = pd.read_sql("SELECT symbol,ts,open,high,low,close,volume FROM candles WHERE interval='1h' "
                          "AND symbol IN (?,?,?) AND ts BETWEEN ? AND ? ORDER BY symbol,ts", conn,
                          params=(*TICKERS, now - 200 * 24 * HOUR, now))
        from .db import get_meta
        ai_enabled = (get_meta(conn, "ai_review") or {}).get("enabled", True)
    if missing:
        scores = trade_filter.shadow_scores(raw, now, report)
        with store.connect() as conn:
            if store.enabled(conn):
                record(conn, report, scores, store.now_ms())
    profit_shadow.cycle(raw, now, ai_enabled)


def view():
    report = trade_filter.latest()
    if report is None:
        return {"report": None, "calls": [], "forward": None}
    with store.connect() as conn:
        calls = [dict(r) for r in conn.execute("SELECT symbol,issued_at,side,trade_probability,action,context_json,resolution "
                 "FROM trade_filter_calls WHERE model_id=? ORDER BY issued_at DESC,symbol LIMIT 9", (report["id"],))]
        summary = dict(conn.execute("SELECT COUNT(*) AS cases,COUNT(outcome) AS scored,"
                 "COUNT(CASE WHEN action='SHADOW_TRADE' THEN net_quote_bps END) AS priced_calls,"
                 "AVG(CASE WHEN action='SHADOW_TRADE' THEN net_quote_bps END) AS mean_net_bps "
                 "FROM trade_filter_calls WHERE model_id=?", (report["id"],)).fetchone())
    for row in calls:
        row["context"] = json.loads(row.pop("context_json"))
    return {"report": report, "calls": calls, "forward": summary}
