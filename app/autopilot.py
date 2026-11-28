"""Unattended research, immutable forward forecasts, scoring and evidence-gated model serving.

python -m app.autopilot          : persistent worker (also starts with the application)
python -m app.autopilot --once   : one data/forecast/scoring cycle, no training thread
python -m app.autopilot --status : JSON status, no feeds or training

No broker/account/order module is imported by this worker. All money results here are virtual estimates.
"""
import argparse
import json
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import autopilot_evidence as evidence, autopilot_models as models, autopilot_store as store, research, forecast_audit, market_evidence, model_gate
from .config import DB_PATH, PREVIEW, TICKERS
from .days import IST, day_of, next_weekday
from .research_features import MINUTES, VERSION, available_at, near_rollover, prepare

EVERY = 30
DAY = 86_400_000
MAX_SHADOWS = 2
MAX_FORECAST_LAG = 180_000
MIN_DISK_BYTES = 2_000_000_000
WINDOWS = (1260, 504)
_stop = threading.Event()
_start_lock = threading.Lock()
_thread = None
_trainer = None
_feeder = None
_maintainer = None
_bundles = {}


def target_window(source_ts, interval):
    if interval == "1d":
        day = next_weekday(datetime.fromtimestamp(source_ts / 1000, IST).date())
        target = int(datetime.combine(day, datetime.min.time(), timezone.utc).timestamp() * 1000) + 4 * 3_600_000
    else:
        target = source_ts + MINUTES[interval] * 60_000
    return target, int(available_at(pd.Series([target]), interval).iloc[0])


def fetch_data(on_quote=None):
    """MT5 only. Reconnects on the next cycle; no pasted AI answers or order API calls."""
    from .db import connect
    from .autopilot_feed import refresh
    from . import mt5_feed
    failures, quotes = [], {}
    conn = connect()
    try:
        for symbol in TICKERS:
            try:
                for interval in ("15m", "1h"):
                    refresh(conn, symbol, interval)
                spread = mt5_feed.bidask(symbol)
                if spread:
                    market_evidence.record_quote(symbol, spread)
                quote = (spread['bid'],spread['time']) if spread else None
                if quote:
                    quotes[symbol] = quote
                    if on_quote:
                        on_quote(symbol, quote)
            except Exception as exc:
                failures.append(f"{symbol}: {type(exc).__name__}: {exc}")
    finally:
        conn.close()
    return quotes, failures


def recent_candles(interval, earliest_pending=None):
    if not DB_PATH.is_file():
        return pd.DataFrame()
    with sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True, timeout=30) as conn:
        parts = []
        for symbol in TICKERS:
            # Enough exact trailing context, plus older prices needed to settle outstanding forecasts after downtime.
            part = pd.read_sql("SELECT symbol,ts,open,high,low,close,volume FROM candles WHERE interval=? AND symbol=? "
                               "AND (ts >= COALESCE((SELECT ts FROM candles WHERE interval=? AND symbol=? "
                               "ORDER BY ts DESC LIMIT 1 OFFSET 1499),0) OR ts>=?) ORDER BY ts", conn,
                               params=(interval, symbol, interval, symbol, earliest_pending or 9_000_000_000_000))
            parts.append(part)
    return pd.concat(parts, ignore_index=True)


def settle(conn, raw, interval, now):
    """Score only the exact target candle after finalization. Never use the next available candle across a gap."""
    if raw.empty:
        return 0
    prices = {(r.symbol, int(r.ts)): float(r.close) for r in raw.itertuples() if np.isfinite(r.close) and r.close > 0}
    pending = conn.execute("SELECT * FROM forecasts WHERE interval=? AND resolution='pending' AND target_end<=?",
                           (interval, now)).fetchall()
    count = 0
    for forecast in pending:
        # Give the live sampler one complete observation window to capture a post-close bid/ask.
        if now < forecast['target_end'] + market_evidence.MAX_QUOTE_AGE:
            has_context=conn.execute('SELECT 1 FROM decision_context WHERE symbol=? AND interval=? AND source_ts=?',
                                     (forecast['symbol'],interval,forecast['source_ts'])).fetchone()
            if has_context and not conn.execute('SELECT 1 FROM market_quotes WHERE symbol=? AND quote_ts>=? AND received_at<=?',
                                                (forecast['symbol'],forecast['target_end'],now)).fetchone():
                continue
        receipt = conn.execute("SELECT close,observed_at FROM price_receipts WHERE symbol=? AND interval=? AND ts=? "
                               "AND available_ts<=observed_at AND observed_at<=?",
                               (forecast["symbol"], interval, forecast["target_ts"], now)).fetchone()
        if receipt is None or not np.isfinite(receipt["close"]) or receipt["close"] <= 0:
            if now - forecast["target_end"] > 7 * DAY:
                reason = "unverified_target" if (forecast["symbol"], forecast["target_ts"]) in prices else "missing_target"
                conn.execute("UPDATE forecasts SET resolution=?,scored_at=? WHERE id=? AND resolution='pending'",
                             (reason, now, forecast["id"]))
            continue
        close = receipt["close"]
        outcome = close / forecast["source_price"] - 1
        net = None
        if forecast["entry_price"] is not None and abs(forecast["prob_up"] - .5) >= .05:
            side = 1 if forecast["prob_up"] >= .5 else -1
            net = side * (close / forecast["entry_price"] - 1) * 10000 - forecast["cost_bps"]
        conn.execute("UPDATE forecasts SET outcome=?,net_bps=?,scored_at=?,resolution='scored' "
                     "WHERE id=? AND resolution='pending'", (outcome, net, now, forecast["id"]))
        conn.execute("INSERT INTO settlement_prices(forecast_id,close,observed_at) VALUES (?,?,?)",
                     (forecast["id"], close, receipt["observed_at"]))
        market_evidence.execution(conn, forecast, now)
        count += 1
    return count


