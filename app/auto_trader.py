"""Persistent automatic PAPER portfolio. No broker order or account API is imported.

One SQLite lease serializes data jobs across processes. Portfolio mutations use
short IMMEDIATE transactions and re-check session state after slow AI/data calls.
"""
from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import auto_context, auto_market, auto_model, auto_rules, auto_execution, auto_calendar, auto_data_quality, auto_evaluation, auto_actions
from .config import MARKET_DIR

IST = auto_model.IST
COST_BPS = 20  # Combined estimated fees, spread and slippage, round trip; not a broker tariff.
STYLES = {
    "intraday": ("Same-day stocks", "Stock trades that finish within the market day.", "stock", "5min", 30),
    "scalping": ("Quick trades", "Short stock trades, checked once a minute; not high-frequency trading.", "stock", "1min", 7),
    "options": ("Options", "Buy fully paid option premiums in whole contract lots. No option selling.", "option", "5min", 30),
    "futures": ("Futures", "Whole contracts funded at full notional value. No assumed leverage.", "future", "5min", 30),
    "commodities": ("Gold & commodities", "Commodity contracts need verified units and historical prices.", "commodity", "5min", 30),
    "forex": ("Currency pairs", "Exchange currency contracts need verified rupee conversion and units.", "forex", "5min", 30),
    "swing": ("Multi-day stocks", "Stock trades that can remain open for several market days.", "stock", "60min", 90),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS auto_sessions(id TEXT PRIMARY KEY, created_at INTEGER, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auto_positions(id TEXT PRIMARY KEY, session_id TEXT NOT NULL, instrument_id TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(session_id,instrument_id));
CREATE TABLE IF NOT EXISTS auto_trades(id TEXT PRIMARY KEY, session_id TEXT NOT NULL, at INTEGER, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auto_decisions(id TEXT PRIMARY KEY, session_id TEXT NOT NULL, at INTEGER, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auto_events(session_id TEXT, event_key TEXT, PRIMARY KEY(session_id,event_key));
CREATE TABLE IF NOT EXISTS auto_settings(key TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auto_models(id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auto_jobs(id TEXT PRIMARY KEY, created_at INTEGER, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auto_lease(name TEXT PRIMARY KEY, token TEXT, until_ms INTEGER);
"""
_stop = threading.Event()
_thread = None
_lock = threading.RLock()


def now_ms():
    return int(time.time() * 1000)


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"))


@contextmanager
def connect():
    MARKET_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(MARKET_DIR / "auto_trader.db", timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def setting(conn, key, default=None):
    row = conn.execute("SELECT data FROM auto_settings WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO auto_settings VALUES (?,?)", (key, encode(value)))


def latest(conn):
    row = conn.execute("SELECT data FROM auto_sessions ORDER BY created_at DESC,rowid DESC LIMIT 1").fetchone()
    return json.loads(row[0]) if row else None


def save_session(conn, session):
    conn.execute("INSERT OR REPLACE INTO auto_sessions VALUES (?,?,?)", (session["id"], session["started_at"], encode(session)))


def roll_day(session, at):
    day = datetime.fromtimestamp(at / 1000, IST).date().isoformat()
    if session.get("day") != day:
        session.update(day=day, day_equity=session.get("last_equity", session["capital"]), daily_stopped=False)


def positions(conn, sid):
    return [json.loads(row[0]) for row in conn.execute("SELECT data FROM auto_positions WHERE session_id=?", (sid,))]


def fresh(quote, at=None):
    at = at or now_ms()
    if not quote or quote.get("stale", True) or not quote.get("market_open"):
        return False
    try:
        return (math.isfinite(float(quote["price"])) and quote["price"] > 0
                and -10_000 <= at - int(quote["market_ts"]) <= 120_000
                and -10_000 <= at - int(quote["received_at"]) <= 120_000)
    except (ValueError, TypeError, KeyError):
        return False


def account(session, holdings, trades):
    invested = sum(p["allocated"] for p in holdings)
    unrealized = sum(p["net"] for p in holdings)
    realized = sum(t["net"] for t in trades)
    equity = session["cash"] + sum(p["current_price"] * p["quantity"] * p["price_multiplier"] -
        auto_execution.fee(p, p["strategy"], "sell", p["current_price"]*p["quantity"]*p["price_multiplier"],
                           p.get("cost_profile", session.get("cost_profile")))["total"] for p in holdings)
    return {"equity": equity, "net": equity - session["capital"], "realized": realized,
            "unrealized": unrealized, "invested": invested,
            "required_reserve": min(session["capital"], max(0, equity)) * .2,
            "free_cash": max(0, session["cash"] - min(session["capital"], max(0, equity)) * .2),
            "fees": sum(t["fees"] for t in trades) + sum(p["entry_cost"] for p in holdings),
            "cost_note": "Charges use the saved profile; bid/ask depth and adverse slippage affect fills separately. Unconfirmed tariffs remain estimates."}


def view():
    at = now_ms()
    catalog = auto_market.catalog_status()
    with connect() as conn:
        session = latest(conn)
        holdings = positions(conn, session["id"]) if session else []
        for p in holdings:
            p["stale"] = at - p.get("quote_at", 0) > 120_000 or p.get("stale", True)
        trades = [json.loads(row[0]) for row in conn.execute("SELECT data FROM auto_trades WHERE session_id=? ORDER BY at DESC", (session["id"] if session else "",))]
        decisions = [json.loads(row[0]) for row in conn.execute("SELECT data FROM auto_decisions WHERE session_id=? ORDER BY at DESC,rowid DESC LIMIT 20", (session["id"] if session else "",))]
        busy = conn.execute("SELECT 1 FROM auto_lease WHERE until_ms>?", (at,)).fetchone() is not None
        news = setting(conn, "news", {"state": "not_checked", "detail": "A public headline sample is fetched when a session checks the market."})
        claude = setting(conn, "claude", auto_context.claude_status())
        last_error = setting(conn, "error")
        profile = setting(conn, "cost_profile", auto_execution.validate_profile())
        calendar = auto_calendar.view(conn, at)
        heartbeat = setting(conn, "monitor_heartbeat")
        model_scan = setting(conn, "model_scan", {})
    styles = []
    for ident, (name, description, kind, _, _) in STYLES.items():
        reason = "Requires fresh prices, enough earlier candles, a qualifying model and an affordable whole lot."
        state = "available_to_check" if catalog.get("counts", {}).get(kind) else "waiting_for_data"
        if ident == "commodities":
            state, reason = "needs_data", "Waiting for verified contract price units. Kotak does not supply MCX history."
        if ident == "forex":
            state, reason = "available_to_check", "USD/INR, EUR/INR and GBP/INR futures require verified 1,000-unit contracts, supported history and full notional funding. Other pairs wait for verified units."
        styles.append({"id": ident, "name": name, "description": description, "state": state, "reason": reason})
    detail = f"{catalog['count']:,} catalogue instruments. All eligible NSE cash shares are quote-screened in batches; model checks rotate separately."
    if not catalog.get("configured"):
        detail = "Save your Kotak Neo Trade API connection in Settings."
    elif catalog.get("errors"):
        detail += " " + " ".join(catalog["errors"][:2])
    return {"mode": "paper", "live_orders_enabled": False, "session": session, "positions": holdings, "trades": trades[:200],
            "account": account(session, holdings, trades) if session else dict(equity=0, net=0, realized=0, unrealized=0, invested=0, fees=0),
            "decisions": decisions, "strategies": styles, "busy": busy, "last_error": last_error,
            "benchmarks": auto_market.benchmarks(),
            "cost_profile": profile, "calendar": calendar, "scanner": {**auto_market.scan_status(), "models": model_scan},
            "alerts": ([{"level":"warning", "message":"Some holdings need fresh executable prices. Exits remain pending."}] if any(p.get("stale") or p.get("pending_exit") for p in holdings) else []) +
                      ([{"level":"warning", "message":"Position monitor heartbeat is delayed. Keep the app running; new entries require reconciliation."}] if session and session["state"]=="running" and (not heartbeat or at-heartbeat>180000) else []),
            "providers": {"kotak": {"state": "catalogue_ready" if catalog.get("ok") else "needs_attention", "detail": detail, "count": catalog["count"]},
                          "news": {k: v for k, v in news.items() if k != "items"}, "claude": claude,
                          "calendar": {"state": calendar["state"], "detail": calendar["detail"]}}}


def save_cost_profile(value):
    profile = auto_execution.validate_profile(value)
    with connect() as conn:
        put(conn, "cost_profile", profile)
    return profile


def validate_capital(capital):
    if isinstance(capital, bool) or not isinstance(capital, (float, int)) or not math.isfinite(capital) or not 1000 <= capital <= 10_000_000:
        raise ValueError("Choose virtual capital between 1,000 and 10,000,000 rupees.")


def start_session(capital, strategies, use_claude=True):
    validate_capital(capital)
    if not strategies or any(s not in STYLES for s in strategies):
        raise ValueError("Choose at least one supported trading style.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        prior = latest(conn)
        if prior and (prior["state"] == "running" or positions(conn, prior["id"])):
            raise ValueError("Stop the current session and wait for its pending exits before starting another.")
        session = {"id": uuid.uuid4().hex, "capital": float(capital), "cash": float(capital), "state": "running",
                   "started_at": now_ms(), "strategies": list(dict.fromkeys(strategies)), "use_claude": bool(use_claude),
                   "day": "", "day_equity": float(capital), "daily_stopped": False}
        session["cost_profile"] = setting(conn, "cost_profile", auto_execution.validate_profile())
        save_session(conn, session)
        put(conn, "error", None)
    launch("scan")
    return view()


def stop_session():
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        session = latest(conn)
        if session:
            session["state"] = "stopped"
            save_session(conn, session)
    # Fast stop is durable even while a model/Claude request is in progress.
    threading.Thread(target=monitor_positions, daemon=True, name="auto-paper-exit").start()
    return view()


def _lease():
    token = uuid.uuid4().hex
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT until_ms FROM auto_lease WHERE name='work'").fetchone()
        if row and row[0] > now_ms():
            return None
        conn.execute("INSERT OR REPLACE INTO auto_lease VALUES ('work',?,?)", (token, now_ms() + 180_000))
    return token


def _job_task(action, token, job_id=None):
    alive = threading.Event()
    def heartbeat():
        while not alive.wait(30):
            with connect() as conn:
                conn.execute("UPDATE auto_lease SET until_ms=? WHERE token=?", (now_ms() + 180_000, token))
    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        if action == "catalog":
            result = auto_market.sync_catalog()
            auto_market.refresh_benchmarks()
            with connect() as conn:
                put(conn, "error", " ".join(result.get("errors", [])) or None)
        elif action == "train":
            run_training(job_id)
        elif action == "evaluate":
            run_evaluation(job_id)
        elif action == "calendar":
            with connect() as conn:
                auto_calendar.refresh(conn)
        else:
            scan()
    except Exception as exc:
        message = f"Automatic paper check failed ({type(exc).__name__}). No replacement prices or trades were invented."
        with connect() as conn:
            put(conn, "error", message)
        if job_id:
            update_job(job_id, state="failed", detail=message)
    finally:
        alive.set()
        with connect() as conn:
            conn.execute("DELETE FROM auto_lease WHERE token=?", (token,))


def launch(action, job_id=None):
    token = _lease()
    if not token:
        return False
    threading.Thread(target=_job_task, args=(action, token, job_id), daemon=True, name="auto-paper-work").start()
    return True


def universe(strategy, limit=64, test_day=None):
    kind = STYLES[strategy][2]
    if kind == "forex":
        return auto_market.currency_universe(limit)
    if kind in ("option", "future"):
        contracts = []
        for benchmark in auto_market.benchmarks():
            reference = benchmark.get("price")
            if test_day and kind == "option" and benchmark["id"]:
                cutoff, _ = auto_model._day(test_day)
                earlier = (datetime.fromisoformat(test_day) - timedelta(days=10)).date().isoformat()
                prior_day = (datetime.fromisoformat(test_day) - timedelta(days=1)).date().isoformat()
                auto_market.history(benchmark["id"], "5min", earlier, prior_day)
                past = auto_market.cached_bars(benchmark["id"], "5min", before_ms=cutoff-1)
                reference = past[-1]["close"] if past else None
            contracts.extend(auto_market.index_contracts(benchmark["symbol"], kind, reference, test_day, max(1, limit // 2)))
        return contracts[:limit]
    if kind == "stock" and not test_day:
        all_rows = sorted(auto_market.equity_universe(), key=lambda r:r["id"])
        with connect() as conn:
            key = f"model_cursor:{strategy}"
            offset = setting(conn, key, 0)
            offset = offset if offset < len(all_rows) else 0
            rows = all_rows[offset:offset+limit]
            put(conn, key, offset+len(rows))
            progress = setting(conn, "model_scan", {})
            progress[strategy] = {"considered":offset+len(rows), "total":len(all_rows), "batch":len(rows), "at":now_ms(), "detail":"History/model eligibility checks; considered is not a count of successful predictions."}
            put(conn, "model_scan", progress)
    else:
        # Historical selection is alphabetical, not ranked using today's turnover.
        rows = sorted(auto_market.equity_universe(), key=lambda r:r["id"])[:limit] if kind == "stock" else auto_market.search(asset_class=kind, limit=1000)
    day = test_day or datetime.now(IST).date().isoformat()
    rows = [r for r in rows if r.get("tradable") and (not r.get("expiry") or r["expiry"] >= day)]
    # Missing currency/commodity units are deliberately not guessed.
    return [r for r in rows if isinstance(r.get("price_multiplier"), (int, float)) and r["price_multiplier"] > 0][:limit]


def get_series(strategy, day, instruments, refresh=True):
    _, _, _, interval, days = STYLES[strategy]
    end = datetime.fromisoformat(day).date()
    start = end - timedelta(days=days)
    before = int(datetime.combine(end + timedelta(days=1), datetime.min.time(), IST).timestamp() * 1000)
    after = int(datetime.combine(start, datetime.min.time(), IST).timestamp() * 1000)
    series, errors = {}, []
    if refresh and any(i['id'].startswith('nse_cm|') for i in instruments):
        with auto_market.connect() as cache:
            action_status=auto_actions.refresh(cache,start.isoformat(),day,now_ms())
            if action_status['state']!='available':errors.append('Corporate-action calendar is unavailable; adjustments remain unverified.')
    for instrument in instruments:
        ident = instrument["id"]
        with auto_market.connect() as cache:
            previous = auto_market._get(cache, f"history:{ident}:{interval}", {})
        covered = previous.get("ok") and not previous.get("errors") and previous.get("from_date", "9999") <= start.isoformat() and previous.get("to_date", "") >= day
        historical = day < datetime.now(IST).date().isoformat()
        recent = now_ms() - previous.get("at", 0) < (60_000 if interval == "1min" else 300_000)
        if refresh and not (covered and (historical or recent)):
            # The first request warms the cache. Subsequent live scans refresh only
            # today's bars; the older immutable training window stays on disk.
            fetch_start = day if covered else start.isoformat()
            result = auto_market.history(ident, interval, fetch_start, day)
            if covered and result.get("ok"):
                with auto_market.connect() as cache:
                    current = auto_market._get(cache, f"history:{ident}:{interval}", {})
                    current["from_date"] = previous["from_date"]
                    auto_market._put(cache, f"history:{ident}:{interval}", current)
            errors.extend(f"{instrument['symbol']}: {e}" for e in result.get("errors", [])[:1])
        raw = auto_market.cached_bars(ident, interval, before_ms=before, after_ms=after)
        with auto_market.connect() as cache:
            instrument={**instrument,**auto_actions.known(cache,instrument['symbol'],start.isoformat(),day,auto_model._day(day)[0]-1)}
        quality = auto_data_quality.analyze(raw, interval, ident.split("|")[0], instrument, start.isoformat(), day, before)
        bars = quality["bars"]
        conflicts = auto_market.history_conflicts(ident,interval)
        if conflicts:
            bars=[]
            errors.append(f"{instrument['symbol']}: conflicting saved candle versions require review.")
        if quality["invalid"] or quality["gaps"] or quality["discontinuities"] or quality["missing_sessions"]:
            errors.append(f"{instrument['symbol']}: history checks found {quality['invalid']} invalid bars, {len(quality['gaps'])} gaps, {len(quality['missing_sessions'])} missing sessions and {len(quality['discontinuities'])} unverified price jumps.")
        if bars:
            series[instrument["id"]] = bars
        else:
            errors.append(f"{instrument['symbol']}: no completed candles available for these dates.")
    return series, errors


def monitor_positions():
    with connect() as conn:
        session = latest(conn)
        held = positions(conn, session["id"]) if session else []
    with connect() as conn:
        put(conn, "monitor_heartbeat", now_ms())
    if not session or not held:
        return
    # Handle stop/target/manual exits before any potentially slow history request.
    result = auto_market.quote_many([p["instrument_id"] for p in held])
    settle_quotes(session["id"], {q["id"]: q for q in result.get("quotes", [])}, now_ms())
    with connect() as conn:
        held = positions(conn, session["id"])
        if result.get("errors"):
            put(conn,"error","Price feed needs attention: "+" ".join(result["errors"][:2]))
    if not held:
        return
    for p in held:
        meta = auto_market.instrument(p["instrument_id"]) or {"id":p["instrument_id"], "symbol":p["symbol"]}
        # Cached history is refreshed outside the portfolio transaction.
        get_series(p["strategy"], datetime.now(IST).date().isoformat(), [meta])
    result = auto_market.quote_many([p["instrument_id"] for p in held])
    settle_quotes(session["id"], {q["id"]: q for q in result.get("quotes", [])}, now_ms())


def settle_quotes(sid, quotes, at):
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        session = latest(conn)
        if not session or session["id"] != sid:
            return
        local = datetime.fromtimestamp(at / 1000, IST)
        held = positions(conn, sid)
        for p in held:
            q = quotes.get(p["instrument_id"])
            if fresh(q, at):
                p.update(current_price=float(q.get("bid") or q["price"]), quote_at=q["market_ts"], stale=False)
                value = p["current_price"] * p["quantity"] * p["price_multiplier"]
                p["net"] = value - auto_execution.fee(p,p["strategy"],"sell",value,p.get("cost_profile"))["total"] - p["allocated"] - p["entry_cost"]
            else:
                p["stale"] = True
        estimated = account(session, held, [])
        roll_day(session, at)
        if estimated["equity"] <= session["day_equity"] * .98:
            session["daily_stopped"] = True
        for p in held:
            reason = p.get("pending_exit")
            if not p["stale"]:
                if session["state"] != "running":
                    reason = "Session stopped"
                elif session.get("daily_stopped"):
                    reason = "Daily loss budget reached"
                elif p["current_price"] <= p["stop_price"]:
                    reason = "Planned stop reached (fill uses the current price)"
                elif p["current_price"] >= p["target_price"]:
                    reason = "Target reached"
                elif auto_rules.holding_due(auto_market.cached_bars(p["instrument_id"], STYLES[p["strategy"]][3], before_ms=at,
                                           after_ms=p["opened_at"]), p["opened_at"], at, p["strategy"]):
                    reason = "Planned completed-candle holding period finished"
                elif p["strategy"] != "swing" and (local.hour, local.minute) >= (15, 20):
                    reason = "End-of-day virtual exit"
            if reason:
                p["pending_exit"] = reason
                q = quotes.get(p["instrument_id"])
                fill = auto_execution.quote_fill(p,p["strategy"],"sell",q,p["quantity"],at,p.get("cost_profile"))
                if not fill["quantity"] or (q and p.get("last_exit_quote") == q.get("market_ts")):
                    p["execution_note"] = fill.get("reason", "Waiting for a new depth snapshot.")
                    conn.execute("UPDATE auto_positions SET data=? WHERE id=?", (encode(p), p["id"]))
                    continue
                sold = fill["quantity"]
                fraction = sold/p["quantity"]
                amount, entry_cost = p["allocated"]*fraction, p["entry_cost"]*fraction
                value, exit_cost = fill["notional"], fill["fee"]
                session["cash"] += value - exit_cost
                trade = {**p, "id":uuid.uuid4().hex, "position_id":p["id"], "quantity":sold, "allocated":amount, "entry_cost":entry_cost,
                         "exit_price": fill["price"], "closed_at": at, "reason": reason, "exit_execution":fill,
                         "fees": entry_cost + exit_cost, "net": value - exit_cost - amount - entry_cost}
                conn.execute("INSERT INTO auto_trades VALUES (?,?,?,?)", (trade["id"], sid, at, encode(trade)))
                if sold == p["quantity"]:
                    conn.execute("DELETE FROM auto_positions WHERE id=?", (p["id"],))
                else:
                    p.update(quantity=p["quantity"]-sold, allocated=p["allocated"]-amount, entry_cost=p["entry_cost"]-entry_cost,
                             planned_stop_risk=p["planned_stop_risk"]*(1-fraction), last_exit_quote=q["market_ts"], net=p["net"]*(1-fraction))
                    conn.execute("UPDATE auto_positions SET data=? WHERE id=?", (encode(p),p["id"]))
            else:
                conn.execute("UPDATE auto_positions SET data=? WHERE id=?", (encode(p), p["id"]))
        session["last_equity"] = account(session, positions(conn,sid), [])["equity"]
        save_session(conn, session)


def open_candidates(sid, candidates, quotes, at):
    """Final transactional gate; caller cannot use stale AI-era prices or stopped sessions."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        session = latest(conn)
        if session:
            roll_day(session, at)
            save_session(conn, session)
        if not session or session["id"] != sid or session["state"] != "running" or session.get("daily_stopped"):
            return [], [{"name": "Session", "reason": "Session is stopped or its daily loss budget was reached."}]
        held = positions(conn, sid)
        if any(p.get("stale", True) or at-p.get("quote_at",0)>120000 or p.get("pending_exit") for p in held):
            return [], [{"name":"Portfolio", "reason":"Existing holdings must reconcile with fresh prices and pending exits before new entries."}]
        existing = {p["instrument_id"] for p in held}
        equity = account(session, held, [])["equity"]
        if equity <= session["day_equity"] * .98:
            session["daily_stopped"] = True
            save_session(conn, session)
            return [], [{"name": "Portfolio", "reason": "The daily loss budget has been reached."}]
        risk_used = sum(max(p["planned_stop_risk"], (p["current_price"] - p["stop_price"]) * p["quantity"] * p["price_multiplier"]) for p in held)
        remaining_risk = max(0., min(session["capital"], equity) * .01 - risk_used)
        if len(held) >= 4 or remaining_risk < 1:
            return [], [{"name": "Portfolio", "reason": "The portfolio's position or planned risk limit is full."}]
        usable, skipped = [], []
        for c in candidates:
            q = quotes.get(c["id"])
            event = f"{c['id']}:{c['strategy']}:{c['source_close_ms']}"
            why = None
            if c["id"] in existing:
                why = "Already held in this session."
            elif conn.execute("SELECT 1 FROM auto_events WHERE session_id=? AND event_key=?", (sid, event)).fetchone():
                why = "This completed candle already opened a trade."
            elif not fresh(q, at):
                why = "A fresh price from an open market is required."
            elif q.get("session_verified") is False:
                why = "The exchange holiday/session calendar is unverified for this instrument."
            elif abs(q["price"] / c["price"] - 1) > .01:
                why = "Price moved over 1% while the decision was being checked."
            elif c.get("price_multiplier") is None:
                why = "Contract quote units are not verified."
            elif datetime.fromtimestamp(at / 1000, IST).hour >= 15 and c["strategy"] != "swing":
                why = "Too late in the market day for a new short-term trade."
            if why:
                skipped.append({"name": c["name"], "reason": why})
                continue
            usable.append({**c, "price": q["price"], "cost_bps": COST_BPS, "event_key": event})
        # Existing cash is passed unchanged; allocation deducts reserve and existing exposure.
        base = min(session["capital"], equity)
        plan = auto_model.allocate(usable, base, min(session["cash"], base), max_positions=4-len(held),
                                   risk_pct=max(.01, min(1., 100 * remaining_risk / base)))
        opened = []
        for a in plan["allocations"]:
            if a["planned_stop_risk"] > remaining_risk + 1e-8 or a["cash_required"] > session["cash"]:
                skipped.append({"name": next((c["name"] for c in usable if c["id"] == a["id"]), a["id"]), "reason": "The final cash or portfolio risk check rejected this allocation."})
                continue
            source = next(c for c in usable if c["id"] == a["id"])
            profile = session.get("cost_profile", auto_execution.validate_profile())
            fill = auto_execution.quote_fill(source,source["strategy"],"buy",quotes[a["id"]],a["quantity"],at,profile)
            # Re-size whole lots against actual spread, fixed charges and shared risk.
            lo, hi, best_fill = 1, fill["quantity"]//a["lot_size"], None
            while lo <= hi:
                mid = (lo+hi)//2
                check = auto_execution.quote_fill(source,source["strategy"],"buy",quotes[a["id"]],mid*a["lot_size"],at,profile)
                check_risk = ((check["price"] or 0)-a["stop_price"])*check["quantity"]*a["price_multiplier"] + check["fee"] + auto_execution.fee(source,source["strategy"],"sell",check["notional"],profile,at)["total"]
                if check["quantity"] and check["notional"]+check["fee"] <= min(session["cash"]-base*.2,base*.25) and check_risk <= remaining_risk:
                    best_fill=check; lo=mid+1
                else: hi=mid-1
            if best_fill: fill=best_fill
            fill["requested_quantity"] = a["quantity"]
            fill["remaining"] = a["quantity"]-fill["quantity"]
            risk = ((fill["price"] or 0)-a["stop_price"])*fill["quantity"]*a["price_multiplier"] + fill["fee"] + auto_execution.fee(source,source["strategy"],"sell",fill["notional"],profile,at)["total"]
            required = fill["notional"]+fill["fee"]
            if not fill["quantity"] or required > min(session["cash"]-base*.2,base*.25) or risk > remaining_risk:
                skipped.append({"name":source["name"], "reason":fill.get("reason") if not fill["quantity"] else "Actual simulated fill and charges exceed the cash or loss budget."})
                continue
            a.update(quantity=fill["quantity"], lots=fill["quantity"]//a["lot_size"], price=fill["price"], amount=fill["notional"],
                     entry_cost=fill["fee"],cash_required=required,planned_stop_risk=risk)
            p = {**a, "id": uuid.uuid4().hex, "instrument_id": a["id"], "session_id": sid,
                 "asset_class":source.get("asset_class","stock"), "cost_profile":profile, "entry_execution":fill,
                 "name": source["name"], "symbol": source["symbol"], "strategy": source["strategy"],
                 "entry_price": a["price"], "current_price": a["price"], "allocated": a["amount"],
                 "opened_at": at, "quote_at": quotes[a["id"]]["market_ts"], "holding_rule":auto_rules.rules_view(source["strategy"]),
                 "reason": source["reason"], "stale": False,
                 "net": -a["entry_cost"] - a["amount"] * COST_BPS / 20_000}
            p["current_price"] = quotes[a["id"]].get("bid") or a["price"]
            mark = p["current_price"]*p["quantity"]*p["price_multiplier"]
            p["net"] = mark-auto_execution.fee(p,p["strategy"],"sell",mark,profile,at)["total"]-p["allocated"]-p["entry_cost"]
            conn.execute("INSERT INTO auto_positions VALUES (?,?,?,?)", (p["id"], sid, a["id"], encode(p)))
            conn.execute("INSERT INTO auto_events VALUES (?,?)", (sid, source["event_key"]))
            session["cash"] -= a["cash_required"]
            remaining_risk -= a["planned_stop_risk"]
            opened.append(p)
        save_session(conn, session)
        skipped.extend({"name": next((c["name"] for c in usable if c["id"] == r["id"]), r["id"]), "reason": r["reason"]} for r in plan["skipped"])
        return opened, skipped


def record_decision(sid, candidates, skipped, news, claude, summary, opened=()):
    at = now_ms()
    fills = {p["instrument_id"]: p for p in opened}
    rows = []
    for c in candidates:
        p = fills.get(c["id"])
        rows.append({**c, "action": "buy" if p else "wait", "allocated": p["allocated"] if p else 0,
                     "quantity": p["quantity"] if p else 0, "news": c.get("news", [])})
    decision = {"id": uuid.uuid4().hex, "at": at, "state": "virtual_trades_opened" if opened else "waiting",
                "summary": summary, "candidates": rows, "skipped": skipped[:100], "news": news, "claude": claude}
    with connect() as conn:
        decision["calendar"] = auto_calendar.view(conn, at)
        conn.execute("INSERT INTO auto_decisions VALUES (?,?,?,?)", (decision["id"], sid, at, encode(decision)))
        put(conn, "error", None)


def scan():
    monitor_positions()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        session = latest(conn)
        if session:
            roll_day(session, now_ms())
            save_session(conn, session)
    if not session or session["state"] != "running":
        return
    catalog = auto_market.catalog_status()
    if not catalog.get("count") or now_ms() - (catalog.get("synced_at") or 0) > 86_400_000:
        auto_market.sync_catalog()
    auto_market.refresh_benchmarks()
    if any(STYLES[s][2]=="stock" for s in session["strategies"]):
        auto_market.scan_equities(max_batches=10, resume=True, stop_event=_stop)
    with connect() as conn:
        news = setting(conn, "news", {})
        if now_ms() - news.get("at", 0) > 900_000:
            news = auto_context.fetch_news(conn)
            put(conn, "news", news)
        calendar = auto_calendar.view(conn)
        if not calendar["sources"] or any(now_ms()-s["at"]>3600000 for s in calendar["sources"]):
            calendar = auto_calendar.refresh(conn)
    day = datetime.now(IST).date().isoformat()
    candidates, skipped = [], []
    claude = {"state": "not_needed", "summary": "No numerical candidate is ready for a review.", "risks": []}
    if session.get("daily_stopped") and session.get("day") == day:
        record_decision(session["id"], [], [], news.get("items", []), claude, "The daily loss budget was reached. New entries wait until another market day.")
        return
    for strategy in session["strategies"]:
        instruments = universe(strategy)
        if not instruments:
            skipped.append({"name": STYLES[strategy][0], "reason": "No eligible instruments with verified quote units. Refresh the catalogue or add the missing data provider."})
            continue
        quotes = auto_market.quote_many([i["id"] for i in instruments])
        valid_quotes = {q["id"]: q for q in quotes.get("quotes", []) if fresh(q)}
        if not valid_quotes:
            skipped.append({"name": STYLES[strategy][0], "reason": "Market closed, prices stale, or quotes unavailable. " + " ".join(quotes.get("errors", [])[:1])})
            continue
        instruments = [i for i in instruments if i["id"] in valid_quotes]
        affordable = []
        for i in instruments:
            event_reason = auto_calendar.gate(calendar, i, now_ms())
            if event_reason:
                skipped.append({"name":i["symbol"], "reason":event_reason})
                continue
            minimum = valid_quotes[i["id"]]["price"] * i["lot_size"] * i["price_multiplier"] * (1 + COST_BPS / 20_000)
            if minimum > min(session["cash"], session["capital"] * .25):
                skipped.append({"name": i["symbol"], "reason": f"Not enough virtual money within the allocation limit. One fully funded lot needs about INR {minimum:,.2f}, including estimated entry costs."})
            else:
                affordable.append(i)
        instruments = affordable
        if not instruments:
            continue
        series, errors = get_series(strategy, day, instruments)
        skipped.extend({"name": STYLES[strategy][0], "reason": e} for e in errors[:8])
        model = auto_model.train(series, day, strategy, COST_BPS)
        if not model.get("ready"):
            skipped.append({"name": STYLES[strategy][0], "reason": model["reason"]})
            continue
        with connect() as conn:
            conn.execute("INSERT OR REPLACE INTO auto_models VALUES (?,?)", (model["model_id"], encode(model)))
        for i in instruments:
            prediction = auto_model.predict(model, series.get(i["id"], []), now_ms())
            interval_ms = {"1min": 60_000, "5min": 300_000, "60min": 3_600_000}[STYLES[strategy][3]]
            if prediction.get("side") != "buy" or now_ms() - (prediction.get("source_close_ms") or 0) > interval_ms * 2:
                skipped.append({"name": i["name"], "reason": prediction["reason"] if prediction.get("side") != "buy" else "Latest completed candle is too old."})
                continue
            candidates.append({**i, **prediction, "strategy": strategy, "price": valid_quotes[i["id"]]["price"],
                               "threshold": model["threshold"], "model_id": model["model_id"], "news": []})
    # One candidate per instrument; styles compete for the same shared cash/risk budget.
    candidates.sort(key=lambda c: -c["probability"])
    candidates = sorted({c["id"]: c for c in reversed(candidates)}.values(), key=lambda c: -c["probability"])[:12]
    eligible = candidates
    if session["use_claude"] and candidates:
        claude = auto_context.review_candidates(candidates, news.get("items", []), now_ms())
        allow = {c["id"]: c for c in claude.get("decisions", []) if c["action"] == "allow"}
        eligible = [c for c in candidates if c["id"] in allow]
        for c in candidates:
            review = next((r for r in claude.get("decisions", []) if r["id"] == c["id"]), {})
            c["reason"] += " " + review.get("reason", "Claude review missing.")
            c["news"] = review.get("news_ids", [])
        with connect() as conn:
            put(conn, "claude", {"state": claude["state"], "detail": claude["summary"]})
    elif not session["use_claude"]:
        claude = {"state": "off", "summary": "Claude review is switched off for this session.", "risks": []}
    # Re-fetch after expensive data/model/AI work. Never fill at the earlier snapshot.
    quotes = auto_market.quote_many([c["id"] for c in eligible])
    opened, rejected = open_candidates(session["id"], eligible, {q["id"]: q for q in quotes.get("quotes", [])}, now_ms())
    skipped.extend(rejected)
    summary = f"Opened {len(opened)} virtual trade(s). The remaining money stays as cash." if opened else "No trade fits all checks right now. Your unspent virtual money stays available."
    record_decision(session["id"], candidates, skipped, news.get("items", []), claude, summary, opened)


def training_view():
    with connect() as conn:
        active = conn.execute("SELECT 1 FROM auto_lease WHERE until_ms>?", (now_ms(),)).fetchone()
        if not active:
            for row in conn.execute("SELECT id,data FROM auto_jobs").fetchall():
                job = json.loads(row["data"])
                if job["state"] in ("queued", "collecting", "training", "replaying"):
                    job.update(state="interrupted", detail="The test worker stopped before completion. Run this date again; any cached prices are retained.")
                    conn.execute("UPDATE auto_jobs SET data=? WHERE id=?", (encode(job), row["id"]))
        return {"jobs": [json.loads(row[0]) for row in conn.execute("SELECT data FROM auto_jobs ORDER BY created_at DESC,rowid DESC LIMIT 50")]}


def update_job(job_id, **changes):
    with connect() as conn:
        row = conn.execute("SELECT data FROM auto_jobs WHERE id=?", (job_id,)).fetchone()
        if row:
            job = {**json.loads(row[0]), **changes}
            conn.execute("UPDATE auto_jobs SET data=? WHERE id=?", (encode(job), job_id))


def start_training(day, strategy, capital):
    auto_model._day(day)
    validate_capital(capital)
    if strategy not in STYLES:
        raise ValueError("Choose a supported trading style.")
    token = _lease()
    if not token:
        raise ValueError("A data check or test is already running. Wait for it to finish.")
    job = {"id": uuid.uuid4().hex, "state": "queued", "created_at": now_ms(), "date": day, "strategy": strategy,
           "capital": capital, "detail": "Collecting earlier candles and the selected day's replay prices.", "result": None}
    with connect() as conn:
        job["cost_profile"] = setting(conn,"cost_profile",auto_execution.validate_profile())
        seen = setting(conn,"evaluated_dates",{})
        job["previously_inspected"] = day in seen.get(strategy,[])
        seen[strategy] = sorted(set(seen.get(strategy,[]))|{day})
        put(conn,"evaluated_dates",seen)
        conn.execute("INSERT INTO auto_jobs VALUES (?,?,?)", (job["id"], job["created_at"], encode(job)))
    threading.Thread(target=_job_task, args=("train", token, job["id"]), daemon=True).start()
    return training_view()


def start_evaluation(start, end, strategy, capital):
    days = auto_evaluation.dates_between(start,end)
    validate_capital(capital)
    if strategy not in STYLES: raise ValueError("Choose a supported style.")
    token = _lease()
    if not token: raise ValueError("Another data check or test is running.")
    with connect() as conn:
        seen = setting(conn,"evaluated_dates",{})
        for row in conn.execute("SELECT data FROM auto_jobs"):
            previous = json.loads(row[0])
            key = previous.get("strategy")
            if key:
                seen[key] = sorted(set(seen.get(key,[]))|set(previous.get("dates",[previous.get("date")]))-{None})
        job = {"id":uuid.uuid4().hex,"state":"queued","kind":"evaluation","created_at":now_ms(),"date":start,
               "end_date":end,"dates":days,"strategy":strategy,"capital":capital,"detail":"Collecting data for a frozen multi-date experiment.",
               "result":None,"cost_profile":setting(conn,"cost_profile",auto_execution.validate_profile()),
               "previously_inspected_dates":[d for d in days if d in seen.get(strategy,[])]}
        # Reserve dates before the run starts, including interrupted/failed runs.
        seen[strategy] = sorted(set(seen.get(strategy,[]))|set(days))
        put(conn,"evaluated_dates",seen)
        conn.execute("INSERT INTO auto_jobs VALUES(?,?,?)",(job["id"],job["created_at"],encode(job)))
    threading.Thread(target=_job_task,args=("evaluate",token,job["id"]),daemon=True).start()
    return training_view()


def run_evaluation(job_id):
    job = next(j for j in training_view()["jobs"] if j["id"]==job_id)
    if not auto_market.catalog_status().get("count"): auto_market.sync_catalog()
    instruments = universe(job["strategy"],limit=64,test_day=job["dates"][0])
    if not instruments:
        update_job(job_id,state="blocked",detail="No verified instruments are available for this test.")
        return
    merged, errors = {}, []
    # Cache windows for each date; preserve early lookback when the range is long.
    download_dates = list(job["dates"])
    if job["strategy"]=="swing":
        forward = min(datetime.fromisoformat(job["dates"][-1]).date()+timedelta(days=5),datetime.now(IST).date()-timedelta(days=1)).isoformat()
        if forward not in download_dates: download_dates.append(forward)
    for day in download_dates:
        update_job(job_id,state="collecting",detail=f"Collecting history for {day}. Cached windows are reused.")
        series, issues = get_series(job["strategy"],day,instruments)
        errors.extend(issues)
        for ident, bars in series.items():
            prior = {b["open_ms"]:b for b in merged.get(ident,[])}
            prior.update({b["open_ms"]:b for b in bars})
            merged[ident] = sorted(prior.values(),key=lambda b:b["open_ms"])
    # Rebuild continuity identifiers over the merged window, not separate downloads.
    for item in instruments:
        ident=item["id"]
        if ident in merged:
            merged[ident]=auto_data_quality.analyze(merged[ident],STYLES[job["strategy"]][3],ident.split("|")[0],item)["bars"]
    result = auto_evaluation.evaluate(merged,job["dates"],job["strategy"],job["capital"],COST_BPS,
        {i["id"]:i for i in instruments},job["cost_profile"],
        progress=lambda i,n,d:update_job(job_id,state="replaying",detail=f"Testing date {i+1} of {n}: {d}. Earlier data only."))
    result["data_errors"] = list(dict.fromkeys(errors))[:100]
    result["previously_inspected_dates"] = job["previously_inspected_dates"]
    update_job(job_id,state="partial" if errors or result["summary"]["blocked_dates"] else "complete",
               detail="Multi-date experiment finished. Review coverage, losing dates and unclosed positions.",result={"evaluation":result})


def run_training(job_id):
    job = next(j for j in training_view()["jobs"] if j["id"] == job_id)
    update_job(job_id, state="collecting")
    if not auto_market.catalog_status().get("count"):
        auto_market.sync_catalog()
    instruments = universe(job["strategy"], test_day=job["date"])
    if not instruments:
        update_job(job_id, state="blocked", detail="No instruments with verified contract units are available for this style. Historical prices or contract metadata are still needed.")
        return
    series, errors = get_series(job["strategy"], job["date"], instruments)
    update_job(job_id, state="training", detail="Training with labels strictly before the chosen IST date; validating on a later, separate earlier block.")
    model = auto_model.train(series, job["date"], job["strategy"], COST_BPS)
    model["notes"] = [model["historical_ai"], model["universe_note"], "Price history is not verified for corporate-action adjustments. Test results are exploratory.", *errors[:12]]
    update_job(job_id, state="replaying", detail="Revealing the selected day's prices in time order.")
    result = auto_model.replay(model, series, job["date"], job["capital"], COST_BPS, {i["id"]: i for i in instruments}, execution_profile=job.get("cost_profile",auto_execution.validate_profile()))
    result.update(fees=result.get("costs"), initial_capital=job["capital"], ending_equity=result.get("equity"),
                  equity_curve=result.get("curve", []), notes=result.get("assumptions", []))
    for t in result.get("trades", []):
        item = next((i for i in instruments if i["id"] == t["id"]), {})
        t.update(instrument_id=t["id"], name=item.get("name", t["id"]), closed_at=t["closed_ms"], net=t["pnl"], fees=t["costs"])
    with connect() as conn:
        if model.get("model_id"):
            conn.execute("INSERT OR REPLACE INTO auto_models VALUES (?,?)", (model["model_id"], encode(model)))
    incomplete = bool(errors) or result.get("coverage", {}).get("symbols_on_day", 0) < len(instruments) or job["date"] == datetime.now(IST).date().isoformat()
    state = "partial" if incomplete and result["status"] == "complete" else "complete" if result["status"] == "complete" else "blocked"
    detail = (f"Replay has incomplete data: {result.get('coverage', {}).get('symbols_on_day', 0)} of {len(instruments)} instruments have prices on this date. Check the test assumptions." if state == "partial" else
              "Replay complete. Compare multiple untouched dates; this result is not future income." if state == "complete" else result.get("reason", "No replay prices were available on this date."))
    update_job(job_id, state=state, detail=detail,
               result={"training": model, "replay": result})


def start_worker():
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return
        _stop.clear()
        def loop():
            last_scan = 0
            while not _stop.is_set():
                try:
                    monitor_positions()
                    with connect() as conn:
                        session = latest(conn)
                    if session and session["state"] == "running" and now_ms() - last_scan > 300_000:
                        if launch("scan"):
                            last_scan = now_ms()
                except Exception as exc:
                    with connect() as conn:
                        put(conn, "error", f"Position monitor needs attention ({type(exc).__name__}).")
                _stop.wait(60)
        _thread = threading.Thread(target=loop, daemon=True, name="auto-paper-monitor")
        _thread.start()
