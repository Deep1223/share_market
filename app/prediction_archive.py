"""Portable local prediction archive. Reads source DBs; never trains, trades or contacts MongoDB.

python -m app.prediction_archive sync
python -m app.prediction_archive verify
"""
import csv
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from bson import BSON

from .config import DB_PATH, MEMORY_DB_PATH, MODELS_DIR, ROOT

DIRECTORY = MODELS_DIR / "prediction_archive"
RESEARCH = MODELS_DIR / "research"
AUTOMATION = MODELS_DIR / "autopilot" / "automation.db"
DIAGNOSIS = ROOT / "docs" / "diagnosis"
SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, interval TEXT,
 updated_at INTEGER NOT NULL, source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS records (
 id TEXT PRIMARY KEY, dataset TEXT NOT NULL, symbol TEXT, interval TEXT,
 decision_ms INTEGER, target_ms INTEGER, probability REAL, outcome REAL, status TEXT NOT NULL,
 payload TEXT NOT NULL, bson_bytes INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS records_filter ON records(dataset,interval,symbol,decision_ms DESC,id);
CREATE INDEX IF NOT EXISTS records_time ON records(decision_ms DESC,id);
CREATE INDEX IF NOT EXISTS records_interval ON records(interval,symbol,decision_ms DESC,id);
CREATE TABLE IF NOT EXISTS files (
 source TEXT PRIMARY KEY, signature TEXT NOT NULL, dataset TEXT, sha256 TEXT NOT NULL,
 archived TEXT NOT NULL, rows INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_thread = None
_stop = threading.Event()
_thread_lock = threading.Lock()


def now_ms():
    return int(time.time() * 1000)


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


@contextmanager
def connect(write=False):
    path = DIRECTORY / "predictions.db"
    if write:
        DIRECTORY.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA cache_size=-131072")  # bounded 128 MiB cache for large CSV transactions
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.executescript(SCHEMA)
    else:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
        conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        if write:
            conn.commit()
    finally:
        conn.close()


@contextmanager
def source_db(path):
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("BEGIN")
    try:
        yield conn
    finally:
        conn.close()


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def timestamp(value):
    n = number(value)
    if n is not None:
        return int(n)
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000) if dt.tzinfo is None else int(dt.timestamp() * 1000)
    except ValueError:
        return None


def dataset(conn, ident, name, kind, source, interval=None):
    conn.execute("INSERT INTO datasets VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at",
                 (ident, name, kind, interval, now_ms(), source))


def put_record(conn, ident, source, row, interval, probability, outcome, status, decision, target=None):
    # Full original row + source identity is the MongoDB document used for capacity measurement.
    # CSV values remain strings so precision, blanks and original timestamps survive the archive.
    doc = {"_id": ident, "dataset": source, "record": row}
    size = len(BSON.encode(doc))
    conn.execute("""INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
      outcome=excluded.outcome,status=excluded.status,payload=excluded.payload,bson_bytes=excluded.bson_bytes
      WHERE records.payload!=excluded.payload OR records.status!=excluded.status OR records.outcome IS NOT excluded.outcome""",
                 (ident, source, row.get("symbol"), interval, timestamp(decision), timestamp(target),
                  number(probability), number(outcome), status, compact(row), size))


def _chart(conn, src):
    from .prediction_integrity import STEP_MS, final_at, target_of
    dataset(conn, "chart", "Chart calls", "chart", "trading.db / predictions")
    for item in src.execute("SELECT * FROM predictions"):
        r = dict(item)
        interval = r["interval"]
        outcome = None
        state = r.get("timing") or "unverified"
        if interval in STEP_MS:
            start = r.get("source_ts") or r["ts"] - STEP_MS[interval]
            target = target_of(start, interval)
            end = final_at(target, interval)
            prices = [dict(x) for x in src.execute("SELECT * FROM candles WHERE symbol=? AND interval=? AND ts IN (?,?)",
                                                  (r["symbol"], interval, start, target))]
            by_time = {p["ts"]: p for p in prices}
            if end <= now_ms() and start in by_time and target in by_time and by_time[start]["close"]:
                outcome = by_time[target]["close"] / by_time[start]["close"] - 1
                r["observed_candles"] = prices
                if state == "prospective":
                    state = "flat" if outcome == 0 else "scored"
            elif state == "prospective":
                state = "pending" if end > now_ms() else "missing_outcome"
        put_record(conn, "chart:" + str(r["id"]), "chart", r, interval, r["prob_up"], outcome,
                   state, r.get("issued_ms") or r.get("created_at"), r["ts"])
    _metadata(conn, "chart_models", [dict(r) for r in src.execute("SELECT * FROM models")])


def _forward(conn, src):
    dataset(conn, "forward", "Live / shadow forecasts", "forward", "automation.db / forecasts")
    tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    related = {}
    for table in ("forecast_sources", "settlement_prices", "execution_entries", "execution_results", "cost_forecasts"):
        related[table] = {r["forecast_id"]: dict(r) for r in src.execute(f'SELECT * FROM "{table}"')} if table in tables else {}
    for item in src.execute("SELECT * FROM forecasts"):
        r = dict(item)
        r["evidence"] = {key: values[r["id"]] for key, values in related.items() if r["id"] in values}
        put_record(conn, "forward:" + str(r["id"]), "forward", r, r["interval"], r["prob_up"], r["outcome"],
                   r["resolution"], r["issued_at"], r["target_ts"])
    for table in ("candidates", "decision_context", "forecast_audit"):
        if table in tables:
            _metadata(conn, table, [dict(r) for r in src.execute(f'SELECT * FROM "{table}"')])


def _daily(conn, src):
    dataset(conn, "daily", "Daily model signals", "daily", "memory.db / signals", "1d")
    scores = {(r["model"], r["symbol"], r["ref"]): dict(r) for r in src.execute("SELECT * FROM scores")}
    for item in src.execute("SELECT * FROM signals"):
        r = dict(item)
        score = scores.get((r["model"], r["symbol"], "signal:" + r["as_of"]))
        if score:
            r["score"] = score
        key = ":".join(("daily", r["model"], r["symbol"], r["as_of"]))
        put_record(conn, key, "daily", r, "1d", r["prob_up"], score.get("outcome") if score else None,
                   "recorded_score" if score else "unverified", r["created_at"])


def _metadata(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO metadata VALUES (?,?)", (key, compact(value)))


def _signature(path):
    s = path.stat()
    return f"{s.st_size}:{s.st_mtime_ns}"


def _keep_file(path):
    sha = digest(path)
    extension = ".csv.gz" if path.name.endswith(".csv.gz") else path.suffix
    target = DIRECTORY / "files" / (sha + extension)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or digest(target) != sha:
        tmp = target.with_suffix(".tmp")
        shutil.copyfile(path, tmp)
        if digest(tmp) != sha:
            tmp.unlink(missing_ok=True)
            raise ValueError("Source changed during archival copy")
        os.replace(tmp, target)
    return target, sha


def _historical_info(path):
    relative = path.relative_to(RESEARCH)
    parts = relative.parts
    if parts[0] == "diagnosis":
        match = re.fullmatch(r"oos_(15m|1h|1d)\.csv\.gz", path.name)
        if not match:
            raise ValueError("Unsupported diagnosis archive")
        return "diagnosis:" + path.stem, "Diagnosis walk-forward", match[1]
    base = path.parent.parent if parts[0] == "comparisons" else path.parent
    report = json.loads((base / "report.json").read_text(encoding="utf-8"))
    if report.get("status") != "completed":
        raise ValueError("Experiment not completed; retained after it finishes")
    if parts[0] == "comparisons":
        plan = report["plan"]
        if path.parent.name == "baseline":
            return "replay:" + plan["baseline_run"], "Frozen historical replay", plan["interval"]
        return "challenger:" + base.name, "Controlled challenger", plan["interval"]
    return "replay:" + base.name, "Frozen historical replay", report["frozen_model"]["config"]["interval"]


def _historical(conn, path):
    path = Path(path).resolve()
    signature = _signature(path)
    source = path.relative_to(MODELS_DIR).as_posix()
    old = conn.execute("SELECT * FROM files WHERE source=?", (source,)).fetchone()
    if old and old["signature"] == signature and (DIRECTORY / old["archived"]).is_file():
        return
    identity, name, interval = _historical_info(path)
    target, sha = _keep_file(path)
    # Replayed copies of the same baseline count once only when their full CSV bytes agree.
    h = hashlib.sha256()
    with gzip.open(target, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    ident = hashlib.sha256((identity + ":" + h.hexdigest()).encode()).hexdigest()
    n = 0
    if not conn.execute("SELECT 1 FROM datasets WHERE id=?", (ident,)).fetchone():
        dataset(conn, ident, f"{name} · {interval} · {identity.split(':')[-1][:8]}", "historical", source, interval)
        with gzip.open(target, "rt", encoding="utf-8", newline="") as f:
            for n, r in enumerate(csv.DictReader(f), 1):
                probability = r.get("prob_up", r.get("p"))
                if r.get("symbol") is None or number(probability) is None:
                    raise ValueError("Prediction archive lacks symbol or probability")
                put_record(conn, f"{ident}:{n}", ident, r, interval, probability, r.get("next_ret"),
                           "historical", r.get("available_ts", r.get("ts")), r.get("target_ts"))
    else:
        n = conn.execute("SELECT COUNT(*) FROM records WHERE dataset=?", (ident,)).fetchone()[0]
    if _signature(path) != signature:
        raise ValueError("Source changed while importing; will retry")
    conn.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?)",
                 (source, signature, ident, sha, target.relative_to(DIRECTORY).as_posix(), n))


def sync():
    from .research import run_lock
    errors = []
    with run_lock(DIRECTORY / "sync.lock"), connect(write=True) as conn:
        for path, importer in ((DB_PATH, _chart), (AUTOMATION, _forward), (MEMORY_DB_PATH, _daily)):
            try:
                if not path.is_file():
                    raise FileNotFoundError("Source database not found")
                conn.execute("SAVEPOINT source_import")
                with source_db(path) as src:
                    importer(conn, src)
                conn.execute("RELEASE source_import")
                conn.commit()
            except Exception as exc:
                conn.rollback()
                errors.append(f"{path.name}: {type(exc).__name__}: {exc}")
        paths = sorted(RESEARCH.glob("replays/*/predictions.csv.gz"))
        paths += sorted(RESEARCH.glob("comparisons/*/*/predictions.csv.gz"))
        paths += sorted(RESEARCH.glob("diagnosis/oos_*.csv.gz"))
        for path in paths:
            try:
                conn.execute("SAVEPOINT historical_import")
                _historical(conn, path)
                conn.execute("RELEASE historical_import")
                conn.commit()
            except Exception as exc:
                conn.rollback()
                errors.append(f"{path.relative_to(RESEARCH)}: {type(exc).__name__}: {exc}")
        # Preserve experiment reports and frozen manifests alongside the raw prediction files.
        reports = [p for p in RESEARCH.rglob("*.json") if p.name in
                   ("report.json", "plan.json", "frozen-model.json", "independent-check.json")]
        reports += [p for p in DIAGNOSIS.rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl", ".csv", ".md")]
        for path in sorted(reports):
            source = path.relative_to(MODELS_DIR).as_posix() if path.is_relative_to(MODELS_DIR) else "diagnosis/" + path.relative_to(DIAGNOSIS).as_posix()
            try:
                signature = _signature(path)
                old = conn.execute("SELECT signature,archived FROM files WHERE source=?", (source,)).fetchone()
                if old and old[0] == signature and (DIRECTORY / old[1]).is_file():
                    continue
                target, sha = _keep_file(path)
                conn.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,0)",
                             (source, signature, None, sha, target.relative_to(DIRECTORY).as_posix()))
            except Exception as exc:
                errors.append(f"{source}: {type(exc).__name__}")
        state = {"at": now_ms(), "errors": errors, "complete": not errors}
        _metadata(conn, "last_sync", state)
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
    return summary()


