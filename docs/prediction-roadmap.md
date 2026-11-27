# Prediction ko strong karne ki poori list

CandleCast ke models (XAUUSD, EURUSD, GBPUSD) ko behtar banane ke liye jo kuch bhi kaam aa sakta hai, sab ek jagah.
Har item ke saath likha hai ki app me abhi hai ya nahi (✅ hai · ⚠️ thoda hai · ❌ nahi hai), aur data kahan se aayega.

Last update: 2026-11-26

**Local prediction archive:** Sidebar mein **Prediction Data** (`/prediction-data`) ab saved historical,
live/shadow, Chart aur daily records dikhata hai. Project ke `models/prediction_archive/` mein copies,
source files aur results preserve hote hain; normal server har minute refresh karta hai. MongoDB upload nahi
hota; 500 MB capacity ka measured-document estimate alag hai. [Archive and verification](prediction-archive.md).

**Controlled training experiment:** Recency-weighted fitting is implemented as one isolated change. Weighting
selection/calibration stay pre-2025; old and new models are compared on identical saved 2025-2026 observations.
[Protocol, commands and acceptance rules](controlled-training.md). Better accuracy or execution is not assumed.
First experiment completed: 15m 50.17% to 50.16%, 1h 49.96% to 50.11%, 1d 51.58% unchanged; zero cost-qualified
signals on all horizons. This recency recipe failed acceptance and was not promoted.

**Historical replay:** Pre-2025-only fitting followed by a frozen 2025-to-present candle replay is now available,
including 20:00-23:00 and 20:00-24:00 IST views. This accelerates research; the already-used historical period
is not counted as fresh live evidence. [Protocol and command](historical-replay.md).

**Latest implementation:** Chart aur Research ab common forward promotion gate use karte hain. Same-candle
reference/baseline comparison, cost-aware auxiliary targets, timestamped bid/ask collection aur as-of calendar
vintages implemented hain. Calendar exporter ka MT5 chart par one-time attachment pending hai; calendar features
ka predictive benefit abhi test nahi hua. Startup command: `.\start.bat`.
[Commands, acceptance rules and remaining limits](model-promotion.md).

**Development update:** Prediction Lab ab implemented hai (`/research`). Isme reproducible model comparison,
pair identity + sessions, separate probability calibration, purged chronological splits, cost stress tests aur
10th/50th/90th percentile forecasts hain. Ye experimental engine hai; existing Chart Model aur Final Prediction
mein legacy reference ab freeze hai; qualified common-gate forecast milne par Chart usse serve karta hai. Historical screening pass hona live profit ka proof nahi hai.
Implementation, commands aur methodology: [Prediction Lab](prediction-lab.md).

---

## 0. Original Chart Model ka baseline (Lab se pehle)

**Data:** MetaTrader 5 (MetaQuotes-Demo), 2026-11-23 se ek hi source. Yahoo ka purana data `*_yahoo` naam se DB me rakha hai.

| Timeframe | History |
|---|---|
| 15 min | ~4 saal (99,000 bars) |
| 1 hour | ~16 saal (99,000 bars) |
| 1 day | ~17 saal (1 hour se bani, din 09:30–09:30 IST) |

**Models ki accuracy (walk-forward test me kitni baar sahi):**

| Model | Yahoo data pe | MT5 data pe |
|---|---|---|
| 15m | 50.54% | 51.54% |
| 1h | 51.92% | 52.19% |
| 1d | 51.66% | 50.47% |

**Model abhi kya dekhta hai (16 features):** `ret_1`, `ret_3`, `ret_6`, `ret_12`, `rsi_14`, `macd_hist`, `ema_9_21`,
`close_ema_21`, `vol_ratio`, `range`, `body`, `upper_wick`, `lower_wick`, `volatility_12`, `minute_of_day`, `dow`.
Yaani sirf us pair ki pichhli candles.

**Model abhi kya poochta hai:** "agli candle upar band hogi ya neeche?"

**Pakki calls ka haal:** Original audit mein "≥55% sure" calls bhi sirf ~50.5% sahi. Is threshold ko reliable
confidence samajhne ka evidence nahi tha. Naye Lab ka calibration aur independent holdout alag report hota hai.

