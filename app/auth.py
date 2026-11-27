"""Database-backed email/password accounts, optional TOTP and revocable sessions.

Accounts and sessions live in MongoDB Atlas when it is configured (app/mongo.py) and in ``trading.db`` otherwise.
Passwords use Python's scrypt implementation with a separate random salt for every account. Browser cookies carry
an opaque random token; only its SHA-256 digest is stored. This means sessions can be revoked individually, on
password change, or across every browser without keeping a signing secret in the repository.
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import struct
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from getpass import getpass

from . import mongo
from .db import connect

COOKIE = "cc_session"
SESSION_HOURS = 12
REMEMBER_DAYS = 30
MIN_PASSWORD = 8
MAX_PASSWORD = 256
MAX_TRIES, LOCK_SECONDS = 5, 15 * 60
OPEN = {"/api/auth/status", "/api/auth/signup", "/api/auth/login"}
ISSUER = "CandleCast"
PUBLIC_SIGNUP = os.environ.get("CANDLECAST_PUBLIC_SIGNUP") == "1"
EMAIL = re.compile(r"^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?(?:\.[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)+$", re.I)
# A remote account database is asked about a session at most this often; sign-out and password changes clear it.
SESSION_CACHE_SECONDS = 60
DUPLICATE = "An account with this email already exists. Sign in instead."
CLOSED = "Account registration is closed for this shared workspace."
UNREACHABLE = "CandleCast could not reach its account database. Check the internet connection and try again."

_lock = threading.Lock()
_fails: dict[str, list[float]] = {}
_locked_until: dict[str, float] = {}
_pending_totp: dict[int, str] = {}
_cache: dict[str, tuple[int, int, dict]] = {}  # token digest -> (cached until, session expires at, user)


class AuthError(ValueError):
    """A safe message and HTTP status that the API may return to the account page."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# Both stores return an account as (id, email, display_name, password_salt, password_hash, role, totp_secret,
# totp_last) and a session as the first seven of those plus (expires_at, last_seen_at).
class _Sql:
    """Accounts in trading.db: the default without MongoDB, and what the tests use."""
    remote = False
    errors: tuple = ()

    def session(self, digest: str, now: int):
        conn = connect()
        try:
            row = conn.execute(
                "SELECT u.id,u.email,u.display_name,u.password_salt,u.password_hash,u.role,u.totp_secret,s.expires_at,s.last_seen_at "
                "FROM auth_sessions s JOIN users u ON u.id=s.user_id "
                "WHERE s.token_hash=? AND s.expires_at>? AND u.active=1",
                (digest, now),
            ).fetchone()
            if not row:
                with conn:
                    conn.execute("DELETE FROM auth_sessions WHERE token_hash=? OR expires_at<=?", (digest, now))
            return row
        finally:
            conn.close()

    def _write(self, *statements: tuple[str, tuple]) -> None:
        conn = connect()
        try:
            with conn:
                for sql, args in statements:
                    conn.execute(sql, args)
        finally:
            conn.close()

    def touch(self, digest: str, now: int) -> None:
        self._write(("UPDATE auth_sessions SET last_seen_at=? WHERE token_hash=?", (now, digest)))

    def add_session(self, digest: str, user_id: int, now: int, expires_at: int) -> None:
        self._write(("DELETE FROM auth_sessions WHERE expires_at<=?", (now,)),
                    ("INSERT INTO auth_sessions (token_hash,user_id,created_at,expires_at,last_seen_at) VALUES (?,?,?,?,?)",
                     (digest, user_id, now, expires_at, now)))

    def drop_session(self, digest: str) -> None:
        self._write(("DELETE FROM auth_sessions WHERE token_hash=?", (digest,)))

    def drop_user_sessions(self, user_id: int) -> None:
        self._write(("DELETE FROM auth_sessions WHERE user_id=?", (user_id,)))

    def has_users(self) -> bool:
        conn = connect()
        try:
            return bool(conn.execute("SELECT 1 FROM users LIMIT 1").fetchone())
        finally:
            conn.close()

    def add_user(self, email: str, name: str, salt: str, password_hash: str) -> int:
        conn = connect()
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                    raise AuthError(DUPLICATE, 409)
                has_account = bool(conn.execute("SELECT 1 FROM users LIMIT 1").fetchone())
                if has_account and not PUBLIC_SIGNUP:
                    raise AuthError(CLOSED, 403)
                try:
                    cursor = conn.execute(
                        "INSERT INTO users (email,display_name,password_salt,password_hash,role) VALUES (?,?,?,?,?)",
                        (email, name, salt, password_hash, "member" if has_account else "owner"),
                    )
                except sqlite3.IntegrityError:
                    raise AuthError(DUPLICATE, 409)
                return int(cursor.lastrowid)
        finally:
            conn.close()

    def user(self, *, email: str | None = None, user_id: int | None = None):
        columns = "id,email,display_name,password_salt,password_hash,role,totp_secret,totp_last"
        conn = connect()
        try:
            if email is not None:
                return conn.execute(f"SELECT {columns} FROM users WHERE email=? AND active=1", (email,)).fetchone()
            return conn.execute(f"SELECT {columns} FROM users WHERE id=?", (user_id,)).fetchone()
        finally:
            conn.close()

    def record_login(self, user_id: int, totp_last: int | None) -> None:
        self._write(("UPDATE users SET last_login_at=datetime('now'),totp_last=? WHERE id=?", (totp_last, user_id)))

    def set_password(self, user_id: int, salt: str, password_hash: str) -> None:
        self._write(("UPDATE users SET password_salt=?,password_hash=?,updated_at=datetime('now') WHERE id=?",
                     (salt, password_hash, user_id)),
                    ("DELETE FROM auth_sessions WHERE user_id=?", (user_id,)))

    def set_totp(self, user_id: int, secret: str | None, last: int | None) -> None:
        self._write(("UPDATE users SET totp_secret=?,totp_last=?,updated_at=datetime('now') WHERE id=?",
                     (secret, last, user_id)))


