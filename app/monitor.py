"""The Health Monitor: watches every other part, fixes what is safe to fix, and lists what needs you.

Every 10 minutes it checks:
- the data folder's disk and its free space, and that every part's background thread is alive (a stopped one is started
  again: the only fix it makes on its own);
- that each model did its job on time (overview.models);
- the AI Analyst: whether today's prompt is waiting for an answer to be pasted;
- Paper Trading: the kill switch and the daily loss limit;
- the cloud copy: the last upload, and how full the bucket's 10 GB is;
- any model whose scored calls are worse than a coin toss.
Problems, fixes and problems that went away go to memory.db (monitor_log). It calls no AI.

Usage: started by app/server.py; or one check by hand: python -m app.monitor
"""
import shutil
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import (ai_analyst, ai_auto, autopilot, broker, chart_model, cloud, final_prediction, live, outbound, overview, pair_model, paper,
               scorekeeper)
from .config import MARKET_DIR, MARKETS, PREVIEW
from .days import IST
from .db import connect as connect_app, get_meta
from .memory_db import connect as connect_memory
from .scorekeeper import track_record
from .system import disk_problem, logger, nap

EVERY = 10 * 60           # seconds between checks
FIRST_DELAY = 2 * 60      # let every part start before the first check
LOW_RIGHT = 45.0          # % right below which a model with enough scored calls is flagged
LOW_MIN_CALLS = 100
MIN_FREE_GB = {"data disk": 10, "system disk": 5}
ALERT_PCT = 80            # the Storage page's warning level until it is set there

say = logger("monitor")  # also appended to <market dir>/logs/monitor.log

# Every part's background thread and how to start it again (as app/server.py starts them)
THREADS = {"chart_model": chart_model.start, "scorekeeper": scorekeeper.start, "pair_model": pair_model.start,
           "final_prediction": final_prediction.start, "paper": paper.start, "cloud": cloud.start, "autopilot": autopilot.start,
           "ai_auto": ai_auto.start}
NAMES = {"chart_model": "Chart Model", "scorekeeper": "Scorekeeper", "pair_model": "Pair Moves Model",
         "final_prediction": "Final Prediction", "paper": "Paper Trading", "cloud": "Cloud copy", "autopilot": "Research Autopilot",
         "ai_auto": "AI Analyst (automatic)"}
LABELS = {"chart": "Chart Model", "pairs": "Pair Moves Model", "ai": "AI Analyst", "final": "Final Prediction",
          **{m: f"AI Analyst · {ai_analyst.SOURCES[m.removeprefix('ai_')]}" for m in ai_analyst.SOURCE_MODELS}}

_state = {"checked_at": None, "findings": []}  # the last check, for the website
_lock = threading.Lock()  # one check at a time (the thread, the website's "Check now")


def finding(area: str, level: str, message: str, todo: str | None = None) -> dict:
    """level: problem (something stopped), warning (working, but worse than it should), info (needs you, nothing wrong)."""
    return {"area": area, "level": level, "message": message, "todo": todo}


def log(kind: str, area: str, message: str) -> None:
    say(f"{kind} · {area}: {message}")
    try:
        mem = connect_memory()
        try:
            with mem:
                mem.execute("INSERT INTO monitor_log (kind, area, message) VALUES (?,?,?)", (kind, area, message))
        finally:
            mem.close()
    except Exception:
        pass  # the disk may be the very problem


def _free_gb(path: str) -> float:
    return shutil.disk_usage(path).free / 1e9


def alert_pct(app) -> int:
    return int((get_meta(app, "storage") or {}).get("alert_pct", ALERT_PCT))


def check(fix: bool = True) -> list[dict]:
    """Every check; with fix, also the safe fix (never in a preview: it would start the background work).
    Returns what is still wrong or waiting for you."""
    fix = fix and not PREVIEW
    if problem := disk_problem():
        return [finding("Disk", "problem", problem, f"Make {MARKET_DIR} reachable again (or set CANDLECAST_MARKET_DIR)")]
    found = _threads(fix)
    mem, app = connect_memory(), connect_app()
    try:
        found += _models(mem, app)
        found += _ai(mem, app)
        found += _paper(app)
        found += _broker(app)
        found += _cloud(app)
        found += _outbound()
        found += _live()
        found += _scores(mem)
    finally:
        mem.close()
        app.close()
    for label, path, minimum in (("data disk", MARKET_DIR.anchor, MIN_FREE_GB["data disk"]),
                                 ("system disk", Path.home().anchor, MIN_FREE_GB["system disk"])):
        if (free := _free_gb(path)) < minimum:
            found.append(finding("Disk", "warning", f"The {label} ({path}) has only {free:.1f} GB free",
                                 "Free some space: the databases keep growing"))
    return found


