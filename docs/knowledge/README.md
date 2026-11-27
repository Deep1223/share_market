# CandleCast knowledge

Researched lessons for the AI Analyst and for the models, one file per subject, each as deep as its headings go (a
`#` heading is depth 1, `##` depth 2, and so on). Every fact carries the link it came from; anything that could not be
confirmed says so. Subjects the models can use also end with a CandleCast experiment: what was tried on our own data
and what it showed.

Load into the lessons database (the AI Analyst quotes from it): `python -m app.lessons_db import`

The plan behind this list: [docs/prediction-roadmap.md](../prediction-roadmap.md).

## A. Knowledge the models learn

| # | Subject | File | Status |
|---|---|---|---|
| A1 | The question: take-profit before stop-loss (labeling) | [01-target.md](01-target.md) | ✅ researched + tested |
| A2 | Higher-timeframe trend | [02-multi-timeframe.md](02-multi-timeframe.md) | ✅ researched + tested (same sign in two tests, not significant alone; lab candidate) |
| A3 | Market sessions (Asia, London, New York, gold fix) | [03-sessions.md](03-sessions.md) | ✅ researched + tested (features not adopted; rollover rule adopted) |
| A4 | Economic calendar (NFP, CPI, central banks) | [04-economic-calendar.md](04-economic-calendar.md) | 📖 researched; test waits for the MT5 calendar export |
| A5 | Volatility and market regime | [05-volatility-regime.md](05-volatility-regime.md) | ✅ researched + tested (vol predictable; regime features not adopted) |
| A6 | Momentum over weeks and months; carry | [06-momentum-carry.md](06-momentum-carry.md) | ✅ researched + tested (no edge beyond each market's trend; daily ML model worse than coin flip) |
| A7 | Round numbers | [07-round-numbers.md](07-round-numbers.md) | ✅ researched + tested (small "magnet" effect in FX; features not adopted) |
| A8 | Dollar strength (DXY) | [08-dollar-index.md](08-dollar-index.md) | ✅ researched + tested (no edge; found gold bars 1 h late in 2011–2014) |
| A9 | Silver and stock indices | [09-intermarket.md](09-intermarket.md) | ✅ researched + tested (no edge; month-end rebalancing trade lost) |
| A10 | Interest rates and bond yields | [10-rates-yields.md](10-rates-yields.md) | ✅ researched + tested with FRED (no edge hourly or daily) |
| A11 | Positioning: CFTC Commitments of Traders | [11-cot.md](11-cot.md) | 📖 researched; weekly outside feed |
| A12 | Tick data and spread | [12-ticks-spread.md](12-ticks-spread.md) | 📖 researched; demo feed lacks spreads |
| A13 | News sentiment | [13-news-sentiment.md](13-news-sentiment.md) | 📖 researched; no automatic live-news input yet |

## B. Knowledge for the trader

| # | Subject | File | Status |
|---|---|---|---|
| B1 | Risk management (size, stops, daily loss) | [14-risk-management.md](14-risk-management.md) | ✅ researched |
| B2 | Trading costs and when to trade | [15-costs.md](15-costs.md) | ✅ researched + measured (Indian route 2–10 bps per round trip) |
| B3 | Correlation between the three pairs | [16-correlation.md](16-correlation.md) | ✅ researched + measured |
| B4 | Choosing the horizon | [17-horizon.md](17-horizon.md) | ✅ researched + measured (daily or longer on the Indian route) |
| B5 | Trading only strong signals | [18-selectivity.md](18-selectivity.md) | ✅ researched + measured |
| B6 | Proof: how many trades are enough | [19-statistical-proof.md](19-statistical-proof.md) | ✅ researched |
| B7 | Trade journal | [20-journal.md](20-journal.md) | ✅ researched |

## C. Methods (how the models are built and tested)

| # | Subject | File | Status |
|---|---|---|---|
| C1 | Probability calibration | [21-calibration.md](21-calibration.md) | ✅ researched + measured (models overconfident; calibrated, none reach 58%) |
| C2 | Ensembles | [22-ensembles.md](22-ensembles.md) | 📖 researched |
| C3 | Weighting recent data | [23-recency.md](23-recency.md) | 📖 researched; decay test next |
| C4 | Honest testing (purging, embargo, multiple testing) | [24-honest-testing.md](24-honest-testing.md) | ✅ researched + applied |
| C5 | Monitoring and auto-stop | [25-monitoring.md](25-monitoring.md) | 📖 researched; pipeline fixes in place |
| C6 | Feature selection | [26-feature-selection.md](26-feature-selection.md) | 📖 researched |
| C7 | Hyperparameter tuning | [27-tuning.md](27-tuning.md) | 📖 researched |
| C8 | Other algorithms | [28-algorithms.md](28-algorithms.md) | 📖 researched |

## D. Outside data (mostly paid or noisy)

| # | Subject | File | Status |
|---|---|---|---|
| D1 | Retail positioning | [29-retail-positioning.md](29-retail-positioning.md) | 📖 researched; not planned |
| D2 | Options data | [30-options.md](30-options.md) | 📖 researched; paid data |
| D3 | Order book | [31-order-book.md](31-order-book.md) | 📖 researched; not available |
| D4 | A real broker's data | [32-broker-data.md](32-broker-data.md) | 📖 researched; check before real money |