class _Mongo:
    """Accounts in MongoDB Atlas (collections users, auth_sessions, counters). Users get small integer ids from a
    counter so the API and TOTP setup see the same shape as with SQLite; a TTL index lets Atlas delete expired
    sessions on its own."""
    remote = True

    def __init__(self):
        from pymongo.errors import PyMongoError
        self.errors = (PyMongoError,)
        self._ready = False

    def _db(self):
        d = mongo.db()
        if not self._ready:
            d.users.create_index("email", unique=True)
            d.auth_sessions.create_index("user_id")
            d.auth_sessions.create_index("expires", expireAfterSeconds=0)
            self._ready = True
        return d

    @staticmethod
    def _row(u: dict) -> tuple:
        return (u["_id"], u["email"], u["display_name"], u["password_salt"], u["password_hash"], u["role"],
                u.get("totp_secret"), u.get("totp_last"))

    def session(self, digest: str, now: int):
        d = self._db()
        s = d.auth_sessions.find_one({"_id": digest, "expires_at": {"$gt": now}})
        u = s and d.users.find_one({"_id": s["user_id"], "active": True})
        if not u:
            d.auth_sessions.delete_one({"_id": digest})
            return None
        return self._row(u)[:7] + (s["expires_at"], s["last_seen_at"])

    def touch(self, digest: str, now: int) -> None:
        self._db().auth_sessions.update_one({"_id": digest}, {"$set": {"last_seen_at": now}})

    def add_session(self, digest: str, user_id: int, now: int, expires_at: int) -> None:
        self._db().auth_sessions.insert_one({
            "_id": digest, "user_id": user_id, "created_at": now, "expires_at": expires_at, "last_seen_at": now,
            "expires": datetime.fromtimestamp(expires_at, timezone.utc),
        })

    def drop_session(self, digest: str) -> None:
        self._db().auth_sessions.delete_one({"_id": digest})

    def drop_user_sessions(self, user_id: int) -> None:
        self._db().auth_sessions.delete_many({"user_id": user_id})

    def has_users(self) -> bool:
        return self._db().users.find_one({}, {"_id": 1}) is not None

    def add_user(self, email: str, name: str, salt: str, password_hash: str) -> int:
        from pymongo import ReturnDocument
        from pymongo.errors import DuplicateKeyError
        d = self._db()
        if d.users.find_one({"email": email}, {"_id": 1}):
            raise AuthError(DUPLICATE, 409)
        has_account = self.has_users()
        if has_account and not PUBLIC_SIGNUP:
            raise AuthError(CLOSED, 403)
        counter = d.counters.find_one_and_update({"_id": "users"}, {"$inc": {"seq": 1}}, upsert=True,
                                                 return_document=ReturnDocument.AFTER)
        now = datetime.now(timezone.utc)
        try:
            d.users.insert_one({
                "_id": int(counter["seq"]), "email": email, "display_name": name, "password_salt": salt,
                "password_hash": password_hash, "role": "member" if has_account else "owner", "active": True,
                "totp_secret": None, "totp_last": None, "created_at": now, "updated_at": now, "last_login_at": None,
            })
        except DuplicateKeyError:
            raise AuthError(DUPLICATE, 409)
        return int(counter["seq"])

    def user(self, *, email: str | None = None, user_id: int | None = None):
        query = {"email": email, "active": True} if email is not None else {"_id": user_id}
        u = self._db().users.find_one(query)
        return self._row(u) if u else None

    def record_login(self, user_id: int, totp_last: int | None) -> None:
        self._db().users.update_one({"_id": user_id}, {"$set": {"last_login_at": datetime.now(timezone.utc),
                                                                "totp_last": totp_last}})

    def set_password(self, user_id: int, salt: str, password_hash: str) -> None:
        d = self._db()
        d.users.update_one({"_id": user_id}, {"$set": {"password_salt": salt, "password_hash": password_hash,
                                                       "updated_at": datetime.now(timezone.utc)}})
        d.auth_sessions.delete_many({"user_id": user_id})

    def set_totp(self, user_id: int, secret: str | None, last: int | None) -> None:
        self._db().users.update_one({"_id": user_id}, {"$set": {"totp_secret": secret, "totp_last": last,
                                                                "updated_at": datetime.now(timezone.utc)}})