def _threads(fix: bool) -> list[dict]:
    if PREVIEW:
        return [finding("Preview", "info", "A preview runs no background work: no downloads, training, calls or trades",
                        "Close it and run start.bat for the real thing")]
    alive = {t.name for t in threading.enumerate() if t.is_alive()}
    found = []
    for name, start in THREADS.items():
        if name in alive:
            continue
        if fix:
            start()
            log("fixed", NAMES[name], "its background thread had stopped; started it again")
        else:
            found.append(finding(NAMES[name], "problem", "Its background thread has stopped",
                                 "The Health Monitor restarts it at its next check"))
    return found


def _models(mem, app) -> list[dict]:
    """Each model's own health, as the Overview shows it: late is a finding."""
    return [finding(m["name"], "warning", f"Late: {m['detail']}") for m in overview.models(mem, app) if m["state"] == "late"]


def _ai(mem, app) -> list[dict]:
    """Today's AI prompt waiting for an answer."""
    s = ai_analyst.status(mem, datetime.now(IST), app)
    if s["ready"] and s["accepting"] and not s["answered"]:
        until = datetime.fromisoformat(s["deadline"]).strftime("%H:%M")
        return [finding("AI Analyst", "info", f"Today's prompt is ready: paste an AI answer by {until} IST",
                        "Open AI Analyst, copy the prompt into Claude, ChatGPT or DeepSeek, paste the reply back")]
    return []


def _paper(app) -> list[dict]:
    s = paper.settings(app)
    found = []
    if s["kill"]:
        found.append(finding("Paper Trading", "warning", "The kill switch is on: no new paper trade",
                             "Turn it off on the Paper Trading page when you want trading again"))
    row = app.execute("SELECT stopped FROM paper_days WHERE day = ?", (datetime.now(IST).date().isoformat(),)).fetchone()
    if row and row[0]:
        found.append(finding("Paper Trading", "warning", f"Stopped for today: {row[0]}",
                             "Nothing to do: it trades again tomorrow"))
    return found


def _broker(app) -> list[dict]:
    """The OpenAlgo connection, once one is set up: reachable, and whether its orders reach the broker."""
    if not broker.connection():
        return []
    st = broker.status()
    if not st["connected"]:
        return [finding("Broker", "warning", st["error"] or "OpenAlgo isn't answering",
                        "Start OpenAlgo and log in to the broker for today (a new login is needed every day)")]
    found = []
    if st["mode"] == "live":
        found.append(finding("Broker", "info", f"OpenAlgo is LIVE with {st['broker'] or 'the broker'}: orders reach the "
                             "exchange", "Switch OpenAlgo to Analyze mode to test without real orders"))
    today = get_meta(app, "broker_day") or {}
    if today.get("day") == datetime.now(IST).date().isoformat() and today.get("stopped"):
        found.append(finding("Broker", "warning", f"Stopped for today: {today['stopped']}",
                             "Nothing to do: it trades again tomorrow"))
    return found


def _cloud(app) -> list[dict]:
    """The cloud copy, once its uploads are on: the last upload's error and how full the bucket is."""
    if not cloud.uploads_on():
        return []
    found = []
    if err := cloud.health().get("error"):
        found.append(finding("Cloud copy", "problem" if "limit" in err else "warning", f"Last upload: {err}",
                             "Open the Storage page"))
    view = cloud.storage_view(alert_pct(app))
    if view["pct"] is not None and view["pct"] >= view["alert_pct"]:
        found.append(finding("Cloud copy", "warning",
                             f"The cloud is {view['pct']:.0f}% full ({view['used'] / 1e9:,.2f} of 10 GB)",
                             "Open the Storage page: uploads stop before 10 GB"))
    return found


