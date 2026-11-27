"""Observed forecast coverage. Missing historical telemetry is never presented as a known cause."""
import pandas as pd

from . import autopilot_store as store
from .research_features import MINUTES, available_at, near_rollover

LAG = 180_000
DAY = 86_400_000


def note(conn, candidate_id, symbol, interval, source_ts, available, now, reason, eligible=True, detail=None):
    """Keep the first observation, latest reason and any subsequently published forecast."""
    forecast = conn.execute("SELECT id FROM forecasts WHERE candidate_id=? AND symbol=? AND source_ts=?",
                            (candidate_id, symbol, source_ts)).fetchone()
    status = "published" if forecast else "excluded" if not eligible else "missed" if now > available + LAG else "waiting"
    if forecast:
        reason = "recorded_before_outcome"
    conn.execute("INSERT INTO forecast_audit VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
                 "ON CONFLICT(candidate_id,symbol,source_ts) DO UPDATE SET last_seen=excluded.last_seen,"
                 "status=CASE WHEN forecast_audit.status='published' THEN 'published' ELSE excluded.status END,"
                 "reason=CASE WHEN forecast_audit.status='published' THEN forecast_audit.reason ELSE excluded.reason END,"
                 "forecast_id=COALESCE(excluded.forecast_id,forecast_audit.forecast_id),detail=excluded.detail",
                 (candidate_id, symbol, interval, source_ts, available, available + LAG, now, now, int(eligible),
                  status, reason, forecast[0] if forecast else None, detail))


def observe(conn, raw, frame, interval, now, error=None):
    from .autopilot import target_window
    start = store.get(conn, "coverage_started_at")
    if start is None:
        start = now
        store.put(conn, "coverage_started_at", start)
    if raw.empty:
        return
    seen = raw[["symbol", "ts"]].copy()
    seen["available"] = available_at(seen.ts, interval)
    # Revisit retained source bars so late arrivals are counted, without querying once per old opportunity.
    seen = seen[(seen.available >= start) & (seen.available <= now)].copy()
    if seen.empty:
        return
    seen["end"] = ([target_window(int(ts), interval)[1] for ts in seen.ts] if interval == "1d"
                   else seen.available + MINUTES[interval] * 60_000)
    seen["rollover"] = near_rollover(seen.available) | near_rollover(seen.end)
    existing_rows = {(r["candidate_id"], r["symbol"], r["source_ts"]): r for r in conn.execute(
        "SELECT * FROM forecast_audit WHERE interval=? AND source_ts>=?", (interval, int(seen.ts.min())))}
    valid = {(r.symbol, int(r.ts)): r for r in frame.itertuples()} if frame is not None else {}
    candidates = conn.execute("SELECT id,ready_at,retired_at,status FROM candidates WHERE interval=?", (interval,)).fetchall()
    enabled = store.enabled(conn)
    for row in seen.itertuples():
        source, available = int(row.ts), int(row.available)
        rollover = bool(row.rollover)
        for candidate in candidates:
            if candidate["ready_at"] > available + LAG or (candidate["retired_at"] and candidate["retired_at"] < available):
                continue
            existing = existing_rows.get((candidate["id"], row.symbol, source))
            if existing and existing["status"] in ("published", "missed", "excluded"):
                continue
            values = valid.get((row.symbol, source))
            eligible = True
            if rollover:
                reason, eligible = "rollover_excluded", False
            elif not enabled:
                reason, eligible = "automation_paused", False
            elif existing and existing["reason"] in ("model_inference_error", "inference_finished_after_deadline", "feature_or_cycle_error", "source_final_price_unconfirmed"):
                reason = existing["reason"]
            elif candidate["status"] not in ("shadow", "active", "standby", "incumbent"):
                reason, eligible = "model_unavailable", False
            elif error:
                reason = "feature_or_cycle_error"
            elif now > available + LAG:
                reason = existing["reason"] if existing else "first_observed_after_deadline_cause_unknown"
            elif values is None:
                reason = "feature_row_unavailable"
            elif pd.isna(values.ret_96) or pd.isna(values.ret_12):
                reason, eligible = "insufficient_history", False
            else:
                reason = "awaiting_forecast"
            note(conn, candidate["id"], row.symbol, interval, source, available, now, reason, eligible,
                 str(error)[:500] if error else existing["detail"] if existing else None)
    if len(seen):
        store.put(conn, f"coverage_cursor_{interval}", int(seen.available.max()))


def coverage(conn, since=0, until=None):
    until = until or store.now_ms()
    groups = [dict(r) for r in conn.execute(
        "SELECT interval,status,reason,COUNT(*) AS n FROM forecast_audit WHERE available_ts>=? AND available_ts<? "
        "GROUP BY interval,status,reason ORDER BY interval,status,reason", (since, until))]
    totals = {key: sum(r["n"] for r in groups if r["status"] == key) for key in ("published", "missed", "waiting", "excluded")}
    denominator = totals["published"] + totals["missed"]
    return {"started_at": store.get(conn, "coverage_started_at"), "from": since, "until": until,
            **totals, "coverage_pct": round(100 * totals["published"] / denominator, 2) if denominator else None,
            "groups": groups, "scope": "Observed stored candles since audit installation; missing feed candles are reported separately"}


def cycle_record(conn, interval, started, finished, latest=None, published=0, scored=0, error=None):
    conn.execute("INSERT INTO cycle_audit(started,finished,interval,latest,published,scored,error) VALUES (?,?,?,?,?,?,?)",
                 (started, finished, interval, latest, published, scored, str(error)[:500] if error else None))
    conn.execute("DELETE FROM cycle_audit WHERE finished<?", (finished - 35 * DAY,))
