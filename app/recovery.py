"""Hash-verified artifact archives and isolated restore drills. Never overwrites a live installation."""
import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath, PureWindowsPath

from .config import MODELS_DIR, ROOT


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def artifacts():
    """Include immutable models/reports, excluding live DBs, locks, secrets, logs and launcher paths."""
    result = []
    for path in MODELS_DIR.rglob("*"):
        if not path.is_file() or path.is_symlink() or path.suffix.lower() not in (".txt", ".json", ".jsonl", ".csv", ".parquet", ".npz", ".md", ".gz"):
            continue
        relative = path.relative_to(MODELS_DIR)
        if relative.as_posix() == "autopilot/startup.json" or any(p.startswith(".") for p in relative.parts):
            continue
        result.append((path, "models/" + relative.as_posix()))
    diagnosis = ROOT / "docs" / "diagnosis"
    if diagnosis.is_dir():
        result.extend((p, "diagnosis/" + p.relative_to(diagnosis).as_posix()) for p in diagnosis.rglob("*")
                      if p.is_file() and not p.is_symlink() and p.suffix in (".json", ".csv", ".md", ".gz"))
    for name in ("prediction-diagnosis.md", "HANDOFF-prediction-diagnosis.md"):
        path = ROOT / "docs" / name
        if path.is_file():
            result.append((path, "diagnosis/" + name))
    return sorted(result, key=lambda pair: pair[1])


def add_artifacts(archive):
    records = []
    for path, name in artifacts():
        # Hash the bytes actually archived, not a possibly newer revision of the source file.
        digest, size = hashlib.sha256(), 0
        with path.open("rb") as source, archive.open(name, "w", force_zip64=True) as target:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block); size += len(block); target.write(block)
        records.append({"name": name, "sha256": digest.hexdigest(), "bytes": size})
    return records


def safe_name(name):
    path = PurePosixPath(name)
    if not name or path.is_absolute() or "\\" in name or ":" in name or ".." in path.parts or str(path) != name:
        raise ValueError("Unsafe archive member")
    return path


def extract_checked(archive, destination):
    root = Path(destination).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as packed:
        names = packed.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate archive members")
        for name in names:
            safe_name(name)
        needed = sum(p.file_size for p in packed.infolist())
        if needed + 100_000_000 > shutil.disk_usage(root).free:
            raise ValueError("Not enough free space for an isolated restore")
        for name in names:
            target = root.joinpath(*safe_name(name).parts)
            if not target.resolve().is_relative_to(root):
                raise ValueError("Restore target escaped destination")
            target.parent.mkdir(parents=True, exist_ok=True)
            with packed.open(name) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
    return json.loads((root / "manifest.json").read_text(encoding="utf-8"))


def validate_tree(root, manifest):
    """Content hashes, SQLite integrity, row counts and every registered Autopilot model file."""
    root = Path(root)
    problems = []
    for record in manifest.get("databases", []) + manifest.get("artifacts", []):
        name = str(safe_name(record["name"]))
        path = root / name
        if not path.is_file():
            problems.append(f"Missing {name}"); continue
        if record.get("sha256") and sha(path) != record["sha256"]:
            problems.append(f"Checksum mismatch: {name}")
        if "tables" in record:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    problems.append(f"SQLite integrity: {name}")
                for table, count in record["tables"].items():
                    identifier = '"' + table.replace('"', '""') + '"'
                    if conn.execute(f"SELECT COUNT(*) FROM {identifier}").fetchone()[0] != count:
                        problems.append(f"Row count mismatch: {name}.{table}")
    ledger = root / "automation.db"
    if ledger.is_file():
        with closing(sqlite3.connect(ledger)) as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='candidates'").fetchone():
                for ident, raw in conn.execute("SELECT id,manifest FROM candidates"):
                    if len(safe_name(ident).parts) != 1:
                        raise ValueError("Invalid candidate identifier")
                    manifest_path = root / "models" / "autopilot" / "bundles" / ident / "manifest.json"
                    if not manifest_path.is_file():
                        problems.append(f"Missing candidate manifest: {ident}"); continue
                    model_manifest = json.loads(raw)
                    if json.loads(manifest_path.read_text(encoding="utf-8")) != model_manifest:
                        problems.append(f"Candidate manifest differs from ledger: {ident}")
                    for model, checksum in model_manifest.get("checksums", {}).items():
                        path = manifest_path.parent / (str(safe_name(model)) + ".txt")
                        if not path.is_file() or sha(path) != checksum:
                            problems.append(f"Missing or corrupt candidate artifact: {ident}/{model}")
    return problems


