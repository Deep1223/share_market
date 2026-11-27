# AI review (1h trades)

Since 2026-11-27 the 1h model can request independent Claude Opus and Codex reviews through the locally installed,
signed-in clients. With the header's **AI review** switch on, a simulated trade needs two on-time TAKE votes and
valid market checks. Code: `app/ai_review.py` and `app/review_workers.py`. These reviews place no broker orders.

## Flow

1. Each hourly close, the frozen trade filter (`app/trade_filter.py`) scores the pairs. The shadow journal
   (`app/trade_shadow.py`) records the decision and the model's own checks: price receipt, fresh quote, calendar, and
   cost against the predicted range.
2. Each selected call becomes a review prompt. A call is also reviewed when its only blocker is that the app could not
   verify the economic calendar, which happens while the MT5 calendar bridge is not attached. Such reviews are for
   observation: the prompt requires WAIT, and even two TAKE replies cannot override the missing calendar evidence.
3. The prompt contains data up to the decision only:
   - the last 24 hourly bars, the last 10 days (09:30 IST days) and the indicators;
   - the model's direction probability and selection score, with the record of its calls that had resolved by then;
   - the expected range, the 80% band, the costs, and available MT5 quote and calendar evidence.
4. The server sends the same frozen prompt to both clients in separate temporary directories. The clients use the
   supplied evidence only, with external tools and web access disabled. Each automatic attempt has a maximum timeout
   of 120 seconds, bounded by the review's 15-minute deadline. Provider failures are shown in the drawer; an automatic
   attempt is not retried. A missing vote can also be submitted manually from that provider before the deadline.
5. The first timely reply per provider is saved. Both must say TAKE; disagreement, a late response or a missing
   response leaves the combined strategy in cash. Turning the switch off closes pending reviews and queued jobs.
   Turning it back on does not reopen them. Reviews already decided remain available for scoring.
6. After the next bar closes, four versions are scored from recorded bid/ask quotes on the same opportunities:
   - the model alone, entered at its call;
   - Claude alone, entered after its approval;
   - Codex alone, entered after its approval;
   - both approvals, entered after the later approval.

All four versions respect the model's market checks. A skipped opportunity earns zero. A taken trade with missing
entry or exit quotes remains unpriced; the comparison shows available results and total opportunities separately.
The results include the spread and configured slippage/commission assumptions. Provider fees are excluded.

Switch off: no reviews are requested, and the Final Prediction uses only the two models' average. It skips the AI
Analyst. The setting is stored in `trading.db` meta `ai_review`.

Tables (memory.db): `ai_reviews` holds one row per call, with the prompt and its SHA-256; `ai_review_replies` holds
accepted votes; `ai_review_jobs` holds automatic attempt statuses; `ai_review_comparisons` holds the four scored
variants. Existing reviews created under the earlier manual policy retain their original decision rules.

## Replay of a past day

```powershell
.\.venv\Scripts\python.exe -m app.ai_review --replay 2026-11-25 [--replies replies.json]
```

The replay uses the trade filter's saved predictions. That model was fitted before 2024 and its threshold was set on
2024 data. Each run proceeds in this order:

1. Write the prompts to `models/ai_review/replays/<day>/packs/`, with hashes in `packs.json`.
2. Read the outcomes: the close-to-close return of the next hourly bar, minus the assumed cost.
3. Apply the AI's decisions from `--replies`, if given.

The money accounting has no leverage: the trades of one hour share the capital. Replay prompts carry no news, because
web access is off. A replay therefore tests only the chart part of the review. Live records are not touched.

To compare an existing Claude reply archive with cached Codex votes:

```powershell
.\.venv\Scripts\python.exe -m app.dual_review_replay 2026-11-25
```

Add `--ask-codex` to request missing Codex votes. Forecast checksums, packet keys, prompt hashes and cached vote
hashes are checked before requests. Saved votes are reused. Missing votes skip the trade. The outputs are
`dual-summary.json` and `dual-hourly.csv` alongside the original replay. These are retrospective reviews using
hourly bid closes and estimated costs, not executions observed at the time.

## 25 Nov 2026 (first replay)

- Day covered: decisions from 05:30 to 23:30 IST, 19 hours. The rollover and post-gap hours had no model input.
- The model picked every gold hour (19 trades, 17 of them BUY) and no EURUSD or GBPUSD trade.
- Model alone: ₹1,000 became ₹951.89 (7 of 19 right).
- With hindsight, choosing the best pair and the right side every hour without leverage, the day could reach at most
  ₹1,093.27 (₹1,087.30 after costs). ₹1,100 was not reachable without leverage, even with perfect knowledge.
- No AI review or AI Analyst answer was saved at the time: 0 of each.
- Blind AI review replay: a fresh Claude Opus 5.5 session reviewed the 19 prompts one at a time. It used no web and saw
  no later data. Its knowledge ends before November 2026. Results are in `report.json` and `trades.csv` in the replay
  folder.

The completed dual-provider replay has 19 Claude votes and 19 Codex votes. Both chose WAIT for every selected call:
the model made 19 trades and ended at INR 951.89 from INR 1,000; Claude, Codex and both approvals each made no trades
and retained INR 1,000. This one-day retrospective comparison does not establish prospective performance.