def publish(conn, frame, interval, quotes, now, clock=None):
    """Only live decisions. A restart cannot fabricate missed forecasts or replace their probabilities."""
    if frame.empty or not store.enabled(conn):
        return 0
    latest = frame.groupby("symbol", sort=True).tail(1)
    latest = latest[(latest.available_ts <= now) & (latest.available_ts >= now - MAX_FORECAST_LAG)]
    latest = latest.dropna(subset=["ret_96", "ret_12"])
    if latest.empty:
        return 0
    candidates = conn.execute("SELECT * FROM candidates WHERE interval=? AND status IN ('shadow','active','standby','incumbent') "
                              "AND ready_at<=? ORDER BY created_at", (interval, now)).fetchall()
    confirmed, source_receipts = [], {}
    for row in latest.itertuples():
        receipt = conn.execute("SELECT close,observed_at FROM price_receipts WHERE symbol=? AND interval=? AND ts=? "
                               "AND available_ts<=observed_at AND observed_at<=?",
                               (row.symbol, interval, int(row.ts), now)).fetchone()
        valid = receipt is not None and receipt["close"] == float(row.close)
        confirmed.append(valid)
        if valid:
            source_receipts[(row.symbol, int(row.ts))] = receipt
        if not valid:
            for candidate in candidates:
                forecast_audit.note(conn, candidate["id"], row.symbol, interval, int(row.ts), int(row.available_ts),
                                    now, "source_final_price_unconfirmed")
    latest = latest.loc[confirmed]
    if latest.empty:
        return 0
    for row in latest.itertuples():
        market_evidence.context(conn,row,interval,frame,now)
    count = 0
    for candidate in candidates:
        try:
            bundle = _bundles.get(candidate["id"])
            if bundle is None:
                bundle = _bundles[candidate["id"]] = models.Bundle(candidate)
            p, ranges = bundle.predict(latest)
            cost_p = bundle.cost_predict(latest) if hasattr(bundle,'cost_predict') else None
            if cost_p is not None:
                # Validate every row before anything is written: a broken cost head must not leave forecasts
                # recorded without their cost probabilities.
                simplex = np.column_stack([np.asarray(cost_p[name], dtype=float) for name in ("down", "neutral", "up")])
                if simplex.shape[0] != len(latest) or not np.isfinite(simplex).all() or (simplex < -1e-9).any() \
                        or not np.allclose(simplex.sum(axis=1), 1., atol=1e-6):
                    raise ValueError("Cost model returned an invalid probability simplex")
            issued = max(now, clock()) if clock else now
            for i, row in enumerate(latest.itertuples()):
                target, end = target_window(int(row.ts), interval)
                if near_rollover(pd.Series([int(row.available_ts), end])).any():
                    continue
                if not int(row.available_ts) <= issued < end or issued - int(row.available_ts) > MAX_FORECAST_LAG:
                    forecast_audit.note(conn, candidate["id"], row.symbol, interval, int(row.ts), int(row.available_ts),
                                        issued, "inference_finished_after_deadline")
                    continue
                quote = quotes.get(row.symbol)
                entry, quote_ts = None, None
                if quote and np.isfinite(quote[0]) and quote[0] > 0 and int(row.available_ts) <= quote[1] <= issued \
                        and issued - quote[1] <= 90_000:
                    entry, quote_ts = float(quote[0]), int(quote[1])
                cur = conn.execute("INSERT OR IGNORE INTO forecasts(candidate_id,symbol,interval,source_ts,available_ts,issued_at,"
                                   "target_ts,target_end,source_price,entry_price,quote_ts,cost_bps,prob_up,prior_up,q10,q50,q90) "
                                   "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (candidate["id"], row.symbol, interval, int(row.ts), int(row.available_ts), issued, target, end,
                                    float(row.close), entry, quote_ts, bundle.manifest["costs_bps"][row.symbol], float(p[i]),
                                    bundle.manifest["prior_up"][row.symbol], *[float(v) for v in ranges[i]]))
                count += cur.rowcount
                if cur.rowcount:
                    source_receipt = source_receipts[(row.symbol, int(row.ts))]
                    conn.execute("INSERT INTO forecast_sources VALUES (?,?,?)",
                                 (cur.lastrowid, source_receipt["close"], source_receipt["observed_at"]))
                    if cost_p is not None:
                        spec = bundle.manifest["cost_target"]
                        conn.execute("INSERT INTO cost_forecasts VALUES (?,?,?,?,?)",
                                     (cur.lastrowid, float(cost_p["up"][i]), float(cost_p["down"][i]),
                                      spec["costs_bps"][row.symbol], spec["policy"]))
                forecast_audit.note(conn, candidate["id"], row.symbol, interval, int(row.ts), int(row.available_ts),
                                    issued, "recorded_before_outcome", detail="fresh_quote" if entry else "missing_or_stale_quote")
        except sqlite3.Error:
            raise  # storage failures are not evidence that the model artifact is broken
        except Exception as exc:
            conn.execute("UPDATE candidates SET status='quarantined',retired_at=? WHERE id=?", (now, candidate["id"]))
            store.event(conn, "model_quarantined", f"{candidate['id']}: {type(exc).__name__}: {exc}", interval, now)
            _bundles.pop(candidate["id"], None)
            for row in latest.itertuples():
                forecast_audit.note(conn, candidate["id"], row.symbol, interval, int(row.ts), int(row.available_ts),
                                    now, "model_inference_error", detail=f"{type(exc).__name__}: {exc}"[:500])
    return count