def _live() -> list[dict]:
    """The MetaTrader 5 terminal, every candle's source (app/mt5_feed.py): without it nothing new comes in. A gap
    fills itself once it is back (fetch.catch_up), so it is a problem to fix, not lost data."""
    if PREVIEW:
        return []
    s = live.status()
    return ([finding("MetaTrader 5", "problem", s["reason"] or "MetaTrader 5 isn't sending prices",
                     "Open MetaTrader 5 and log in: new candles, the models and Paper Trading wait for it")]
            if s["state"] != "live" else [])


def _outbound() -> list[dict]:
    """A rejected provider target means some future code tried to leave the three-pair boundary."""
    audit = outbound.view()
    if not audit["available"]:
        return [finding("Outbound API", "warning", "The outbound audit log is temporarily unavailable",
                        "Check that the data disk is writable, then use Check now")]
    blocked = audit["blocked_24h"]
    return ([finding("Outbound API", "warning", f"{blocked} blocked outbound market-data "
                     f"call{'s' if blocked != 1 else ''} in the last 24 hours",
                     "Open the Outbound API audit below and inspect the blocked target")]
            if blocked else [])


def _scores(mem) -> list[dict]:
    """Models doing worse than a coin on the pairs."""
    return [finding(LABELS.get(model, model), "warning", f"Right only {right}% on {n:,} scored calls: worse than a coin toss",
                    "Look at its calls on the Scores page")
            for model, n, right, _ in track_record(mem) if n >= LOW_MIN_CALLS and right is not None and right < LOW_RIGHT]


def run_check() -> dict:
    """One check with fixes; logs problems that appeared or went away. Returns the state for the website."""
    with _lock:
        findings = check(fix=True)
        before = {(f["area"], f["message"]) for f in _state["findings"]}
        now_set = {(f["area"], f["message"]) for f in findings}
        for f in findings:
            if (f["area"], f["message"]) not in before and f["level"] != "info":
                log(f["level"], f["area"], f["message"])
        for area, message in before - now_set:
            if not any(f["area"] == area and f["level"] == "info" for f in _state["findings"]):
                log("resolved", area, message)
        _state.update(checked_at=datetime.now(IST).isoformat(timespec="seconds"), findings=findings)
        return dict(_state)


def view() -> dict:
    """For the website: what is wrong now and what the Health Monitor fixed or found lately."""
    if _state["checked_at"] is None:
        with _lock:
            _state.update(checked_at=datetime.now(IST).isoformat(timespec="seconds"), findings=check(fix=False))
    mem = connect_memory()
    try:
        entries = mem.execute("SELECT kind, area, message, at FROM monitor_log WHERE area NOT IN "
                              "('Narad', 'Data keeper', 'Backtest auto run') AND kind <> 'review' "
                              "ORDER BY id DESC LIMIT 60").fetchall()
    finally:
        mem.close()
    return {
        "checked_at": _state["checked_at"],
        "findings": _state["findings"],
        "log": [{"kind": k, "area": a, "message": msg, "at": at.replace(" ", "T") + "Z"} for k, a, msg, at in entries],
        "markets": list(MARKETS),
        "outbound": outbound.view(),
    }


def health() -> dict:
    """The Health Monitor's own line on the Overview, like the other parts'."""
    checked = _state["checked_at"]
    problems = [f for f in _state["findings"] if f["level"] == "problem"]
    warnings = [f for f in _state["findings"] if f["level"] == "warning"]
    late = checked is None or datetime.now(IST) - datetime.fromisoformat(checked) > timedelta(seconds=3 * EVERY)
    return {"key": "monitor", "name": "Health Monitor", "role": "Watches everything", "last": checked,
            "state": "waiting" if checked is None else "late" if late else "ok",
            "detail": ("First check within 2 minutes of the server starting" if checked is None else
                       f"{len(problems)} problems, {len(warnings)} warnings" if problems or warnings
                       else "Everything is running")}


def run() -> None:
    time.sleep(FIRST_DELAY)
    while True:
        try:
            run_check()
        except Exception as e:  # the disk, a DB lock…: try again next round
            say(f"check failed — {type(e).__name__}: {e}")
        nap(EVERY)


def start() -> None:
    threading.Thread(target=run, daemon=True, name="monitor").start()


if __name__ == "__main__":
    for f in check(fix=False):
        print(f"{f['level']:<8} {f['area']:<16} {f['message']}" + (f"  -> {f['todo']}" if f["todo"] else ""))
