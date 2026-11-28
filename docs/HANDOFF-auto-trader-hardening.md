# Handoff: automatic paper trader: 8-point hardening plan (Codex)

Agent: Codex (VS Code, session 01a220a1, started 10:59 IST); note written by Claude Code (Opus 5.5) at the user's request
Status: DONE 21:27 IST (Codex task complete), files released
Started: 2026-11-28 19:23 IST (user request in the Codex session)
Updated: 2026-11-28 21:30 IST
Files: docs/AUTO-TRADER-STATUS.md, docs/CLAUDE-auto-trader-review.md, docs/auto-hardening-ui-validation.json, docs/auto-hardening-validation.json, docs/auto-hardening-cached-dates.json, tools/check_auto_cached_dates.py
Next: none

User request (Codex session, 19:23 IST): "make it all" for this table:
1. swing trading exit rules match (historical model looks 5 candles ahead, the simulator held 3 days),
2. backup and restore test for `auto_trader.db`,
3. actual charges and realistic execution (Kotak plan charges, buy/sell spread, available quantity),
4. historical data quality (missing candles, splits/bonus, expired contracts),
5. bigger stock scanner (initial scan was 8 stocks),
6. multiple-date performance testing after costs on unseen dates,
7. proper event calendar (company results, scheduled economic announcements),
8. failure/recovery testing (internet loss, restart, holidays, delayed prices) with alerts.

This note was written after the fact. Codex worked before `AGENTS.md` existed and wrote no handoff note. Its session
log (`~/.codex/sessions/2026/11/28/rollout-2026-11-28T10-59-53-01a220a1-...jsonl`) is the source for this note.

## Done (Codex's own summary, 21:27 IST)
- Swing rules matched; actual database backup and restore verified.
- Editable charges, buy/sell spread and partial fills.
- Historical-data checks and a batch scanner over 2,427 eligible NSE shares.
- Multiple-date testing, event calendar, failure/recovery alerts.
- English UI checked at desktop and mobile; 152 tests passed (136 auto-trader hardening + 16 MCX), TypeScript and
  production build passed (`docs/auto-hardening-validation.json`, `docs/auto-hardening-ui-validation.json`).
- Dashboard: "View checks & settings"; training page: "Compare multiple dates".

## Where the code is
- The app code of this task (`app/auto_*.py`, `app/auto_trader_api.py`, `web/src/pages/Auto*.tsx`,
  `web/src/components/AutoChecks.tsx`, their tests, `tools/verify_auto_backup.py`) was already uncommitted when the
  baseline was taken and is in commit `b31e7e3`.
- This commit holds what Codex wrote after 21:17: the status and review docs, the validation reports, and
  `tools/check_auto_cached_dates.py` (read-only smoke test on cached prices: opens `auto_trader.db` with `mode=ro`,
  never starts trading, writes `docs/auto-hardening-cached-dates.json`).

## Verified by Claude (21:30 IST)
- Full backend suite on the same app code (isolated state): 411 tests OK (`docs/HANDOFF-fix-forex-focus-test.md`).
- No credentials in the committed files. `tools/check_auto_cached_dates.py` was read, not run.

## Not done / open (from Codex)
- The user's exact Kotak tariff, and a forward paper-trading test once the market opens.
- Historical and calendar coverage has limits. The three cached-date tests made zero trades, so profitability is not
  proven. Real-money orders stay disabled.
- Updated review prompt for Claude: `docs/CLAUDE-auto-trader-review.md`.
