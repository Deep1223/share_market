# Automatic paper trading handoff

This feature is a virtual-money simulator. It has no order, funds, transfer, or broker-login execution path. Start creates a separate persistent paper session; it never deposits money. Existing paper/broker modules and their settings are preserved.

## Pages

- `/auto-trade`: amount, seven trading styles, Nifty 50 and Sensex reference cards, automatic decisions, portfolio and finished trades. The modal shows allocations, reasons, news and Claude's review.
- `/model-training`: train before an IST date, then replay the selected day chronologically. Current Claude knowledge and later news are excluded. Partial downloads and missing replay instruments are reported.
- `/trading-flow`: decision-process tree and actual current allocations, required reserve, free cash and results.

Website copy is English. Extra details expand on demand. Pages were checked at desktop and mobile widths, including keyboard dismissal of dialogs and virtual Start/Stop.

## Scope and limits

- Search covers the downloaded Kotak catalogue. The initial discovery scan is deliberately bounded: eight cash-stock instruments per stock style, nearest-expiry Nifty/Sensex option contracts around the reference level, and index futures. It does not predict every listed instrument simultaneously.
- NSE USD/INR, EUR/INR and GBP/INR futures are supported only when the catalogue verifies a one-contract lot and 1,000-unit quote multiplier. Full notional funding is required; no margin/leverage is assumed. Other FX conversions and commodity units remain gated. Kotak MCX historical candles are unavailable.
- New entries require a recent exchange timestamp and an open-session estimate. A received response alone is not proof of a current exchange price. Index responses with missing/invalid exchange timestamps are reference levels only.
- Whole lots, a 20% cash reserve, 25% maximum instrument allocation, four simultaneous holdings, 1% planned portfolio stop risk, and a 2% daily stop apply. Price gaps can exceed planned losses.
- Costs currently assume 20 basis points round trip, including fees and execution differences. This is an explicit research assumption, not the user's verified Kotak tariff; fixed order fees and segment-specific taxes need a further cost-model revision before relying on small-contract results.
- Historical prices and current catalogue membership are not verified for corporate actions or delisted-company coverage. A single successful date is not evidence of a profitable strategy.
- Numerical models are fitted even when they have no validated edge, so they can be studied in replay. Automatic entries additionally require accuracy above a majority baseline, at least 30 qualifying validation samples, and positive average after-cost selected return. These checks are minimum evidence gates, not a promised success rate.
- Claude reviews use the local, explicitly authorized Claude CLI with tools disabled. It receives only a bounded market/news snapshot; credentials are excluded. A failed or invalid required review causes new entries to wait. The user explicitly authorized this login/provider in the conversation; the older project preference quoted by the review does not require asking again.
- Public BBC/ET headlines are a partial news sample, not a complete event calendar. Publication and first-observed timestamps are retained. Any feed failure produces a limited/unavailable status.

## Persistence and scheduling

`auto_trader.db` lives in the configured `CANDLECAST_MARKET_DIR` (normally the user's local CandleCast data folder). `market_*` tables hold catalogue/quotes/history; `auto_*` tables hold sessions, holdings, decisions, models, tests and timestamped news. All model artifacts are JSON. Existing sessions/history are retained.

The ordinary server starts a position monitor once per minute and requests a new scan approximately every five minutes for a running session. A renewable SQLite lease serializes expensive jobs across processes. Short immediate transactions protect portfolio state. Stop is durable during a slow data/Claude call; exits wait for fresh prices. The app must remain running and connected for monitoring.

## Independent review integration

Claude's original report is `docs/CLAUDE-auto-trader-findings.md`. Its nine expected-failure cases were converted to regression checks after fixes: unknown contract units, intraday day-end exits, validation readiness, mismatched candle intervals, partial news status, rate-limit classification, Stop/scan race, and incomplete-history caching. The Stop test uses an actual concurrent thread; a same-thread nested writer would deadlock once the transaction is correctly protected. Derivative test fixtures now supply an explicit verified multiplier.

Actual Kotak catalogue, stock quotes, stock history, both index quotes and Nifty history were read successfully. The first 27 November test produced no trades; its approximately 80.8% classifier accuracy was below its approximately 81.0% majority baseline. That is not a demonstrated trading edge. The revised dashboard shows the baseline and the engine refuses such a model for automatic entries.

## Local operation

Use the existing `start.bat` launcher. If an older server is already running, restart that specific CandleCast server before expecting new Python routes. The built frontend is in `web/dist`. No real session is automatically created by installation; the user presses Start for virtual practice.

Final focused validation: 104 tests passed as a suite; one additional legacy-cache retry regression passed separately (105 total), TypeScript checking passed, and the production build passed. The three local pages returned HTTP 200; an unauthenticated automatic-trading API request returned HTTP 401. Browser measurements and virtual Start/Stop results are in `docs/auto-trader-validation.json`.

Focused checks:

```powershell
.venv\Scripts\python.exe -m unittest tests.test_auto_trader_api tests.test_auto_trader tests.test_auto_context tests.test_auto_market tests.test_auto_model tests.test_auto_claude_review tests.test_paper_practice tests.test_paper_risk -v
```

From `web`, use `node_modules\.bin\tsc.cmd --noEmit -p tsconfig.json` and `node_modules\.bin\vite.cmd build`.

Data-format references: [Kotak instruments](https://github.com/Kotak-Neo/Kotak-Neo/blob/main/docs/market-data-apis/instruments.md), [Kotak quotes and index names](https://github.com/Kotak-Neo/Kotak-Neo/blob/main/docs/market-data-apis/quotes.md), [NSE INR currency contract units](https://www.nseindia.com/static/products-services/currency-derivatives-contract-specification-inr).

The initial v2 replay was explicitly marked partial (3 of 8 instruments had selected-day candles) and was ineligible for automatic entries. A further fix forces legacy partial cache records to retry even when an older version incorrectly stored their `ok` flag as true.
