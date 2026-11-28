# Claude task: independently review CandleCast automatic paper trading

Work in `G:\candlecast`. Read this entire prompt before changing anything.

Codex is implementing the automatic paper trader in parallel. First inspect the current files and report findings. Do not edit files that Codex is actively editing. Put your initial report in `docs/CLAUDE-auto-trader-findings.md`; put independent regression tests in `tests/test_auto_claude_review.py`. Ask me to coordinate before changing application files.

## Product requirements

- The user is a complete beginner. Website text must be English only. Keep the main screen compact and explain technical terms.
- Start with ₹10,000 **virtual** capital. Never submit real broker orders, transfer money, buy subscriptions, change real trading permissions, or reveal credentials.
- Cover intraday stocks, scalping, long options, futures, commodities, regulated exchange currency instruments, and swing trading. Missing reliable data, contract units, affordable lots, or evidence must produce a clear waiting state, never invented trades.
- Kotak Neo supplies read-only instrument catalogues, prices and supported history. Separate catalogue coverage from the much smaller actual model/scan universe. Do not claim every listed instrument has historical or live data.
- Allocation must respect available cash, whole lots, fees, a cash reserve, exposure limits and portfolio risk. No assumed leverage or guessed FX conversion. Stops do not guarantee loss limits during gaps.
- Claude may review a bounded prospective snapshot of prices, numerical predictions and timestamped news. It must have no tools or credentials and cannot override deterministic limits. Historical testing must exclude current Claude knowledge and later-received news.
- Separate pages: `/auto-trade` (live quotes with virtual trades), `/model-training` (past-date train/replay), `/trading-flow` (actual account and allocation tree).
- No guaranteed daily income, zero-loss promise, invented accuracy or claims of 80–90% performance. ₹1,000–₹2,000/day on ₹10,000 is a requested target, not evidence or a forced trade rule.

## Inspect

`app/auto_market.py`, `app/auto_market_worker.py`, `app/auto_context.py`, `app/auto_model.py`, `app/auto_trader.py`, `app/auto_trader_api.py`, their tests, and `web/src/pages/AutoTrading.tsx`, `AutoTraining.tsx`, `TradingFlow.tsx`, `auto-trader.css`, `web/src/utils/autoTrader.ts`.

Some files may still be in progress. Do not replace them with mocks to make a test pass. Preserve all existing unrelated changes, including the MCX/depth work and existing broker safeguards.

## Highest-priority checks

1. Future leakage: train inputs AND outcome labels strictly precede the selected IST day; scaler sees only training rows; validation is chronological and purged; historical entries use the next available open; no future candle, same-bar close, future news, or current Claude memory influences earlier actions. Report survivorship/corporate-action limitations.
2. Money: opening cash + realized cash flows reconcile to ending equity; fees/spread/slippage are not omitted or double counted; min lots and price multipliers are correct; missing multipliers block entries; no borrowing; cash reserve and aggregate risk remain valid with existing positions.
3. Race/restart safety: repeat Start/Scan does not duplicate fills, Stop cancels pending entries, stale quotes never fill exits or entries, restart retains state, old sessions/history are not reset, worker failures are visible.
4. Provider errors: disconnected or expired Kotak credentials, missing history, malformed responses, Claude timeout/invalid JSON, incomplete news, holidays and stale timestamps all fail visibly. Never print `.env`, broker credentials, tokens or encrypted credential contents.
5. UI: every displayed amount comes from real persisted paper state; empty states are honest; modal explains stock/pair, amount, rationale, costs and news; flow diagram distinguishes invested cash from reserve; desktop/mobile work without horizontal overflow; keyboard modal controls work.
6. Owner-only mutations and authenticated API access. No API endpoint in the new feature may reach a broker order method.

## Validation and deliverable

Use isolated temporary data/model directories and fake providers for deterministic tests. Do not reset or trade the user's existing account. This project uses unittest: run `.venv\Scripts\python.exe -m unittest tests.test_auto_hardening tests.test_auto_trader tests.test_auto_context tests.test_auto_market tests.test_auto_model tests.test_auto_trader_api -v` and TypeScript checking with `node_modules\.bin\tsc.cmd --noEmit -p tsconfig.json` from `web`. Record exact commands/results and separate verified bugs from suspected issues. Rank findings by severity with file/line and a minimal reproduction. Suggest concrete fixes, without making unsupported trading-performance claims.

If you need authentication, ask me to log in locally; never request that I paste secrets into chat.

## Added review scope: eight hardening items, 28 November 2026

Read `docs/AUTO-TRADER-STATUS.md` and `docs/auto-hardening-validation.json` first. Inspect the new `auto_rules`, `auto_execution`, `auto_data_quality`, `auto_actions`, `auto_calendar`, `auto_evaluation` modules, backup/restore integration and `web/src/components/AutoChecks.tsx`.

Verify shared completed-candle holding rules, fee-profile snapshots/effective dates, whole-lot partial fills, repeated-depth protection, calendar as-of revisions, no future bar-volume liquidity, model/quote scanner cursors, expired-contract/history limitations, and copied leases being cleared in an isolated restore. Multi-date totals are independent experiments, not one compounded portfolio; swing dates can overlap. Previously inspected dates must be labelled. Check that unverified tariffs, adjustments, segment calendars and derivative quantity units remain visibly unverified.

The final local baseline is 136 focused tests plus 16 existing MCX tests, TypeScript/build success and desktop/mobile UI checks. Actual cached three-date tests produced zero trades; do not treat zero loss or completion as evidence of a trading edge. Existing MCX research/depth code belongs to the other workstream; do not overwrite it.
