# Automatic paper trading handoff

This feature is a virtual-money simulator. It has no order, funds, transfer, or broker-login execution path. Start creates a separate persistent paper session; it never deposits money. Existing paper/broker modules and their settings are preserved.

## Pages

- `/auto-trade`: amount, seven trading styles, Nifty 50 and Sensex reference cards, automatic decisions, portfolio and finished trades. The decision modal shows allocations, reasons, news and Claude's review. **View checks & settings** opens catalogue/model coverage, editable product charges and the dated event calendar.
- `/model-training`: single-date training/replay or a frozen experiment over 2–20 weekdays. Every model trains before its own test date. Reused dates, incomplete data, losing dates, costs, open positions and the cash baseline are shown. Current Claude knowledge and later news are excluded.
- `/trading-flow`: decision-process tree and actual current allocations, required reserve, free cash and results.

Website copy is English. Extra details expand on demand. Pages were checked at desktop and mobile widths, including keyboard dismissal of dialogs and virtual Start/Stop.

The final local check found 2,427 eligible NSE cash equities in the installed catalogue. The main server on `http://127.0.0.1:8000` exposes the new costs, calendar and multi-date evaluation routes. The user's session was stopped with zero open positions; validation did not start it. Catalogue counts are provider-specific and are not a count of all unique shares in India.

## Scope and limits

- Search covers the downloaded Kotak catalogue. Cash quote screening now queues **all eligible NSE equities**, in resumable batches of 50 (at most 500 per cycle). Numerical history checks rotate through separate 64-instrument batches per stock style. Counts distinguish catalogue size, quotes received/fresh/missing and instruments considered for model checks. There is no claim that all shares are predicted simultaneously. Historical experiments use an explicit sample of up to 64 current catalogue stocks, selected alphabetically rather than by today's turnover.
- NSE USD/INR, EUR/INR and GBP/INR futures are supported only when the catalogue verifies a one-contract lot and 1,000-unit quote multiplier. Full notional funding is required; no margin/leverage is assumed. Other FX conversions and commodity units remain gated. Kotak MCX historical candles are unavailable.
- New entries require recent exchange/receipt timestamps, an open market, verified session coverage, usable opposing bid/ask depth and known quantity units. NSE cash/F&O ordinary-session holidays for 2026 are recorded from official circulars, including the January 15 addition. Other segment/year calendars remain unverified and gate entries. Derivative depth quantity units also remain unverified; catalogue lot sizes alone do not establish their interpretation. Index responses with invalid exchange timestamps remain reference-only.
- Whole lots, a 20% cash reserve, 25% maximum instrument allocation, four simultaneous holdings, 1% planned portfolio stop risk, and a 2% daily stop apply. Price gaps can exceed planned losses.
- The user's Kotak plan is **unconfirmed**. Default charges are an explicit 20-bps round-trip estimate, plus the observed spread and 5-bps adverse slippage per fill. Product tariffs can specify brokerage, caps, exchange/SEBI charges, side-specific STT/CTT, stamp duty, GST and depository charges. The supported formula must match the owner's actual tariff; there is no automatic tariff verification. A profile is snapshotted per session/test. Dates before its effective date and missing products fall back to clearly labelled estimates.
- Paper fills consume at most 10% of displayed opposing quantity, in whole lots. Partial entry remainders are cancelled; partial exits remain pending. The same depth timestamp cannot be consumed twice for an exit. Quantity is resized against actual simulated charges, cash reserve and shared risk. Historical fills use prior completed candle volume (1% cap) and adverse slippage as a proxy; historical order-book execution is not reconstructed.
- `auto_rules.py` defines the common holding rule. Swing labels, replay and the running simulator use five completed hourly candles, excluding truncated final-session candles. Missing data/closures never count as elapsed holding bars. A single-day test may end with an open holding; batch swing tests can use five following calendar days for exits, with entries only on the original date.
- History validation rejects invalid OHLCV, overlaps/conflicting duplicates and post-expiry bars, flags gaps/missing ordinary sessions and unexplained large jumps, and separates training windows at known corporate-action boundaries. Official NSE action snapshots preserve first observation; later knowledge is excluded from earlier tests. Changed provider candle versions are retained separately and quarantine that history. Adjusted total-return prices, a complete delisted-stock universe and missing expired-contract data are **not** fabricated. These remain limits on economic conclusions.
- Numerical models are fitted for exploratory replay even without a validated edge. Automatic entries require accuracy above a majority baseline, at least 30 non-overlapping selected validation samples and a positive mean after-cost return among them. Ordinary overlapping diagnostics remain labelled as such. Label costs remain a 20-bps proxy; detailed replay tariffs do not retroactively change the learning target. These are minimum evidence checks, not a promised success rate.
- Claude reviews use the local, explicitly authorized Claude CLI with tools disabled. It receives only a bounded market/news snapshot; credentials are excluded. A failed or invalid required review causes new entries to wait. The user explicitly authorized this login/provider in the conversation; the older project preference quoted by the review does not require asking again.
- Public BBC/ET headlines remain a partial news sample. A separate calendar now reads official NSE company events, the RBI 2026–27 policy schedule and BLS US releases, and supports CSV/ICS imports. Events preserve source, time/all-day uncertainty and first observation; revisions retain as-of snapshots. Timed events pause new entries from one hour before to 30 minutes after; all-day events pause the relevant date. Missing/stale NSE company coverage blocks stock entries. The calendar explicitly remains partial: it does not cover every country, company or unscheduled announcement. The fixed RBI schedule does not establish exact announcement times or later rescheduling.

