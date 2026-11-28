# CandleCast: rules for every AI agent

Several AI tools (Claude Code, Codex, Gemini through agy, Kiro, others) work in this repository at the same time, in
several tabs. Any of them can stop in the middle of a task when its tokens run out, and another one continues. These
rules are the same for every agent. They exist so that anyone can see which agent is doing what, and so that any agent
can continue another agent's work at the same quality. If another instruction file (CLAUDE.md, GEMINI.md, an agent's
own memory) disagrees with this file about coordination, this file wins.

Commands below are for Windows PowerShell from the project root `G:\candlecast`.

## 1. Before the first edit

1. Run `.venv\Scripts\python tools\agents.py status`. It shows:
   - ACTIVE tasks and how long since each one last changed anything,
   - STALE tasks (ACTIVE but nothing changed for 60+ minutes: that agent has probably stopped),
   - files claimed by two tasks at once,
   - files changed recently that no live task claims, with the note that last mentioned each one.
2. If the user wants you to continue a stopped task, follow section 4. Otherwise start a new task:
3. Create your note:
   `.venv\Scripts\python tools\agents.py new <short-slug> --agent "<tool and model>" --files "<file>, <file>" --task "<what>"`
   This writes `docs/HANDOFF-<short-slug>.md` from the template in section 2 and refuses if a file is already claimed
   by another live task. A claimed file belongs to that task: do not edit it. Tell the user and wait or choose
   another way.
4. Need one more file later? Run `.venv\Scripts\python tools\agents.py check <file> --note docs/HANDOFF-<slug>.md`
   and, if it is free, add it to your `Files:` line before editing it.

## 2. Handoff note format

```
# Handoff: <task in a few words>

Agent: <tool and model, e.g. Claude Code (Opus 5.5) | Codex | Gemini via agy | Kiro>
Status: ACTIVE
Started: 2026-11-28 21:10 IST
Updated: 2026-11-28 21:10 IST
Files: app/foo.py, app/bar.py (only bar()), tests/test_foo.py
Next: <one line: the exact next step another agent would take>

User request: "<the user's words, verbatim>"

## Done so far
- 21:15 <step finished, with test result if any>

## Not done / open
```

`Status:` is one of `ACTIVE` (being worked on), `PAUSED` (stopped on purpose, can resume), `BLOCKED` (waiting for the
user, say for what), `DONE` (finished, files released). `Files:` is one comma-separated line; text in brackets after a
path is a comment. Your note itself is always yours.

## 3. While working

- After every finished step (a file done, a test run, a restart), update `Updated:` and `Next:` and add one line under
  "Done so far". The limit can hit at any moment; the note must always say exactly where the work stands.
- Edit only the files on your `Files:` line.
- Use exact-string edits on files other agents also change. Never rewrite a whole shared file.
- Never revert, delete, reformat or "clean up" changes you did not make, even if they look wrong. Write them under
  "Seen, not touched" in your note and tell the user.
- Long jobs (training, backfills): write the command, log file and expected end time into the note before starting.

## 4. Continuing a stopped task (takeover)

1. Read the whole note, then `git diff -- <its files>` and the files themselves. The code may be ahead of the note.
2. Edit the note: `Agent: <you> (took over from <old agent> at HH:MM IST)`, `Status: ACTIVE`, new `Updated:`.
3. Check what "Done so far" claims before building on it: run its tests, open its files.
4. Continue from `Next:`.

## 5. Finishing: the same bar for every agent

1. Full backend suite, not only your tests: `.venv\Scripts\python -m unittest discover -s tests -q`
2. If `web/src` changed: `cd web; node node_modules/typescript/bin/tsc --noEmit; npm run build` (rebuilds `web/dist`).
3. Before calling a release done: `.venv\Scripts\python tools\check_release.py` (isolated state, no MT5 or broker).
4. If `app/` changed: restart with `start.bat -NoBrowser` and check `http://127.0.0.1:8000/healthz` returns ok. Make
   sure only one supervisor, one research worker and one server run afterwards.
5. Update the note: `Status: DONE, files released`, the exact test counts, what was restarted, what is still open.
   Report failures as failures, with the output. Never write DONE for work that was not run and checked.
6. Commit only your own files, never `git add -A` or `git add .`:
   `git add <your files> docs/HANDOFF-<slug>.md`
   `git commit -m "<what changed>" -m "Agent: <tool and model>" -m "Task: docs/HANDOFF-<slug>.md"`
   Never commit `data/`, `logs/`, `.tmp/`, `.venv*`, `deploy/.env` or any credential. Never push unless the user asks.
   `git log --grep "Agent: Codex"` then shows every change one agent made.

## 6. Talking to the user

- Reply in simple Hinglish. Code, comments, docs, notes and commit messages stay in English.
- Start your first reply with the note you are working from, for example `Task: docs/HANDOFF-lock-guard.md`.
- At the end say what was done, what was verified, and what is still open.

## 7. Project facts every agent must know

- Scope: forex XAUUSD, EURUSD, GBPUSD from MetaTrader 5 (local, MetaQuotes-Demo), the only market data source. MT5
  calls run in the `app/mt5_worker.py` child process. Since 2026-11-28 there is also a Kotak Neo auto PAPER trader
  (stocks, options, futures, INR FX) and an MCX gold depth feed (`docs/HANDOFF-kotak-feed.md`, `HANDOFF-mcx-*.md`).
- A trading day runs 09:30 to 09:30 IST. Final prediction 09:45, fixed at 11:00.
- Never ask for or store an AI API key. Automatic AI answers and trade reviews go through the `agy` CLI (Gemini and
  Claude Sonnet) in empty temp folders; manual paste still works. Do not wire the Anthropic Claude Code login into the
  app; the one approved exception is the auto-trader review on Opus.
- Paper trading only. Real orders stay gated behind the trust check and the user's explicit approval; plan is six
  months of paper trading first. Never place a real order.
- Research so far: no direction edge after costs (about 51%); the Range Model predicts bar size, not direction.
  Claim an edge only from a walk-forward test after Indian costs, and leave out the 17:00 New York rollover bars.
- Data: `%LOCALAPPDATA%\candlecast\data`; tick and depth data are files under `data/ticks/` (gitignored, not a DB).
- `G:` is a USB exFAT drive that can reset when the PC wakes from standby: file locks and logs die and a second
  supervisor can start. After a wake, check for duplicate processes.
- Login and signup use MongoDB Atlas (`app/mongo.py`). Restart the server after backend changes.
- UI: 6px radius, one control height, no extra explanatory copy, every page fits a ~620px tall viewport.
- Old handoff notes in `docs/HANDOFF-*.md` record why things are the way they are. Read the ones for the area you
  touch before changing it.