def drill(archive, scratch_parent=None):
    with tempfile.TemporaryDirectory(prefix="restore-drill-", dir=scratch_parent) as folder:
        manifest = extract_checked(archive, folder)
        problems = validate_tree(Path(folder), manifest)
        return {"ok": not problems, "archive": Path(archive).name, "databases": len(manifest.get("databases", [])),
                "artifacts": len(manifest.get("artifacts", [])), "problems": problems,
                "method": "Extracted into an isolated temporary directory; hashes, row counts and bundle references checked"}


def restore(archive, destination):
    """Restore only to a new directory, leave DBs at root and models under models/. No workers are started."""
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError("Restore destination must be a new directory; live files are never replaced")
    manifest = extract_checked(archive, destination)
    problems = validate_tree(destination, manifest)
    if problems:
        raise ValueError("Restore failed verification: " + "; ".join(problems))
    pause_auto_trader(destination / "auto_trader.db")
    # Paths inside the restored DB refer to this restored copy, never the original live model directory.
    ledger = destination / "automation.db"
    if ledger.exists():
        moved = destination / "models" / "autopilot" / "automation.db"
        moved.parent.mkdir(parents=True, exist_ok=True)
        ledger.rename(moved)
        ledger = moved
        with closing(sqlite3.connect(ledger)) as conn:
            for (ident,) in conn.execute("SELECT id FROM candidates").fetchall():
                conn.execute("UPDATE candidates SET path=? WHERE id=?",
                             (str(destination / "models" / "autopilot" / "bundles" / ident), ident))
            conn.execute("UPDATE settings SET enabled=0")
            conn.commit()
    predictions = destination / "predictions.db"
    if predictions.exists():
        moved = destination / "models" / "prediction_archive" / "predictions.db"
        moved.parent.mkdir(parents=True, exist_ok=True)
        predictions.rename(moved)
    trading = destination / "trading.db"
    if trading.exists():
        with closing(sqlite3.connect(trading)) as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='models'").fetchone():
                for ident, path in conn.execute("SELECT id,path FROM models").fetchall():
                    local = destination / "models" / PureWindowsPath(path).name
                    if not local.is_file():
                        raise ValueError(f"Missing registered Chart model {ident}")
                    conn.execute("UPDATE models SET path=? WHERE id=?", (str(local), ident))
                conn.commit()
    return {"ok": True, "destination": str(destination), "automation": "paused"}


def pause_auto_trader(path):
    """Restored cash and holdings survive; copied leases cannot start new entries."""
    if not Path(path).exists():
        return
    with closing(sqlite3.connect(path)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "auto_sessions" in tables:
            for ident, raw in conn.execute("SELECT id,data FROM auto_sessions").fetchall():
                session = json.loads(raw)
                if session.get("state") == "running":
                    session.update(state="stopped", recovery_note="Restored copy: new entries are paused; held positions require fresh prices.")
                    conn.execute("UPDATE auto_sessions SET data=? WHERE id=?", (json.dumps(session), ident))
        if "auto_lease" in tables:
            conn.execute("DELETE FROM auto_lease")
        if "auto_jobs" in tables:
            for ident, raw in conn.execute("SELECT id,data FROM auto_jobs").fetchall():
                job = json.loads(raw)
                if job.get("state") in ("queued", "collecting", "training", "replaying", "running"):
                    job.update(state="interrupted", detail="Restored backup: run the unfinished test again.")
                    conn.execute("UPDATE auto_jobs SET data=? WHERE id=?", (json.dumps(job), ident))
        conn.commit()
