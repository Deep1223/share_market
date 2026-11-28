"""Durable automation state and append-only prospective forecasts; separate from broker/account databases."""
import json
import sqlite3
import time
from contextlib import contextmanager

from .config import MODELS_DIR

DIRECTORY = MODELS_DIR / "autopilot"
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 1);
INSERT OR IGNORE INTO settings(id) VALUES (1);
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS schedule (
 interval TEXT PRIMARY KEY, last_attempt INTEGER NOT NULL DEFAULT 0, next_due INTEGER NOT NULL DEFAULT 0,
 last_data_ts INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0, runs INTEGER NOT NULL DEFAULT 0,
 stage TEXT NOT NULL DEFAULT 'Waiting for first run', run_id TEXT);
CREATE TABLE IF NOT EXISTS candidates (
 id TEXT PRIMARY KEY, interval TEXT NOT NULL, run_id TEXT NOT NULL, created_at INTEGER NOT NULL,
 ready_at INTEGER NOT NULL, path TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'shadow',
 manifest TEXT NOT NULL, reviewed_days INTEGER NOT NULL DEFAULT 0, last_review INTEGER NOT NULL DEFAULT 0,
 evidence TEXT, promoted_at INTEGER, retired_at INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS one_active ON candidates(interval) WHERE status='active';
CREATE TABLE IF NOT EXISTS forecasts (
 id INTEGER PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id), symbol TEXT NOT NULL,
 interval TEXT NOT NULL, source_ts INTEGER NOT NULL, available_ts INTEGER NOT NULL, issued_at INTEGER NOT NULL,
 target_ts INTEGER NOT NULL, target_end INTEGER NOT NULL, source_price REAL NOT NULL CHECK(source_price>0),
 entry_price REAL, quote_ts INTEGER, cost_bps REAL NOT NULL CHECK(cost_bps>=0),
 prob_up REAL NOT NULL CHECK(prob_up>=0 AND prob_up<=1), prior_up REAL NOT NULL CHECK(prior_up>=0 AND prior_up<=1),
 q10 REAL NOT NULL, q50 REAL NOT NULL, q90 REAL NOT NULL,
 outcome REAL, net_bps REAL, scored_at INTEGER, resolution TEXT NOT NULL DEFAULT 'pending',
 UNIQUE(candidate_id, symbol, source_ts), CHECK(issued_at>=available_ts AND issued_at<target_end));
CREATE INDEX IF NOT EXISTS forecast_pending ON forecasts(resolution, interval, target_end);
CREATE INDEX IF NOT EXISTS forecast_evidence ON forecasts(candidate_id, issued_at);
CREATE TRIGGER IF NOT EXISTS immutable_forecast BEFORE UPDATE OF
 candidate_id,symbol,interval,source_ts,available_ts,issued_at,target_ts,target_end,source_price,
 entry_price,quote_ts,cost_bps,prob_up,prior_up,q10,q50,q90 ON forecasts
 BEGIN SELECT RAISE(ABORT, 'Prospective forecasts cannot be rewritten'); END;
CREATE TRIGGER IF NOT EXISTS immutable_score BEFORE UPDATE OF outcome,net_bps,scored_at,resolution ON forecasts
 WHEN OLD.resolution != 'pending' BEGIN SELECT RAISE(ABORT, 'Resolved outcomes cannot be rewritten'); END;
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, at INTEGER NOT NULL, kind TEXT NOT NULL, interval TEXT, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS forecast_audit (
 candidate_id TEXT NOT NULL, symbol TEXT NOT NULL, interval TEXT NOT NULL, source_ts INTEGER NOT NULL,
 available_ts INTEGER NOT NULL, deadline INTEGER NOT NULL, first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL,
 eligible INTEGER NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL, forecast_id INTEGER, detail TEXT,
 PRIMARY KEY(candidate_id,symbol,source_ts));
CREATE INDEX IF NOT EXISTS audit_window ON forecast_audit(available_ts,interval);
CREATE TABLE IF NOT EXISTS cycle_audit (
 id INTEGER PRIMARY KEY, started INTEGER NOT NULL, finished INTEGER NOT NULL, interval TEXT NOT NULL,
 latest INTEGER, published INTEGER NOT NULL, scored INTEGER NOT NULL, error TEXT);
