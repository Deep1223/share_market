# Handoff: automatic AI Analyst answers through agy (Claude), 2026-11-27 22:45 IST

Status: DONE, files released. Full suite: 207 tests OK. Server restarted at 22:40 IST with `start.bat -NoBrowser`;
`/healthz` returned `{"status":"ok"}`. **`web/dist` was not rebuilt (fixed 23:20 IST in HANDOFF-ai-review-agy.md: built)**: `npm run build` stops on
`web/src/components/ProfitFilterPanel.tsx(59,7): error TS1005: '}' expected` (Codex's untracked file, imported by
`Research.tsx`; line 58 `{historical && <Results ... />` lacks its closing `}`). It was left alone. The next build after
that fix picks up the AI Analyst page change below; until then the old page works with the new API.

User request (2026-11-27): no time to copy the AI Analyst prompt and paste the reply by hand; the app should do it by
itself once the project is started. No AI API and no API key. The Anthropic Claude Code login must not be used; the
Antigravity CLI `agy` (Google AI Pro sign-in) is allowed.

## What it does
- NEW `app/ai_auto.py`: a server thread (`ai_auto`) checks every 60 s. When the day's AI Analyst prompt is ready and it
  is before 11:00 IST, each runner without an answer for the day is asked through
  `agy --model <m> --sandbox --disable-slash-commands --print-timeout 290s --print=<prompt>` in an empty temp folder,
  and the reply goes through `ai_analyst.answer(source, text)` exactly like a pasted one.
- Runners: `gemini` = `gemini-4-hydrogen-medium`, `sonnet` = `claude-sonnet-4-6` (served by Google AI Pro, not Anthropic).
  Tested by hand on the 25 Nov prompt: valid JSON in 30 s and 54 s.
- At most 3 asks per source per day, 5 minutes apart. The header AI switch (`ai_review.enabled`) off stops it.
- Pasting by hand still works for Claude, ChatGPT, DeepSeek and Other.

## Changed
- `app/ai_analyst.py`: `SOURCES` gains `gemini` and `sonnet` (so signals `ai_gemini`, `ai_sonnet`); docstring; `view()`
  returns `auto` (each runner's state: done, running, failed, waiting, off, missing).
- `app/server.py`: import and `ai_auto.start()` in `lifespan`. `app/monitor.py`: `ai_auto` in `THREADS`/`NAMES`.
- `app/memory_db.py`: comment only. `tests/test_forex_focus.py`: `ai_auto` in the startup test's `starts`.
- NEW `tests/test_ai_auto.py` (7 tests).
- Web (not yet built): `utils/ai.ts` `auto` field; `AIAnalyst.tsx` title line, the paste radio hides the automatic
  sources, `AutoStatus` lists runners not yet answered under "Today's answers".

## Not touched
`ai_review.py`, `review_workers.py`: the 1h review still runs the Claude Code CLI (`claude -p --model opus`, the user's
Anthropic login) and Codex (not installed on this PC, so every dual review ends WAIT). Raised with the user.
