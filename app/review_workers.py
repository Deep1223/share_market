"""Run independent paper-trade reviews with the user's locally signed-in AI clients.

Since 2026-11-27 live reviews (policy agy-v1) go to Gemini and Claude Sonnet through the Antigravity CLI (agy, the
Google AI Pro sign-in; app/ai_auto.ask), so no reply has to be pasted and the Anthropic Claude Code login isn't used.
Reviews opened earlier (dual-v1: Claude Opus through the Claude Code CLI, and Codex) keep their reviewers for scoring;
the claude and codex paths below remain for app/dual_review_replay.py only.
"""
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


POLICY = "agy-v1"                                                     # new live reviews
AGY_MODELS = {"gemini": "gemini-4-hydrogen-medium", "sonnet": "claude-sonnet-4-6"}
REVIEWERS = {"gemini": "Gemini", "sonnet": "Claude Sonnet"}           # POLICY's reviewers, all must say TAKE
POLICIES = {"dual-v1": {"claude": "Claude Opus", "codex": "Codex"}, POLICY: REVIEWERS}
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="paper-review")


def executable(source):
    if source in AGY_MODELS:
        from .ai_auto import agy
        return agy()
    found = shutil.which(source)
    if found and (os.name != "nt" or found.lower().endswith(".exe")):
        return found
    if source == "claude" and found and os.name == "nt":
        # The Windows npm shim points to this native executable. Run it without a shell.
        native = Path(found).parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
        if native.is_file():
            return str(native)
    return None


def review(source, prompt, timeout):
    if source in AGY_MODELS:
        from .ai_auto import ask
        text = ask(AGY_MODELS[source], prompt, timeout)
        if len(text) > 20_000:
            raise ValueError("Missing or oversized review")
        return text
    program = executable(source)
    if not program:
        raise RuntimeError("CLI unavailable")
    with tempfile.TemporaryDirectory(prefix="candlecast-review-") as folder:
        if source == "claude":
            args = [program, "-p", "--model", "opus", "--tools", "", "--strict-mcp-config",
                    "--setting-sources", "", "--disable-slash-commands", "--permission-mode", "dontAsk",
                    "--no-session-persistence", "--output-format", "text"]
        else:
            output = Path(folder) / "reply.txt"
            args = [program, "-a", "never", "exec", "--ephemeral", "--ignore-user-config",
                    "--skip-git-repo-check", "--sandbox", "read-only", "-c", 'web_search="disabled"',
                    "--disable", "shell_tool", "--disable", "unified_exec", "--disable", "apps",
                    "--disable", "plugins", "--disable", "multi_agent", "--disable", "image_generation",
                    "-o", str(output), "-"]
        result = subprocess.run(args, input=prompt, cwd=folder, capture_output=True, timeout=timeout,
                                encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            detail = (result.stderr + result.stdout).lower()
            if any(term in detail for term in ("usage limit", "quota", "rate limit", "rate_limit")):
                raise RuntimeError("Provider usage limit")
            if any(term in detail for term in ("log in", "login", "sign in", "not authenticated", "401")):
                raise RuntimeError("Provider sign-in required")
            raise RuntimeError(f"Provider exited with code {result.returncode}")
        text = result.stdout if source == "claude" else output.read_text(encoding="utf-8")
        if not text.strip() or len(text) > 20_000:
            raise ValueError("Missing or oversized review")
        return text


def dispatch():
    from . import ai_review
    with ai_review._lock:
        if not ai_review.enabled():
            return
        from contextlib import closing
        with closing(ai_review._memory()) as mem, mem:
            now = ai_review._now()
            mem.execute("UPDATE ai_review_jobs SET state='expired' WHERE state='running' AND review_id IN "
                        "(SELECT id FROM ai_reviews WHERE deadline < ? OR state <> 'open')", (now,))
            pending = mem.execute("SELECT id, prompt, deadline FROM ai_reviews WHERE state='open' AND deadline>? "
                                  "AND json_extract(model,'$.review_policy')=? ORDER BY deadline", (now, POLICY)).fetchall()
            claimed = []
            for rid, prompt, deadline in pending:
                for source in REVIEWERS:
                    if mem.execute("INSERT OR IGNORE INTO ai_review_jobs(review_id,source,state) "
                                   "SELECT ?,?,'running' WHERE NOT EXISTS (SELECT 1 FROM ai_review_replies "
                                   "WHERE review_id=? AND source=?)", (rid, source, rid, source)).rowcount:
                        claimed.append((rid, source, prompt, deadline))
    for job in claimed:
        _pool.submit(_run, *job)


def _run(rid, source, prompt, deadline):
    from contextlib import closing
    from . import ai_review
    state, detail = "received", ""
    try:
        with ai_review._lock, closing(ai_review._memory()) as mem:
            remaining = (deadline - ai_review._now()) / 1000
            pending = mem.execute("SELECT 1 FROM ai_reviews r JOIN ai_review_jobs j ON j.review_id=r.id "
                                  "WHERE r.id=? AND r.state='open' AND j.source=? AND j.state='running' "
                                  "AND NOT EXISTS (SELECT 1 FROM ai_review_replies WHERE review_id=r.id "
                                  "AND source=j.source)", (rid, source)).fetchone()
            if remaining <= 0 or not ai_review.enabled() or not pending:
                with mem:
                    mem.execute("UPDATE ai_review_jobs SET state='expired',detail='Review closed' "
                                "WHERE review_id=? AND source=? AND state='running'", (rid, source))
                return
        text = review(source, prompt, min(180, remaining))
        ai_review.answer(rid, source, text)
    except subprocess.TimeoutExpired:
        state, detail = "failed", "Review timed out"
    except RuntimeError as exc:
        state, detail = "failed", str(exc)[:120]
    except (ValueError, OSError):
        state, detail = "failed", "No valid on-time review"
    with closing(ai_review._memory()) as mem, mem:
        mem.execute("UPDATE ai_review_jobs SET state=?,detail=? WHERE review_id=? AND source=? AND state='running'",
                    (state, detail, rid, source))
