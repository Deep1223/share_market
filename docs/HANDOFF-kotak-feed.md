# Handoff: Kotak Neo market-depth adapter (Claude), 2026-11-28 IST

Status: DONE, files released. Full backend suite 259 tests OK (11 new in tests/test_kotak_feed.py), `tsc` clean,
`web/dist` rebuilt, server and research worker restarted 10:27 IST (one supervisor).

User request: "kotak ka feed adapter bana do" — MCX gold depth from the user's Kotak Neo account into the depth
collector of `docs/HANDOFF-mcx-depth.md`.

## Design
- The official SDK `kotakneoapi` (3.0.13) requires pandas < 3; the app runs pandas 3.1. So the SDK lives in its own
  environment `.venv-kotak` (gitignored; `setup_kotak.bat`, `requirements-kotak.txt`) and runs as a child process:
  `app/kotak_worker.py`. It imports only standard-library app modules (`kotak_feed`, `tick_store`, `days`, `config`).
- `app/mcx_feed.py`: when Kotak details are saved, the Kotak worker is the source during 08:55-23:59 IST weekdays;
  otherwise OpenAlgo. One writer per contract: an OpenAlgo session yields as soon as Kotak is configured.
  `KotakProcess` holds the worker's stdin; closing it (or the parent dying) stops the worker. Exit codes are written to
  the outbound audit (`kotak` / `market_feed`); restarts back off 5-300 s.
- `app/kotak_worker.py`: TOTP login + MPIN validate, `search_scrip(mcx_fo, base, FUT)` for GOLD / GOLDM /
  GOLDPETAL, front month at least 3 days from expiry, `subscribe_full_depth` (falls back to `subscribe_depth`),
  every `SFeedScrip` filed via tick_store under `GOLDM03DEC26FUT`-style names (same as the OpenAlgo route).
  Status: `data/ticks/status-kotak.json`, mirrored into `status-mcx.json`; log `data/ticks/kotak-worker.log`.
  Market data only: no order, position or funds call. `--test` logs in, prints the chosen contracts, exits.
- `app/kotak_feed.py`: credentials (consumer key, mobile, UCC, MPIN, TOTP secret) encrypted with Windows DPAPI for
  this Windows user in `%APPDATA%/candlecast/kotak.dat`; RFC 6238 TOTP; errors scrubbed of every saved value.
- API (sign-in required; changes owner-only): `GET /api/kotak` (hints only), `POST /api/kotak`, `POST /api/kotak/test`,
  `POST /api/kotak/forget`. Settings → Broker connection has a "Kotak Neo" card.
- `app/depth_research.py` reads Kotak's shape (`buy`/`sell`, `last_traded_price`, `volume_traded_today`).

## Not verified (no live Kotak session was available)
The exact contents of MCX full-depth messages (levels per side), the `pExpiryDate` format of MCX rows, whether
`pSymbol` is the WebSocket token for MCX, and whether Kotak's feed access needs the email request to
ks.apihelp@kotak.com for this account. The raw messages are stored unchanged, so features can be rebuilt.
Kotak's historical-data API does not cover `mcx_fo`; MT5 stays the source of gold history.