_stores: dict[str, object] = {}


def _store():
    kind = "mongo" if mongo.enabled() else "sql"
    if kind not in _stores:
        _stores[kind] = _Mongo() if kind == "mongo" else _Sql()
    return _stores[kind]


@contextmanager
def _reach(store):
    """Turn a network failure of the account database into a clear 503 for the account page."""
    try:
        yield
    except store.errors as e:
        raise AuthError(UNREACHABLE, 503) from e


def _forget(digest: str | None = None) -> None:
    if digest is None:
        _cache.clear()
    else:
        _cache.pop(digest, None)


def _email(value: str) -> str:
    value = (value or "").strip().lower()
    if len(value) > 254 or not EMAIL.fullmatch(value):
        raise AuthError("Enter a valid email address.")
    return value


def _name(value: str) -> str:
    value = " ".join((value or "").split())
    if not 2 <= len(value) <= 60:
        raise AuthError("Enter your name using 2 to 60 characters.")
    return value


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32).hex()


def _password_fields(password: str) -> tuple[str, str]:
    if len(password or "") < MIN_PASSWORD:
        raise AuthError(f"Use at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise AuthError(f"Use no more than {MAX_PASSWORD} characters.")
    salt = secrets.token_bytes(16)
    return salt.hex(), _hash(password, salt)


def _password_ok(row: sqlite3.Row | tuple | None, password: str) -> bool:
    if not row:
        # Keep roughly the same expensive path for unknown accounts to reduce timing-based account discovery.
        _hash(password or "", b"\0" * 16)
        return False
    salt, expected = row[3], row[4]
    return hmac.compare_digest(_hash(password or "", bytes.fromhex(salt)), expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


def _row_user(row) -> dict:
    return {"id": int(row[0]), "email": row[1], "name": row[2], "role": row[5]}


def _session_user(token: str | None) -> dict | None:
    if not token:
        return None
    now = int(time.time())
    digest = _token_hash(token)
    store = _store()
    hit = _cache.get(digest) if store.remote else None
    if hit and hit[0] > now and hit[1] > now:
        return dict(hit[2])
    try:
        row = store.session(digest, now)
        # Retain useful session activity without writing on every API request.
        if row and now - int(row[8]) > 300:
            store.touch(digest, now)
    except store.errors:
        # A short outage keeps a session that was live moments ago; anything else has to sign in again.
        return dict(hit[2]) if hit and hit[1] > now else None
    if not row:
        _forget(digest)
        return None
    user = _row_user(row)
    user["totp"] = bool(row[6])
    if store.remote:
        _cache[digest] = (now + SESSION_CACHE_SECONDS, int(row[7]), user)
    return dict(user)


def valid(token: str | None) -> bool:
    return _session_user(token) is not None


def allowed(request) -> bool:
    return valid(request.cookies.get(COOKIE))


def _issue(user_id: int, remember: bool = False) -> tuple[str, int]:
    max_age = REMEMBER_DAYS * 86_400 if remember else SESSION_HOURS * 3_600
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    store = _store()
    with _reach(store):
        store.add_session(_token_hash(token), user_id, now, now + max_age)
    return token, max_age


def is_set() -> bool:
    store = _store()
    with _reach(store):
        return store.has_users()


def status(request) -> dict:
    user = _session_user(request.cookies.get(COOKIE))
    setup = is_set()
    return {
        "setup": setup,
        "signed_in": user is not None,
        "totp": bool(user and user.get("totp")),
        "registration_open": not setup or PUBLIC_SIGNUP,
        "user": {key: user[key] for key in ("id", "email", "name", "role")} if user else None,
    }


def signup(email: str, name: str, password: str, remember: bool = True) -> tuple[str, int]:
    email, name = _email(email), _name(name)
    salt, password_hash = _password_fields(password)
    store = _store()
    with _lock, _reach(store):
        user_id = store.add_user(email, name, salt, password_hash)
    return _issue(user_id, remember)


def _fail(key: str, now: float) -> None:
    tries = [attempt for attempt in _fails.get(key, []) if now - attempt < LOCK_SECONDS] + [now]
    _fails[key] = tries
    if len(tries) >= MAX_TRIES:
        _locked_until[key], _fails[key] = now + LOCK_SECONDS, []
        raise AuthError(f"Too many sign-in attempts. Try again in {LOCK_SECONDS // 60} minutes.", 429)
    raise AuthError(f"Email or password is incorrect ({MAX_TRIES - len(tries)} tries left).", 401)


def login(email: str, password: str, code: str | None, remember: bool, client: str) -> tuple[str, int]:
    try:
        normalized = _email(email)
    except AuthError:
        normalized = (email or "").strip().lower()[:254]
    key = f"{client}|{normalized}"
    store = _store()
    with _lock:
        now = time.time()
        if (until := _locked_until.get(key, 0)) > now:
            raise AuthError(f"Too many sign-in attempts. Try again in {max(1, round((until - now) / 60))} minutes.", 429)
        with _reach(store):
            row = store.user(email=normalized)
        if not _password_ok(row, password):
            _fail(key, now)
        if row[6] and not code:
            raise AuthError("Enter the 6-digit authenticator code for this account.", 428)
        counter = _code_counter(row[6], code) if row[6] else 0
        if row[6] and (counter is None or counter <= (row[7] if row[7] is not None else -1)):
            _fail(key, now)
        _fails.pop(key, None)
        _locked_until.pop(key, None)
        with _reach(store):
            store.record_login(int(row[0]), counter if row[6] else None)
        user_id = int(row[0])
    return _issue(user_id, remember)


def logout(token: str | None) -> None:
    if not token:
        return
    digest = _token_hash(token)
    _forget(digest)
    store = _store()
    with _reach(store):
        store.drop_session(digest)


def change_password(token: str | None, current: str, new: str) -> tuple[str, int]:
    user = _session_user(token)
    if not user:
        raise AuthError("Your session has ended. Sign in again.", 401)
    salt, password_hash = _password_fields(new)
    store = _store()
    with _reach(store):
        row = store.user(user_id=user["id"])
        if not _password_ok(row, current):
            raise AuthError("The current password is incorrect.", 401)
        store.set_password(user["id"], salt, password_hash)
    _forget()
    return _issue(user["id"], remember=False)


def sign_out_everywhere(token: str | None) -> None:
    user = _session_user(token)
    if not user:
        return
    store = _store()
    with _reach(store):
        store.drop_user_sessions(user["id"])
    _forget()


# Authenticator codes (TOTP: HMAC-SHA1, 6 digits, 30 seconds, one step of clock drift either way)
def _code(key_b32: str, counter: int) -> str:
    key = base64.b32decode(key_b32.upper() + "=" * (-len(key_b32) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    return f"{(struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def _code_counter(key_b32: str, code: str | None, at: float | None = None) -> int | None:
    code = re.sub(r"\D", "", code or "")
    now = int((at if at is not None else time.time()) // 30)
    for counter in (now - 1, now, now + 1):
        if len(code) == 6 and hmac.compare_digest(_code(key_b32, counter), code):
            return counter
    return None


def _account(token: str | None, password: str | None = None) -> tuple[dict, sqlite3.Row | tuple]:
    user = _session_user(token)
    if not user:
        raise AuthError("Your session has ended. Sign in again.", 401)
    store = _store()
    with _reach(store):
        row = store.user(user_id=user["id"])
    if password is not None and not _password_ok(row, password):
        raise AuthError("The password is incorrect.", 401)
    return user, row


def totp_start(token: str | None, password: str) -> dict:
    user, _ = _account(token, password)
    key = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    _pending_totp[user["id"]] = key
    label = re.sub(r"[^A-Za-z0-9@._+-]", "", user["email"])
    return {
        "key": " ".join(key[index:index + 4] for index in range(0, len(key), 4)),
        "uri": f"otpauth://totp/{ISSUER}:{label}?secret={key}&issuer={ISSUER}&digits=6&period=30",
    }


def totp_confirm(token: str | None, code: str) -> None:
    user, _ = _account(token)
    with _lock:
        key = _pending_totp.get(user["id"])
        if not key:
            raise AuthError("Start authenticator setup again; no key is waiting.")
        counter = _code_counter(key, code)
        if counter is None:
            raise AuthError("That code does not match. Check your phone's clock and try the next code.", 401)
        store = _store()
        with _reach(store):
            store.set_totp(user["id"], key, counter)
        _pending_totp.pop(user["id"], None)
    _forget()


def totp_disable(token: str | None, password: str, code: str) -> None:
    user, row = _account(token, password)
    if not row[6]:
        return
    if _code_counter(row[6], code) is None:
        raise AuthError("The authenticator code is incorrect.", 401)
    store = _store()
    with _reach(store):
        store.set_totp(user["id"], None, None)
    _forget()


def _setup_cli() -> int:
    """Create the first database account without putting credentials in shell history."""
    if is_set():
        print("At least one CandleCast account already exists in the database.")
        return 1
    name = input("Owner name: ").strip()
    email = input("Owner email: ").strip()
    password = getpass(f"New password ({MIN_PASSWORD}+ characters): ")
    confirm = getpass("Confirm password: ")
    if password != confirm:
        print("Passwords do not match.")
        return 2
    try:
        token, _ = signup(email, name, password, remember=False)
        logout(token)
    except AuthError as exc:
        print(exc)
        return 2
    where = "MongoDB" if mongo.enabled() else "trading.db"
    print(f"Owner account {email.lower()} created in {where}.")
    return 0


if __name__ == "__main__":
    import sys

    if sys.argv[1:] != ["setup"]:
        print("Usage: python -m app.auth setup")
        raise SystemExit(2)
    raise SystemExit(_setup_cli())