CREATE TABLE IF NOT EXISTS price_receipts (
 symbol TEXT NOT NULL, interval TEXT NOT NULL, ts INTEGER NOT NULL, close REAL NOT NULL,
 available_ts INTEGER NOT NULL, observed_at INTEGER NOT NULL, PRIMARY KEY(symbol,interval,ts));
CREATE TABLE IF NOT EXISTS settlement_prices (
 forecast_id INTEGER PRIMARY KEY REFERENCES forecasts(id), close REAL NOT NULL, observed_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS forecast_sources (
 forecast_id INTEGER PRIMARY KEY REFERENCES forecasts(id), close REAL NOT NULL, observed_at INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS immutable_forecast_source BEFORE UPDATE ON forecast_sources
 BEGIN SELECT RAISE(ABORT, 'Source snapshots cannot be rewritten'); END;
CREATE TRIGGER IF NOT EXISTS immutable_forecast_source_delete BEFORE DELETE ON forecast_sources
 BEGIN SELECT RAISE(ABORT, 'Source snapshots cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS immutable_settlement_price BEFORE UPDATE ON settlement_prices
 BEGIN SELECT RAISE(ABORT, 'Settlement snapshots cannot be rewritten'); END;
CREATE TRIGGER IF NOT EXISTS immutable_settlement_delete BEFORE DELETE ON settlement_prices
 BEGIN SELECT RAISE(ABORT, 'Settlement snapshots cannot be deleted'); END;
CREATE TABLE IF NOT EXISTS market_quotes (
 id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, quote_ts INTEGER NOT NULL, received_at INTEGER NOT NULL,
 bid REAL NOT NULL CHECK(bid>0), ask REAL NOT NULL CHECK(ask>=bid), source TEXT NOT NULL,
 UNIQUE(symbol,quote_ts,bid,ask));
CREATE INDEX IF NOT EXISTS quote_lookup ON market_quotes(symbol,quote_ts,received_at);
CREATE TABLE IF NOT EXISTS decision_context (
 symbol TEXT NOT NULL, interval TEXT NOT NULL, source_ts INTEGER NOT NULL, recorded_at INTEGER NOT NULL,
 quote_ts INTEGER NOT NULL, received_at INTEGER NOT NULL, bid REAL NOT NULL, ask REAL NOT NULL,
 prior_up REAL NOT NULL, slippage_bps REAL NOT NULL, commission_bps REAL NOT NULL, calendar TEXT NOT NULL,
 PRIMARY KEY(symbol,interval,source_ts));
CREATE TRIGGER IF NOT EXISTS immutable_decision_context BEFORE UPDATE ON decision_context
 BEGIN SELECT RAISE(ABORT, 'Decision context cannot be rewritten'); END;
CREATE TABLE IF NOT EXISTS execution_results (
 forecast_id INTEGER PRIMARY KEY REFERENCES forecasts(id), exit_bid REAL, exit_ask REAL, exit_quote_ts INTEGER,
 exit_received_at INTEGER, net_bps REAL, stress_net_bps REAL, status TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS immutable_execution_result BEFORE UPDATE ON execution_results
 BEGIN SELECT RAISE(ABORT, 'Execution result cannot be rewritten'); END;
CREATE TABLE IF NOT EXISTS execution_entries (
 forecast_id INTEGER PRIMARY KEY REFERENCES forecasts(id), bid REAL NOT NULL, ask REAL NOT NULL,
 quote_ts INTEGER NOT NULL, received_at INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS immutable_execution_entry BEFORE UPDATE ON execution_entries
 BEGIN SELECT RAISE(ABORT, 'Execution entry cannot be rewritten'); END;
CREATE TABLE IF NOT EXISTS cost_forecasts (
 forecast_id INTEGER PRIMARY KEY REFERENCES forecasts(id), prob_up_after_cost REAL NOT NULL,
 prob_down_after_cost REAL NOT NULL, assumed_cost_bps REAL NOT NULL, policy TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS immutable_cost_forecast BEFORE UPDATE ON cost_forecasts
 BEGIN SELECT RAISE(ABORT, 'Cost forecast cannot be rewritten'); END;
CREATE TABLE IF NOT EXISTS calendar_vintages (
 id INTEGER PRIMARY KEY, value_id TEXT NOT NULL, event_id TEXT NOT NULL, scheduled_at INTEGER NOT NULL,
 currency TEXT NOT NULL, name TEXT NOT NULL, importance INTEGER NOT NULL, observed_at INTEGER NOT NULL,
 provider_observed_at INTEGER NOT NULL, actual REAL, forecast REAL, previous REAL, revision TEXT NOT NULL,
 fingerprint TEXT NOT NULL UNIQUE);
CREATE INDEX IF NOT EXISTS calendar_asof ON calendar_vintages(observed_at,currency,scheduled_at);
CREATE TABLE IF NOT EXISTS external_vintages (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, source_series TEXT NOT NULL, observation_date TEXT NOT NULL,
 value REAL NOT NULL, observed_at INTEGER NOT NULL, fingerprint TEXT NOT NULL UNIQUE);
CREATE INDEX IF NOT EXISTS external_asof ON external_vintages(name,observed_at);
CREATE TRIGGER IF NOT EXISTS immutable_external_vintage BEFORE UPDATE ON external_vintages
 BEGIN SELECT RAISE(ABORT, 'External context vintages cannot be rewritten'); END;
CREATE TRIGGER IF NOT EXISTS immutable_external_vintage_delete BEFORE DELETE ON external_vintages
 BEGIN SELECT RAISE(ABORT, 'External context vintages cannot be deleted'); END;
CREATE TABLE IF NOT EXISTS trade_filter_calls (
 model_id TEXT NOT NULL, symbol TEXT NOT NULL, source_ts INTEGER NOT NULL, issued_at INTEGER NOT NULL,
 target_end INTEGER NOT NULL, close REAL NOT NULL, side INTEGER NOT NULL, chart_score REAL NOT NULL,
 trade_probability REAL NOT NULL, selected INTEGER NOT NULL, action TEXT NOT NULL, context_json TEXT NOT NULL,
 scored_at INTEGER, outcome REAL, net_quote_bps REAL, resolution TEXT NOT NULL DEFAULT 'pending',
 PRIMARY KEY(model_id,symbol,source_ts));
CREATE INDEX IF NOT EXISTS trade_filter_due ON trade_filter_calls(resolution,target_end);
CREATE TABLE IF NOT EXISTS profit_calls (
 id INTEGER PRIMARY KEY, run_id TEXT NOT NULL, baseline_id TEXT NOT NULL, symbol TEXT NOT NULL,
 source_ts INTEGER NOT NULL, available_ts INTEGER NOT NULL, issued_at INTEGER NOT NULL, target_end INTEGER NOT NULL,
 close REAL NOT NULL, context_json TEXT NOT NULL, forecasts_json TEXT NOT NULL, methods_json TEXT NOT NULL,
 ai_enabled INTEGER NOT NULL, UNIQUE(run_id,symbol,source_ts),
 CHECK(issued_at>=available_ts AND issued_at<target_end));
CREATE TRIGGER IF NOT EXISTS immutable_profit_call BEFORE UPDATE ON profit_calls
 BEGIN SELECT RAISE(ABORT, 'Paper decisions cannot be rewritten'); END;
CREATE TABLE IF NOT EXISTS profit_results (
 call_id INTEGER NOT NULL REFERENCES profit_calls(id), method TEXT NOT NULL, action TEXT NOT NULL,
 status TEXT NOT NULL, reason TEXT NOT NULL, net_bps REAL, stress_bps REAL, weight REAL NOT NULL,
 scored_at INTEGER NOT NULL, execution_json TEXT NOT NULL, PRIMARY KEY(call_id,method));
CREATE TRIGGER IF NOT EXISTS immutable_profit_result BEFORE UPDATE ON profit_results
 BEGIN SELECT RAISE(ABORT, 'Paper results cannot be rewritten'); END;
"""


def now_ms():
    return int(time.time() * 1000)


@contextmanager
def connect():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DIRECTORY / "automation.db", timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        for interval in ("15m", "1h", "1d"):
            conn.execute("INSERT OR IGNORE INTO schedule(interval) VALUES (?)", (interval,))
        conn.commit()
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def enabled(conn):
    return bool(conn.execute("SELECT enabled FROM settings WHERE id=1").fetchone()[0])


def get(conn, key, default=None):
    row = conn.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value, allow_nan=False)))


def event(conn, kind, detail, interval=None, at=None):
    conn.execute("INSERT INTO events(at,kind,interval,detail) VALUES (?,?,?,?)",
                 (at or now_ms(), kind, interval, detail))


def set_enabled(value):
    with connect() as conn:
        conn.execute("UPDATE settings SET enabled=? WHERE id=1", (int(value),))
        event(conn, "resumed" if value else "paused", "Automatic research and serving " + ("enabled" if value else "paused"))
