"""Unattended coverage reports, independent evidence checks, backup and restore drills."""
import argparse
import json
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import autopilot_store as store, forecast_audit, independent_verification as verify, local_backup, research
from .config import ROOT
from .days import IST

_lock = threading.Lock()


def directory():
    return store.DIRECTORY / "operations"


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def status():
    result = read(directory() / "status.json", {})
    result["backup"] = read(local_backup.STATUS, {})
    result["reports"] = sorted((directory() / "reports").glob("????-??-??.json"), reverse=True)[:14]
    result["reports"] = [p.stem for p in result["reports"]]
    result["release_check"] = read(directory() / "release-check.json")
    result['model_gate'] = read(directory()/'model-gate.json')
    failure = read(directory() / "failure.json", {})
    if failure.get("at", 0) > result.get("heartbeat", 0):
        result["worker_failure"] = failure
    return result


def live_health(now=None):
    now = now or store.now_ms()
    with store.connect() as conn:
        heartbeat = store.get(conn, "heartbeat", 0)
        coverage = forecast_audit.coverage(conn, now - 24 * 3_600_000, now)
        started, completed = store.get(conn, "feed_started_at", 0), store.get(conn, "feed_completed_at", 0)
        cycles = [dict(r) for r in conn.execute("SELECT interval,COUNT(*) AS cycles,MAX(finished-started) AS max_duration_ms,"
                  "SUM(CASE WHEN error IS NOT NULL THEN 1 ELSE 0 END) AS failures FROM cycle_audit WHERE finished>? GROUP BY interval",
                  (now - 24 * 3_600_000,))]
        errors, feeds = store.get(conn, "errors", []), store.get(conn, "feeds", {})
    findings = []
    if not heartbeat or now - heartbeat > 300_000:
        findings.append("Research heartbeat is missing or older than five minutes")
    if started > completed and now - started > 180_000:
        findings.append("Terminal download has been running for more than three minutes")
    for interval, feed in feeds.items():
        age = now - (feed.get("latest") or 0)
        if interval == "15m" and age > 45 * 60_000 and datetime.fromtimestamp(now / 1000, IST).weekday() < 5:
            findings.append("No recent 15-minute source candle; check market hours and feed availability")
    if coverage["missed"]:
        findings.append(f"{coverage['missed']} observed model/candle opportunities missed their deadline in the last 24 hours")
    free = shutil.disk_usage(store.DIRECTORY).free
    if free < 2_000_000_000:
        findings.append("Less than 2 GB free; backup and new training deferred")
    if not local_backup.healthy():
        findings.append("A current verified backup is not available")
    return {"at": now, "heartbeat": heartbeat, "coverage": coverage, "cycles": cycles, "feed_errors": errors,
            "feed_started_at": started, "feed_completed_at": completed, "disk_free_bytes": free, "findings": findings}


