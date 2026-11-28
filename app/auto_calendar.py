"""Exchange sessions and timestamped economic/company event snapshots.

Coverage is explicit and partial. No paid feeds, arbitrary URL fetching, or
backdating newly downloaded information into an earlier trading decision.
"""
import csv
import hashlib
import io
import json
import re
import time as clock
import urllib.request
from datetime import datetime, date, time, timedelta, timezone
from zoneinfo import ZoneInfo

IST = timezone(timedelta(hours=5, minutes=30))
NSE_HOLIDAYS_2026 = {"2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02", "2026-10-20",
    "2026-11-10", "2026-11-24", "2026-12-25"}
SESSION_SOURCES = ["https://archives.nseindia.com/content/circulars/CMTR71775.pdf",
                   "https://nsearchives.nseindia.com/content/circulars/CMTR72260.pdf",
                   "https://nsearchives.nseindia.com/content/circulars/FAOP71777.pdf",
                   "https://nsearchives.nseindia.com/content/circulars/FAOP72262.pdf"]
SOURCES = {
    "NSE company events": "https://www.nseindia.com/api/event-calendar?index=equities",
    "US economic releases": "https://www.bls.gov/schedule/news_release/bls.ics",
    "RBI policy schedule": "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=62422",
}
SCHEMA = "CREATE TABLE IF NOT EXISTS auto_calendar_versions(source TEXT,observed_at INTEGER,data TEXT,PRIMARY KEY(source,observed_at));"


def session(segment, at_ms):
    at = datetime.fromtimestamp(at_ms/1000, IST)
    verified = segment in ("nse_cm","nse_fo") and at.year == 2026
    closed = at.weekday() >= 5 or (verified and at.date().isoformat() in NSE_HOLIDAYS_2026)
    start, end = (time(9), time(23, 55)) if segment == "mcx_fo" else (time(9), time(17)) if segment == "cde_fo" else (time(9,15), time(15,30))
    return {"open": bool(not closed and start <= at.time() < end), "verified": verified,
            "note": "NSE 2026 ordinary sessions and published holidays; special sessions disabled." if verified else
                    "Session calendar is unverified for this segment/year. Automatic entries wait."}


def stamp(value, tz=IST):
    text = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return int(datetime.combine(date.fromisoformat(text), time(), tz).timestamp()*1000), True
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Event time must include its timezone, or be an all-day YYYY-MM-DD date.")
    return int(parsed.timestamp()*1000), False


def event(title, when, source, url, symbols=None, kind="economic", all_day=None):
    at, day = stamp(when)
    title = re.sub(r"<[^>]+>", "", str(title)).strip()[:300]
    if not title: raise ValueError("Event title is missing.")
    values = {"title": title, "at": at, "all_day": day if all_day is None else all_day,
              "source": source, "url": url, "symbols": symbols or [], "kind": kind}
    values["id"] = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:24]
    return values


def parse_ics(body, source="US economic releases", url=None):
    text = body.decode("utf-8-sig") if isinstance(body, bytes) else body
    if len(text)>2000000: raise ValueError("Calendar exceeds the import limit.")
    text = re.sub(r"\r?\n[ \t]", "", text)
    rows = []
    for block in text.split("BEGIN:VEVENT")[1:5001]:
        fields = {}
        for line in block.split("END:VEVENT")[0].splitlines():
            if ":" in line:
                key, val = line.split(":",1)
                fields[key] = val
        key = next((k for k in fields if k.split(";")[0] == "DTSTART"), None)
        if not key or not fields.get("SUMMARY"): continue
        raw = fields[key]
        if "RRULE" in fields:
            raise ValueError("Recurring events must be expanded by the source before import.")
        if fields.get("STATUS") == "CANCELLED": continue
        if len(raw)==8:
            when = datetime.strptime(raw, "%Y%m%d").date().isoformat()
        else:
            parsed = datetime.strptime(raw.rstrip("Z"), "%Y%m%dT%H%M%S")
            zone_name = key.split("TZID=",1)[1].split(";")[0] if "TZID=" in key else "America/New_York"
            zone_name = {"US-Eastern":"America/New_York", "Eastern Standard Time":"America/New_York"}.get(zone_name,zone_name)
            zone = timezone.utc if raw.endswith("Z") else ZoneInfo(zone_name)
            when = parsed.replace(tzinfo=zone).isoformat()
        rows.append(event(fields["SUMMARY"].replace("\\,", ","), when, source, url or SOURCES["US economic releases"]))
    if not rows: raise ValueError("No dated events were found.")
    return rows


def parse_company(body):
    raw = json.loads(body)
    raw = raw.get("data", []) if isinstance(raw, dict) else raw
    if not isinstance(raw, list): raise ValueError("Invalid company calendar response.")
    rows = []
    for r in raw[:10000]:
        symbol = str(r.get("symbol", "")).strip()
        when = r.get("date") or r.get("bm_date")
        purpose = r.get("purpose") or r.get("bm_purpose")
        if not symbol or not when or not purpose: continue
        parsed = None
        for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
            try: parsed = datetime.strptime(when,fmt).date().isoformat(); break
            except ValueError: pass
        if parsed:
            rows.append(event(f"{symbol}: {purpose}", parsed, "NSE company events",
                "https://www.nseindia.com/companies-listing/corporate-filings-event-calendar", [symbol], "company"))
    # Empty or changed schemas are not evidence that all companies have no events.
    if not rows: raise ValueError("No usable company events; coverage unconfirmed.")
    return rows


