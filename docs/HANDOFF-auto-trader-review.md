# Handoff: independent review of automatic paper trading (Claude), 2026-11-28 IST

Status: DONE 2026-11-28 14:10 IST, files released. Report: `docs/CLAUDE-auto-trader-findings.md`
(9 verified bugs as expected-failure tests, 1 decision for the user, 8 suspected issues). No app file edited.

Task source: `docs/CLAUDE-auto-trader-review.md` (written by Codex).

Claude writes ONLY these files:
- `docs/CLAUDE-auto-trader-findings.md` (report)
- `tests/test_auto_claude_review.py` (independent regression tests)
- this note

Claude does NOT edit any application file (`app/auto_*.py`, `app/server.py`, `web/src/**`). Fixes are proposed in the
findings report for Codex or the user to apply.
