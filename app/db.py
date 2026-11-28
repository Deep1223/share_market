"""The app DB (<data folder>/trading.db): candles of the three pairs, the trained chart models, the Chart page's
predictions and Paper Trading's account."""
import json
import sqlite3

from .config import DB_PATH, MARKET_DIR
from .system import disk_problem

SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
    symbol   TEXT    NOT NULL,
    interval TEXT    NOT NULL,          -- 15m | 1h | 1d (1d_2200utc: the old 22:00 UTC days, kept unread)
    ts       INTEGER NOT NULL,          -- candle open time, UTC epoch ms
    open     REAL, high REAL, low REAL, close REAL, volume REAL,
    PRIMARY KEY (symbol, interval, ts)
);

CREATE TABLE IF NOT EXISTS models (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL,
    interval   TEXT    NOT NULL,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    path       TEXT    NOT NULL,         -- relative to project root
    metrics    TEXT,                     -- JSON
    active     INTEGER NOT NULL DEFAULT 0,  -- the one model per (market, interval) the app uses
    market     TEXT    NOT NULL DEFAULT 'forex'  -- config.MARKET
);

CREATE TABLE IF NOT EXISTS predictions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id   INTEGER REFERENCES models(id),
    symbol     TEXT    NOT NULL,
    interval   TEXT    NOT NULL,
    ts         INTEGER NOT NULL,         -- candle being predicted
    prob_up    REAL    NOT NULL,         -- the probability shown: calibrated when calibrated = 1, else raw
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    -- Provenance, since 2026-11-24 (app/prediction_integrity.py). NULL on older rows: their timing is unverified.
    source_ts  INTEGER,                  -- the final candle the call was made on
    target_end INTEGER,                  -- epoch ms when the predicted candle is final
    issued_ms  INTEGER,                  -- epoch ms the call was made
    prob_raw   REAL,                     -- the model's own output before calibration
    calibrated INTEGER,                  -- 1: prob_up is calibrated
    timing     TEXT,                     -- prospective (scored) | late (shown, not scored)
    origin     TEXT                      -- chart (the chart page) | verify (app.verify_models --record)
);

CREATE INDEX IF NOT EXISTS idx_predictions_symbol_ts ON predictions(symbol, ts);
CREATE UNIQUE INDEX IF NOT EXISTS uq_predictions ON predictions(model_id, symbol, interval, ts);
-- A recorded call is evidence: never rewritten (new models add their own rows)
CREATE TRIGGER IF NOT EXISTS predictions_immutable BEFORE UPDATE ON predictions
BEGIN SELECT RAISE(ABORT, 'Recorded predictions cannot be rewritten'); END;

-- Small settings: daily_cut (the day the daily candles use, fetch.migrate_daily), paper (Paper Trading's, JSON)
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Website accounts. Passwords are scrypt hashes; raw session tokens only live in secure browser cookies.
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT    NOT NULL COLLATE NOCASE UNIQUE,
    display_name  TEXT    NOT NULL,
    password_salt TEXT    NOT NULL,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL DEFAULT 'member' CHECK (role IN ('owner', 'member')),
    active        INTEGER NOT NULL DEFAULT 1,
    totp_secret   TEXT,
    totp_last     INTEGER,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash   TEXT    PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at   INTEGER NOT NULL,
    expires_at   INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_expiry ON auth_sessions(expires_at);

-- Paper Trading (app/paper.py): every trade of the virtual rupee account
CREATE TABLE IF NOT EXISTS paper_trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol        TEXT    NOT NULL,          -- XAUUSD | EURUSD | GBPUSD
    contract      TEXT    NOT NULL,          -- EURUSD | GBPUSD (NSE futures) | GOLDPETAL | GOLDGUINEA | GOLDM (MCX)
    side          INTEGER NOT NULL,          -- 1 buy, -1 sell
    lots          INTEGER NOT NULL,
    mode          TEXT    NOT NULL,          -- manual | auto
    call_day      TEXT,                      -- auto: the day of the Final Prediction it followed
    prob_up       REAL,                      -- auto: that call
    usdinr        REAL    NOT NULL,          -- the rupee rate its amounts use
    opened_at     TEXT    NOT NULL,          -- ISO 8601 UTC
    open_price    REAL    NOT NULL,          -- fill in the pair's own price (US dollars), half the spread included
    open_charges  REAL    NOT NULL,          -- rupees: brokerage, exchange, SEBI, stamp duty, GST
    stop_price    REAL,
    target_price  REAL,
    checked_ts    INTEGER,                   -- the last 15-minute candle checked against the stop and the target
    closed_at     TEXT,
    close_price   REAL,
    close_charges REAL,                      -- rupees, with the commodity transaction tax on a sell
    reason        TEXT,                      -- why it closed
    pnl           REAL,                      -- rupees, after both sides' charges
    slippage_bps  REAL NOT NULL DEFAULT 0,    -- per-fill assumption, frozen when opened
    open_impact   REAL,                      -- spread + slippage, already included in fill/P&L
    close_impact  REAL                       -- NULL means unrecorded for legacy trades
);
CREATE INDEX IF NOT EXISTS idx_paper_open ON paper_trades(closed_at, symbol);