def save_snapshot(conn, source, rows, now, state="available", detail=""):
    conn.execute(SCHEMA)
    data = {"source": source, "state": state, "at": now, "events": rows, "detail": detail}
    conn.execute("INSERT OR REPLACE INTO auto_calendar_versions VALUES(?,?,?)", (source, now, json.dumps(data)))


def refresh(conn, now=None, fetcher=None):
    now = now or int(clock.time()*1000)
    for source, url in SOURCES.items():
        try:
            if source == "RBI policy schedule":
                # Published official schedule, checked 2026-11-28. Availability begins
                # at this installation's first observation, not its publication date.
                rows = [event("RBI monetary policy decision (meeting final day)", d, source, url) for d in
                        ("2026-04-08", "2026-06-05", "2026-08-05", "2026-10-07", "2026-12-04", "2027-02-05")]
                detail = "Official 2026-27 schedule snapshot; decision times and later schedule changes are unverified."
            else:
                if fetcher: body = fetcher(url)
                else:
                    req = urllib.request.Request(url, headers={"User-Agent":"CandleCast/1.0 personal research", "Accept":"application/json,text/calendar"})
                    with urllib.request.urlopen(req, timeout=15) as response: body = response.read(2000001)
                if len(body)>2000000: raise ValueError("Calendar too large")
                rows = parse_company(body) if source == "NSE company events" else parse_ics(body)
                detail = "Source schedule, not a complete global event calendar."
            state = "available" if any(r["at"]>=now-86400000 for r in rows) else "outdated"
            save_snapshot(conn, source, rows, now, state, detail=detail)
        except Exception as exc:
            save_snapshot(conn, source, [], now, "unavailable", f"Could not refresh ({type(exc).__name__}). Absence of events is not confirmed.")
    return view(conn, now)


def import_calendar(conn, body, format, now=None):
    now = now or int(clock.time()*1000)
    source = "Owner imported calendar"
    if format == "ics": rows = parse_ics(body, source, "https://www.bls.gov/help/hlpiCAL.htm")
    elif format == "csv":
        if len(body)>2000000: raise ValueError("Calendar too large")
        rows = []
        for r in csv.DictReader(io.StringIO(body)):
            if len(rows)>=5000: raise ValueError("Import at most 5,000 events.")
            url = r.get("source_url", "")
            if not url.startswith("https://"): raise ValueError("Every event needs its HTTPS source URL.")
            symbols = [s.strip().upper() for s in r.get("symbols", "").split("|") if s.strip()]
            rows.append(event(r.get("title"), r.get("time"), source, url, symbols, "company" if symbols else "economic"))
        if not rows: raise ValueError("No events. CSV columns: title,time,symbols,source_url.")
    else: raise ValueError("Choose CSV or ICS.")
    save_snapshot(conn, source, rows, now, "imported", "Owner supplied; source coverage is unverified. Re-import replaces this source's current snapshot.")
    return view(conn, now)


def view(conn, at=None):
    at = at or int(clock.time()*1000)
    conn.execute(SCHEMA)
    records = [json.loads(r[0]) for r in conn.execute("SELECT v.data FROM auto_calendar_versions v JOIN (SELECT source,MAX(observed_at) t FROM auto_calendar_versions WHERE observed_at<=? GROUP BY source) x ON v.source=x.source AND v.observed_at=x.t", (at,))]
    events = []
    for r in records:
        if at-r["at"] > 86400000: r["state"] = "stale"
        for e in r["events"]:
            if at-86400000 <= e["at"] <= at+14*86400000:
                events.append({**e, "observed_at":r["at"], "provider_state":r["state"]})
    return {"state":"limited" if records else "not_checked", "complete":False,
            "detail":"NSE company events, RBI schedule and US releases. Other countries, unscheduled news and some companies may be missing.",
            "sources":[{k:v for k,v in r.items() if k!="events"} for r in records],
            "events":sorted(events, key=lambda e:e["at"])[:200]}


def gate(calendar, instrument, at, strict=True):
    if strict and not any(s["source"] == "NSE company events" and s["state"] == "available" for s in calendar.get("sources", [])) and instrument.get("asset_class", "stock") == "stock":
        return "Company event coverage is unavailable or stale; new stock entries wait."
    symbol = instrument.get("symbol", "").removesuffix("-EQ")
    for e in calendar.get("events", []):
        if e["observed_at"]>at: continue
        if e["symbols"] and symbol not in e["symbols"]: continue
        if e["provider_state"] in ("unavailable", "stale"): continue
        if (e["all_day"] and datetime.fromtimestamp(at/1000,IST).date()==datetime.fromtimestamp(e["at"]/1000,IST).date()) or (not e["all_day"] and e["at"]-3600000<=at<=e["at"]+1800000):
            return "Scheduled event pause: " + e["title"]
    return None
