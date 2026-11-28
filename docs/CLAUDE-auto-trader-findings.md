# Automatic paper trading: independent review findings (Claude)

Date: 2026-11-28, 13:05–14:10 IST. Reviewed the files as they were at about 14:07 IST:
`app/auto_model.py`, `auto_market.py`, `auto_market_worker.py` (13:13), `auto_context.py`, `auto_trader.py` (13:16),
`auto_trader_api.py`, `web/src/pages/AutoTrading.tsx` / `AutoTraining.tsx` (13:17), `TradingFlow.tsx`,
`web/src/utils/autoTrader.ts`. No application file was edited.

## How this was checked

| Command | Result |
|---|---|
| `.venv\Scripts\python.exe -m unittest tests.test_auto_claude_review -v` | 39 tests: 30 pass, 9 expected failures (`OK (expected failures=9)`) |
| Each expected-failure test called directly | all 9 fail with `AssertionError` (not a crash), so each one shows its bug |
| `web\node_modules\.bin\tsc.cmd -b` (from `web`) | exit 0 |

`pytest` is not installed in `.venv`, so the tests use `unittest`, like the rest of `tests/`. They use synthetic
candles, fake Kotak clients, fake reviewers and temporary SQLite files (`auto_trader.MARKET_DIR` and
`auto_market.path` are patched). They make no network, Kotak, Claude or agy calls, and they don't touch the user's
data folder. Each `@unittest.expectedFailure` test reproduces one bug below. Once a bug is fixed, delete that
test's decorator. If you leave it, the run reports an "unexpected success" and fails.

Not checked: the pages in a browser (desktop/mobile overflow, keyboard use), a live Kotak session, a live Claude
call, and `vite build` (it rewrites `web/dist`, which Codex owns).

## What held up (verified by passing tests)

- **No future leakage in training.** Changing or adding candles on or after the chosen day leaves the model
  unchanged (same `model_id`). Every label matures before the cutoff (the start of that day in IST). The scaler and
  fit are identical when validation-block candles change. Validation is chronological, and overlapping outcomes
  are purged.
- **`predict()`** ignores a candle that is still forming. It refuses decision times before the model's cutoff.
- **`replay()`** rejects a model with outcomes on or after the replay day, and rejects mismatched costs.
  Decisions before time T don't change when later candles are removed. Every entry fills at a later candle's
  open, never at the signal candle's close.
- **Money.** In `replay()`, cash, equity, realized P&L, open P&L and costs reconcile exactly. Each fee is counted
  once and cash never goes negative. `allocate()` keeps the 20% reserve with existing positions, never borrows,
  uses whole lots, and blocks foreign quotes that have no conversion. Live `open_candidates()` + `settle_quotes()`
  reconcile: cash = capital + net of the closed trade.
- **Race/restart.** Stale or old quotes and a stopped session never open a trade. A repeat scan of the same candle
  doesn't fill twice (the `auto_events` key). After Stop, an exit waits for a fresh price. State lives in SQLite,
  so a restart keeps it. A new session is refused while one is running.
- **Provider errors fail visibly.** Worker timeouts, crashes and non-JSON output give a clear error and never echo
  worker stdout/stderr. A rejected (401) history request returns no bars and doesn't repeat the provider text.
  MCX history says it is unavailable. Unknown, invented or duplicate Claude decisions, invalid JSON and timeouts
  all make every candidate wait. News published or received after the decision time is excluded.
- **No order path.** No `app/auto_*.py` file calls an order, login, funds or portfolio method (static check). The
  worker refuses every action except catalog/quotes/history. All `/api/auto-trader` routes sit behind the global
  sign-in middleware (`app/server.py:77`), and every route that changes something calls `owner()`.

## Verified bugs, most severe first

### BUG-3 (High): live trading uses a model with no validated evidence
- `app/auto_model.py:233` returns `ready: True` whenever there are enough rows. `app/auto_trader.py:463` gates
  entries only on `ready`.
