# Handoff: fix the outdated server startup test

Agent: Claude Code (Opus 5.5)
Status: DONE 21:30 IST, files released
Started: 2026-11-28 21:18 IST
Updated: 2026-11-28 21:30 IST
Files: tests/test_forex_focus.py (only test_server_starts_only_active_workers)
Next: none

User request: "failing test bhi fix kar do"

## Done so far
- 21:18 claimed the files above.
- 21:30 cause: `server.lifespan` now also calls `auto_trader.start_worker()` and `auto_trader._stop.set()`
  (automatic paper trader, 2026-11-28); the test patched `threading.Thread` only, so the real
  `auto-paper-monitor` thread object was built. The app is right, the test was outdated. The test now patches
  `auto_trader.start_worker` and `_stop` and asserts each is used once. No app file changed, no restart needed.
  Full backend suite (isolated state): 411 tests OK.

## Not done / open