def forward_rows(conn, candidate_id, since=0):
    """Scored forecasts that count as evidence. Ones issued or resolved near the 17:00 New York rollover are left
    out (research_features.near_rollover); prepare() stopped making them, but older ones are still stored."""
    rows = pd.read_sql("SELECT f.*,ctx.recorded_at AS context_at,ctx.prior_up AS shared_prior,book.bid AS context_bid,"
                       "book.quote_ts AS execution_entry_ts,ex.exit_quote_ts AS execution_exit_ts,"
                       "ex.net_bps AS observed_net,ex.stress_net_bps,ex.status AS execution_status,"
                       "cost.prob_up_after_cost,cost.prob_down_after_cost FROM forecasts f JOIN settlement_prices s ON s.forecast_id=f.id "
                       "JOIN forecast_sources src ON src.forecast_id=f.id "
                       "LEFT JOIN decision_context ctx ON ctx.symbol=f.symbol AND ctx.interval=f.interval AND ctx.source_ts=f.source_ts "
                       "AND ctx.recorded_at<=f.issued_at LEFT JOIN execution_results ex ON ex.forecast_id=f.id "
                       "LEFT JOIN execution_entries book ON book.forecast_id=f.id AND book.quote_ts>=f.issued_at "
                       "LEFT JOIN cost_forecasts cost ON cost.forecast_id=f.id "
                       "WHERE candidate_id=? AND resolution='scored' AND issued_at>=? ORDER BY issued_at,symbol",
                       conn, params=(candidate_id, since))
    manifest_row = conn.execute("SELECT manifest FROM candidates WHERE id=?", (candidate_id,)).fetchone()
    manifest = json.loads(manifest_row[0]) if manifest_row else {}
    cost_spec = manifest.get("cost_target") or {}
    rows["prob_neutral_after_cost"] = 1 - rows.prob_up_after_cost - rows.prob_down_after_cost
    rows["cost_model_kind"] = cost_spec.get("kind", "legacy_dual" if cost_spec else "none")
    rows["cost_policy"] = cost_spec.get("policy")
    priors = cost_spec.get("class_priors", {})
    for index, name in enumerate(("down", "neutral", "up")):
        rows[f"prior_{name}_after_cost"] = rows.symbol.map(
            lambda symbol: (priors.get(symbol) or [np.nan, np.nan, np.nan])[index])
    rows['execution_verified'] = rows.execution_status.eq('verified_quote_estimate') & rows.context_at.notna() & rows.execution_entry_ts.notna()
    rows['prior_up'] = rows.shared_prior.fillna(rows.prior_up)
    gate = cost_spec.get("gate", {})
    direction_margin = float(gate.get("direction_margin", .05))
    matching_probability = float(gate.get("matching_class_probability", .55))
    signal = (rows.prob_up - .5).abs() >= direction_margin
    has_cost = rows.prob_up_after_cost.notna()
    signal &= ~has_cost | ((rows.prob_up >= .5) & (rows.prob_up_after_cost >= matching_probability)) | \
              ((rows.prob_up < .5) & (rows.prob_down_after_cost >= matching_probability))
    rows['net_bps']=pd.to_numeric(rows.observed_net,errors='coerce').where(signal & rows.execution_verified)
    rows['stress_net_bps']=pd.to_numeric(rows.stress_net_bps,errors='coerce').where(signal & rows.execution_verified)
    rows['entry_price']=rows.context_bid.where(rows.execution_verified)
    return rows[~(near_rollover(rows.available_ts) | near_rollover(rows.target_end))].reset_index(drop=True)