---

## 1. Sach (reality check)

- **Accuracy ka baseline zaroori hai.** Up/down balance, flat candles aur prediction horizon badalne par raw accuracy ka meaning badalta hai.
- **Zyada compute se guarantee nahi milti.** Bahut strategies try karke lucky winner mil sakta hai; saare experiments aur reused test periods record karne hain.
- **Asli measure:** Probability quality, costs ke baad return, uncertainty aur drawdown. 45% win rate aur 2:1 average win/loss ratio bhi costs se pehle positive expectancy de sakte hain; actual costs aur losses test karne padenge.
- **3 lakh candles = 3 lakh independent bets nahi.** Pairs correlated hain aur nearby candles dependent hain. Lab uncertainty ke liye days ke blocks use karta hai.
- **Koi fixed improvement promise nahi.** 52–55% ya kisi aur accuracy ka target validated result ki jagah nahi le sakta.

---

## 2. Model kya dekhe: knowledge (features)

| # | Knowledge | Kya batati hai | Abhi | Data kahan se |
|---|---|---|---|---|
| 2.1 | **Bade timeframe ka trend** | 15m model ko pata ho ki 1h/daily trend kis taraf hai | ❌ har timeframe alag seekhta hai | MT5 (pehle se hai) |
| 2.2 | **Market sessions** | Asia shant; London open aur New York open pe bade move; gold ka London fix | ⚠️ sirf `minute_of_day` | Ghadi se, free |
| 2.3 | **Economic calendar** | NFP, CPI, Fed/ECB/BoE faisle: news ke time bhaari jhatke; umeed vs asli number ka fark | ❌ | MT5 Calendar (MQL5 script se export) |
| 2.4 | **Interest rates / bond yields** | Rate ka fark currency chalata hai; US real yield badhe to gold aksar girta hai | ❌ | Bahar se (FRED), naya feed |
| 2.5 | **Dollar ki taakat (DXY)** | Teeno pairs dollar ke against: dollar mazboot to teeno neeche | ❌ | MT5 ke 6 forex pairs se khud banayenge (EURUSD, USDJPY, GBPUSD, USDCAD, USDSEK, USDCHF) |
| 2.6 | **Doosre markets** | Silver gold ke saath chalta hai; US500/DE40 risk ka mood dikhate hain | ❌ (Pair Moves sirf 3 pairs ke daily move dekhta hai) | MT5: XAGUSD, US500, DE40, … |
| 2.7 | **Volatility regime** | Shant market shant rehta hai, tez market tez rehta hai; disha se kahin aasaan predict hota hai | ⚠️ `volatility_12`, `range` | MT5 |
| 2.8 | **Round numbers** | 3,600 / 1.1000 jaise levels pe orders jama hote hain (FX research me sabit) | ❌ | Price se khud |
| 2.9 | **Momentum aur carry** | Lambe time (hafte–mahine) ka trend chalta rehta hai; sabse zyada research wala edge | ⚠️ sirf chhote returns | MT5 |
| 2.10 | **Positioning (CFTC COT)** | Bade traders long hain ya short (har hafte) | ❌ | cftc.gov, free, hafte me ek baar |
| 2.11 | **Tick data / spread** | Spread chauda hona, ticks ki raftaar = tension ka andaza | ❌ | MT5 ticks |
| 2.12 | **News ka mood** | Central bank ke bayan, headlines | ⚠️ AI Analyst (copy-paste) | Pehle se hai |
| 2.13 | **Tick volume** | Volume ka andaza (spot gold OTC hai, asli volume hota hi nahi) | ✅ `vol_ratio` (ab tick count se) | MT5 |
| 2.14 | **Pair identity** | Shared model ko pata ho ki Gold, EURUSD ya GBPUSD hai | ✅ Lab candidate; production pending | Existing pair names |
| 2.15 | **Candle ke andar ka sequence** | Recovery, rejection aur high/low banne ka order | ❌ planned | Timestamped 1m/ticks |

> 2026-11-24: User ne broader development authorize kiya hai. Extra symbols ko research features ki tarah
> investigate karna scope mein hai. Abhi Lab existing three-pair stored history use karta hai; external feeds
> integrate karne par historical availability, licensing aur feed quality verify karni hai.

