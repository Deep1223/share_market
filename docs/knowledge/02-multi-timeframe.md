# Higher-timeframe trend (multi-timeframe analysis)
> Why: a 15-minute move happens inside an hourly and a daily move; a model that sees only 15-minute candles cannot tell whether it is trading with or against the bigger flow.

Multi-timeframe analysis reads the same market on several bar sizes: a longer one for direction, a shorter one for
timing. CandleCast's models were each trained on one bar size only (15m, 1h or 1d), so the 15-minute model never saw
the hourly or daily trend.

## The classic idea: Elder's Triple Screen
Alexander Elder's Triple Screen trading system calls the long-term trend the **tide**, the intermediate trend the
**wave** and the short-term trend the **ripple**
([Admiral Markets: triple screen](https://admiralmarkets.com/education/articles/forex-strategy/triple-screen-trading-system)).

### The three screens
1. **First screen:** the longest timeframe sets the bias (trade only in the tide's direction).
2. **Second screen:** on the middle timeframe, wait for a wave against the tide, a pullback, as the entry area.
3. **Third screen:** on the shortest timeframe, the entry trigger: a short-term breakout in the tide's direction,
   often with a trailing stop.

([Admiral Markets](https://admiralmarkets.com/education/articles/forex-strategy/triple-screen-trading-system);
[asktraders: Elder's triple screening](https://www.asktraders.com/learn-to-trade/trading-guide/elders-triple-screening-strategy/))

### Timeframe ladders
Sources differ. One says the system was originally weekly charts for the tide and daily charts for the wave; others list
weekly/daily/4-hour for longer trades and daily/4-hour/1-hour for shorter ones
([Admiral Markets](https://admiralmarkets.com/education/articles/forex-strategy/triple-screen-trading-system);
[RoboForex: triple screen](https://roboforex.com/blog/education/triple-screen-trading-system-how-to/)). A fixed ratio
between screens (often quoted as "a factor of five") could not be confirmed from the sources found.

### Origin
Sources disagree on the date: 1985, a 1986 *Futures* magazine article, or his 1993 book *Trading for a Living*
([TradingView: triple screen](https://www.tradingview.com/education/triplescreenstrategy)). Elder's own books are the
primary source.

**Q:** In the Triple Screen system, which timeframe decides the direction of the trade?
**A:** The longest one (the "tide"); the shorter timeframes only choose when to enter in that direction.

## Evidence that the bigger move carries information
### Intraday momentum in stock index ETFs
Gao, Han, Li and Zhou, "Market intraday momentum", *Journal of Financial Economics* 129(2): 394–414 (2018): on S&P 500
ETF data from 1993–2013 the first half-hour return (measured from the previous day's close) predicts the last half-hour
return ([RePEc](https://econpapers.repec.org/RePEc:eee:jfinec:v:129:y:2018:i:2:p:394-414)).

#### Size of the effect
The working paper reports a predictive R² of 1.6% from the first half-hour, 2.6% with the twelfth half-hour added, and a
timing strategy return of 6.67% a year; the published numbers may differ
([working paper PDF](https://c.mql5.com/forextsd/forum/173/intraday_momentum_-_the_first_half-hour_return_predicts_the_last_half-hour_return.pdf)).

#### When it is stronger
More volatile days, higher-volume days, recession days and some macroeconomic news days; the authors link it to day
traders, informed traders and infrequent portfolio rebalancing
([working paper PDF](https://c.mql5.com/forextsd/forum/173/intraday_momentum_-_the_first_half-hour_return_predicts_the_last_half-hour_return.pdf)).

### Intraday momentum in currencies
Elaut, Frömmel and Lampaert, "Intraday momentum in FX markets: Disentangling informed trading from liquidity
provision", *Journal of Financial Markets* 37 (2018): 35–51. On RUB–USD transaction data from the Moscow exchange
(2005–2014), the first half-hour return predicts the last half-hour return, and the effect appears driven by liquidity
providers avoiding overnight positions rather than by informed trading
([RePEc](https://econpapers.repec.org/RePEc:eee:finmar:v:37:y:2018:i:c:p:35-51);
[dissertation version](https://core.ac.uk/download/141880604.pdf)). That market has explicit trading hours; the 24-hour
EURUSD and GBPUSD spot markets do not, so the result cannot be carried over directly.

### Gold
No direct test of first/last half-hour momentum in US gold futures was found. Search summaries describe a study of
Chinese metal futures (including gold) in which the first half-hour of the day session predicted later returns until
night trading started, after which the first half-hour of the night session took over, and another reporting intraday
predictability in gold and silver ETFs, stronger on volatile days. Neither paper was read directly and their exact
citations are **not confirmed**; treat both as leads, not facts.

**Q:** Does the first half-hour predict the rest of the day in every market?
**A:** No. It is documented for US stock ETFs, some commodity futures and a ruble market with fixed trading hours; in
24-hour FX and in gold it depends on how the trading sessions are structured, so it must be tested, not assumed.

## The trap: look-ahead when mixing timeframes
### Reading a bar before it has closed
A higher-timeframe bar is only known once it has closed. Joining hourly or daily values to 15-minute rows by the
higher bar's *start* time hands every 15-minute bar the hour's or day's final close, which is the future. Reading a
still-forming higher bar, or forward-filling values without knowing when a new bar completed, changes the information
the model had ([arXiv 2609.26822: event-driven multi-timeframe forecasting](https://arxiv.org/pdf/2609.26822)).

### How large the error can be
A 2026 Bitcoin preprint reports that a higher-timeframe alignment leak inflated ROC-AUC by about 0.20 before it was
corrected; it is a preprint, not peer-reviewed
([preprints.org 202603.0994](https://www.preprints.org/manuscript/202603.0994)).

### The fix: stamp each higher bar with when it becomes known
Label resampled bars by their end time, so a weekly value is available only after the week closes
([backtesting.py: multiple timeframes](https://www.mintlify.com/kernc/backtesting.py/guides/multiple-timeframes)).
A feature describing time *i* may use only data up to *i*
([arXiv 2303.16117: feature engineering for financial competitions](https://arxiv.org/pdf/2303.16117)).

#### CandleCast's rule
A 15-minute bar starting at *t* is decided at *t* + 15 min. An hour starting at *T* may feed it only if *T* + 1 h ≤ that
time; a 09:30 IST day only from the next day's start (Friday's day from Monday 09:30).

#### Leak test
Recompute the features with every later higher-timeframe value replaced by garbage; features up to the cut-off must not
change. CandleCast's test passes (74,256 EURUSD rows unchanged).

**Q:** Why is joining daily data to 15-minute rows by date dangerous?
**A:** The daily row for a date contains that day's close, which is only known at the end of the day; every 15-minute
row of that day would see its own future.

## Higher-timeframe features CandleCast tested
All from completed bars only:

| Feature | Meaning |
|---|---|
| `h1_ret_1`, `h1_ret_4` | return of the last completed hour, and of the last 4 hours |
| `h1_ema_21` | last hourly close vs its 21-hour EMA |
| `h1_rsi_14` | 14-hour RSI |
| `d1_ret_1`, `d1_ret_5` | return of the last completed day, and of the last 5 days |
| `d1_ema_21` | last daily close vs its 21-day EMA |
| `d1_range_pos` | where the price sits inside the previous day's high–low range (0 = low, 1 = high) |
| `since_d1_close` | move since the previous day's close (the "first half-hour from the previous close" idea) |

## CandleCast experiment (2026-11-24)
Code: tools/research/multi_timeframe.py. Same data, walk-forward, purging, timeouts and assumed costs as the
labeling experiment ([01-target.md](01-target.md)): about 4 years of 15-minute MT5 candles, XAUUSD, EURUSD, GBPUSD.

### Next-candle model
| Trades taken | 16 features: right / gross / after cost | + higher timeframe: right / gross / after cost |
|---|---|---|
| conf ≥ 0.05 (≈8% of candles) | 57.29% / +0.48 / −0.45 bps | 57.57% / +0.68 / −0.25 bps |
| conf ≥ 0.08 (≈3% of candles) | 62.06% / +0.73 / −0.21 bps | 62.56% / +0.97 / +0.04 bps |

### Barrier model (2-hour limit, timeouts counted)
| Trades taken | 16 features: gross / after cost | + higher timeframe: gross / after cost |
|---|---|---|
| conf ≥ 0.05 | +0.46 / −0.48 bps | +0.61 / −0.34 bps |
| conf ≥ 0.08 | +0.48 / −0.47 bps | +0.98 / +0.02 bps |
| XAUUSD, conf ≥ 0.08 | −0.22 / −1.19 bps | +1.54 / +0.56 bps |

### Reading the results
1. The gain shows up in both label types and at both confidence levels, which makes it more believable than one good
   slice; accuracy barely moves, but the moves the model catches get larger.
2. At the highest confidence both models reach about break-even after the assumed costs; gold's barrier model is the
   only clearly positive slice.
3. The gain is modest, measured on one walk-forward period, and the cost is an assumption. Rough size of the noise:
   with about 20,000 barrier trades and per-trade results of about 13 bps either way, the standard error of the average
   is near 0.1 bps, so a 0.5 bps improvement is unlikely to be luck; for the 4,000 next-candle trades the improvement is
   within about 1.5 standard errors and is not conclusive on its own.
4. Checked again with the 5 p.m. New York rollover window left out of training and testing (it holds an untradable
   bid artifact, see [03-sessions.md](03-sessions.md)): the barrier model's most confident trades go from −0.33 bps
   (16 features) to +1.00 bps (with higher timeframe) gross per trade, so the gain is not the artifact.
5. **Independent check in the Prediction Lab** (app/higher_timeframe.py, built by another session from the row's own
   candles, with prefix-invariance and "wreck every later price" leak tests passing): scored by Brier skill on the lab's
   holdout with the rollover band removed, the higher-timeframe candidate came out ahead with the same sign (15m
   next-candle −0.049% vs −0.057% without it; 15m ±1 ATR first-touch +0.211% vs +0.208%; 1h no difference), but every
   difference sits well inside the noise. So: same direction in two separate tests, significant in neither on its own.
6. Decision: keep the higher-timeframe features as a candidate; the lab's evidence gate decides whether they serve. They go into the production models together with the next subjects
   (sessions, volatility regime) after those are tested the same way.

**Q:** Did higher-timeframe features help CandleCast's 15-minute models?
**A:** Yes, modestly: on 4 years of data the most confident trades gained about 0.25–0.5 bps each before costs, enough
to bring them to break-even after an assumed retail cost; gold gained the most.