def promote(conn, candidate_id, interval, reason, now):
    """One atomic pointer change; historical forecasts and production model files are never overwritten."""
    conn.execute("UPDATE candidates SET status='retired',retired_at=? WHERE interval=? AND status='standby'", (now, interval))
    conn.execute("UPDATE candidates SET status='standby' WHERE interval=? AND status='active'", (interval,))
    conn.execute("UPDATE candidates SET status='active',promoted_at=? WHERE id=?", (now, candidate_id))
    store.event(conn, "promoted", f"{candidate_id}: {reason}", interval, now)


def review(conn, now):
    """Promotion only at 30-new-day checkpoints; degradation monitoring can suspend an active model sooner."""
    if not store.enabled(conn):
        return
    for interval in MINUTES:
        candidates = conn.execute("SELECT * FROM candidates WHERE interval=? AND status IN ('active','shadow','standby','incumbent') "
                                  "ORDER BY created_at", (interval,)).fetchall()
        frames, summaries, total_days = {}, {}, {}
        for candidate in candidates:
            all_rows = forward_rows(conn, candidate["id"])
            total_days[candidate["id"]] = int(pd.to_datetime(all_rows.issued_at, unit="ms", utc=True).dt.date.nunique()) if len(all_rows) else 0
            window = 365 if interval == "1d" else 120
            recent = all_rows[all_rows.issued_at >= now - window * DAY]
            frames[candidate["id"]] = recent
            summaries[candidate["id"]] = evidence.summarize(recent)
            conn.execute("UPDATE candidates SET evidence=? WHERE id=?", (json.dumps(summaries[candidate["id"]], allow_nan=False), candidate["id"]))
        active = next((c for c in candidates if c["status"] == "active"), None)
        reference = next((c for c in candidates if c['status']=='incumbent'), None)
        if active and evidence.deteriorated(summaries[active["id"]]):
            conn.execute("UPDATE candidates SET status='quarantined',retired_at=? WHERE id=?", (now, active["id"]))
            store.event(conn, "suspended", "Active model deteriorated; falling back to the existing model", interval, now)
            active = None
            standby = next((c for c in candidates if c["status"] == "standby" and summaries[c["id"]]["eligible"]
                            and reference is not None and model_gate.comparison(frames[c['id']],frames[reference['id']])['passed']), None)
            if standby:
                promote(conn, standby["id"], interval, "Previous champion still passes current forward criteria; rollback", now)
                active = standby
        for candidate in candidates:
            if candidate["status"] != "shadow":
                continue
            count = total_days[candidate["id"]]
            if count - candidate["reviewed_days"] < evidence.REVIEW_NEW_DAYS:
                continue
            summary = summaries[candidate["id"]]
            conn.execute("UPDATE candidates SET reviewed_days=?,last_review=? WHERE id=?", (count, now, candidate["id"]))
            comparator=active or reference
            paired=model_gate.comparison(frames[candidate['id']],frames[comparator['id']]) if comparator else {
                'passed':False,'matched':0,'reason':'Frozen Chart reference has not been registered'}
            summary['paired_comparison']=paired
            summary['checks']['paired_reference']=paired['passed']
            summary['eligible']=summary['eligible'] and paired['passed']
            conn.execute('UPDATE candidates SET evidence=? WHERE id=?',(json.dumps(summary,allow_nan=False),candidate['id']))
            beats=paired['passed']
            if summary["eligible"] and beats:
                promote(conn, candidate["id"], interval, "Independent forward criteria and paired comparison passed", now)
                active = candidate
            else:
                store.event(conn, "review_wait", f"{candidate['id']}: {summary['reason']}; {paired['reason']}; next review after 30 new scored days", interval, now)
        # Give each shadow time to accumulate real evidence. No infinite archive of models running inference.
        conn.execute("UPDATE candidates SET status='retired',retired_at=? WHERE interval=? AND status='shadow' AND ready_at<?",
                     (now, interval, now - (540 if interval == "1d" else 120) * DAY))