- Reproduction: `test_bug3_model_without_validation_evidence_is_not_ready`. On random-walk data, validation
  accuracy equals the majority baseline (0.665 = 0.665) and `selected_samples` is 0, yet the model is "ready".
- Why it matters: the requirements say missing evidence must produce a waiting state. Earlier CandleCast models
  tested at about 51% direction accuracy, with no edge.
- Fix: add a `no_evidence` status and wait unless the untouched validation block shows enough selected samples
  (for example ≥ 30), a positive mean net return after costs, and a hit rate above the base positive rate. Keep
  the threshold fixed: don't tune it on the same validation block. Show the reason on the dashboard.

### BUG-1 / BUG-1b (High): unknown contract units become "1"
- `app/auto_market_worker.py:98-99`: a derivative row with no lot-size column gets `lot_size=1`,
  `price_multiplier=1.0`, `tradable=True` (`test_bug1b_derivative_without_lot_size_is_not_tradable`).
  `auto_trader.universe()` keeps such rows, because only `price_multiplier` is checked (`auto_trader.py:244`).
- `app/auto_model.py:441` and `allocate()` (`:296`, `:301`) also default to lot 1 and multiplier 1 when metadata is
  missing. `test_bug1_replay_without_contract_metadata_must_not_buy_derivatives` shows 18 buys of `nse_fo` /
  `mcx_fo` instruments with no metadata. `run_training()` does pass metadata today, so this second path is latent.
- Fix: for `*_fo` segments, a missing or invalid lot makes the row non-tradable, with a note. In `allocate()`,
  require an explicit `lot_size` and `price_multiplier` for any non-`_cm` identifier.

### BUG-8 (Medium-High): pressing Stop during a scan can be undone
- `app/auto_trader.py:428-432`: `scan()` reads the session, calls `roll_day()`, then saves the whole session
  without `BEGIN IMMEDIATE`. A Stop committed in that gap is overwritten back to `running`, and the scan goes on
  to open trades. The window is small, but the effect is serious.
- Reproduction: `test_bug8_stop_during_scan_is_not_overwritten` (state is `running` after Stop).
- Fix: do that read-modify-write inside `BEGIN IMMEDIATE`. Better, update only the day fields
  (`day`, `day_equity`, `daily_stopped`), and only when the day changed. Never save `state` from an old copy.

### BUG-2 (Medium): replay doesn't follow the live rules, so its results don't describe live behaviour
- Live: no new non-swing entry from 15:00 IST (`auto_trader.py:375`), and an end-of-day exit at 15:20
  (`:323`). Replay (`auto_model.py:400-475`) has neither. It opens intraday entries at 15:00 and 15:15 and keeps
  them overnight.
- Reproduction: `test_bug2_intraday_replay_finishes_flat`, which ends with 2 open positions.
- Fix: pass the session rules into `replay()`: the entry cut-off, the end-of-day exit at the first available
  candle open at or after 15:20, and the same 4-position cap.

### BUG-9 (Medium): a history download that stopped part-way is cached as complete
- `app/auto_market.py:199-200` saves `ok`, `from_date` and `to_date` for the requested range even when the worker
  hit an error and returned only part of it (the worker sets `ok = bool(output)`). `auto_trader.get_series()`
  (`:258`) then treats the range as covered and never fetches the missing part again.
- Reproduction: `test_bug9_partial_history_download_is_not_cached_as_complete` (1 provider call instead of 2).
- Fix: save the first and last candle dates actually received. Mark a range covered only when there were no
  errors.

### BUG-6 (Low-Medium): news shows "current" when one feed failed
- `app/auto_context.py:78`. Reproduction: `test_bug6_partial_news_failure_is_not_reported_as_current`.
- Fix: return `limited` whenever `errors` is not empty, and name the failed source.

### BUG-7 (Low): ordinary Kotak errors are reported as "rate limit reached"
- `app/auto_market_worker.py:197` treats any response with a `rateLimit` key as a rate limit. The SDK
  (`neo_api_client/services/historical_data.py`) adds `rateLimit` to every response that carries rate-limit
  headers. Reproduction: `test_bug7_non_429_error_is_not_reported_as_rate_limit`.