---

## 3. Model kya pooche: sawaal (target)

| # | Cheez | Kaise madad karti hai | Abhi |
|---|---|---|---|
| 3.1 | **"Target pehle ya stop loss?"** | "Agli candle upar/neeche" market ka sabse shor wala sawaal hai. Pro tareeka (López de Prado, *Advances in Financial ML*, "triple barrier"): pehle target lagega ya stop loss | ❌ |
| 3.2 | **Cost-aware target** | Small/flat moves training mein negative examples rehte hain; direction ke saath cost-exceeding probability test hoti hai | Implemented; forward benefit pending |
| 3.3 | **Sahi horizon** | 15 min me shor sabse zyada; daily/weekly trend me signal saaf, trades kam, kharcha kam | ⚠️ 1d model hai |
| 3.4 | **Return distribution** | Downside, median aur upside ke estimates; actual range coverage test | ✅ Lab mein 10/50/90 quantiles; production pending |

---

## 4. Model kaise bane: method

| # | Cheez | Kaise madad karti hai | Abhi |
|---|---|---|---|
| 4.1 | **Sirf pakke mauke pe khelna** | Har candle pe nahi, sirf jab model sach me pakka ho: kam trades, zyada sahi | ⚠️ hai, kaam nahi karta (≥55% calls bhi ~50.5%) |
| 4.2 | **Probability calibration** | Predicted probability aur observed frequency ko align karne ka experiment | ✅ Lab mein separate-period calibration; live proof pending |
| 4.3 | **Kai models ka mel (ensemble)** | 15m, 1h, daily, Pair Moves, AI ki raay jodna; jiska record achha uska vote zyada | ⚠️ Final Prediction jodta hai, record se weight nahi |
| 4.4 | **Market ka mood (regime)** | Trend wale aur range wale market ke liye alag niyam / alag model | ❌ |
| 4.5 | **Naye data ko zyada wazan** | 2012 ka market aaj jaisa nahi; purana rakho, naye ko zyada importance | ❌ sab barabar |
| 4.6 | **Kam lekin achhe features** | Shor wale features hatane se model kabhi behtar hota hai | ❌ |
| 4.7 | **Behtar tuning** | Abhi har ghante sirf 2 settings try hoti hain; Optuna jaisa systematic search | ⚠️ random 2 trials |
| 4.8 | **Doosre algorithms** | Logistic regression, neural nets (LSTM/Transformer); akele aksar LightGBM se behtar nahi, ensemble me kaam aa sakte hain | ❌ sirf LightGBM |
| 4.9 | **Imaandaar testing** | Outcome availability ke basis par overlap purge; selection, calibration aur test alag | ✅ Lab mein purged chronological blocks; legacy walk-forward abhi unchanged |
| 4.10 | **Lagatar nigrani** | Model ka record girne lage to apne aap ruk jaaye | ⚠️ Scorekeeper score karta hai, rokta nahi |
| 4.11 | **Zyada history** | MT5 me "Max bars in chart" (Tools → Options → Charts) 100,000 se badhao to 15m ki aur purani history milegi | ⚠️ abhi 99,000 bars |
| 4.12 | **Reproducible experiments** | Data/features/code fingerprint, fixed seed, versions aur model artifacts | ✅ Lab registry aur downloadable reports |

---

## 5. Bahar ka data (zyadatar paid ya noisy)

| # | Cheez | Kya hai | Note |
|---|---|---|---|
| 5.1 | **Retail positioning** | Retail traders kitne long/short (aksar ulta signal) | Kuch broker free dikhate hain, noisy |
| 5.2 | **Options ka data** | Implied volatility, risk reversals: bade players kis taraf dar rahe hain | Achha signal, zyadatar paid (CME, Bloomberg) |
| 5.3 | **Order book (market depth)** | Kis price pe kitne orders khade hain | Spot forex OTC; MT5 demo me lagbhag nahi milta |
| 5.4 | **Asli broker ka data** | Demo server ki jagah ECN broker ke quotes aur spread | Live trading se pehle zaroori |
| 5.5 | **Related futures flow** | Executed volume, anonymous orders, cancellations; spot se lead/lag test | Planned; spot order book ka substitute assume nahi karna |
| 5.6 | **Point-in-time macro/news** | Original released value aur received-at timestamp; revisions baad mein | Live vintage collector implemented; one-time MT5 chart attachment pending, historical vintages not reconstructed |