def cycle(download=True, now=None, background_feed=False):
    """Fast loop; heavy fitting runs in another thread so forecasts do not wait for research to finish."""
    now = store.now_ms() if now is None else now
    with store.connect() as conn:
        enabled = store.enabled(conn)
        store.put(conn, "heartbeat", now)
        feed_due = store.get(conn, "feed_next_due", 0)
        feed_failures = store.get(conn, "feed_failures", 0)
        saved_feed_errors = store.get(conn, "feed_errors", [])
        saved_quotes = store.get(conn, "quotes", {}) if background_feed else {}
    quotes, failures = (saved_quotes, list(saved_feed_errors) if download or background_feed else [])
    if download and not background_feed and enabled and now >= feed_due:
        try:
            quotes, failures = fetch_data()
        except Exception as exc:
            failures = [f"{type(exc).__name__}: {exc}"]
        feed_failures = feed_failures + 1 if failures else 0
        delay = min(300_000, EVERY * 1000 * 2 ** min(feed_failures, 4))
        with store.connect() as conn:
            store.put(conn, "feed_failures", feed_failures)
            store.put(conn, "feed_errors", failures)
            store.put(conn, "feed_next_due", store.now_ms() + delay)
    # Fetching may take time. Forecast timestamps must reflect actual time AFTER receipt.
    decision_time = max(now, store.now_ms()) if download or background_feed else now
    made, scored, feeds = 0, 0, {}
    for interval in MINUTES:
        raw, frame = pd.DataFrame(), None
        started = store.now_ms()
        try:
            with store.connect() as conn:
                earliest = conn.execute("SELECT MIN(target_ts) FROM forecasts WHERE interval=? AND resolution='pending'",
                                        (interval,)).fetchone()[0]
            raw = recent_candles(interval, earliest)
            if raw.empty:
                feeds[interval] = {"state": "missing", "latest": None}
                with store.connect() as conn:
                    forecast_audit.cycle_record(conn, interval, started, store.now_ms(), error="No stored candles")
                continue
            frame, _ = prepare(raw, interval, decision_time)
            latest = frame.groupby("symbol").available_ts.max()
            latest_time = int(latest.min()) if len(latest) == 3 else 0
            feeds[interval] = {"state": "current" if 0 <= decision_time - latest_time <= MAX_FORECAST_LAG else "waiting_for_bar",
                               "latest": latest_time}
            with store.connect() as conn:
                interval_scored = settle(conn, raw, interval, decision_time)
                interval_made = 0
                scored += interval_scored
                if enabled:
                    interval_made = publish(conn, frame, interval, quotes, decision_time,
                                    clock=store.now_ms if download or background_feed else None)
                    made += interval_made
                observed = store.now_ms() if download or background_feed else decision_time
                forecast_audit.observe(conn, raw, frame, interval, observed)
                forecast_audit.cycle_record(conn, interval, started, store.now_ms(), latest_time, interval_made, interval_scored)
                store.put(conn, f"latest_{interval}", latest_time)
            if interval == "1h" and enabled and not PREVIEW:
                from . import trade_shadow
                try:
                    trade_shadow.cycle(frame, observed)
                except Exception as exc:
                    failures.append(f"1h trade filter: {type(exc).__name__}: {exc}")
        except Exception as exc:
            failures.append(f"{interval}: {type(exc).__name__}: {exc}")
            feeds[interval] = {"state": "error", "latest": None}
            with store.connect() as conn:
                forecast_audit.observe(conn, raw, frame, interval, decision_time, error=exc)
                forecast_audit.cycle_record(conn, interval, started, store.now_ms(), error=exc)
    with store.connect() as conn:
        # Review when new outcomes arrive, and once after restarting to recheck the serving state.
        if scored or not store.get(conn, "reviewed_at"):
            review(conn, decision_time)
            store.put(conn, "reviewed_at", decision_time)
        store.put(conn, "feeds", feeds)
        previous = store.get(conn, "errors", [])
        store.put(conn, "errors", failures)
        if failures and failures != previous:
            store.event(conn, "feed_error", "; ".join(failures)[:1500], at=decision_time)
        if previous and not failures:
            store.event(conn, "recovered", "Data processing resumed", at=decision_time)
        store.put(conn, "heartbeat", store.now_ms())
        store.put(conn, "last_cycle", {"at": decision_time, "forecasts": made, "scored": scored})
        retained = {r[0] for r in conn.execute("SELECT id FROM candidates WHERE status IN ('active','shadow','standby','incumbent')")}
        for key in list(_bundles):
            if key not in retained:
                _bundles.pop(key, None)
    return {"forecasts": made, "scored": scored, "errors": failures}


