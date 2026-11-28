"""The cloud copy: everything CandleCast keeps on disk, also kept in Cloudflare R2, so no disk holds the only copy.

One Cloudflare account. Its R2 keys are in %APPDATA%/candlecast/cloud.json ({account_id, access_key_id,
secret_access_key, bucket, upload}), outside the project folder, so they never reach git. Nothing is uploaded
(push, the server's thread) until "upload" is true there: the user turns it on when they want the copy.

What goes up, into the bucket's latest/ folder:
- the app's databases in the data folder (trading, memory, knowledge): latest/<name>.db.zst. Each
  is a consistent snapshot made with SQLite's backup API (the server keeps writing meanwhile), checked with
  quick_check, then compressed with zstd;
- latest/files.zip: the data folder's small state files (*.json), the models/ and
  backups/ folders, and %APPDATA%/candlecast's settings (never secret files such as cloud.json or broker.json;
  the legacy auth.json name is excluded too);
- latest/manifest.json: for each object, the sha256 and size of the uncompressed file, the row count of every
  table, when it went up, and the source's signature (size and time of the .db and its -wal) to spot changes.
Only what changed since its last upload goes up again. While the server runs, its "cloud" thread checks every
hour. One version is kept, so the bucket stays near the data's compressed size. R2's free tier is 10 GB (beyond
it R2 charges $0.015 per GB-month), and the bucket is never filled past LIMIT: before each object goes up, the
bucket's objects are added up with it, and an upload that would pass the limit is refused (the cloud keeps its
last copy). Unfinished multipart uploads, which R2 also counts, are cleared first. An upload that would replace a
database with one holding under half its rows (a fresh, empty DB made by mistake) is refused too, so the cloud
keeps the good copy; `push --force` overrides that check, never the limit. The Storage page shows it all
(storage_view).

Commands (python -m app.cloud <command>):
  status    what is in the bucket, and what changed here since it went up
  push      upload what changed, now (--force: everything, and past the row check)
  verify    download every object and check it against the manifest (sha256, quick_check, row counts)
  restore   on a new laptop: download everything into %LOCALAPPDATA%/candlecast/data (--force: overwrite)
"""
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

from .config import (BACKUP_DIR, DB_PATH, KNOWLEDGE_DB_PATH, LOCAL_DATA, MARKET_DIR, MEMORY_DB_PATH,
                     MODELS_DIR)
from .system import logger, nap, single_instance
from . import outbound

SETTINGS = Path(os.environ.get("CANDLECAST_CLOUD_FILE")
                or Path(os.environ.get("APPDATA", str(Path.home()))) / "candlecast" / "cloud.json")
APPDATA_DIR = SETTINGS.parent
# Never copied to the cloud: the R2 keys, the sign-in (password hash, session secret), the OpenAlgo API key, and the
# old AI providers' keys (keys.json, from before 2026-11-22)
SECRET_FILES = {SETTINGS.name, "auth.json", "broker.json", "keys.json", "mongo.json"}
PREFIX = "latest/"
MANIFEST = PREFIX + "manifest.json"
FILES = "files.zip"
LIMIT = 10 * 10 ** 9        # bytes the bucket may hold: R2's free 10 GB, counted in the smaller decimal GB
RESERVE = 1 << 20           # kept free for the manifest
EVERY = 60 * 60             # the server's thread uploads what changed this often
FIRST_DELAY = 10 * 60       # let the models start first
CHUNK = 8 << 20
PART = 64 << 20             # multipart upload part size
MIN_KEEP = 0.5              # a new snapshot with fewer rows than this share of the last one isn't uploaded
# The databases CandleCast uses; anything else in the data folder (the old NSE market.db, backtest.db) isn't copied
DATABASES = [DB_PATH.name, MEMORY_DB_PATH.name, KNOWLEDGE_DB_PATH.name, "auto_trader.db"]

_log = logger("cloud")
_lock = threading.Lock()    # one upload at a time in this process
_status = {"last": None, "error": None, "running": False}  # the thread's last run, for the website


