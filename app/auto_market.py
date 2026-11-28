"""Read-only Kotak data and local catalogue/candle cache for auto paper trading.

The SDK lives in its own Python environment. This bridge never invokes login,
order, portfolio or funds methods. Cached historical candles are completed bars;
their initial download time remains visible for point-in-time provenance.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import datetime

from .config import MARKET_DIR, ROOT
from . import kotak_feed, auto_data_quality
from .auto_market_worker import INTERVALS, IST, split_id

_lock = threading.RLock()
_request_lock = threading.Lock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS market_instruments (
 id TEXT PRIMARY KEY, symbol TEXT NOT NULL, name TEXT NOT NULL, segment TEXT NOT NULL,
 asset_class TEXT NOT NULL, tradable INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1,
 metadata TEXT NOT NULL, observed_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS market_class ON market_instruments(asset_class,active,tradable);
CREATE TABLE IF NOT EXISTS market_instrument_versions(id TEXT,observed_at INTEGER,metadata TEXT,PRIMARY KEY(id,observed_at));
CREATE TABLE IF NOT EXISTS market_quotes (
 id TEXT PRIMARY KEY, data TEXT NOT NULL, received_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS market_bars (
 id TEXT NOT NULL, interval TEXT NOT NULL, open_ms INTEGER NOT NULL, close_ms INTEGER NOT NULL,
 open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL, volume REAL NOT NULL,
 received_at INTEGER NOT NULL, source TEXT NOT NULL DEFAULT 'Kotak Neo',
 PRIMARY KEY(id,interval,open_ms)
);
CREATE INDEX IF NOT EXISTS market_bar_close ON market_bars(id,interval,close_ms);
CREATE TABLE IF NOT EXISTS market_bar_revisions(id TEXT,interval TEXT,open_ms INTEGER,observed_at INTEGER,data TEXT,PRIMARY KEY(id,interval,open_ms,observed_at));
CREATE TABLE IF NOT EXISTS market_status (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# Starting discovery basket, not a prediction or a claim to scan every listed stock.
LIQUID_SEEDS = ("RELIANCE", "HDFCBANK", "ICICIBANK", "SBIN", "INFY", "TCS", "ITC", "AXISBANK", "LT",
                "KOTAKBANK", "BHARTIARTL", "HINDUNILVR", "BAJFINANCE", "TATAMOTORS", "MARUTI", "SUNPHARMA",
                "TITAN", "NTPC", "TATASTEEL", "POWERGRID", "ONGC", "COALINDIA", "BEL", "WIPRO", "TECHM",
                "HCLTECH", "JSWSTEEL", "ULTRACEMCO", "ASIANPAINT", "NESTLEIND", "ADANIPORTS", "INDUSINDBK",
                "BAJAJFINSV", "EICHERMOT", "M&M", "HINDALCO", "GRASIM", "CIPLA", "DRREDDY", "APOLLOHOSP",
                "BPCL", "TATACONSUM", "SBILIFE", "HDFCLIFE", "SHRIRAMFIN", "TRENT", "ADANIENT", "JIOFIN")
BENCHMARKS = (("NIFTY", "Nifty 50", "nse_cm"), ("SENSEX", "Sensex", "bse_cm"))


def benchmarks():
    """Cached reference indices. Index levels are points, never buyable shares."""
    now = int(time.time() * 1000)
    output = []
    with connect() as conn:
        for symbol, name, segment in BENCHMARKS:
            row = conn.execute("SELECT i.id,q.data FROM market_instruments i LEFT JOIN market_quotes q ON i.id=q.id "
                               "WHERE i.active=1 AND i.symbol=? AND i.segment=? LIMIT 1", (symbol, segment)).fetchone()
            quote = json.loads(row[1]) if row and row[1] else {}
            output.append({"id": row[0] if row else None, "symbol": symbol, "name": name, "segment": segment,
                           "price": quote.get("price"), "change_pct": quote.get("change_pct"),
                           "market_ts": quote.get("market_ts"), "received_at": quote.get("received_at"),
                           "stale": bool(quote.get("stale", True) or now - (quote.get("market_ts") or 0) > 120_000),
                           "market_open": quote.get("market_open", False),
                           "note": "Reference index in points. Options and futures are separate contracts; whole lots and funding rules apply."})
    return output


def refresh_benchmarks():
    return quote_many([r["id"] for r in benchmarks() if r["id"]])


def index_contracts(underlying, kind, reference_price=None, as_of=None, limit=4):
    """Nearest listed index contracts, balanced between calls and puts for options.

    The reference must be known at selection time. No index-price inference is
    used to score the option: each premium needs its own candles and fresh quote.
    """
    if underlying not in ("NIFTY", "SENSEX") or kind not in ("option", "future"):
        return []
    day = as_of or datetime.now(IST).date().isoformat()
    with connect() as conn:
        rows = [json.loads(row[0]) for row in conn.execute(
            "SELECT metadata FROM market_instruments WHERE " + ("" if as_of else "active=1 AND tradable=1 AND ") + "asset_class=? "
            "AND json_extract(metadata,'$.underlying')=?", (kind, underlying))]
    rows = [r for r in rows if r.get("expiry", "") >= day and r.get("lot_size", 0) > 0 and r.get("price_multiplier") == 1]
    for r in rows:
        r["tradable"] = True
        r["historical_membership_verified"] = False
    rows.sort(key=lambda r: (r["expiry"], r["symbol"]))
    if kind == "future":
        return rows[:limit]
    if not reference_price or reference_price <= 0 or not rows:
        return []
    expiry = rows[0]["expiry"]
    chosen = []
    for side in ("CE", "PE"):
        candidates = [r for r in rows if r["expiry"] == expiry and r.get("option_type") == side and (r.get("strike_raw") or 0) > 0]
        # NSE/BSE index option master strikes are stored in paise.
        candidates.sort(key=lambda r: (abs(r["strike_raw"] / 100 - reference_price), r["symbol"]))
        chosen.extend(candidates[:max(1, limit // 2)])
    return chosen[:limit]


def currency_universe(limit=8):
    with connect() as conn:
        rows = [json.loads(row[0]) for row in conn.execute(
            "SELECT metadata FROM market_instruments WHERE active=1 AND tradable=1 AND asset_class='forex' "
            "AND json_extract(metadata,'$.price_multiplier')=1000 ORDER BY json_extract(metadata,'$.expiry'),symbol")]
    day = datetime.now(IST).date().isoformat()
    return [r for r in rows if r.get("expiry", "") >= day and r.get("underlying") in ("USDINR", "EURINR", "GBPINR")][:limit]


def path():
    return MARKET_DIR / "auto_trader.db"


@contextmanager
def connect():
    folder = path()
    folder.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(folder, timeout=30)
    conn.row_factory = sqlite3.Row
    with _lock:
        conn.executescript(SCHEMA)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _get(conn, key, default=None):
    row = conn.execute("SELECT value FROM market_status WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def _put(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO market_status VALUES (?,?)", (key, json.dumps(value, allow_nan=False)))


def call(action, payload=None, timeout=90):
    """Bounded local SDK subprocess; only allowlisted read-only market-data calls."""
    if action not in {"catalog", "quotes", "history"}:
        return {"ok": False, "errors": ["Unsupported market-data operation."]}
    if not kotak_feed.python().is_file():
        return {"ok": False, "errors": ["Kotak Python environment is missing. Run setup_kotak.bat."]}
    if not kotak_feed.configured():
        return {"ok": False, "errors": ["Save the Kotak Neo Trade API connection in Settings first."]}
    env = dict(os.environ, NEO_LOG_FILE_ENABLED="false", NEO_LOG_LEVEL="CRITICAL", PYTHONIOENCODING="utf-8")
    try:
        with _request_lock:
            done = subprocess.run([str(kotak_feed.python()), "-u", "-m", "app.auto_market_worker"],
                                  input=json.dumps({"action": action, "payload": payload or {}}),
                                  cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=max(5, min(900, timeout)), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
        result = json.loads(lines[-1]) if lines else None
        if not isinstance(result, dict) or "ok" not in result:
            return {"ok": False, "errors": [f"Kotak data worker did not return valid data (exit {done.returncode})."]}
        return result
    except subprocess.TimeoutExpired:
        return {"ok": False, "errors": ["Kotak data request timed out. Try a smaller date range or fewer instruments."]}
    except (OSError, ValueError):
        return {"ok": False, "errors": ["Kotak data worker could not be started or returned invalid JSON."]}


def sync_catalog():
    result = call("catalog", timeout=300)
    now = int(time.time() * 1000)
    records = result.get("instruments") or []
    with connect() as conn:
        if result.get("ok") and records:
            conn.executemany("INSERT OR IGNORE INTO market_instrument_versions VALUES(?,?,?)",
                             [(r["id"],now,json.dumps(r,allow_nan=False)) for r in records])
            for segment in result.get("segments", []):
                conn.execute("UPDATE market_instruments SET active=0 WHERE segment=?", (segment,))
            conn.executemany("INSERT INTO market_instruments(id,symbol,name,segment,asset_class,tradable,active,metadata,observed_at) "
                             "VALUES (?,?,?,?,?,?,1,?,?) ON CONFLICT(id) DO UPDATE SET symbol=excluded.symbol,name=excluded.name,"
                             "segment=excluded.segment,asset_class=excluded.asset_class,tradable=excluded.tradable,active=1,"
                             "metadata=excluded.metadata,observed_at=excluded.observed_at",
                             [(r["id"], r["symbol"], r["name"], r["segment"], r["asset_class"], int(r["tradable"]),
                               json.dumps(r, allow_nan=False), now) for r in records])
        counts = dict(conn.execute("SELECT asset_class,COUNT(*) FROM market_instruments WHERE active=1 GROUP BY asset_class"))
        status = {"ok": bool(result.get("ok")), "count": sum(counts.values()), "counts": counts,
                  "synced_at": now if records else _get(conn, "catalog", {}).get("synced_at"),
                  "attempted_at": now, "errors": result.get("errors", []),
                  "segments": result.get("segments", []),
                  "universe_note": "Current Kotak catalogue, not historical index membership. Dual listings count separately."}
        _put(conn, "catalog", status)
    return status


def search(query="", asset_class=None, limit=100):
    limit = max(1, min(1000, int(limit)))
    clauses, args = ["active=1"], []
    if query:
        text = str(query).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("(symbol LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\')")
        args.extend([f"%{text}%", f"%{text}%"])
    if asset_class:
        clauses.append("asset_class=?")
        args.append(asset_class)
    with connect() as conn:
        return [dict(json.loads(row[0])) for row in conn.execute(
            "SELECT metadata FROM market_instruments WHERE " + " AND ".join(clauses) + " ORDER BY tradable DESC,segment,symbol LIMIT ?", [*args, limit])]


def instrument(ident):
    split_id(ident)
    with connect() as conn:
        row = conn.execute("SELECT metadata,active,observed_at FROM market_instruments WHERE id=?", (ident,)).fetchone()
    if not row:
        return None
    return {**json.loads(row[0]), "active": bool(row[1]), "catalog_observed_at": row[2]}


def catalog_status():
    with connect() as conn:
        status = _get(conn, "catalog", {"ok": False, "count": 0, "counts": {}, "synced_at": None, "errors": []})
        bars = conn.execute("SELECT COUNT(*) FROM market_bars").fetchone()[0]
        cache = conn.execute("SELECT COUNT(DISTINCT id) FROM market_bars").fetchone()[0]
        q = conn.execute("SELECT MAX(received_at) FROM market_quotes").fetchone()[0]
    configured = kotak_feed.configured()
    return {**status, "configured": configured, "readable": bool(kotak_feed.credentials()) if configured else False,
            "environment_ready": kotak_feed.python().is_file(), "cached_bars": bars, "cached_instruments": cache,
            "last_quote_at": q, "paper_only": True, "source": "Kotak Neo",
            "limitations": ["Historical MCX candles are unavailable from Kotak.",
                            "All live execution is disabled; catalogue presence does not establish trading permissions.",
                            "Historical catalogues and corporate-action adjustments are not verified."]}


def quote_many(ids):
    ids = list(dict.fromkeys(ids))
    for ident in ids:
        split_id(ident)
    if not ids:
        return {"ok": True, "quotes": [], "errors": []}
    result = call("quotes", {"ids": ids}, timeout=max(90, len(ids) // 4))
    with connect() as conn:
        for quote in result.get("quotes", []):
            conn.execute("INSERT OR REPLACE INTO market_quotes VALUES (?,?,?)", (quote["id"], json.dumps(quote), quote["received_at"]))
    # Missing quotes are never silently replaced with stale cached data.
    return result


def history(ident, interval, from_date, to_date):
    split_id(ident)
    if interval not in INTERVALS:
        raise ValueError("Unsupported candle interval")
    start, end = datetime.fromisoformat(from_date), datetime.fromisoformat(to_date)
    if end < start:
        raise ValueError("History end precedes its start")
    windows = max(1, ((end - start).days + 1) // INTERVALS[interval][1] + 1)
    result = call("history", {"id": ident, "interval": interval, "from_date": from_date, "to_date": to_date}, timeout=min(900, 35 * windows + 30))
    now = int(time.time() * 1000)
    with connect() as conn:
        existing = {r["open_ms"]:dict(r) for r in conn.execute("SELECT * FROM market_bars WHERE id=? AND interval=?",(ident,interval))}
        conflicts = []
        for b in result.get("bars",[]):
            old = existing.get(b["open_ms"])
            if old and any(not math.isclose(float(old[k]),float(b[k]),rel_tol=1e-9,abs_tol=1e-8) for k in ("open","high","low","close","volume","close_ms")):
                conflicts.append((ident,interval,b["open_ms"],now,json.dumps(b)))
        if conflicts:
            conn.executemany("INSERT OR IGNORE INTO market_bar_revisions VALUES(?,?,?,?,?)",conflicts)
            result.setdefault("errors",[]).append(f"{len(conflicts)} candles differ from the first saved version. History is quarantined for review.")
        conn.executemany("INSERT OR IGNORE INTO market_bars(id,interval,open_ms,close_ms,open,high,low,close,volume,received_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?)",
                         [(ident, interval, b["open_ms"], b["close_ms"], b["open"], b["high"], b["low"], b["close"], b["volume"], now)
                          for b in result.get("bars", []) if b["close_ms"] <= now])
        _put(conn, f"history:{ident}:{interval}", {"ok": bool(result.get("ok") and not result.get("errors")), "at": now,
             "from_date": from_date, "to_date": to_date, "rows": len(result.get("bars", [])), "errors": result.get("errors", [])})
    result["quality"] = cached_quality(ident, interval, from_date=from_date, to_date=to_date)
    result["quality"].pop("bars", None)
    return result


def cached_bars(ident, interval, before_ms=None, after_ms=None):
    """Completed candles; cutoff includes only rows fully closed at/before before_ms."""
    split_id(ident)
    now = int(time.time() * 1000)
    before = min(now, int(before_ms)) if before_ms is not None else now
    clauses, args = ["id=?", "interval=?", "close_ms<=?"], [ident, interval, before]
    if after_ms is not None:
        clauses.append("open_ms>=?")
        args.append(int(after_ms))
    with connect() as conn:
        return [dict(row) for row in conn.execute("SELECT open_ms,close_ms,open,high,low,close,volume,received_at,source "
                                                  "FROM market_bars WHERE " + " AND ".join(clauses) + " ORDER BY open_ms", args)]


def liquid_universe(limit=30):
    return equity_universe(limit)


def equity_universe(limit=None, fresh_only=False):
    with connect() as conn:
        rows = conn.execute("SELECT i.metadata,q.data FROM market_instruments i LEFT JOIN market_quotes q ON i.id=q.id "
                            "WHERE i.active=1 AND i.tradable=1 AND i.asset_class='stock' AND i.segment='nse_cm'").fetchall()
    chosen = []
    for row in rows:
        item = json.loads(row[0])
        quote = json.loads(row[1]) if row[1] else {}
        if not fresh_only or (not quote.get("stale", True) and time.time()*1000-(quote.get("market_ts") or 0)<120000):
            item["selection_note"] = "All eligible NSE cash equities in the current catalogue; historical membership is unverified."
            item["turnover"] = (quote.get("volume") or 0) * (quote.get("price") or 0)
            chosen.append(item)
    chosen.sort(key=lambda item: (-item["turnover"], item["symbol"]))
    return chosen[:max(1, int(limit))] if limit is not None else chosen


def scan_status():
    with connect() as conn:
        return _get(conn, "equity_scan") or {"state": "not_started", "processed": 0, "total": 0}


def scan_equities(batch_size=50, max_batches=10, resume=True, progress=None, stop_event=None):
    """Persistent alphabetical quote cursor; numerical model checks are separate."""
    rows = sorted(equity_universe(), key=lambda r: r["id"])
    ids = [r["id"] for r in rows]
    import hashlib
    version = hashlib.sha256("|".join(ids).encode()).hexdigest()[:16]
    now = int(time.time()*1000)
    old = scan_status()
    if resume and old.get("version") == version and old.get("state") == "complete" and now-old.get("at",0)<60000:
        return old
    status = old if resume and old.get("version") == version and old.get("processed",0)<len(rows) else {
        "version": version, "processed": 0, "received": 0, "fresh": 0, "missing": 0, "started_at": now}
    status.update(state="scanning", total=len(rows), at=now, errors=[])
    size = max(1, min(50, int(batch_size)))
    for _ in range(max_batches if max_batches is not None else (len(rows)+size-1)//size):
        if stop_event is not None and stop_event.is_set():
            status["state"] = "paused"
            break
        batch = ids[status["processed"]:status["processed"]+size]
        if not batch: break
        result = quote_many(batch)
        quotes = result.get("quotes", [])
        if not quotes:
            status.update(state="unavailable", errors=result.get("errors", [])[:3])
            break
        status["processed"] += len(batch)
        status["received"] += len(quotes)
        status["fresh"] += sum(not q.get("stale", True) and q.get("market_open",False) for q in quotes)
        status["missing"] += len(batch)-len(quotes)
        status["at"] = int(time.time()*1000)
        with connect() as conn: _put(conn, "equity_scan", status)
        if progress: progress(dict(status))
    if status["processed"] >= len(rows): status["state"] = "complete" if rows else "no_catalogue"
    status["detail"] = "Quote screening only. Model checks rotate through batches separately; unavailable quotes are not analysed."
    with connect() as conn: _put(conn, "equity_scan", status)
    return status


def cached_quality(ident, interval, before_ms=None, after_ms=None, from_date=None, to_date=None):
    meta = instrument(ident) or {}
    return auto_data_quality.analyze(cached_bars(ident, interval, before_ms, after_ms), interval,
        segment=ident.split("|")[0], instrument=meta, from_date=from_date, to_date=to_date, as_of_ms=before_ms)


def history_conflicts(ident,interval):
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM market_bar_revisions WHERE id=? AND interval=?",(ident,interval)).fetchone()[0]