def train_next():
    """One bounded candidate at a time, new data only; persistent exponential retry after failures."""
    now = store.now_ms()
    with store.connect() as conn:
        if not store.enabled(conn):
            return False
        selected = None
        for job in conn.execute("SELECT * FROM schedule ORDER BY last_attempt,interval").fetchall():
            interval = job["interval"]
            latest = store.get(conn, f"latest_{interval}", 0)
            shadows = conn.execute("SELECT COUNT(*) FROM candidates WHERE interval=? AND status='shadow' AND id NOT LIKE 'chart-%'", (interval,)).fetchone()[0]
            if shadows >= MAX_SHADOWS or now < job["next_due"] or not latest:
                continue
            # A second predeclared window can seed the second challenger; later retries require new observations.
            if job["runs"] >= 2 and latest <= job["last_data_ts"]:
                continue
            selected = dict(job)
            selected["latest"] = latest
            conn.execute("UPDATE schedule SET last_attempt=?,next_due=?,stage='Preparing scheduled comparison' WHERE interval=?",
                         (now, now + 3_600_000, interval))
            break
        if selected is None:
            return False
    interval = selected["interval"]
    try:
        if shutil.disk_usage(store.DIRECTORY).free < MIN_DISK_BYTES:
            raise ValueError("Less than 2 GB free: training deferred; existing forecasting continues")
        config = research.validate_config(interval, max_days=WINDOWS[selected["runs"] % len(WINDOWS)])
        result = research.execute(config)
        if result["status"] == "reused":
            result = next(r for r in research.records() if r["id"] == result["report"]["reused_run"])
        if result["status"] != "completed":
            raise ValueError(result.get("error", "Historical experiment did not complete"))
        with store.connect() as conn:
            if not store.enabled(conn):
                conn.execute("UPDATE schedule SET stage='Paused after comparison',next_due=? WHERE interval=?", (store.now_ms() + DAY, interval))
                return False
            conn.execute("UPDATE schedule SET stage='Refitting fresh forward candidate',run_id=? WHERE interval=?", (result["id"], interval))
        models.fit_bundle(result, research.read_candles(interval))
        with store.connect() as conn:
            conn.execute("UPDATE schedule SET last_data_ts=?,next_due=?,failures=0,runs=runs+1,stage='Forward candidate collecting evidence',run_id=? WHERE interval=?",
                         (selected["latest"], store.now_ms() + DAY, result["id"], interval))
        return True
    except Exception as exc:
        failures = selected["failures"] + 1
        delay = min(6 * 3_600_000, 300_000 * 2 ** min(failures - 1, 7))
        with store.connect() as conn:
            conn.execute("UPDATE schedule SET failures=?,next_due=?,stage=? WHERE interval=?",
                         (failures, store.now_ms() + delay, f"Retry scheduled: {type(exc).__name__}: {exc}"[:500], interval))
            store.event(conn, "training_retry", f"{exc}; retry in {delay // 60000} minutes", interval)
        return False


def trainer(lease_stop):
    next_filter_attempt = 0
    while not _stop.is_set() and not lease_stop.is_set():
        try:
            if not PREVIEW:
                model_gate.ensure_references()
                if store.now_ms() >= next_filter_attempt:
                    from . import trade_filter
                    next_filter_attempt = store.now_ms() + 6 * 3_600_000
                    with store.connect() as conn:
                        enabled = store.enabled(conn)
                    if enabled and trade_filter.latest() is None and shutil.disk_usage(store.DIRECTORY).free >= MIN_DISK_BYTES:
                        trade_filter.run()
            worked = train_next()
        except Exception as exc:
            with store.connect() as conn:
                store.event(conn, "worker_error", f"Training supervisor: {type(exc).__name__}: {exc}")
            worked = False
        lease_stop.wait(2 if worked else 60)


def feeder(lease_stop):
    """Slow terminal IPC never blocks forecast issuance, scoring or the main heartbeat."""
    def save_quote(symbol, quote):
        with store.connect() as conn:
            quotes = store.get(conn, "quotes", {})
            quotes[symbol] = [float(quote[0]), int(quote[1])]
            store.put(conn, "quotes", quotes)

    while not _stop.is_set() and not lease_stop.is_set():
        try:
            with store.connect() as conn:
                due = store.enabled(conn) and store.now_ms() >= store.get(conn, "feed_next_due", 0)
                failures = store.get(conn, "feed_failures", 0)
            if due:
                with store.connect() as conn:
                    store.put(conn, "feed_started_at", store.now_ms())
                try:
                    _, errors = fetch_data(on_quote=save_quote)
                except Exception as exc:
                    errors = [f"{type(exc).__name__}: {exc}"]
                failures = failures + 1 if errors else 0
                with store.connect() as conn:
                    store.put(conn, "feed_errors", errors)
                    store.put(conn, "feed_failures", failures)
                    store.put(conn, "feed_completed_at", store.now_ms())
                    store.put(conn, "feed_next_due", store.now_ms() + min(300_000, EVERY * 1000 * 2 ** min(failures, 4)))
        except Exception:
            # A storage outage is also caught by the main loop and supervisor. Retry without losing the lease.
            pass
        lease_stop.wait(5)


def reconcile_versions():
    """A feature-rule change requires fresh models and evidence, even if column names are unchanged."""
    with store.connect() as conn:
        if store.get(conn,'gate_policy') != model_gate.POLICY:
            conn.execute("UPDATE candidates SET status='shadow',promoted_at=NULL WHERE status IN ('active','standby')")
            store.put(conn,'gate_policy',model_gate.POLICY)
            store.put(conn,'reviewed_at',0)
            store.event(conn,'promotion_policy_changed','All families must qualify under the shared observed-cost gate')
        for row in conn.execute("SELECT id,interval,manifest FROM candidates WHERE status IN ('shadow','active','standby','incumbent')").fetchall():
            if json.loads(row["manifest"]).get("feature_version") != VERSION:
                conn.execute("UPDATE candidates SET status='quarantined',retired_at=? WHERE id=?", (store.now_ms(), row["id"]))
                conn.execute("UPDATE schedule SET next_due=0,last_data_ts=0 WHERE interval=?", (row["interval"],))
                store.event(conn, "version_changed", f"{row['id']}: feature rules changed; fresh evidence required", row["interval"])


