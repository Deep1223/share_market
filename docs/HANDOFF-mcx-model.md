# Handoff: separate MCX gold model (Claude), 2026-11-28 IST

Status: DONE, files released. Full backend suite 283 tests OK (6 new in tests/test_mcx_model.py; tests/test_mcx_feed.py
now isolates the owner's real Kotak file). `tsc` clean. Research worker restarted 11:5x IST (feed: waiting_market,
source kotak).

**Update 13:06 IST (owner asked):** `web/dist` rebuilt (tsc clean, no file changed in the 15 minutes before) and
the server restarted; `/healthz` ok, `/api/depth/model` mounted. One supervisor, one worker, one server.

User request: "ok dono rakho, mcx gold ka alag model banao" (keep MT5 for training/24 h/EURUSD/GBPUSD; Kotak for MCX).

## What exists
- `app/mcx_candles.py`: 15m / 1h candles per contract from the Kotak depth files: mid-price OHLC, exchange volume
  (day-cumulative differences), open interest, book imbalance/pressure, spread. Finished days cached once in
  `data/ticks/derived/<BASE>/<date>-<interval>.csv`. MT5 XAUUSD 15m closes read-only for spot context.
- `app/mcx_model.py`: features = the Chart Model's candle features + MCX features (OI change, real-volume ratio,
  imbalance, pressure, spread) + spot (same-bar and 1h spot move, MCX premium z-score). Per contract (no roll or
  overnight crossing). Ridge logistic, walk-forward by day. Stages collecting < 20 usable days, preliminary 20-39,
  final 40+. Nightly (mcx_feed, after MCX closes): walk-forward report `data/ticks/reports/mcx-model.json`, refit
  `data/ticks/models/mcx-<BASE>-<interval>.json`. From preliminary on, a shadow forecast per closed bar
  (90 s after each 15-minute boundary) to `data/ticks/forecasts/mcx-<interval>.jsonl`, scored the next night.
  Nothing trades.
- `GET /api/depth/model`; Prediction Lab panel "MCX gold model (shadow)".
