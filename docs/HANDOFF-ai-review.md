# Handoff: automatic dual-provider reviews and replay, 2026-11-27

Status: complete. All 200 backend tests, TypeScript and the production build passed with an unchanged source
fingerprint (`models/autopilot/operations/release-check.json`). The local server was reloaded at 21:18 IST and
`/healthz` returned `{"status":"ok"}`. No reviews were pending at reload. Both local clients are installed and their
required CLI flags were checked; validation used mocked provider responses and the already cached replay votes.

The latest implementation supersedes the manual workflow below. The switch dispatches the same frozen packet to
local Claude Opus and Codex clients. Both must approve within 15 minutes and the market checks must pass. An
unverified calendar cannot be bypassed. The drawer shows provider status and four forward paper comparisons.

Continuation fixes: malformed structured replies are rejected as validation failures; switching off closes queued
jobs immediately; closed jobs cannot start when the switch is reenabled. Replay integrity checks precede provider
requests, and synthetic replay tests cover shared capital, missing votes and cache reuse.
The startup regression test now mocks every active worker and asserts that no background thread starts; previously
it could leak live-feed and review workers into the rest of the test suite.

The cached 25 Nov replay is complete: 19 votes from each provider, all WAIT. Model alone: INR 951.89 from INR 1,000;
Claude, Codex and both: INR 1,000 each, with no trades. Results remain retrospective. Recalculate without provider
requests using `.venv\Scripts\python.exe -m app.dual_review_replay 2026-11-25`.

See [ai-review.md](ai-review.md) for current operation and [trade-filter.md](trade-filter.md) for the broader journal.

## Earlier handoff: manual review switch and first replay (Claude), 2026-11-27 03:10 IST

Status: DONE, files released. Codex's turn for the same request (02:33 IST) stopped at its usage limit before editing
any file, so Claude took it over. Full suite: 189 tests OK. `web/dist` rebuilt. Server restarted at 03:03 IST with
`start.bat -NoBrowser`. The AI switch is ON (`trading.db` meta `ai_review`). Details: [ai-review.md](ai-review.md).

## Changed
- NEW `app/ai_review.py`: the switch, the review prompts (data up to the decision only), reply parsing, the 15-minute
  deadline, quote-based scoring of model-alone vs AI-checked trades, and `replay(day)`. A thread is started by the
  server. It reads `trade_filter_calls` read-only from `models/autopilot/automation.db`.
- NEW `tests/test_ai_review.py` (8 tests), `docs/ai-review.md`, outputs in `models/ai_review/replays/2026-11-25/`.
- `app/server.py`: `ai_review` import, `ai_review.start()` in the lifespan, and three routes: `GET /api/ai-review`,
  `POST /api/ai-review/switch`, `POST /api/ai-review/answer`.
- `app/final_prediction.py`: switch off means `combine()` ignores the AI Analyst, and `view()` says why.
- Web: `TopBar.tsx` gets the AI switch and the reviews button in the desk strip; the AI Analyst chip is hidden when the
  switch is off. NEW `AiReviewDrawer.tsx` and `utils/aiReview.ts`; one CSS block after the kill-switch rules in
  `design-system.css`.
- Not touched: `overview.py`, `trade_shadow.py`, `trade_filter.py`, `autopilot*`, `broker*`, `paper.py`.

## For Codex
- While the MT5 calendar bridge is unattached, every live 1h call has the reason `calendar_unverified`. With the switch
  on, `ai_review` still opens a review for such a call and asks the AI to check the calendar. Every other reason
  stays a WAIT. Your journal's own actions are unchanged.

## 25 Nov 2026 replay
| Run | Result |
|---|---|
| Model alone | ₹1,000 → ₹951.89; 19 gold trades, 7 right |
| With AI review | 0 of 19 taken → ₹1,000 |
| Hindsight ceiling | ₹1,093.27 (₹1,087.30 after costs); no leverage, best pair and side each hour |

- The AI review was a blind replay: one fresh Claude Opus 5.5 session, one prompt per turn in time order, no web.
- Reviews recorded at the time: 0.