def run():
    global _trainer, _feeder, _maintainer
    from . import lease_guard, mcx_feed, operations
    _depth = None
    # One leader owns both forecasting and scheduling, even if the UI server and login task coexist.
    while not _stop.is_set():
        try:
            with research.run_lock(store.DIRECTORY / "leader.lock"):
                lease_stop = threading.Event()
                # A USB drive reset can kill this lock while the process lives on; see app/lease_guard.py.
                guard = lease_guard.Guard(store.DIRECTORY / "leader.lock")
                try:
                    reconcile_versions()
                    _trainer = threading.Thread(target=trainer, args=(lease_stop,), name="autopilot_research", daemon=True)
                    _trainer.start()
                    _feeder = threading.Thread(target=feeder, args=(lease_stop,), name="autopilot_feed", daemon=True)
                    _feeder.start()
                    _maintainer = threading.Thread(target=operations.run, args=(lease_stop, _stop), name="autopilot_operations", daemon=True)
                    _maintainer.start()
                    # MCX gold depth collection to project files; independent of forecasting and never places orders.
                    _depth = threading.Thread(target=mcx_feed.run, args=(lease_stop,), name="mcx_depth", daemon=True)
                    _depth.start()
                    with store.connect() as conn:
                        store.put(conn, "leader_pid", os.getpid())
                        store.put(conn, "feature_version", VERSION)
                        store.event(conn, "started", "Autonomous worker acquired the leader lease")
                    backoff = EVERY
                    while not _stop.is_set():
                        lease = guard.check()
                        if lease != "ok":
                            try:
                                with store.connect() as conn:
                                    store.event(conn, "lease_" + lease, "Leader lock lost (drive reset?); " + (
                                        "taken back" if lease == "reacquired" else "another worker leads now, this one waits"))
                            except Exception:
                                pass
                            if lease == "lost":
                                break
                        try:
                            cycle(download=False, background_feed=True)
                            backoff = EVERY
                        except Exception as exc:
                            try:
                                with store.connect() as conn:
                                    store.put(conn, "errors", [f"Supervisor: {type(exc).__name__}: {exc}"])
                            except Exception:
                                pass
                            backoff = min(300, backoff * 2)
                        if _trainer is not None and not _trainer.is_alive():
                            _trainer = threading.Thread(target=trainer, args=(lease_stop,), name="autopilot_research", daemon=True)
                            _trainer.start()
                        if _feeder is not None and not _feeder.is_alive():
                            _feeder = threading.Thread(target=feeder, args=(lease_stop,), name="autopilot_feed", daemon=True)
                            _feeder.start()
                        if _maintainer is not None and not _maintainer.is_alive():
                            _maintainer = threading.Thread(target=operations.run, args=(lease_stop, _stop), name="autopilot_operations", daemon=True)
                            _maintainer.start()
                        if not _depth.is_alive():
                            _depth = threading.Thread(target=mcx_feed.run, args=(lease_stop,), name="mcx_depth", daemon=True)
                            _depth.start()
                        _stop.wait(backoff)
                finally:
                    lease_stop.set()
                    # Retain leadership until an in-flight fitting task finishes; another process must not race it.
                    if _trainer is not None:
                        _trainer.join()
                    if _feeder is not None:
                        _feeder.join()
                    if _maintainer is not None:
                        _maintainer.join()
                    if _depth is not None:
                        _depth.join(timeout=30)
                    guard.close()
        except ValueError:
            _stop.wait(60)  # another healthy process owns the same data folder
        except Exception:
            _stop.wait(60)


def start():
    global _thread
    if PREVIEW:
        return
    with _start_lock:
        if _thread and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=run, name="autopilot", daemon=True)
        _thread.start()


def stop():
    _stop.set()