## Persistence and scheduling

`auto_trader.db` lives in the configured `CANDLECAST_MARKET_DIR` (normally the user's local CandleCast data folder). `market_*` tables hold catalogue/quotes/history; `auto_*` tables hold sessions, holdings, decisions, models, tests and timestamped news. All model artifacts are JSON. Existing sessions/history are retained.

The ordinary server starts a position monitor once per minute and requests a new scan approximately every five minutes for a running session. A renewable SQLite lease serializes expensive jobs across processes. Short immediate transactions protect portfolio state. Stop is durable during a slow data/Claude call; exits wait for fresh prices. The app must remain running and connected for monitoring.

Local and existing-configured cloud database backup lists now include `auto_trader.db`. SQLite backup snapshots preserve WAL transactions; restore drills verify hashes, integrity and row counts. Restored copies stop sessions, clear copied worker leases and mark unfinished jobs interrupted while preserving cash/holdings/history. Cloud uploads have not been enabled or triggered by this work. `tools/verify_auto_backup.py` creates a dedicated auto-database archive and performs an isolated restore test; it never replaces live files.

Failure tests cover no depth/stale quotes, unavailable feeds, partial exits and repeated snapshots, restart persistence/duplicate guards, holiday closures, calendar outages, unknown contract units and restored leases. Dashboard alerts show stale holdings and delayed monitor heartbeat. These controlled tests do not replace a full open-market session on the user's feed.

## Independent review integration

Claude's original report is `docs/CLAUDE-auto-trader-findings.md`. Its nine expected-failure cases were converted to regression checks after fixes: unknown contract units, intraday day-end exits, validation readiness, mismatched candle intervals, partial news status, rate-limit classification, Stop/scan race, and incomplete-history caching. The Stop test uses an actual concurrent thread; a same-thread nested writer would deadlock once the transaction is correctly protected. Derivative test fixtures now supply an explicit verified multiplier.

Actual Kotak catalogue, stock quotes, stock history, both index quotes and Nifty history were read successfully. The first 27 November test produced no trades; its approximately 80.8% classifier accuracy was below its approximately 81.0% majority baseline. That is not a demonstrated trading edge. The revised dashboard shows the baseline and the engine refuses such a model for automatic entries.

## Local operation

Use the existing `start.bat` launcher. If an older server is already running, restart that specific CandleCast server before expecting new Python routes. The built frontend is in `web/dist`. No real session is automatically created by installation; the user presses Start for virtual practice.

Hardening validation: 136 focused paper/model/API/data/recovery tests passed, plus 16 existing MCX tests (152 total). TypeScript and production build passed. Desktop 1440px and mobile 390px checks covered the three pages, dialogs, cost saving, keyboard dismissal and an actual multi-date fixture job without horizontal overflow or JavaScript errors. See `docs/auto-hardening-ui-validation.json`; earlier virtual Start/Stop checks remain in `docs/auto-trader-validation.json`.

A read-only three-date check on cached AXISBANK, APOLLOHOSP and BEL data for 18–20 November 2026 completed with zero trades and zero P/L. All three fitted models were ineligible for automatic entries. This validates the processing path, not profitability; see `docs/auto-hardening-cached-dates.json`. An actual 135-MB auto database snapshot was compressed to a verified approximately 14-MB archive, restored into a temporary directory, and checked with automation stopped in the restored copy. The live database was not restored or reset.

Focused checks:

```powershell
.venv\Scripts\python.exe -m unittest tests.test_auto_hardening tests.test_auto_trader_api tests.test_auto_trader tests.test_auto_context tests.test_auto_market tests.test_auto_model tests.test_auto_claude_review tests.test_paper_practice tests.test_paper_risk
.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_mcx*.py'
```

From `web`, use `node_modules\.bin\tsc.cmd --noEmit -p tsconfig.json` and `node_modules\.bin\vite.cmd build`.

Data-format references: [Kotak instruments](https://github.com/Kotak-Neo/Kotak-Neo/blob/main/docs/market-data-apis/instruments.md), [Kotak quotes and index names](https://github.com/Kotak-Neo/Kotak-Neo/blob/main/docs/market-data-apis/quotes.md), [NSE INR currency contract units](https://www.nseindia.com/static/products-services/currency-derivatives-contract-specification-inr).

Calendar/plan references: [Kotak pricing](https://www.kotakneo.com/pricing/), [NSE company event calendar](https://www.nseindia.com/companies-listing/corporate-filings-event-calendar), [NSE corporate actions](https://www.nseindia.com/companies-listing/corporate-filings-actions), [BLS calendar subscription](https://www.bls.gov/help/hlpiCAL.htm), [RBI 2026–27 policy schedule](https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=62422), [NSE cash holidays](https://archives.nseindia.com/content/circulars/CMTR71775.pdf), [NSE F&O holidays](https://nsearchives.nseindia.com/content/circulars/FAOP71777.pdf). Public-source checks received 29 upcoming events across the configured calendar and 180 action records in the November window; those are response counts, not a claim of complete market coverage.

The initial v2 replay was explicitly marked partial (3 of 8 instruments had selected-day candles) and was ineligible for automatic entries. A further fix forces legacy partial cache records to retry even when an older version incorrectly stored their `ok` flag as true.
