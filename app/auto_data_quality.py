"""Conservative history checks; never fabricate candles or corporate adjustments."""
from datetime import datetime, timedelta, timezone, time, date
import math

IST = timezone(timedelta(hours=5, minutes=30))
WIDTH = {"1min": 60000, "5min": 300000, "15min": 900000, "60min": 3600000, "D": 86400000}


def analyze(bars, interval, segment="nse_cm", instrument=None, from_date=None, to_date=None, as_of_ms=None):
    width = WIDTH[interval]
    meta = instrument or {}
    rows, invalid, duplicates, gaps, discontinuities = [], 0, 0, [], []
    seen = {}
    for raw in sorted(bars, key=lambda b: b.get("open_ms", 0)):
        r = dict(raw)
        try:
            if as_of_ms is not None and r["close_ms"] > as_of_ms:
                continue
            if not all(math.isfinite(float(r[k])) and float(r[k]) > 0 for k in ("open", "high", "low", "close")):
                raise ValueError()
            if not math.isfinite(float(r.get("volume", 0))) or r.get("volume", 0) < 0 or r["close_ms"] <= r["open_ms"]:
                raise ValueError()
            if r["low"] > min(r["open"], r["close"]) or r["high"] < max(r["open"], r["close"]):
                raise ValueError()
            opened = datetime.fromtimestamp(r["open_ms"]/1000, IST)
            if meta.get("expiry") and opened.date().isoformat() > meta["expiry"]:
                raise ValueError()
            if meta.get("listing_date") and opened.date().isoformat() < meta["listing_date"]:
                raise ValueError()
            if interval != "D" and segment in ("nse_cm", "bse_cm", "nse_fo", "bse_fo"):
                if opened.weekday() >= 5 or not time(9, 15) <= opened.time() < time(15, 30):
                    raise ValueError()
                close = int(datetime.combine(opened.date(), time(15, 30), IST).timestamp()*1000)
                r["close_ms"] = min(r["close_ms"], close)
            if r["open_ms"] in seen:
                duplicates += 1
                if any(r[k] != seen[r["open_ms"]][k] for k in ("close_ms", "open", "high", "low", "close", "volume")):
                    invalid += 1
                continue
            seen[r["open_ms"]] = r
            rows.append(r)
        except (KeyError, ValueError, TypeError, OverflowError):
            invalid += 1
    sequence = 0
    missing_sessions = []
    if from_date and to_date and interval != "D" and segment == "nse_cm":
        from .auto_calendar import session
        cursor, finish = date.fromisoformat(from_date), date.fromisoformat(to_date)
        observed_days = {datetime.fromtimestamp(r["open_ms"]/1000,IST).date().isoformat() for r in rows}
        while cursor <= finish:
            middle = int(datetime.combine(cursor,time(12),IST).timestamp()*1000)
            info = session(segment,middle)
            completed = int(datetime.combine(cursor,time(15,30),IST).timestamp()*1000)
            if info["verified"] and info["open"] and (as_of_ms is None or completed <= as_of_ms) and cursor.isoformat() not in observed_days:
                missing_sessions.append(cursor.isoformat())
            cursor += timedelta(days=1)
    for i, r in enumerate(rows):
        broken = False
        if i:
            previous = rows[i-1]
            a, b = (datetime.fromtimestamp(v/1000, IST) for v in (previous["open_ms"], r["open_ms"]))
            if a.date() == b.date() and r["open_ms"] > previous["close_ms"]:
                gaps.append({"after_ms": previous["close_ms"], "before_ms": r["open_ms"], "missing": max(1, (r["open_ms"]-previous["close_ms"])//width)})
                broken = True
            if a.date() != b.date() and (b.date()-a.date()).days > 4:
                gaps.append({"after_ms": previous["close_ms"], "before_ms": r["open_ms"], "missing": None})
                broken = True
            if any(a.date().isoformat() < d < b.date().isoformat() for d in missing_sessions):
                broken = True
            if abs(math.log(r["open"]/previous["close"])) > math.log(1.3):
                discontinuities.append({"at": r["open_ms"], "ratio": r["open"]/previous["close"], "reason": "Large price discontinuity: verify split, bonus, roll or genuine market movement."})
                broken = True
            if r["open_ms"] < previous["close_ms"]:
                invalid += 1
                broken = True
            # Verified action records are explicit discontinuities even for small
            # bonus issues that a percentage-jump heuristic would miss.
            for action in meta.get("corporate_actions", []):
                ex_day = action.get("ex_date", "")
                if a.date().isoformat() < ex_day <= b.date().isoformat():
                    discontinuities.append({"at":r["open_ms"],"reason":"Corporate action boundary: "+action.get("purpose","Split/bonus/dividend")})
                    broken = True
        if broken:
            sequence += 1
        r["sequence_id"] = sequence
    warnings = []
    if gaps or missing_sessions: warnings.append("Missing history: windows crossing detected gaps or missing sessions are excluded.")
    if discontinuities: warnings.append("Unverified large price changes: windows crossing them are excluded; no split/bonus adjustment is invented.")
    if not meta.get("corporate_actions_verified"): warnings.append("Corporate-action adjustment status is unverified.")
    if not meta.get("point_in_time"): warnings.append("Current catalogue; delisted shares and historical contract availability are not complete.")
    return {"state": "blocked" if invalid else "limited" if warnings else "checked", "bars": rows if not invalid else [],
            "rows": len(rows), "invalid": invalid, "duplicates": duplicates, "gaps": gaps[:100],
            "discontinuities": discontinuities[:100], "warnings": warnings, "adjustments_verified": bool(meta.get("corporate_actions_verified")),
            "missing_sessions": missing_sessions[:100],
            "point_in_time_universe": bool(meta.get("point_in_time")), "coverage_verified": not gaps and not invalid and not missing_sessions,
            "detail": "Validation checks available bars; it cannot establish that an unobserved session had no trades."}