def say(msg: str) -> None:
    try:
        _log(msg)
    except OSError:  # the data folder's disk is missing: the message was printed, just not logged
        pass


def settings() -> dict | None:
    try:
        s = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return s if all(s.get(k) for k in ("account_id", "access_key_id", "secret_access_key")) else None


def uploads_on() -> bool:
    return bool((settings() or {}).get("upload"))


def _need_uploads() -> None:
    if not uploads_on():
        raise RuntimeError(f'uploads are off: set "upload": true in {SETTINGS} to start the cloud copy')


def client():
    """(R2 client, bucket name). R2 speaks the S3 API; its region is always "auto"."""
    import boto3
    from botocore.config import Config
    s = settings()
    if not s:
        raise RuntimeError(f"no Cloudflare R2 keys: put account_id, access_key_id and secret_access_key in {SETTINGS}")
    s3 = boto3.client(
        "s3", endpoint_url=f"https://{s['account_id']}.r2.cloudflarestorage.com", region_name="auto",
        aws_access_key_id=s["access_key_id"], aws_secret_access_key=s["secret_access_key"],
        config=Config(retries={"max_attempts": 10, "mode": "standard"}, connect_timeout=30, read_timeout=300,
                      # newer boto3 adds CRC checksums to every request by default; send them only when needed
                      request_checksum_calculation="when_required", response_checksum_validation="when_required"))
    return outbound.AuditedS3(s3), s.get("bucket") or "candlecast"


def _missing(e) -> bool:
    return e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NoSuchBucket", "NotFound")


def _ensure_bucket(s3, bucket: str) -> None:
    from botocore.exceptions import ClientError
    try:
        s3.head_bucket(Bucket=bucket)
    except ClientError as e:
        if not _missing(e):
            raise
        s3.create_bucket(Bucket=bucket)
        say(f"made the R2 bucket {bucket}")


def _manifest(s3, bucket: str) -> dict:
    from botocore.exceptions import ClientError
    try:
        return json.loads(s3.get_object(Bucket=bucket, Key=MANIFEST)["Body"].read())
    except ClientError as e:
        if _missing(e):
            return {"objects": {}}
        raise


def usage(s3=None, bucket: str | None = None) -> dict:
    """What the bucket holds now: {bucket, exists, objects [{key, size, at}], used} (bytes)."""
    from botocore.exceptions import ClientError
    if s3 is None:
        s3, bucket = client()
    objects = []
    try:
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
            objects += [{"key": o["Key"], "size": o["Size"], "at": o["LastModified"].isoformat()}
                        for o in page.get("Contents", [])]
    except ClientError as e:
        if _missing(e):
            return {"bucket": bucket, "exists": False, "objects": [], "used": 0}
        raise
    return {"bucket": bucket, "exists": True, "objects": objects, "used": sum(o["size"] for o in objects)}


def _abort_unfinished(s3, bucket: str) -> int:
    """Cancel multipart uploads a cut-short run left behind: R2 keeps (and counts) their parts until then."""
    gone = 0
    for page in s3.get_paginator("list_multipart_uploads").paginate(Bucket=bucket):
        for u in page.get("Uploads", []):
            s3.abort_multipart_upload(Bucket=bucket, Key=u["Key"], UploadId=u["UploadId"])
            gone += 1
    if gone:
        say(f"cancelled {gone} unfinished uploads left by an earlier run")
    return gone


def _fits(sizes: dict[str, int], key: str, size: int) -> None:
    """Refuse an upload that would fill the bucket past LIMIT. sizes: the bucket's objects now."""
    after = sum(sizes.values()) - sizes.get(key, 0) + size + RESERVE
    if after > LIMIT:
        raise RuntimeError(f"not uploaded: the bucket would hold {after / 1e9:,.2f} GB, past its {LIMIT / 1e9:,.0f} GB "
                           f"limit (it holds {sum(sizes.values()) / 1e9:,.2f} GB now)")


def _put_manifest(s3, bucket: str, m: dict) -> None:
    m["updated"] = _now()
    s3.put_object(Bucket=bucket, Key=MANIFEST, Body=json.dumps(m, indent=1).encode(), ContentType="application/json")