def summary():
    if not (DIRECTORY / "predictions.db").exists():
        return {"ready": False, "path": str(DIRECTORY), "syncing": bool(_thread and _thread.is_alive())}
    with connect() as conn:
        conn.execute("BEGIN")
        groups = [dict(r) for r in conn.execute("""SELECT d.*,COUNT(r.id) records,COALESCE(SUM(r.bson_bytes),0) bson_bytes,
          MIN(r.decision_ms) first_ms,MAX(r.decision_ms) last_ms FROM datasets d LEFT JOIN records r ON r.dataset=d.id
          GROUP BY d.id ORDER BY d.kind,d.name""")]
        total = sum(r["records"] for r in groups)
        bson_bytes = sum(r["bson_bytes"] for r in groups)
        state = conn.execute("SELECT value FROM metadata WHERE key='last_sync'").fetchone()
        counts = [dict(r) for r in conn.execute("SELECT interval,status,COUNT(*) records FROM records GROUP BY interval,status")]
        aliases = conn.execute("SELECT COALESCE(SUM(rows),0) FROM files WHERE dataset IS NOT NULL").fetchone()[0]
        historical = sum(r["records"] for r in groups if r["kind"] == "historical")
        saved_files = conn.execute("SELECT COUNT(DISTINCT archived) FROM files").fetchone()[0]
    size = sum(p.stat().st_size for p in DIRECTORY.rglob("*") if p.is_file())
    avg = bson_bytes / total if total else 0
    # Index sizes depend on actual index definitions. These are explicit planning assumptions, not measurements.
    budget = 500_000_000
    usable = budget * .8  # reserve 20% for other collections and growth
    capacity = {"budget_bytes": budget, "reserve_pct": 20, "bson_bytes": bson_bytes, "average_document_bytes": avg,
                "index_low_bytes": 100, "index_high_bytes": 300,
                "records_low": int(usable / (avg + 300)) if avg else 0,
                "records_high": int(usable / (avg + 100)) if avg else 0,
                "current_low_bytes": bson_bytes + total * 100, "current_high_bytes": bson_bytes + total * 300,
                "scope": "Prediction documents only; models, source files and supporting evidence tables are extra."}
    return {"ready": True, "path": str(DIRECTORY), "records": total, "datasets": groups, "counts": counts,
            "historical_records": historical, "duplicate_file_rows": max(0, aliases - historical),
            "local_bytes": size, "saved_files": saved_files, "capacity": capacity,
            "last_sync": json.loads(state[0]) if state else None}