def daily(day, now=None):
    now = now or store.now_ms()
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=IST)
    since, until = int(start.timestamp() * 1000), min(now, int((start + timedelta(days=1)).timestamp() * 1000))
    if until <= since:
        raise ValueError("No elapsed time in that reporting day")
    with store.connect() as conn:
        coverage = forecast_audit.coverage(conn, since, until)
        counts = dict(conn.execute("SELECT resolution,COUNT(*) FROM forecasts WHERE issued_at>=? AND issued_at<? GROUP BY resolution",
                                   (since, until)).fetchall())
        events = [dict(r) for r in conn.execute("SELECT at,kind,interval,detail FROM events WHERE at>=? AND at<? ORDER BY at", (since, until))]
    independent = verify.ledger_audit(since=since, until=until)
    result = {"day": day, "timezone": "Asia/Kolkata", "generated_at": now, "coverage": coverage, "counts": counts,
              "independent_verification": independent, "events": events,
              "limitations": ["Report reflects outcomes available at generation time; pending results can update later",
                              "Coverage excludes candles never received; pre-installation skip causes are unknown",
                              "These are virtual results with assumed costs, not broker fills"]}
    root = directory() / "reports"
    research._write(root / (day + ".json"), result)
    lines = [f"# CandleCast daily report — {day} IST", "", f"Generated: {datetime.fromtimestamp(now / 1000, IST).isoformat()}", "",
             f"Forecasts: {sum(counts.values())}; scored: {counts.get('scored', 0)}; pending: {counts.get('pending', 0)}.",
             f"Observed coverage: {coverage['published']} published, {coverage['missed']} missed, {coverage['excluded']} excluded.",
             f"Independent ledger verification: {independent['status']}.", "", "## Forecast coverage", "",
             "| Horizon | Status | Reason | Count |", "|---|---|---|---:|"]
    lines.extend(f"| {r['interval']} | {r['status']} | {r['reason']} | {r['n']} |" for r in coverage["groups"])
    lines += ["", "## Independently reconstructed results", "", "| Model | Horizon | Pair | Outcomes | Accuracy % | Brier | Mean net bps |",
              "|---|---|---|---:|---:|---:|---:|"]
    for r in independent.get("metrics", []):
        net = "—" if r["net_mean_bps"] is None else f"{r['net_mean_bps']:.3f}"
        lines.append(f"| {r['candidate_id'][:8]} | {r['interval']} | {r['symbol']} | {r['n']} | {r['accuracy_pct']:.2f} | {r['brier']:.5f} | {net} |")
    lines += ["", *result["limitations"], "", "Uncertainty, reliability bins, evidence fingerprints and event details are in the adjacent JSON report."]
    temporary = root / (day + ".md.tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(root / (day + ".md"))
    return result


def tick():
    """Expensive jobs are rate limited and retryable; the forecast loop never waits on them."""
    if not _lock.acquire(blocking=False):
        return
    try:
        now = store.now_ms()
        saved = read(directory() / "status.json", {})
        saved["health"] = live_health(now)
        saved["heartbeat"] = now
        errors = []
        if now >= saved.get("backup_next_due", 0):
            try:
                if saved["health"]["disk_free_bytes"] < 2_000_000_000:
                    raise ValueError("Less than 2 GB free")
                local_backup.once()
                saved.pop("backup_error", None)
                saved["backup_next_due"] = store.now_ms() + local_backup.EVERY * 1000
                if now >= saved.get("drill_next_due", 0):
                    checked = local_backup.restore_drill()
                    if not checked["ok"]:
                        raise ValueError("Restore drill failed: " + "; ".join(checked["problems"]))
                    saved["drill_next_due"] = store.now_ms() + 86_400_000
            except Exception as exc:
                saved["backup_error"] = f"Backup/recovery: {type(exc).__name__}: {exc}"
                saved["backup_next_due"] = store.now_ms() + 30 * 60_000
        if now >= saved.get("report_next_due", 0):
            try:
                today = datetime.fromtimestamp(now / 1000, IST).date()
                for ago in range(7):
                    daily((today - timedelta(days=ago)).isoformat(), now)
                saved["report_next_due"] = store.now_ms() + 15 * 60_000
                handoff = ROOT / "docs" / "HANDOFF-prediction-diagnosis.md"
                text = handoff.read_text(encoding="utf-8") if handoff.exists() else ""
                saved["claude_handoff"] = "in_progress" if "Status: IN PROGRESS" in text else "available_for_review" if text else "not_available"
                saved["claude_artifact_check"] = verify.csv_audit(ROOT / "docs" / "diagnosis" / "forecast_reconciliation.csv")
                saved["claude_oos_checks"] = verify.oos_audit(ROOT / "docs" / "diagnosis",
                                                             store.DIRECTORY.parent / "research" / "diagnosis")
                research._write(directory() / "independent-verification.json", saved["claude_artifact_check"])
                research._write(directory() / "independent-oos.json", {"at": now, "checks": saved["claude_oos_checks"]})
                saved.pop("report_error", None)
            except Exception as exc:
                saved["report_error"] = f"Report/verification: {type(exc).__name__}: {exc}"
                saved["report_next_due"] = store.now_ms() + 5 * 60_000
        saved["errors"] = [saved[k] for k in ("backup_error", "report_error") if k in saved]
        saved["health"] = live_health()
        try:
            from . import external_context, market_evidence, model_gate
            market_evidence.ingest_calendar()
            try:
                external_context.collect()  # optional dollar/yield context; its failure never blocks the gate report
            except Exception as exc:
                saved['external_context_error'] = f"{type(exc).__name__}: {exc}"[:300]
            else:
                saved.pop('external_context_error', None)
            research._write(directory()/'model-gate.json',model_gate.report())
            saved.pop('gate_error',None)
        except Exception as exc:
            saved['gate_error']=f'Model gate/collection: {type(exc).__name__}: {exc}'
        saved['errors']=[saved[k] for k in ('backup_error','report_error','gate_error') if k in saved]
        saved["heartbeat"] = store.now_ms()
        research._write(directory() / "status.json", saved)
    finally:
        _lock.release()


def run(lease_stop, stop):
    while not stop.is_set() and not lease_stop.is_set():
        try:
            with research.run_lock(directory() / "worker.lock"):
                tick()
        except Exception as exc:
            research._write(directory() / "failure.json", {"at": store.now_ms(), "error": type(exc).__name__})
        lease_stop.wait(60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("once", "status", "verify", "report"))
    parser.add_argument("--day")
    args = parser.parse_args()
    if args.command == "once":
        with research.run_lock(directory() / "worker.lock"):
            tick()
        print(json.dumps(status(), indent=2))
    elif args.command == "verify":
        print(json.dumps({"ledger": verify.ledger_audit(), "claude": verify.csv_audit(ROOT / "docs/diagnosis/forecast_reconciliation.csv")}, indent=2))
    elif args.command == "report":
        print(json.dumps(daily(args.day or datetime.now(IST).date().isoformat()), indent=2))
    else:
        print(json.dumps(status(), indent=2))