---

## 6. Trade kaise ho: execution aur risk

| # | Cheez | Kaise madad karti hai | Abhi |
|---|---|---|---|
| 6.1 | **Risk management** | Volatility ke hisaab se lot size, ATR se stop loss, din ka max nuksaan; same accuracy pe munafa/nuksaan yahi tay karta hai | ⚠️ Paper Trading me limits hain |
| 6.2 | **Kharcha kam** | Kam spread wale time (London/NY) pe trade, news ke waqt nahi, kam trades; chhota edge kharche me hi kha jaata hai | ❌ |
| 6.3 | **Correlation ka dhyan** | Teeno pairs dollar ke against: teeno me ek hi disha ka trade = asal me ek hi daav | ❌ |

---

## 7. Saboot: kaise pata chalega ki kaam kar raha hai

| # | Cheez | Kya | Abhi |
|---|---|---|---|
| 7.1 | **6 mahine Paper Trading** | Kharche ke baad ka asli result, real paisa lagane se pehle | ✅ plan hai |
| 7.2 | **Kaafi trades** | 55% asli hai ya kismat, ye jaanne ke liye kam se kam kuch sau trades | ⏳ |
| 7.3 | **Trade journal** | Har trade ke baad: kyun jeete/haare, galtiyon ka pattern | ❌ (aapki taraf se) |
| 7.4 | **Experiment journal** | Failed, completed aur reused runs; same holdout ko new evidence nahi kehna | ✅ Lab |

---

## 8. Kis kram me karein (suggestion)

Har change ki acceptance pehle define hogi. Same holdout dekhne ke baad use dobara independent evidence nahi bolenge.

- [x] **Release 1 — Research foundation:** Data validation, closed bars, gap exclusion, label-end purge, four chronological blocks, fixed candidate comparison, separate calibration, costs + stress costs, block uncertainty intervals, report registry, API aur dashboard.
- [x] **Release 1 — Prediction experiments:** Pair identity, DST-aware sessions, longer returns/volatility context, return quantiles aur measured coverage. Better model selection-period Brier score se choose hota hai; final test se nahi.
- [x] **Release 2 — Forward evidence infrastructure:** Immutable timestamped forecasts, exact-outcome scoring, bounded automatic experiments, promotion gates, retry/recovery aur Windows sign-in startup implemented. Real forward evidence ab accumulate hogi; passing result abhi established nahi. [Autopilot details](autopilot.md).
- [ ] **Release 3 — Better trade targets:** Triple-barrier labels, no-trade class and variable horizon. Acceptance: ambiguous same-bar stop/target conservative handling, overlap-aware purge and executable entry assumptions.
- [ ] **Release 4 — Market context:** Completed higher-timeframe features, cross-asset returns, calendar timing and original macro releases. Acceptance: every feature available before the decision; stale data blocks the affected forecast.
- [ ] **Release 5 — Execution realism:** Broker-specific bid/ask, slippage/latency, correlated exposure and paper risk limits. Acceptance: ledger reconciliation and positive forward evidence after realistic costs.
- [x] **Release 6 — Promotion infrastructure:** Versioned/checksummed bundles, compatible serving, forward screening, paired challenger comparison, suspension aur qualified rollback implemented. Actual model promotion independent future evidence milne par hi; live broker execution qualification alag hai.
- [ ] **Later — Expensive feeds:** Intrabar paths, related futures order flow and options. Acceptance: useful incremental out-of-sample improvement after feed costs and latency.

**Current decision:** Historical Lab runs alone do not establish a profitable edge. Autopilot now gathers fresh
forward forecasts and can promote only after its forward gates pass. No model is approved merely because it won
a historical comparison. Exact reports, candidate status and evidence live on the Research page. Automatic
evaluation is implemented; higher predictive accuracy or profitable execution still needs measured evidence.