def records(dataset_id=None, interval=None, symbol=None, offset=0, limit=50):
    if not (DIRECTORY / "predictions.db").exists():
        return {"total": 0, "rows": []}
    where, params = [], []
    for column, value in (("dataset", dataset_id), ("interval", interval), ("symbol", symbol)):
        if value:
            where.append(f"{column}=?")
            params.append(value)
    clause = " WHERE " + " AND ".join(where) if where else ""
    with connect() as conn:
        conn.execute("BEGIN")
        total = conn.execute("SELECT COUNT(*) FROM records" + clause, params).fetchone()[0]
        rows = [dict(r) for r in conn.execute("SELECT * FROM records" + clause + " ORDER BY decision_ms DESC,id LIMIT ? OFFSET ?",
                                             (*params, limit, offset))]
    for r in rows:
        r["raw"] = json.loads(r.pop("payload"))
        r["hit"] = None
        if r["status"] in ("historical", "scored", "recorded_score") and r["outcome"] not in (None, 0) and r["probability"] not in (None, .5):
            r["hit"] = (r["probability"] >= .5) == (r["outcome"] > 0)
    return {"total": total, "rows": rows}


def verify():
    errors = []
    with connect() as conn:
        check = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            errors.append(check)
        for r in conn.execute("SELECT DISTINCT archived,sha256 FROM files"):
            path = DIRECTORY / r["archived"]
            if not path.is_file() or digest(path) != r["sha256"]:
                errors.append(f"File checksum mismatch: {r['archived']}")
        for r in conn.execute("SELECT id,dataset,payload,bson_bytes FROM records"):
            doc = {"_id": r["id"], "dataset": r["dataset"], "record": json.loads(r["payload"])}
            if len(BSON.encode(doc)) != r["bson_bytes"]:
                errors.append(f"Document size mismatch: {r['id']}")
    return {"ok": not errors, "errors": errors}


def start():
    global _thread
    with _thread_lock:
        if _thread and _thread.is_alive():
            return
        _stop.clear()
        def worker():
            while not _stop.is_set():
                try:
                    sync()
                except Exception as exc:
                    import logging
                    logging.getLogger(__name__).warning("Local prediction archive sync failed: %s", type(exc).__name__)
                _stop.wait(60)
        _thread = threading.Thread(target=worker, name="prediction_archive", daemon=True)
        _thread.start()


if __name__ == "__main__":
    action = sys.argv[1:]
    if action == ["sync"]:
        result = sync()
    elif action == ["verify"]:
        result = verify()
    else:
        raise SystemExit("Usage: python -m app.prediction_archive sync|verify")
    print(json.dumps(result, indent=2))
    raise SystemExit(1 if result.get("ok") is False or result.get("last_sync", {}).get("errors") else 0)