- Fix: report a rate limit only for status 429, or when the remaining-requests header is 0.

### BUG-4 (Low, latent): the model doesn't record its candle interval
- `predict()` accepts daily candles for a 15-minute model (`test_bug4_prediction_rejects_candles_of_another_interval`).
  Current callers use the same series for training and prediction, so nothing breaks today. Store `interval` in
  the model and check the candle spacing in `predict()`.

## Decided: keep Anthropic Claude Opus (user, 2026-11-28 14:20 IST)

The user chose Option B below: the auto-trader review keeps using Anthropic Opus through the Claude Code login.
No code change is needed. The note is kept for context.

**The review uses your Anthropic Claude login.** `auto_context.review_candidates()` calls
`review_workers.review("claude", …)` (`app/auto_context.py:143`), which runs `claude -p --model opus` through
the Claude Code login. `claude_status()` (`:93`) checks for that same program. The saved project rule
(2026-10-29) says CandleCast must not use the Anthropic Claude login without asking you first; agy models (Google
AI Pro) are fine. The review is on by default and scans run every 5 minutes, so this could mean dozens of Opus
calls per market day. Codex reports that one call has already timed out (the limit is 90 s).
- Option A: switch to `review_workers.review("sonnet", …)`, which is Claude Sonnet through agy (Google AI Pro),
  the same path the hourly reviews already use.
- Option B: keep Anthropic Opus, but only with your explicit approval.

## Suspected issues and design gaps (not proven by a test)

1. **Options pick illiquid contracts.** `auto_trader.universe()` (`:240`) takes the first 1,000 option rows in
   alphabetical order, then the first 8. These are not the most-traded contracts, so the Options style will
   mostly wait or score illiquid strikes. Rank by turnover/open interest from fresh quotes, or limit options to
   near-the-money contracts on a few indices.
2. **Replaying today is called "complete".** `_day()` allows today, and `AutoTraining.tsx:20` defaults the date to
   today, so a day still in progress is replayed and labelled complete. Default to the last completed trading day,
   and block today until the session closes.
3. **One flat cost for everything.** `COST_BPS = 20` (0.20% round trip) for every segment. With a ₹10,000
   account, fixed per-order charges on options and futures can be a large share of a small trade. Not checked
   against a tariff. `app/paper.py:143` (`order_charges`) already models charges per contract and could be
   extended for each segment.
4. **Reserve shown as spendable.** "Money kept aside: Available for another opportunity" (`AutoTrading.tsx:69`)
   and "Cash kept aside" (`TradingFlow.tsx:39`) include the 20% reserve, which can't be spent. The requirement
   says the flow should separate invested money from the reserve. Show "Required reserve (20%)" and "Free cash"
   as separate lines.
5. **Corporate actions.** `auto_market.history()` stores candles with `INSERT OR IGNORE`, so a corrected candle
   never replaces the old one, and nothing detects splits or bonuses. A split day becomes a fake −50% move in the
   features and labels. Add a check for large overnight gaps, or a list of corporate actions.
6. **Live Kotak shapes not confirmed.** The quote format of `lstup_time` and the value of the `exchange` field are
   unknown. If either differs, every quote is treated as stale or dropped. That is safe (no trades), but the
   dashboard only says "quotes unavailable". Check this once with a logged-in session.
7. **MCX closing time.** `session_open()` (`auto_market_worker.py:120`) ends MCX at 23:30, but from November to
   March MCX non-agri trades until 23:55. Commodities are blocked anyway today.
8. **Silent skip.** In `open_candidates()`, an allocation dropped by the second risk/cash check (`auto_trader.py:387`)
   is left out of `skipped` without a reason, and skipped rows are named by instrument id instead of name
   (`:407`).

## Files written by Claude
- `docs/CLAUDE-auto-trader-findings.md` (this report)
- `tests/test_auto_claude_review.py`
- `docs/HANDOFF-auto-trader-review.md` (claim note)