def promoted_prediction(symbol, interval, source_ts=None, as_of=None, now=None):
    """Serving reads an already-issued exact-horizon forecast; it never recomputes or backfills a signal."""
    now = store.now_ms() if now is None else now
    if not (store.DIRECTORY / "automation.db").is_file():
        return None
    with store.connect() as conn:
        if not store.enabled(conn):
            return None
        heartbeat = store.get(conn, "heartbeat", 0)
        if not 0 <= now - heartbeat <= 300_000:
            return None
        rows = conn.execute("SELECT f.*,c.promoted_at,c.manifest,cost.prob_up_after_cost,cost.prob_down_after_cost,ctx.recorded_at AS context_at "
                            "FROM forecasts f JOIN candidates c ON f.candidate_id=c.id "
                            "LEFT JOIN cost_forecasts cost ON cost.forecast_id=f.id "
                            "LEFT JOIN decision_context ctx ON ctx.symbol=f.symbol AND ctx.interval=f.interval AND ctx.source_ts=f.source_ts AND ctx.recorded_at<=f.issued_at "
                            "WHERE c.status='active' AND f.symbol=? AND f.interval=? AND f.issued_at<=? AND f.target_end>? "
                            "AND f.issued_at>=c.promoted_at ORDER BY f.issued_at DESC LIMIT 3", (symbol, interval, now, now)).fetchall()
        for row in rows:
            if source_ts is not None and row["source_ts"] != source_ts:
                continue
            if as_of is not None and day_of(row["source_ts"]) != as_of:
                continue
            manifest = json.loads(row["manifest"])
            cost_spec = manifest.get("cost_target") or {}
            gate = cost_spec.get("gate", {})
            direction_margin = float(gate.get("direction_margin", .05))
            matching_probability = float(gate.get("matching_class_probability", .55))
            trade_eligible = abs(row["prob_up"] - .5) >= direction_margin and row["context_at"] is not None
            if cost_spec and row["prob_up_after_cost"] is None:
                trade_eligible = False
            if row["prob_up_after_cost"] is not None:
                matching = row["prob_up_after_cost"] if row["prob_up"] >= .5 else row["prob_down_after_cost"]
                trade_eligible &= matching >= matching_probability
            neutral = None if row["prob_up_after_cost"] is None else max(
                0., 1 - row["prob_up_after_cost"] - row["prob_down_after_cost"])
            class_probability = {"down": row["prob_down_after_cost"], "neutral": neutral,
                                 "up": row["prob_up_after_cost"]}
            finite_class = {name: value for name, value in class_probability.items() if value is not None}
            cost_class = max(finite_class, key=finite_class.get) if finite_class else None
            return {"prob_up": row["prob_up"], "candidate_id": row["candidate_id"], "issued_at": row["issued_at"],
                    "trade_eligible": bool(trade_eligible), "trade_direction":
                        ("up" if row["prob_up"] >= .5 else "down") if trade_eligible else None,
                    "prob_up_after_cost": row["prob_up_after_cost"],
                    "prob_down_after_cost": row["prob_down_after_cost"],
                    "prob_neutral_after_cost": neutral, "cost_class": cost_class,
                    "cost_model_kind": cost_spec.get("kind", "legacy_dual" if cost_spec else None),
                    "cost_policy": cost_spec.get("policy"),
                    "range_kind": manifest.get("ranges_method", "conditional_quantiles"),
                    "target_end": row["target_end"], "source": "autopilot", "q10": row["q10"],
                    "q50": row["q50"], "q90": row["q90"]}
    return None


def view():
    with store.connect() as conn:
        heartbeat = store.get(conn, "heartbeat")
        enabled = store.enabled(conn)
        online = bool(heartbeat and 0 <= store.now_ms() - heartbeat < 300_000)
        candidates = []
        for row in conn.execute("SELECT * FROM candidates ORDER BY created_at DESC LIMIT 30"):
            manifest = json.loads(row["manifest"])
            candidates.append({k: row[k] for k in ("id", "interval", "status", "ready_at", "run_id", "promoted_at")} |
                              {"selected": manifest["selected"], "max_days": manifest["max_days"],
                               "training_until": manifest["training_until"], "evidence": json.loads(row["evidence"] or "null")})
        counters = dict(conn.execute("SELECT resolution,COUNT(*) FROM forecasts GROUP BY resolution").fetchall())
        forecasts = [dict(r) for r in conn.execute("SELECT f.symbol,f.interval,f.issued_at,f.target_end,f.prob_up,f.resolution,"
                                                  "c.status,c.id AS candidate_id FROM forecasts f JOIN candidates c ON f.candidate_id=c.id "
                                                  "ORDER BY f.issued_at DESC,f.id DESC LIMIT 12")]
        return {"enabled": enabled, "online": online, "state": "paused" if not enabled else "running" if online else "offline",
                "heartbeat": heartbeat, "errors": store.get(conn, "errors", []), "feeds": store.get(conn, "feeds", {}),
                "feed_retry_at": store.get(conn, "feed_next_due"),
                "last_cycle": store.get(conn, "last_cycle"), "counts": counters, "candidates": candidates,
                "schedule": [dict(r) for r in conn.execute("SELECT * FROM schedule ORDER BY interval")],
                "events": [dict(r) for r in conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT 30")],
                "forecasts": forecasts, "startup": startup_status(),
                "policy": {"minimum_forward_days": evidence.MIN_DAYS, "minimum_signals": evidence.MIN_SIGNALS,
                           "review_every_new_days": evidence.REVIEW_NEW_DAYS, "max_shadow_models_per_horizon": MAX_SHADOWS,
                           "execution": "virtual_only", "research_windows": list(WINDOWS)}}


def startup_status():
    try:
        return json.loads((store.DIRECTORY / "startup.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--no-download", action="store_true")
    args = parser.parse_args()
    if args.status:
        print(json.dumps(view(), indent=2))
    elif args.once:
        with research.run_lock(store.DIRECTORY / "leader.lock"):
            print(json.dumps(cycle(download=not args.no_download), indent=2))
    else:
        try:
            run()
        except KeyboardInterrupt:
            stop()
