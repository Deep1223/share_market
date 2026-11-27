"""MongoDB Atlas for CandleCast's small shared records: website accounts and their sign-in sessions.

Large data (candles, models, predictions, scores, paper trades) stays in the local SQLite databases. The connection
string never lives in git: it comes from CANDLECAST_MONGO_URI (an empty value turns MongoDB off, which the tests use)
or from %APPDATA%/candlecast/mongo.json, {"uri": "mongodb+srv://...", "db": "candlecast"}. Without either, accounts
stay in trading.db as before.

  python -m app.mongo setup    paste the connection string (input hidden), test it and save it
  python -m app.mongo status   show whether MongoDB is configured and reachable, and how many accounts it holds
"""
import json
import os
import sys
import threading
import time
from getpass import getpass
from pathlib import Path

SETTINGS = Path(os.environ.get("APPDATA", str(Path.home()))) / "candlecast" / "mongo.json"
DEFAULT_DB = "candlecast"
TIMEOUT_MS = 5000

_lock = threading.Lock()
_client = None
_settings: dict | None = None
_loaded = False


def settings() -> dict | None:
    """{"uri", "db"} when MongoDB is configured, else None. Read once per process; restart the server after setup."""
    global _settings, _loaded
    if not _loaded:
        if "CANDLECAST_MONGO_URI" in os.environ:
            uri = os.environ["CANDLECAST_MONGO_URI"].strip()
            _settings = {"uri": uri, "db": os.environ.get("CANDLECAST_MONGO_DB") or DEFAULT_DB} if uri else None
        else:
            try:
                data = json.loads(SETTINGS.read_text(encoding="utf-8"))
                _settings = data if isinstance(data, dict) and data.get("uri") else None
            except (OSError, ValueError):
                _settings = None
        _loaded = True
    return _settings


def enabled() -> bool:
    return settings() is not None


def _connect(uri: str):
    from pymongo import MongoClient
    return MongoClient(uri, serverSelectionTimeoutMS=TIMEOUT_MS, connectTimeoutMS=TIMEOUT_MS, appname="candlecast")


def db():
    """The configured database. One client per process; pymongo pools and reconnects on its own."""
    global _client
    s = settings()
    if s is None:
        raise RuntimeError(f"MongoDB is not configured: run python -m app.mongo setup (writes {SETTINGS})")
    with _lock:
        if _client is None:
            _client = _connect(s["uri"])
    return _client[s.get("db") or DEFAULT_DB]


def _setup() -> int:
    uri = getpass("MongoDB connection string (hidden): ").strip()
    if not uri.startswith(("mongodb://", "mongodb+srv://")):
        print("That is not a MongoDB connection string (it starts with mongodb+srv:// or mongodb://).")
        return 2
    name = input(f"Database name [{DEFAULT_DB}]: ").strip() or DEFAULT_DB
    try:
        _connect(uri).admin.command("ping")
    except Exception as e:  # report the reason without echoing the string, which holds the password
        print(f"Could not reach MongoDB: {type(e).__name__}. Check the password and Atlas Network Access.")
        return 1
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps({"uri": uri, "db": name}), encoding="utf-8")
    os.replace(tmp, SETTINGS)
    print(f"Saved to {SETTINGS}. Restart the CandleCast server to use it.")
    return 0


def _status() -> int:
    s = settings()
    if s is None:
        print(f"MongoDB is off: no {SETTINGS} and no CANDLECAST_MONGO_URI. Accounts live in trading.db.")
        return 1
    started = time.time()
    try:
        d = db()
        d.command("ping")
        users = d.users.count_documents({})
        sessions = d.auth_sessions.count_documents({"expires_at": {"$gt": int(time.time())}})
    except Exception as e:
        print(f"MongoDB is configured but unreachable: {type(e).__name__}.")
        return 1
    print(f"MongoDB ok: database '{s.get('db') or DEFAULT_DB}', {users} account(s), {sessions} live session(s), "
          f"{(time.time() - started) * 1000:.0f} ms")
    return 0


if __name__ == "__main__":
    command = sys.argv[1:] or ["status"]
    if command == ["setup"]:
        raise SystemExit(_setup())
    if command == ["status"]:
        raise SystemExit(_status())
    print("Usage: python -m app.mongo setup|status")
    raise SystemExit(2)
