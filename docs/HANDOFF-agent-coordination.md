# Handoff: one rulebook + status tool for all AI agents

Agent: Claude Code (Opus 5.5)
Status: DONE 21:20 IST, files released
Started: 2026-11-28 21:10 IST
Updated: 2026-11-28 21:18 IST
Files: AGENTS.md, CLAUDE.md, GEMINI.md, .kiro/steering/agents.md, tools/agents.py, tests/test_agents_tool.py, docs/HANDOFF-agent-coordination.md
Next: none

User request: "multiple tab, multiple ai se code karva raha hu ... token khatam ho jaye to ... pata nahi chal raha he ki
konsa ai and tab kya code kar raha tha ... aab se me koi bhi ai me kam karu sab me same direction me ai me sab same
level me work kare"

## Done so far
- 21:10 claimed the files above. No app file is touched. `docs/HANDOFF-lock-guard.md` (another tab, then ACTIVE) left alone.
- 21:12 `AGENTS.md`: the one rulebook (claim, note format, checkpoint after every step, takeover, finish bar, commit
  with `Agent:` trailer, Hinglish replies, project facts). `CLAUDE.md`, `GEMINI.md` and `.kiro/steering/agents.md`
  only point to it, so Claude Code, Codex, Gemini/agy and Kiro all load the same rules.
- 21:15 `tools/agents.py` (standard library only): `status` (live/stale tasks, files claimed twice, recent changes no
  live note claims, with the note or doc that last named each), `check` (exit 1 if another live task claims a file),
  `new` (writes the note from the template, refuses claimed files). Reads older notes too (bullet file lists, Status
  lines like "IN PROGRESS ... until this note says DONE").
- 21:18 `tests/test_agents_tool.py`: 9 tests OK. Full backend suite (isolated state): 411 tests, 410 pass. The one
  failure is the known `test_forex_focus...test_server_starts_only_active_workers` (`auto-paper-monitor` thread, see
  `docs/HANDOFF-lock-guard.md`); not touched here. No restart needed (no `app/` change).

## Seen, not touched
- `status` at 21:11 showed ~25 auto-trader files (`app/auto_*.py`, `web/src/pages/Auto*.tsx`, tests) changed
  18:52-20:07 IST with no handoff note; only `docs/AUTO-TRADER-STATUS.md` and the CLAUDE-auto-trader docs name them.
- `docs/HANDOFF-ai-analyst-ui.md` and `docs/HANDOFF-operations.md` have no `Status:` line (shown as unknown, not live).

- 21:17 user said "haa baseline commit kar do": commit `b31e7e3` holds every agent's uncommitted work (169 files),
  excluding `.tmp/` (345 MB QA scratch) and `logs/` (Kotak SDK log). Staged content was scanned: no credentials,
  no file over 1 MB. Per-task commits with an `Agent:` trailer start from here.

## Not done / open
- `.tmp/` and `logs/` are untracked but not in `.gitignore`; a `git add -A` would pick them up.