def _transfer():
    from boto3.s3.transfer import TransferConfig
    return TransferConfig(multipart_threshold=PART, multipart_chunksize=PART, max_concurrency=4)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sig(paths: list[Path]) -> list:
    """Size and modified time of each file that exists: a change in any of them means the data changed."""
    out = []
    for p in paths:
        try:
            st = p.stat()
        except OSError:
            continue
        out.append([p.name, st.st_size, st.st_mtime_ns])
    return out


def _rows(conn: sqlite3.Connection) -> dict:
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}


def _pack(src: Path, dst: Path) -> tuple[str, int]:
    """zstd-compress src into dst; (sha256, size) of the uncompressed bytes."""
    import zstandard
    h, size = hashlib.sha256(), 0
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        with zstandard.ZstdCompressor(level=3, threads=-1).stream_writer(fout, closefd=False) as w:
            while chunk := fin.read(CHUNK):
                h.update(chunk)
                size += len(chunk)
                w.write(chunk)
    return h.hexdigest(), size


def _unpack(src: Path, dst: Path) -> tuple[str, int]:
    import zstandard
    h, size = hashlib.sha256(), 0
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        r = zstandard.ZstdDecompressor().stream_reader(fin)
        while chunk := r.read(CHUNK):
            h.update(chunk)
            size += len(chunk)
            fout.write(chunk)
    return h.hexdigest(), size


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _room(folder: Path, need: int) -> None:
    free = shutil.disk_usage(folder).free
    if free < need:
        raise RuntimeError(f"not enough free space on {folder.anchor}: {need / 1e9:,.1f} GB needed, "
                           f"{free / 1e9:,.1f} GB free")


def _snapshot_db(db: Path, tmp: Path, old: dict | None, force: bool) -> tuple[Path, dict]:
    """A consistent, checked, compressed copy of one database, and its manifest entry (without the upload)."""
    _room(tmp, int(db.stat().st_size * 1.5) + (1 << 30))
    snap = tmp / db.name
    src = sqlite3.connect(db, timeout=60)
    try:
        dst = sqlite3.connect(snap)
        try:
            src.backup(dst)  # one step: in WAL mode the server's writers aren't blocked meanwhile
            dst.execute("PRAGMA journal_mode=DELETE")  # one self-contained file
            check = dst.execute("PRAGMA quick_check").fetchone()[0]
            if check != "ok":
                raise RuntimeError(f"failed SQLite's quick_check ({check}); not uploaded, the cloud keeps its last copy")
            rows = _rows(dst)
        finally:
            dst.close()
    finally:
        src.close()
    before, now = sum((old or {}).get("rows", {}).values()), sum(rows.values())
    if not force and before > 1000 and now < before * MIN_KEEP:
        snap.unlink()
        raise RuntimeError(f"has {now:,} rows against {before:,} in the cloud: it looks like a fresh or damaged DB, "
                           "so it wasn't uploaded (python -m app.cloud push --force uploads it anyway)")
    packed = tmp / (db.name + ".zst")
    sha, size = _pack(snap, packed)
    snap.unlink()
    return packed, {"kind": "db", "sha256": sha, "size": size, "packed": packed.stat().st_size, "rows": rows}


def _databases(data_dir: Path) -> list[Path]:
    """The app's databases that exist in data_dir."""
    return [data_dir / name for name in DATABASES if (data_dir / name).exists()]


def _small_files(data_dir: Path) -> list[tuple[Path, str]]:
    """(file, its name in files.zip) for everything that isn't a database."""
    out = [(p, "data/" + p.name) for p in sorted(data_dir.glob("*.json"))]
    for folder, name in ((MODELS_DIR, "models"), (BACKUP_DIR, "backups")):
        if folder.exists():
            out += [(p, f"{name}/{p.relative_to(folder).as_posix()}") for p in sorted(folder.rglob("*"))
                    if p.is_file() and not p.is_symlink() and not p.name.endswith(("-wal", "-shm", ".lock", ".log", ".tmp"))]
    if APPDATA_DIR.exists():
        out += [(p, "appdata/" + p.name) for p in sorted(APPDATA_DIR.glob("*.json")) if p.name not in SECRET_FILES]
    return out


