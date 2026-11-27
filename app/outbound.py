"""Credential-free audit trail for every automatic outbound service.

Only safe metadata is accepted. Headers, request bodies, API keys, account IDs, bucket names, query strings,
signed URLs and raw replies are never written. Events live in memory.db and are capped so logging cannot grow
without bound.
"""
import json
import re
import threading
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

from .config import TICKERS
from .memory_db import connect

MAX_EVENTS = 10_000
SAFE_META = {"symbol", "ticker", "interval", "period", "rows", "http_status"}
OUTCOMES = {"success", "error", "blocked"}
_lock = threading.Lock()
_TOKEN = re.compile(r"[A-Za-z0-9=^._-]{1,40}\Z")


def _clean(value, limit: int = 120) -> str:
    return re.sub(r"[\r\n\t]", " ", str(value))[:limit]


def _token(value, fallback: str = "<redacted-invalid-target>") -> str:
    text = str(value)
    return text if _TOKEN.fullmatch(text) else fallback


def _safe_url(value: str, openalgo: bool = False) -> str:
    """Keep an origin and, only for OpenAlgo, its fixed API path; discard signed/secret URL paths."""
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname or "configured-host"
        port_number = parsed.port
    except (TypeError, ValueError):
        return "configured-host"
    hostname = f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname
    port = f":{port_number}" if port_number else ""
    path = parsed.path if openalgo and re.fullmatch(r"/api/v1/[A-Za-z0-9_-]{1,40}", parsed.path or "") else ""
    return f"{parsed.scheme or 'http'}://{hostname}{port}{path}"


def _safe_target(service: str, value) -> str:
    text = _clean(value)
    if service == "mt5_market_data":
        return _token(text)
    if service == "cloudflare_r2":
        return "Cloudflare R2"
    if "://" in text:
        return _safe_url(text, openalgo=service == "openalgo")
    # A future integration cannot accidentally persist a URL query or fragment through the generic writer.
    text = re.split(r"[?#]", text, maxsplit=1)[0]
    return text if re.fullmatch(r"[A-Za-z0-9 =^._:/-]{1,120}", text) else "<redacted-invalid-target>"


def _meta(values: dict) -> dict:
    clean = {}
    for key, value in values.items():
        if key not in SAFE_META or value is None:
            continue
        if isinstance(value, (int, float, bool)):
            clean[key] = value
        elif key in {"symbol", "ticker", "interval", "period"}:
            clean[key] = _token(value, "<redacted>")
        else:
            clean[key] = _token(value, "unknown")
    return clean


def _label(value, limit: int) -> str:
    text = str(value)[:limit]
    return text if re.fullmatch(r"[A-Za-z0-9_.:-]+", text) else "unknown"


def record(service: str, operation: str, target: str, outcome: str, duration_ms: int | None = None,
           status: str | None = None, **meta) -> bool:
    """Append one safe event. Audit-disk trouble never breaks the operation being observed."""
    if outcome not in OUTCOMES:
        raise ValueError(f"Invalid outbound outcome: {outcome}")
    try:
        with _lock:
            conn = connect()
            try:
                with conn:
                    conn.execute(
                        "INSERT INTO outbound_api_log(service, operation, target, outcome, duration_ms, status, meta) "
                        "VALUES (?,?,?,?,?,?,?)",
                        (_label(service, 40), _label(operation, 60), _safe_target(service, target), outcome,
                         duration_ms, _label(status, 80) if status else None,
                         json.dumps(_meta(meta), separators=(",", ":"))),
                    )
                    conn.execute("DELETE FROM outbound_api_log WHERE id <= "
                                 "MAX(0, (SELECT MAX(id) FROM outbound_api_log) - ?)", (MAX_EVENTS,))
            finally:
                conn.close()
        return True
    except Exception:
        return False


@contextmanager
def request(service: str, operation: str, target: str, **safe_meta):
    """Log a call when it finishes. The yielded dict may add rows/http_status/status without exposing a payload."""
    started = time.perf_counter()
    result: dict = {}
    try:
        yield result
    except Exception as exc:
        duration = round((time.perf_counter() - started) * 1000)
        status = result.get("status") or type(exc).__name__
        record(service, operation, target, "error", duration, status, **{**safe_meta, **_meta(result)})
        raise
    else:
        duration = round((time.perf_counter() - started) * 1000)
        record(service, operation, target, "success", duration, result.get("status"),
               **{**safe_meta, **_meta(result)})


