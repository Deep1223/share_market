# Handoff: MCX gold live depth feed + file storage + delayed test (Claude), 2026-11-28 IST

Status: DONE, files released. Full backend suite 248 tests OK (10 new in tests/test_mcx_feed.py), `tsc` clean,
`web/dist` rebuilt. Server and research worker restarted 09:51 IST on the new code; `/healthz` ok; the duplicate
older supervisor (pid 11052, from 2026-11-27 23:15) was stopped so one supervisor owns the worker again.

User request: "MCX gold ka live feed aur storage banao ... Ye flow k sath pura plan implement kar do". Flow:
1. live feed + storage now, 2. features + test after 4-8 weeks of data, 3. fast orders last, only if the test proves
an edge after costs. Storage: files inside the project, not a DB; no 10 GB limit.

## What runs
- `app/mcx_feed.py` (thread `mcx_depth` inside the research worker, `autopilot.run`): weekdays 08:55-23:59 IST it
  connects to OpenAlgo's WebSocket (`ws://<host>:8765`, or `wss://<domain>/ws` for an https host,
  `CANDLECAST_OPENALGO_WS` overrides), authenticates with the Settings API key, subscribes `Depth` (5 levels) for the
  front-month GOLD, GOLDM and GOLDPETAL (`broker.contract`, roll 3 days), and files every snapshot. Reconnects with
  5-300 s backoff; reconnects if no snapshot for 120 s. Status: `data/ticks/status-mcx.json`.
- `app/tick_store.py`: `G:\candlecast\data\ticks\mcx\<SYMBOL>\<YYYY-MM-DD IST>\<HH>.jsonl`, gzipped to `<HH>.jsonl.gz`
  when the hour ends; one line per snapshot with local receipt ms and the feed's data verbatim. Gitignored
  (`data/ticks/`). The API key is never written.
- `app/depth_research.py`: after MCX closes each day it rebuilds 1-minute features (top/5-level book imbalance, total
  buy/sell pressure, tick-rule signed volume over 1 and 5 minutes, 5-minute move) and writes
  `data/ticks/reports/depth-test.json`. Stages: `collecting` (< 20 days with 240+ minutes), `preliminary` (20-39),
  `final` (40+). Predeclared test: walk-forward ridge logistic per contract and horizon (5/15/60 min), trades at
  p >= 0.55 / <= 0.45, costs = median observed spread + Zerodha round-trip charges, day-block bootstrap, Bonferroni,
  300+ trades, both halves positive.
- Fast orders: only a gate (`depth_research.gate`). It opens only at `final` with a passed test. No order code was
  written: building the fast order path is step 3, after a proven edge.
- `GET /api/depth` (sign-in required) and the "MCX gold order book" panel on the Prediction Lab page.

## Needed from the user before data arrives (state now: `not_configured`)
OpenAlgo running with a broker that streams MCX depth (MCX segment active), its WebSocket server on 8765, the broker
logged in each trading day, and the OpenAlgo address + API key saved in Settings → Broker.

## Not verified
The raw Depth frame keys inside each level (`price`, `quantity`, `orders`) and `total_buy_quantity` /
`total_sell_quantity` are not stated in OpenAlgo's docs; the parser also accepts the REST `bids`/`asks` shape and
the raw frames are stored unchanged, so features can be rebuilt if the shape differs.
