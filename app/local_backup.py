"""Consistent, verified, rotating local database backups for production.

Usage:
  python -m app.local_backup once
  python -m app.local_backup run       # forever; used by Docker Compose
  python -m app.local_backup verify    # latest archive
  python -m app.local_backup drill     # extract and verify in an isolated temporary directory
  python -m app.local_backup restore ARCHIVE NEW_DIRECTORY  # paused, never overwrite live files
  python -m app.local_backup health    # exit 0 when the scheduled backup is current
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import BACKUP_DIR, DB_PATH, KNOWLEDGE_DB_PATH, MEMORY_DB_PATH, MODELS_DIR, MARKET_DIR
from . import recovery

EVERY = max(3600, int(float(os.environ.get("CANDLECAST_BACKUP_EVERY_HOURS", "6")) * 3600))
RETENTION_DAYS = max(1, int(os.environ.get("CANDLECAST_BACKUP_RETENTION_DAYS", "14")))
MIN_KEEP = 4
DATABASES = (DB_PATH, MEMORY_DB_PATH, KNOWLEDGE_DB_PATH, MARKET_DIR / "auto_trader.db", MODELS_DIR / "autopilot" / "automation.db",
             MODELS_DIR / "prediction_archive" / "predictions.db")
STATUS = BACKUP_DIR / "backup-status.json"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(at: datetime | None = None) -> str:
    return (at or _now()).isoformat(timespec="seconds").replace("+00:00", "Z")


def _write_status(**values) -> None:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    previous = {}
    try:
        previous = json.loads(STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps({**previous, **values}, indent=1), encoding="utf-8")
    os.replace(tmp, STATUS)


def _snapshot(source: Path, target: Path) -> dict:
    uri = f"file:{source.resolve().as_posix()}?mode=ro"
    src, dst = sqlite3.connect(uri, uri=True, timeout=30), sqlite3.connect(target)
    try:
        src.backup(dst)
        check = dst.execute("PRAGMA quick_check").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"{source.name} quick_check: {check}")
        tables = {name: count for name, count in dst.execute(
            "SELECT name, 0 FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")}
        for name in tables:
            tables[name] = int(dst.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
        return {"name": source.name, "bytes": target.stat().st_size, "tables": tables, "sha256": recovery.sha(target)}
    finally:
        dst.close()
        src.close()


def _prune() -> int:
    root = BACKUP_DIR.resolve()
    archives = sorted(BACKUP_DIR.glob("candlecast-*.zip"), key=lambda path: path.stat().st_mtime, reverse=True)
    cutoff = _now() - timedelta(days=RETENTION_DAYS)
    removed = 0
    for archive in archives[MIN_KEEP:]:
        changed = datetime.fromtimestamp(archive.stat().st_mtime, timezone.utc)
        if changed >= cutoff or archive.resolve().parent != root:
            continue
        archive.unlink()
        removed += 1
    return removed


def once() -> Path:
    from .research import run_lock
    with run_lock(BACKUP_DIR / "backup.lock"):
        return _once()


def _once() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    started = _now()
    pending = None
    try:
        required = sum(p.stat().st_size for p in DATABASES if p.exists()) * 2
        required += sum(p.stat().st_size for p, _ in recovery.artifacts()) + 100_000_000
        if shutil.disk_usage(BACKUP_DIR).free < required:
            raise ValueError("Insufficient disk space for a complete verified backup")
        with tempfile.TemporaryDirectory(prefix="backup-", dir=BACKUP_DIR) as scratch_name:
            scratch = Path(scratch_name)
            records = []
            for source in DATABASES:
                if source.exists():
                    records.append(_snapshot(source, scratch / source.name))
            if not records:
                raise RuntimeError("no CandleCast databases exist yet")
            manifest = {"format": 2, "created_at": _iso(started), "databases": records,
                        "consistency": "Each SQLite database is a consistent snapshot; cross-database snapshots are sequential"}
            stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
            final = BACKUP_DIR / f"candlecast-{stamp}.zip"
            pending = BACKUP_DIR / f".candlecast-{stamp}.tmp"
            with zipfile.ZipFile(pending, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                for record in records:
                    archive.write(scratch / record["name"], record["name"])
                manifest["artifacts"] = recovery.add_artifacts(archive)
                archive.writestr("manifest.json", json.dumps(manifest, indent=1))
            os.replace(pending, final)
        problems = verify(final)
        if problems:
            final.unlink(missing_ok=True)
            raise RuntimeError("; ".join(problems))
        removed = _prune()
        _write_status(ok=True, last_success=_iso(), archive=final.name, bytes=final.stat().st_size,
                      databases=len(records), artifacts=len(manifest["artifacts"]), pruned=removed, error=None)
        return final
    except Exception as exc:
        if pending is not None:
            pending.unlink(missing_ok=True)
        _write_status(ok=False, last_attempt=_iso(), error=type(exc).__name__)
        raise


def latest() -> Path | None:
    archives = sorted(BACKUP_DIR.glob("candlecast-*.zip"), key=lambda path: path.stat().st_mtime, reverse=True)
    return archives[0] if archives else None


def verify(archive: Path | None = None) -> list[str]:
    archive = archive or latest()
    if archive is None:
        return ["no backup archive"]
    try:
        return recovery.drill(archive)["problems"]
    except (OSError, ValueError, KeyError, sqlite3.Error, zipfile.BadZipFile) as exc:
        return [str(exc)]


def restore_drill(archive=None):
    archive = archive or latest()
    if archive is None:
        raise ValueError("No backup archive")
    report = recovery.drill(archive)
    _write_status(restore_drill={**report, "at": _iso()})
    return report


def healthy() -> bool:
    try:
        status = json.loads(STATUS.read_text(encoding="utf-8"))
        last = datetime.fromisoformat(status["last_success"].replace("Z", "+00:00"))
        return bool(status.get("ok") and latest() and (_now() - last).total_seconds() <= max(2 * EVERY, 86_400))
    except (OSError, ValueError, KeyError):
        return False


def run() -> None:
    while True:
        try:
            made = once()
            print(f"[{_iso()}] backup verified: {made.name}", flush=True)
        except Exception as exc:
            print(f"[{_iso()}] backup failed: {type(exc).__name__}", flush=True)
        time.sleep(EVERY)


def main(argv: list[str]) -> int:
    command = argv[0] if argv else "once"
    if command == "run":
        run()
        return 0
    if command == "once":
        print(once())
        return 0
    if command == "verify":
        problems = verify(Path(argv[1]) if len(argv) > 1 else None)
        print("Every backup check passed." if not problems else "Problems: " + "; ".join(problems))
        return 1 if problems else 0
    if command == "drill":
        result = restore_drill(Path(argv[1]) if len(argv) > 1 else None)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    if command == "restore" and len(argv) == 3:
        print(json.dumps(recovery.restore(Path(argv[1]), Path(argv[2])), indent=2))
        return 0
    if command == "health":
        return 0 if healthy() else 1
    if command == "list":
        for path in sorted(BACKUP_DIR.glob("candlecast-*.zip"), reverse=True):
            print(f"{path.name}\t{path.stat().st_size}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