def push(data_dir: Path = MARKET_DIR, force: bool = False) -> dict:
    """Upload every database and the small files that changed since their last upload: {object: what happened}."""
    _need_uploads()
    if not _databases(data_dir):
        raise RuntimeError(f"no databases in {data_dir}: is the disk connected?")
    if not _lock.acquire(blocking=False):
        raise RuntimeError("an upload is already running in this process")
    try:
        if not single_instance("cloud"):
            raise RuntimeError("another CandleCast window is uploading (the server does it every hour)")
        s3, bucket = client()
        _ensure_bucket(s3, bucket)
        m = _manifest(s3, bucket)
        m["data_dir"] = str(data_dir)
        _abort_unfinished(s3, bucket)
        sizes = {o["key"]: o["size"] for o in usage(s3, bucket)["objects"]}  # kept up to date as objects go up
        done = {}
        tmp = Path(tempfile.mkdtemp(prefix="candlecast-cloud-"))
        try:
            for db in _databases(data_dir):
                key = db.name + ".zst"
                sig = _sig([db, db.with_name(db.name + "-wal")])  # before the snapshot: a write meanwhile shows next time
                old = m["objects"].get(key)
                if old and old.get("sig") == sig and not force:
                    done[key] = "unchanged"
                    continue
                started = time.time()
                try:
                    packed, entry = _snapshot_db(db, tmp, old, force)
                    _fits(sizes, PREFIX + key, entry["packed"])
                    s3.upload_file(str(packed), bucket, PREFIX + key, Config=_transfer())
                    packed.unlink()
                    sizes[PREFIX + key] = entry["packed"]
                except Exception as e:
                    done[key] = f"failed: {e}"
                    say(f"{db.name} {done[key]}")
                    continue
                m["objects"][key] = {**entry, "sig": sig, "at": _now()}
                _put_manifest(s3, bucket, m)  # after each one, so a run cut short keeps what went up
                done[key] = "uploaded"
                say(f"{db.name}: {entry['size'] / 1e6:,.0f} MB, {entry['packed'] / 1e6:,.0f} MB packed, "
                    f"up in {time.time() - started:,.0f}s")
            files = _small_files(data_dir)
            sig = _sig([p for p, _ in files])
            sig = [[name, *s[1:]] for (_, name), s in zip(files, sig)] if len(sig) == len(files) else sig
            for p, name in files:
                wal = p.with_name(p.name + "-wal")
                if p.suffix == ".db" and wal.exists():
                    sig += [[name + "-wal", *s[1:]] for s in _sig([wal])]
            old = m["objects"].get(FILES)
            if old and old.get("sig") == sig and not force:
                done[FILES] = "unchanged"
            else:
                zpath = tmp / FILES
                with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
                    for p, name in files:
                        if p.suffix == ".db":
                            from .local_backup import _snapshot
                            snapshot = tmp / ("snapshot-" + str(len(z.namelist())) + ".db")
                            _snapshot(p, snapshot)
                            z.write(snapshot, name)
                        else:
                            z.write(p, name)
                try:
                    _fits(sizes, PREFIX + FILES, zpath.stat().st_size)
                except RuntimeError as e:
                    done[FILES] = f"failed: {e}"
                    say(f"{FILES} {done[FILES]}")
                else:
                    s3.upload_file(str(zpath), bucket, PREFIX + FILES, Config=_transfer())
                    sizes[PREFIX + FILES] = zpath.stat().st_size
                    m["objects"][FILES] = {"kind": "files", "sha256": _sha(zpath), "size": zpath.stat().st_size,
                                           "packed": zpath.stat().st_size, "count": len(files), "sig": sig, "at": _now()}
                    _put_manifest(s3, bucket, m)
                    done[FILES] = "uploaded"
                    say(f"{FILES}: {len(files)} files, {zpath.stat().st_size / 1e6:,.1f} MB")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return done
    finally:
        _lock.release()