def market_target(symbol: str, interval: str, period: str) -> str:
    """Return the allowed pair, or log and reject it before the MetaTrader 5 terminal is asked for it."""
    if symbol not in TICKERS:
        safe_symbol = _token(symbol)
        record("mt5_market_data", "copy_rates", safe_symbol, "blocked", 0, "not_allowlisted",
               symbol=safe_symbol, interval=interval, period=period)
        raise ValueError(f"Disabled market-data symbol {safe_symbol}: only {', '.join(TICKERS)}")
    return symbol


def openalgo_target(host: str, operation: str) -> str:
    """Origin + fixed API operation; user info, paths, query strings and fragments are stripped."""
    safe_operation = re.sub(r"[^a-zA-Z0-9_-]", "", operation)[:40] or "request"
    try:
        parsed = urlsplit(host)
        hostname = parsed.hostname or "configured-host"
        port_number = parsed.port
    except (TypeError, ValueError):
        return f"http://configured-host/api/v1/{safe_operation}"
    hostname = f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname
    port = f":{port_number}" if port_number else ""
    return f"{parsed.scheme or 'http'}://{hostname}{port}/api/v1/{safe_operation}"


class AuditedS3:
    """Small boto3 proxy that records each actual R2 method and paginator without bucket/account details."""
    def __init__(self, client):
        self._client = client

    def get_paginator(self, name: str):
        return _AuditedPaginator(self._client.get_paginator(name), name)

    def __getattr__(self, name: str):
        value = getattr(self._client, name)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            with request("cloudflare_r2", name, "Cloudflare R2"):
                return value(*args, **kwargs)
        return call


class _AuditedPaginator:
    def __init__(self, paginator, name: str):
        self._paginator, self._name = paginator, name

    def paginate(self, *args, **kwargs):
        def pages():
            with request("cloudflare_r2", f"paginate_{self._name}", "Cloudflare R2"):
                yield from self._paginator.paginate(*args, **kwargs)
        return pages()


def recent(limit: int = 60) -> list[dict]:
    limit = max(1, min(int(limit), 200))
    try:
        conn = connect()
        try:
            rows = conn.execute(
                "SELECT id, at, service, operation, target, outcome, duration_ms, status, meta "
                "FROM outbound_api_log ORDER BY id DESC LIMIT ?", (limit,),
            ).fetchall()
        finally:
            conn.close()
        return [{"id": row[0], "at": row[1].replace(" ", "T") + "Z", "service": row[2],
                 "operation": row[3], "target": row[4], "outcome": row[5], "duration_ms": row[6],
                 "status": row[7], "meta": json.loads(row[8] or "{}")} for row in rows]
    except Exception:
        return []


def blocked_since(hours: int = 24) -> int:
    try:
        conn = connect()
        try:
            return int(conn.execute("SELECT COUNT(*) FROM outbound_api_log WHERE outcome='blocked' "
                                    "AND at >= datetime('now', ?)", (f"-{int(hours)} hours",)).fetchone()[0])
        finally:
            conn.close()
    except Exception:
        return 0


def view() -> dict:
    policy = [{"symbol": symbol, "ticker": ticker} for symbol, ticker in TICKERS.items()]
    try:
        conn = connect()
        try:
            blocked = int(conn.execute(
                "SELECT COUNT(*) FROM outbound_api_log WHERE outcome='blocked' AND at >= datetime('now', '-24 hours')"
            ).fetchone()[0])
            rows = conn.execute(
                "SELECT id, at, service, operation, target, outcome, duration_ms, status, meta "
                "FROM outbound_api_log ORDER BY id DESC LIMIT 60"
            ).fetchall()
            events = [{"id": row[0], "at": row[1].replace(" ", "T") + "Z", "service": row[2],
                       "operation": row[3], "target": row[4], "outcome": row[5], "duration_ms": row[6],
                       "status": row[7], "meta": json.loads(row[8] or "{}")} for row in rows]
        finally:
            conn.close()
    except Exception:
        return {"available": False, "blocked_24h": 0, "policy": policy, "events": []}
    return {"available": True, "blocked_24h": blocked, "policy": policy, "events": events}