-- Every order CandleCast sent to a broker through OpenAlgo (app/broker.py), sent or not
CREATE TABLE IF NOT EXISTS orders (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT    NOT NULL,              -- ISO 8601 UTC
    mode      TEXT    NOT NULL,              -- analyze (OpenAlgo simulates it) | live (sent to the broker)
    pair      TEXT    NOT NULL,              -- XAUUSD | EURUSD | GBPUSD
    symbol    TEXT,                          -- the contract, e.g. GOLDPETAL05DEC26FUT
    exchange  TEXT,                          -- CDS | MCX
    side      TEXT,                          -- BUY | SELL
    quantity  INTEGER,                       -- units sent (lots x the contract's lot size)
    reason    TEXT    NOT NULL,              -- manual | auto | close | kill switch | daily loss limit
    status    TEXT    NOT NULL,              -- sent | failed
    orderid   TEXT,
    message   TEXT
);

-- Paper Trading's days: the equity each started with (the daily loss limit) and whether auto mode followed its call
CREATE TABLE IF NOT EXISTS paper_days (
    day          TEXT PRIMARY KEY,           -- IST date
    start_equity REAL    NOT NULL,
    acted        INTEGER NOT NULL DEFAULT 0,
    stopped      TEXT                        -- why nothing more is traded that day
);
"""

_migrated = False  # fetch.migrate_daily ran in this process


def migrate_paper(conn) -> None:
    """Keep legacy fills intact; their unrecorded execution impact stays unknown."""
    have = {row[1] for row in conn.execute("PRAGMA table_info(paper_trades)")}
    for column, kind in {"slippage_bps": "REAL NOT NULL DEFAULT 0", "open_impact": "REAL",
                         "close_impact": "REAL"}.items():
        if column not in have:
            try:
                conn.execute(f"ALTER TABLE paper_trades ADD COLUMN {column} {kind}")
            except sqlite3.OperationalError:
                # Another starting worker may have migrated the same column meanwhile.
                if column not in {r[1] for r in conn.execute("PRAGMA table_info(paper_trades)")}:
                    raise


# Columns added to predictions after it was first created (2026-11-24); older rows keep NULL
PREDICTION_COLUMNS = {"source_ts": "INTEGER", "target_end": "INTEGER", "issued_ms": "INTEGER", "prob_raw": "REAL",
                      "calibrated": "INTEGER", "timing": "TEXT", "origin": "TEXT"}


def migrate_predictions(conn) -> None:
    """Adds the provenance columns to an older predictions table, leaving every existing row as it was."""
    have = {row[1] for row in conn.execute("PRAGMA table_info(predictions)")}
    for column, kind in PREDICTION_COLUMNS.items():
        if column not in have:
            conn.execute(f"ALTER TABLE predictions ADD COLUMN {column} {kind}")
    conn.commit()


def get_meta(conn, key: str, default=None):
    """A JSON setting from meta (storage, paper), or default."""
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_meta(conn, key: str, value) -> None:
    with conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value)))


def connect() -> sqlite3.Connection:
    global _migrated
    if problem := disk_problem():  # the data folder's drive is missing
        raise RuntimeError(problem)
    MARKET_DIR.mkdir(parents=True, exist_ok=True)
    # timeout: the server writes from several threads; wait for the lock instead of failing.
    conn = sqlite3.connect(DB_PATH, timeout=30)
    # FULL sync: slower, but a power cut is far less likely to leave a broken DB.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    migrate_predictions(conn)
    migrate_paper(conn)
    if not _migrated:
        from .fetch import migrate_daily  # fetch imports this module
        migrate_daily(conn)
        _migrated = True
    return conn
