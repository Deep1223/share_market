"""The AI Analyst without copy-paste: once the day's prompt is ready (weekdays from 09:45 IST, after both models have
called the day), each runner below sends it through the Antigravity CLI (agy, signed in with Google AI Pro on this
PC) and saves the reply as that source's answer, exactly as if it had been pasted. No AI API and no API key; nothing
goes through the Anthropic Claude Code login.

A runner is asked at most TRIES times a day, RETRY apart, and never after 11:00 IST (days.FREEZE_AT). A source that
already has an answer for the day isn't asked again. The header's AI switch (ai_review.enabled) off stops it, as it
stops the Final Prediction from taking the AI Analyst. The CLI runs in an empty temporary folder with its sandbox on
and slash commands off; the prompt itself says to use only the data in it. Pasting by hand still works for any source.

Usage: started by app/server.py; or one round now: python -m app.ai_auto
"""
import os
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import ai_analyst, ai_review
from .days import IST, freeze_time
from .memory_db import connect as connect_memory
from .system import logger, nap

RUNNERS = {"gemini": "gemini-4-hydrogen-medium", "sonnet": "claude-sonnet-4-6"}  # source -> agy model
TRIES = 3            # asks per source per day
RETRY = 5 * 60       # seconds between a failed ask and the next
TIMEOUT = 300        # seconds one ask may take; they take 30 to 60
MAX_PROMPT = 30_000  # characters: the prompt goes on the command line, which Windows caps at 32,767
EVERY = 60           # seconds between checks

say = logger("ai_auto")
_state: dict[str, dict] = {}  # source -> {as_of, tries, state, detail, at}: this server run's asks, for the page


def agy() -> str | None:
    """The agy executable, or None when it isn't installed."""
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
    return str(local) if local.is_file() else shutil.which("agy")


def ask(model: str, text: str, timeout: float = TIMEOUT) -> str:
    """One answer from agy's `model` to the prompt `text` within `timeout` seconds: the reply as printed.
    Also used by the 1h AI review (app/review_workers.py)."""
    program = agy()
    if not program:
        raise RuntimeError("agy is not installed")
    if len(text) > MAX_PROMPT:
        raise RuntimeError("The prompt is too long to send")
    with tempfile.TemporaryDirectory(prefix="candlecast-ai-") as folder:
        result = subprocess.run(
            [program, "--model", model, "--sandbox", "--disable-slash-commands",
             "--print-timeout", f"{max(int(timeout) - 10, 10)}s", f"--print={text}"],
            cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, encoding="utf-8",
            errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        detail = (result.stderr + result.stdout).lower()
        if any(t in detail for t in ("quota", "rate limit", "usage limit", "resource_exhausted", "exhausted")):
            raise RuntimeError("Google AI Pro usage limit reached")
        if any(t in detail for t in ("log in", "login", "sign in", "authenticat", "401")):
            raise RuntimeError("agy needs sign-in: run agy once in a terminal")
        raise RuntimeError(f"agy stopped with code {result.returncode}")
    if not result.stdout.strip():
        raise RuntimeError("agy gave an empty reply")
    return result.stdout


def cycle(now: datetime | None = None) -> None:
    """Ask each runner that has no answer for the current prompt yet, while answers are still taken."""
    now = now or datetime.now(IST)
    if not ai_review.enabled():
        return
    with closing(connect_memory()) as mem:
        p = ai_analyst.prompt(mem, now)
        if p is None or now >= freeze_time(p["as_of"]):
            return
        answered = {s for (s,) in mem.execute("SELECT source FROM ai_answers WHERE as_of = ?", (p["as_of"],))}
    for source, model in RUNNERS.items():
        if source in answered:
            continue
        last = _state.get(source)
        tries = last["tries"] if last and last["as_of"] == p["as_of"] else 0
        if tries >= TRIES or (tries and time.time() - last["at"] < RETRY):
            continue
        _state[source] = {"as_of": p["as_of"], "tries": tries + 1, "state": "running", "detail": "", "at": time.time()}
        try:
            calls = ai_analyst.answer(source, ask(model, p["text"]))
            _state[source].update(state="done")
            say(f"{source}: " + ", ".join(f"{s} {100 * c['prob_up']:.0f}% up" for s, c in calls.items()))
        except subprocess.TimeoutExpired:
            _state[source].update(state="failed", detail=f"No answer within {TIMEOUT // 60} minutes")
        except (RuntimeError, OSError, ai_analyst.AnswerError) as e:
            _state[source].update(state="failed", detail=str(e)[:160])
        if _state[source]["state"] == "failed":
            say(f"{source} ask {tries + 1} of {TRIES}: {_state[source]['detail']}")


def status(as_of: str | None, answered: set[str]) -> list[dict]:
    """For the AI Analyst page: each runner's state for the day, {source, label, state, detail}.
    state: done, running, failed, waiting, off (the header's AI switch) or missing (agy not installed)."""
    on, installed = ai_review.enabled(), agy() is not None
    out = []
    for source in RUNNERS:
        last = _state.get(source)
        last = last if last and last["as_of"] == as_of else None
        if source in answered:
            state, detail = "done", ""
        elif not on:
            state, detail = "off", "AI switch is off"
        elif not installed:
            state, detail = "missing", "agy is not installed"
        elif last:
            state, detail = last["state"], last["detail"]
            if state == "failed" and last["tries"] >= TRIES:
                detail = f"{detail} · gave up after {TRIES} tries"
        else:
            state, detail = "waiting", ""
        out.append({"source": source, "label": ai_analyst.SOURCES[source], "state": state, "detail": detail})
    return out


def run() -> None:
    while True:
        try:
            cycle()
        except Exception as e:  # a locked database or a missing file: try again at the next check
            say(f"error — {type(e).__name__}: {e}")
        nap(EVERY)


def start() -> None:
    if not any(t.name == "ai_auto" for t in threading.enumerate()):
        threading.Thread(target=run, daemon=True, name="ai_auto").start()


if __name__ == "__main__":
    cycle()
    with closing(connect_memory()) as mem:
        current = ai_analyst.prompt(mem, datetime.now(IST))
        as_of = current and current["as_of"]
        done = {s for (s,) in mem.execute("SELECT source FROM ai_answers WHERE as_of = ?", (as_of,))}
    for row in status(as_of, done):
        print(row)
