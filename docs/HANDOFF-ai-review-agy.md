# Handoff: 1h AI review through agy, no manual paste (Claude), 2026-11-27 23:05 IST

## Follow-up (23:20 IST): DONE, the user asked Claude to fix the three open items itself
Full suite 213 OK, `tsc` clean, `web/dist` rebuilt. Server restarted; the three `app.autopilot` children were ended
with `taskkill /T` so their supervisors restart them on the new code.

1. **Calendar bridge attached.** `CandleCastLiveCalendar` now sits in MT5 profile `Default`, `chart01.chr` (EURUSD
   H1), as an `<expert>` block (`expertmode=0`, no trading). MT5 loads it on every start; a graceful MT5 restart was
   tested and it reloaded by itself. `candlecast_calendar_live.csv` is written every 30 s, and `calendar_feed` went
   from `awaiting_bridge` to `current` (143 vintages on the first ingest).
   - NEW `tools/mt5/attach_calendar.ps1` repeats this if the chart is ever lost. It suspends (never stops)
     CandleCast's Python processes while MT5 is closed, because the MT5 workers relaunch the terminal at once. It also
     edits the chart file (backup `*.chr.before-calendar`), restarts MT5 and waits for "loaded successfully".
   - `tools/mt5/CandleCastCalendar.ini` (the `/config` route) works only for that one session: MT5 does not save a
     startup-config chart into the profile.
   - MT5 updated itself to build 6361 during this.
2. **`ProfitFilterPanel.tsx`**: the missing `}` on line 58 was added; `names` gained Claude Opus, Gemini and Claude
   Sonnet.
3. **`app/profit_shadow.py`** is policy-aware. `ai_methods` reads the review's `review_policy` and uses
   `review_workers.POLICIES[...]`; reviews without one count as dual-v1; with no review it uses the current reviewers.
   `METHODS` lists all AI methods; `PER_CALL` (7) replaces `len(METHODS)` in `settle`. `view` shows AI methods only
   when they have rows. NEW `tests/test_profit_shadow_ai.py` (5 tests).

Status: DONE, files released. Full suite: 208 tests OK. Server restarted at ~23:00 IST (`start.bat -NoBrowser`),
`/healthz` ok, `ai_review.view()` shows policy `agy-v1` with Gemini and Claude Sonnet installed. Live check on the
stored 22:30 SELL XAUUSD prompt: both replied valid JSON (WAIT) in 21 s and 24 s.
**`web/dist` not rebuilt (fixed 23:20 IST, see Follow-up above)**: the build still stops on `web/src/components/ProfitFilterPanel.tsx(59,7)` (Codex's file,
missing `}` after `<Results ... />` on line 58). TypeScript of the changed files passed in a scratch copy with that file
stubbed. The next build after the fix ships the drawer change.

User request (2026-11-27, screenshot of the drawer asking for a manual Codex reply): "ai review mujse kyu puch raha he
auto ai se har prediction karna chahiye muje na dalna pade aisa karo".

## Changed
- `app/review_workers.py`: `POLICY = "agy-v1"`, `AGY_MODELS` (gemini = gemini-4-hydrogen-medium, sonnet =
  claude-sonnet-4-6), `REVIEWERS` = Gemini + Claude Sonnet, `POLICIES` = {dual-v1: Claude Opus + Codex, agy-v1: ...}.
  `review()`/`executable()` route agy sources to `ai_auto.ask`/`ai_auto.agy`; `dispatch()` picks `POLICY` reviews only.
  Per-attempt timeout 180 s (was 120). The claude/codex code paths stay for `dual_review_replay.py`.
- `app/ai_review.py`: new reviews record `review_policy = POLICY`; `answer()` and `_score()` use the review's own
  policy's reviewers (old dual-v1 rows still score as before); `decided_by` joins the labels; `view()` adds `votes` and
  `jobs` per open review; `SOURCES` gains gemini/sonnet; docstring.
- `app/ai_auto.py`: `ask(model, text, timeout=TIMEOUT)`.
- `tests/test_ai_review.py`: live-flow tests use gemini/sonnet. `tests/test_ai_auto.py`: routing test.
- Web: `AiReviewDrawer.tsx` has no copy/paste any more: each open trade lists every reviewer's vote, "reviewing…" or
  the failure reason, plus "View prompt". `utils/aiReview.ts`: `votes`, `jobs`.

## For Codex
- `app/profit_shadow.py` still hard-codes `claude`/`codex`/`both` and `source IN ('claude','codex')`. For agy-v1
  reviews it will read the AI methods as WAIT. Please make it use `review_workers.POLICIES[review_policy]`.
- While the MT5 calendar bridge is unattached every live call is `calendar_unverified`, so the prompt says WAIT and
  two TAKEs cannot open a paper trade (unchanged rule).