def verify(compare_dir: Path | None = None) -> list[str]:
    """Download every object and check it against the manifest; with compare_dir, also check each database's row
    counts against the copy there. The problems found: empty when every check passed."""
    s3, bucket = client()
    m = _manifest(s3, bucket)
    if not m["objects"]:
        return ["the bucket has nothing uploaded yet"]
    problems = []
    tmp = Path(tempfile.mkdtemp(prefix="candlecast-verify-"))
    try:
        for key, e in m["objects"].items():
            got = tmp / key
            _room(tmp, e["size"] + e["packed"] + (1 << 30))
            s3.download_file(bucket, PREFIX + key, str(got), Config=_transfer())
            if e["kind"] == "files":
                if _sha(got) != e["sha256"]:
                    problems.append(f"{key}: sha256 differs from the manifest")
                elif (bad := zipfile.ZipFile(got).testzip()) is not None:
                    problems.append(f"{key}: {bad} is damaged")
                got.unlink()
                print(f"  {key}: {'ok' if not problems or not problems[-1].startswith(key) else 'PROBLEM'}")
                continue
            db = tmp / key.removesuffix(".zst")
            sha, size = _unpack(got, db)
            got.unlink()
            mine = []
            if (sha, size) != (e["sha256"], e["size"]):
                mine.append(f"{key}: sha256/size differ from the manifest")
            else:
                conn = sqlite3.connect(db)
                try:
                    if (check := conn.execute("PRAGMA quick_check").fetchone()[0]) != "ok":
                        mine.append(f"{key}: quick_check says {check}")
                    elif (rows := _rows(conn)) != e["rows"]:
                        mine.append(f"{key}: row counts differ from the manifest")
                finally:
                    conn.close()
                if not mine and compare_dir is not None:
                    here = sqlite3.connect(compare_dir / db.name)
                    try:
                        if (local := _rows(here)) != rows:
                            diff = {t: (local.get(t), rows.get(t)) for t in set(local) | set(rows)
                                    if local.get(t) != rows.get(t)}
                            mine.append(f"{key}: rows differ from {compare_dir / db.name}: {diff}")
                    finally:
                        here.close()
            db.unlink()
            problems += mine
            print(f"  {key}: {'ok' if not mine else 'PROBLEM'} ({size / 1e6:,.0f} MB, {sum(e['rows'].values()):,} rows)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return problems


def restore(force: bool = False) -> int:
    """A new laptop: download every object into LOCAL_DATA, and the small files where they belong."""
    dst = LOCAL_DATA
    if any(dst.glob("*.db")) and not force:
        print(f"{dst} already has databases; restore --force overwrites them.")
        return 1
    s3, bucket = client()
    m = _manifest(s3, bucket)
    if not m["objects"]:
        print("The bucket has nothing uploaded yet.")
        return 1
    dst.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="candlecast-restore-"))
    try:
        for key, e in m["objects"].items():
            _room(dst, e["size"] + e["packed"] + (1 << 30))
            got = tmp / key
            s3.download_file(bucket, PREFIX + key, str(got), Config=_transfer())
            if e["kind"] == "files":
                with zipfile.ZipFile(got) as z:
                    for name in z.namelist():
                        top, rest = name.split("/", 1)
                        target = {"data": dst, "models": MODELS_DIR, "backups": BACKUP_DIR, "appdata": APPDATA_DIR}[top] / rest
                        if target.exists() and not force and top != "data":
                            continue  # this laptop's own keys and models win
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(z.read(name))
                print(f"  {key}: {e['count']} files")
                continue
            part = dst / (key.removesuffix(".zst") + ".part")
            sha, size = _unpack(got, part)
            got.unlink()
            if (sha, size) != (e["sha256"], e["size"]):
                part.unlink()
                print(f"  {key}: damaged download (sha256 differs); stopped")
                return 1
            if key.removesuffix(".zst") == "auto_trader.db":
                from .recovery import pause_auto_trader
                pause_auto_trader(part)
            os.replace(part, dst / key.removesuffix(".zst"))
            print(f"  {key}: {size / 1e6:,.0f} MB")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"Restored into {dst}; the app uses it from its next start.")
    return 0


