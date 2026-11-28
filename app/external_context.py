"""Prospective, locally timestamped dollar/yield context.

FRED values can be revised. CandleCast never backdates a downloaded value to its observation date: the first local
receipt is its availability, and every changed value becomes a new immutable vintage. These fields remain collection-
only until enough genuine point-in-time history exists; they are not joined onto old candles.
"""
import csv
import hashlib
import io
import math
import os
import urllib.request
from datetime import datetime, timedelta, timezone

from . import autopilot_store as store, outbound

SERIES = {
    "broad_usd_index": "DTWEXBGS",
    "real_yield_10y": "DFII10",
    "yield_2y": "DGS2",
    "yield_10y": "DGS10",
}
EVERY = 6 * 3_600_000
MIN_MODEL_DAYS = 252
MAX_BYTES = 2_000_000


def _download(series, now):
    since = (datetime.fromtimestamp(now / 1000, timezone.utc) - timedelta(days=45)).date().isoformat()
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd={since}"
    with outbound.request("fred", "prospective_context", "https://fred.stlouisfed.org", ticker=series) as audit:
        request = urllib.request.Request(url, headers={"User-Agent": "curl/8.4.0"})
        with urllib.request.urlopen(request, timeout=20) as response:
            body = response.read(MAX_BYTES + 1)
            audit["http_status"] = getattr(response, "status", 200)
        if len(body) > MAX_BYTES:
            raise ValueError("FRED response exceeded 2 MB")
        audit["rows"] = body.count(b"\n") - 1
    return body.decode("utf-8-sig")


def _latest(text, series):
    rows = list(csv.DictReader(io.StringIO(text)))
    for row in reversed(rows):
        value = row.get(series)
        if value not in (None, "", "."):
            number = float(value)
            if not math.isfinite(number):
                raise ValueError(f"Non-finite FRED value for {series}")
            date = row.get("DATE") or row.get("observation_date") or next(iter(row.values()))
            datetime.fromisoformat(date)  # strict date validation
            return date, number
    raise ValueError(f"FRED returned no current value for {series}")


def collect(now=None, fetcher=None, force=False):
    """Fetch four public series at most every six hours. Failures never block forecasting."""
    now = store.now_ms() if now is None else int(now)
    if os.environ.get("CANDLECAST_EXTERNAL_CONTEXT", "1") != "1":
        with store.connect() as conn:
            store.put(conn, "external_feed", {"state": "disabled", "at": now})
        return 0
    with store.connect() as conn:
        if not force and now < store.get(conn, "external_next_due", 0):
            return 0
    fetcher = fetcher or _download
    values, errors = [], []
    for name, series in SERIES.items():
        try:
            date, value = _latest(fetcher(series, now), series)
            digest = hashlib.sha256(f"{name}|{series}|{date}|{value:.17g}".encode()).hexdigest()
            values.append((name, series, date, value, now, digest))
        except Exception as exc:
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
    with store.connect() as conn:
        before = conn.total_changes
        conn.executemany("INSERT OR IGNORE INTO external_vintages(name,source_series,observation_date,value,observed_at,fingerprint) "
                         "VALUES (?,?,?,?,?,?)", values)
        count = conn.total_changes - before
        state = "current" if len(values) == len(SERIES) else "partial" if values else "error"
        store.put(conn, "external_feed", {"state": state, "at": now, "new_vintages": count,
                                          "series_received": len(values), "errors": errors})
        store.put(conn, "external_next_due", now + (EVERY if values else 15 * 60_000))
    return int(count)


def asof(conn, now):
    """Latest locally received vintage and prior observed-date change, all as known at `now`."""
    output, coverage = {}, {}
    for name, series in SERIES.items():
        latest = conn.execute("SELECT * FROM external_vintages WHERE name=? AND observed_at<=? "
                              "ORDER BY observed_at DESC,id DESC LIMIT 1", (name, now)).fetchone()
        days = conn.execute("SELECT COUNT(DISTINCT observation_date) FROM external_vintages WHERE name=? AND observed_at<=?",
                            (name, now)).fetchone()[0]
        coverage[name] = int(days)
        if latest is None:
            output[name] = None
            output[name + "_change"] = None
            continue
        previous = conn.execute("SELECT value FROM external_vintages WHERE name=? AND observed_at<=? "
                                "AND observation_date<>? ORDER BY observation_date DESC,observed_at DESC,id DESC LIMIT 1",
                                (name, now, latest["observation_date"])).fetchone()
        output[name] = float(latest["value"])
        output[name + "_change"] = None if previous is None else float(latest["value"] - previous[0])
    return {"as_of": int(now), "feed": store.get(conn, "external_feed", {"state": "not_started"}),
            "values": output, "point_in_time_days": coverage,
            "ready_for_model": all(days >= MIN_MODEL_DAYS for days in coverage.values()),
            "minimum_days": MIN_MODEL_DAYS,
            "note": "Prospective local-receipt vintages; never backfilled into historical model rows"}
