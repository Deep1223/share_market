"""Shared memory of the models (<data folder>/memory.db): every model's call on each pair (signals), the
Scorekeeper's scores, the AI Analyst's prompts and the answers pasted back, and the Health Monitor's log."""
import sqlite3

from .config import MARKET_DIR, MEMORY_DB_PATH
from .system import disk_problem

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- A model's call on each pair for its next day: the Chart Model from the chart, the Pair Moves Model from the three
-- pairs' moves, the AI Analyst from both (an answer pasted from Claude, ChatGPT, DeepSeek… per source, and their
-- average as ai), the Final Prediction from them
CREATE TABLE IF NOT EXISTS signals (
    model      TEXT NOT NULL,                -- chart | pairs | ai | ai_claude | ai_chatgpt | ai_deepseek | ai_other | ai_gemini | ai_sonnet | final
    symbol     TEXT NOT NULL,
    as_of      TEXT NOT NULL,                -- last final day the call used (its date); it is for the next one
    prob_up    REAL NOT NULL,                -- probability the next day closes above as_of's close
    detail     TEXT,                         -- JSON: what the call was made from
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (model, symbol, as_of)
);

-- The Scorekeeper's ledger: each model's call on a pair, scored against what the pair actually did
CREATE TABLE IF NOT EXISTS scores (
    model      TEXT NOT NULL,                -- as in signals
    ref        TEXT NOT NULL,                -- what was called: signal:<as_of>
    symbol     TEXT NOT NULL,
    session    TEXT NOT NULL,                -- the day the call was about, YYYY-MM-DD
    said       REAL NOT NULL,                -- the call, -1..+1 (2 x prob_up - 1)
    confidence REAL,
    move       REAL NOT NULL,                -- the pair's close-to-close change that day (0.01 = 1%)
    market     REAL NOT NULL,                -- kept from the stock days; 0 for the pairs
    outcome    REAL NOT NULL,                -- what the call is judged on: the move
    hit        INTEGER,                      -- 1 the call's sign matched the outcome, 0 not, NULL for a neutral call
    scored_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (model, ref, symbol)
);

-- The AI Analyst's prompt for each day, as shown to copy, and every answer pasted back
CREATE TABLE IF NOT EXISTS ai_prompts (
    as_of      TEXT PRIMARY KEY,             -- the last final day it uses; its calls are for the next one
    prompt     TEXT NOT NULL,
    lessons    TEXT,                         -- JSON {symbol: [{id, title}]}: the lessons it gives, to check citations
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ai_answers (
    as_of      TEXT NOT NULL,
    source     TEXT NOT NULL,                -- claude | chatgpt | deepseek | other
    answer     TEXT NOT NULL,                -- the reply as pasted
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (as_of, source)
);

-- The Health Monitor's diary: problems it found, what it fixed on its own, problems that went away
CREATE TABLE IF NOT EXISTS monitor_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    kind    TEXT NOT NULL,                   -- problem | warning | fixed | resolved
    area    TEXT NOT NULL,                   -- the model or part it is about: Chart Model, Disk…
    message TEXT NOT NULL,
    at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Every outbound service call, with credentials, request bodies, query strings and raw replies deliberately absent.
-- The Health Monitor shows recent calls and warns if a market-data target was blocked by the three-pair policy.
CREATE TABLE IF NOT EXISTS outbound_api_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL DEFAULT (datetime('now')),
    service     TEXT NOT NULL,
    operation   TEXT NOT NULL,
    target      TEXT NOT NULL,
    outcome     TEXT NOT NULL,              -- success | error | blocked
    duration_ms INTEGER,
    status      TEXT,
    meta        TEXT                         -- JSON containing only the safe keys accepted by app/outbound.py
);
CREATE INDEX IF NOT EXISTS idx_outbound_at ON outbound_api_log(at);
"""

# The models got plain names on 2026-11-22. Their stored calls, scores and log lines are renamed once, not deleted.
# Tables nothing uses any more (writer_calls, krishna_reports, news…) stay in old files untouched.
RENAMED = "2026-11-22"
MODEL_KEYS = {"sanjay": "chart", "chanakya": "pairs", "drona_call": "ai", "trikal": "final"}
DETAIL_KEYS = {'"sanjay"': '"chart"', '"chanakya"': '"pairs"', '"drona_first"': '"ai_first"', '"drona"': '"ai"'}
AREAS = {"Sanjay": "Chart Model", "Chanakya": "Pair Moves Model", "Drona": "AI Analyst", "Drona's call": "AI Analyst",
         "Trikal": "Final Prediction", "Chitragupta": "Scorekeeper", "Krishna": "Health Monitor"}


def _renamed(conn) -> bool:
    row = conn.execute("SELECT value FROM meta WHERE key = 'names'").fetchone()
    return bool(row) and row[0] == RENAMED


def _rename(conn: sqlite3.Connection) -> None:
    """Once per data folder: the old model keys and names in the stored rows become the new ones."""
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    if _renamed(conn):
        return
    conn.execute("BEGIN IMMEDIATE")  # one at a time, across the server's threads and other windows
    try:
        if not _renamed(conn):
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "krishna_log" in tables and "monitor_log" not in tables:
                conn.execute("ALTER TABLE krishna_log RENAME TO monitor_log")
                tables.add("monitor_log")
            for table in ("signals", "scores"):
                if table in tables:
                    for old, new in MODEL_KEYS.items():
                        conn.execute(f"UPDATE OR IGNORE {table} SET model = ? WHERE model = ?", (new, old))
            if "signals" in tables:
                detail = "detail"
                for old, new in DETAIL_KEYS.items():  # "drona_first" before "drona"
                    detail = f"replace({detail}, '{old}', '{new}')"
                conn.execute(f"UPDATE signals SET detail = {detail} WHERE model IN ('final', 'ai') AND detail IS NOT NULL")
            if "monitor_log" in tables:
                for old, new in AREAS.items():
                    conn.execute("UPDATE monitor_log SET area = ? WHERE area = ?", (new, old))
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('names', ?)", (RENAMED,))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


# The day changed on 2026-11-22 from 22:00-22:00 UTC to 09:30-09:30 IST (app/days.py). Calls made under the old day
# and not scored yet are parked once under "<model>@2200utc": kept, never scored, and out of the way of the new
# day's calls for the same dates. ARCHIVED marks such keys.
DAY_CUT = "0930-IST"
ARCHIVED = "@"


def _park(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT value FROM meta WHERE key = 'day_cut'").fetchone()
    if row and row[0] == DAY_CUT:
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = 'day_cut'").fetchone()
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not (row and row[0] == DAY_CUT) and {"signals", "scores"} <= tables:
            conn.execute(f"UPDATE OR IGNORE signals SET model = model || '{ARCHIVED}2200utc' "
                         f"WHERE instr(model, '{ARCHIVED}') = 0 AND NOT EXISTS (SELECT 1 FROM scores s "
                         "WHERE s.model = signals.model AND s.ref = 'signal:' || signals.as_of AND s.symbol = signals.symbol)")
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('day_cut', ?)", (DAY_CUT,))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def connect() -> sqlite3.Connection:
    if problem := disk_problem():
        raise RuntimeError(problem)
    MARKET_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(MEMORY_DB_PATH, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _rename(conn)  # before SCHEMA, which would otherwise make an empty monitor_log next to the old krishna_log
    conn.executescript(SCHEMA)
    _park(conn)
    return conn