def status() -> dict:
    """The bucket's objects and whether each changed here since it went up."""
    s3, bucket = client()
    m = _manifest(s3, bucket)
    out = {"bucket": bucket, "data_dir": str(MARKET_DIR), "updated": m.get("updated"), "objects": []}
    for key, e in sorted(m["objects"].items()):
        if e["kind"] == "db":
            db = MARKET_DIR / key.removesuffix(".zst")
            changed = _sig([db, db.with_name(db.name + "-wal")]) != e.get("sig")
        else:
            files = _small_files(MARKET_DIR)
            changed = [[name, *s[1:]] for (_, name), s in zip(files, _sig([p for p, _ in files]))] != e.get("sig")
        out["objects"].append({"name": key, "size": e["size"], "packed": e["packed"], "at": e["at"],
                               "rows": sum(e.get("rows", {}).values()), "changed": changed})
    out["packed_total"] = sum(o["packed"] for o in out["objects"])
    out["free_tier_used"] = out["packed_total"] / LIMIT
    return out


def health() -> dict:
    return {**_status, "uploads_on": uploads_on()}


CLOUD_EVERY = 10 * 60   # seconds the Storage page's view of the bucket is reused before R2 is asked again
_cloud_seen: dict = {"at": 0.0, "view": None}


def _size(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def _cloud(refresh: bool) -> dict:
    """The bucket's side of the Storage page, asked of R2 at most every CLOUD_EVERY seconds (refresh: now)."""
    if settings() is None:
        return {"configured": False, "error": None}
    if not refresh and _cloud_seen["view"] is not None and time.time() - _cloud_seen["at"] < CLOUD_EVERY:
        return _cloud_seen["view"]
    try:
        s3, bucket = client()
        u = usage(s3, bucket)
        m = _manifest(s3, bucket) if u["exists"] else {"objects": {}}
        view = {"configured": True, "error": None, **u, "checked_at": _now(), "manifest": m.get("objects", {}),
                "updated": m.get("updated")}
    except Exception as e:  # offline, wrong keys…: the page says so
        view = {"configured": True, "error": f"{type(e).__name__}: {e}", "objects": [], "used": None,
                "checked_at": _now(), "manifest": {}}
    _cloud_seen.update(at=time.time(), view=view)
    return view


def storage_view(alert_pct: int, refresh: bool = False) -> dict:
    """For the Storage page: every database and file group here, what the bucket holds of each, and how full the
    LIMIT is."""
    cloud = _cloud(refresh)
    manifest, held = cloud.get("manifest", {}), {o["key"]: o for o in cloud.get("objects", [])}
    rows = []
    for name in DATABASES:
        db = MARKET_DIR / name
        key = name + ".zst"
        e, o = manifest.get(key), held.get(PREFIX + key)
        rows.append({"name": name, "what": {DB_PATH.name: "candles, chart models, paper trades",
                                            MEMORY_DB_PATH.name: "calls, scores, AI prompts and answers, log",
                                            KNOWLEDGE_DB_PATH.name: "lessons the AI prompt quotes",
                                            "auto_trader.db": "automatic virtual trades, models, market history and decisions"}[name],
                     "local": _size(db), "local_wal": _size(db.with_name(name + "-wal")),
                     "cloud": o and o["size"], "cloud_at": e and e.get("at"),
                     "rows": e and sum(e.get("rows", {}).values()),
                     "changed": bool(e) and _sig([db, db.with_name(name + "-wal")]) != e.get("sig")})
    small = _small_files(MARKET_DIR) if MARKET_DIR.exists() else []
    e, o = manifest.get(FILES), held.get(PREFIX + FILES)
    rows.append({"name": FILES, "what": f"{len(small)} small files: models, backups, settings",
                 "local": sum(_size(p) or 0 for p, _ in small), "local_wal": None,
                 "cloud": o and o["size"], "cloud_at": e and e.get("at"), "rows": None, "changed": None})
    known = {PREFIX + r["name"] + (".zst" if r["name"] != FILES else "") for r in rows}
    other = [o for k, o in held.items() if k not in known]  # the manifest, or anything put there by hand
    try:
        disk = shutil.disk_usage(MARKET_DIR.anchor)
        local_disk = {"path": MARKET_DIR.anchor, "free": disk.free, "total": disk.total}
    except OSError:
        local_disk = None
    used = cloud.get("used")
    return {
        "limit": LIMIT, "used": used, "pct": None if used is None else 100 * used / LIMIT, "alert_pct": alert_pct,
        "uploads_on": uploads_on(), "configured": cloud.get("configured", False), "bucket": cloud.get("bucket"),
        "bucket_exists": cloud.get("exists"), "error": cloud.get("error"), "checked_at": cloud.get("checked_at"),
        "last_upload": _status.get("last"), "upload_error": _status.get("error"),
        "rows": rows, "other": [{"key": o["key"], "size": o["size"]} for o in other],
        "local_total": sum((r["local"] or 0) + (r["local_wal"] or 0) for r in rows),
        "data_dir": str(MARKET_DIR), "disk": local_disk, "settings_file": str(SETTINGS),
    }


def _loop() -> None:
    nap(FIRST_DELAY)
    while True:
        if settings() is None:
            _status["error"] = f"no R2 keys in {SETTINGS}"
        elif not uploads_on():
            _status["error"] = None  # off on purpose
        else:
            _status["running"] = True
            try:
                done = push()
                _status.update(last={"at": _now(), "done": done}, error=next(
                    (f"{k} {w}" for k, w in done.items() if w.startswith("failed")), None))
            except Exception as e:
                _status["error"] = f"{type(e).__name__}: {e}"
                say(f"upload failed: {_status['error']}")
            finally:
                _status["running"] = False
        nap(EVERY)


def start() -> None:
    """The server's thread: every hour, upload what changed."""
    if any(t.name == "cloud" and t.is_alive() for t in threading.enumerate()):
        return
    threading.Thread(target=_loop, name="cloud", daemon=True).start()


def main(argv: list[str]) -> int:
    cmd, force = (argv[0] if argv else "status"), "--force" in argv
    if cmd == "configure":
        import getpass
        account_id = input("Cloudflare account ID: ").strip()
        access_key_id = getpass.getpass("R2 access key ID: ").strip()
        secret_access_key = getpass.getpass("R2 secret access key: ").strip()
        bucket = input("R2 bucket [candlecast]: ").strip() or "candlecast"
        upload = input("Enable hourly uploads now? [y/N]: ").strip().lower() == "y"
        if not all((account_id, access_key_id, secret_access_key)):
            print("Account ID and both R2 keys are required.")
            return 2
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS.with_suffix(".tmp")
        tmp.write_text(json.dumps({"account_id": account_id, "access_key_id": access_key_id,
                                   "secret_access_key": secret_access_key, "bucket": bucket,
                                   "upload": upload}, indent=1), encoding="utf-8")
        os.replace(tmp, SETTINGS)
        try:
            os.chmod(SETTINGS, 0o600)
        except OSError:
            pass
        print(f"R2 settings saved in {SETTINGS}; uploads are {'on' if upload else 'off'}.")
        return 0
    if cmd == "restore":
        return restore(force)
    if cmd == "push":
        for key, what in push(force=force).items():
            print(f"{key}: {what}")
        return 0
    if cmd == "verify":
        problems = verify()
        print("Every check passed." if not problems else "Problems:\n  " + "\n  ".join(problems))
        return 1 if problems else 0
    if cmd == "status":
        s = status()
        print(f"Bucket {s['bucket']}, last change {s['updated']}; data folder here: {s['data_dir']}")
        for o in s["objects"]:
            print(f"  {o['name']:<22} {o['size'] / 1e6:>10,.0f} MB  {o['packed'] / 1e6:>9,.0f} MB packed  {o['at']}"
                  f"{'  CHANGED since' if o['changed'] else ''}")
        print(f"  total in R2: {s['packed_total'] / 1e9:,.2f} GB ({s['free_tier_used']:.0%} of the 10 GB free tier)")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
