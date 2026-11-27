# Volatility and market regime
> Why: how much a price will move is far more predictable than which way; and the same signal behaves differently in quiet, churning or trending markets.

## Volatility clusters
Large price changes tend to be followed by large changes, of either sign, and small by small: **volatility
clustering**, first described by Benoit Mandelbrot in 1963
([Wikipedia: Volatility clustering](https://www.wikipedia.org/wiki/Volatility_clustering)).

### ARCH and GARCH
Robert Engle's ARCH model (1982) lets today's variance depend on past squared shocks and so forecast volatility; Engle
received the 2003 Nobel prize "for methods of analyzing economic time series with time-varying volatility (ARCH)".
His student Tim Bollerslev generalised it to GARCH (1986), where variance also depends on its own past values
([Econlib: Robert Engle](https://www.econlib.org/library/Enc/bios/Engle.html);
[Engle: GARCH 101](https://www.bauer.uh.edu/rsusmel/phd/garch101(ENGLE).pdf);
[Bollerslev: GARCH musings](https://public.econ.duke.edu/~boller/Papers/GARCH_Musings.pdf)).

### HAR: volatility from three horizons
Corsi, "A Simple Approximate Long-Memory Model of Realized Volatility", *Journal of Financial Econometrics* 7(2):
174–196 (2009): the Heterogeneous Autoregressive model (HAR-RV) regresses today's realized volatility on yesterday's,
the past week's average (5 days) and the past month's average (22 days). Despite its simplicity it reproduces long
memory, fat tails and self-similarity, and it is a standard benchmark for volatility forecasting
([RePEc](https://econpapers.repec.org/RePEc:oup:jfinec:v:7:y:2009:i:2:p:174-196);
[paper PDF](https://statmath.wu.ac.at/~hauser/LVs/FinEtricsQF/References/Corsi2009JFinEtrics_LMmodelRealizedVola.pdf)).

#### Why three horizons
Different traders act on different horizons (intraday, weekly, monthly); each group's activity leaves its own
volatility component, and together they look like long memory.

**Q:** Why is volatility forecastable when returns are not?
**A:** Because volatility clusters: calm follows calm and turbulence follows turbulence, so recent realized volatility
predicts near-future volatility. The sign of the next move has no such persistence.

## Using volatility in trading
### Size and stops
A position sized by forecast volatility risks about the same amount in calm and turbulent markets; stops and targets
set in multiples of volatility (as triple-barrier labels do, see [01-target.md](01-target.md)) mean the same thing in
every regime.

### Volatility-managed portfolios
Moreira and Muir, "Volatility-Managed Portfolios", *Journal of Finance* 72(4): 1611–1644 (2017): scaling each month's
exposure by the inverse of the previous month's realized variance (less exposure after turbulent months) raised the
market portfolio's Sharpe ratio by about 25%, because expected returns do not rise in proportion to volatility
([NBER w22208](https://www.nber.org/papers/w22208)).

#### Not settled
A 2020 *Journal of Financial Economics* study found volatility-managed portfolios do not systematically beat the
unmanaged ones in direct comparisons, with gains for five of nine equity factors; DeMiguel, Martín-Utrera and Uppal
(*Journal of Finance*, 2024) extend the idea to multifactor portfolios
([search summary](https://www.nber.org/papers/w22208);
[DeMiguel et al. 2024](https://lbsresearch.london.edu/id/eprint/3716/1/The%20Journal%20of%20Finance%20-%202024%20-%20DeMIGUEL%20-%20A%20Multifactor%20Perspective%20on%20Volatility%E2%80%90Managed%20Portfolios.pdf)).

## Regime: trending or churning
### Kaufman's efficiency ratio
Net price change over a window divided by the sum of the absolute bar-to-bar changes in it: near 1 the price moved in
a straight line, near 0 it churned. Perry Kaufman introduced it in *Smarter Trading* (1995) to drive his adaptive
moving average, typically over 10 bars
([TA-Lib: ER](https://ta-lib.org/functions/er.html);
[TC2000: Kaufman efficiency ratio](https://help.tc2000.com/m/69445/l/755884-kaufman-efficiency-ratio)).

### Wilder's ADX
J. Welles Wilder, *New Concepts in Technical Trading Systems* (1978): the Average Directional Index measures trend
strength on 0–100, not direction (that comes from the +DI and −DI lines). Readings below 20 are usually called weak and
above 40 strong; the popular "above 25 means a trend" is a convention, not confirmed as Wilder's own rule
([Wikipedia: Average directional movement index](https://www.wikipedia.com/wiki/Average_Directional_Index);
[CMC Markets: ADX](https://www.cmcmarkets.com/en-gb/trading-guides/adx-indicator)).

#### How ADX is built
True range; +DM (today's high minus yesterday's, when larger than the low's fall) and −DM; each smoothed with Wilder's
1/14 average; +DI = 100·smoothed +DM / ATR, −DI likewise; DX = 100·|+DI − −DI| / (+DI + −DI); ADX = DX smoothed again.

**Q:** Does a high ADX say the price will rise?
**A:** No. ADX measures how strongly the price is trending, in either direction; +DI and −DI tell which way.

## CandleCast experiment (2026-11-24)
Code: tools/research/regime.py. About 4 years of 15-minute MT5 candles; rollover window left out
([03-sessions.md](03-sessions.md)); walk-forward, purging, timeouts and assumed costs as in [01-target.md](01-target.md).

### 1. Volatility is predictable, direction is not
HAR-style regression of the next 2 hours' log realized volatility on the last 2 hours, 8 hours and day; fitted on the
first half of the data, scored on the second. The same regressors were used for the next 2 hours' return.

| Pair | Next-2h volatility, out-of-sample R² | Next-2h return, out-of-sample R² |
|---|---|---|
| EURUSD | 0.315 | 0.000 |
| GBPUSD | 0.261 | 0.000 |
| XAUUSD | 0.548 | 0.000 |

A third to a half of the variation in near-term volatility is forecastable from recent volatility alone; none of the
direction is.

### 2. Regime features in the models
Added on top of the 16 + higher-timeframe set: volatility ratios (last 2 h vs last day, last day vs last ~20 days),
efficiency ratio over 3 and 12 hours, and 15-minute ADX(14). Most confident trades (|p − 0.5| ≥ 0.08), gross bps per
trade:

| Model | without regime | with regime |
|---|---|---|
| Next-candle, conf ≥ 0.05 | +0.43 | +0.21 |
| Next-candle, conf ≥ 0.08 (≈670 trades) | +0.78 | +1.18 |
| Barrier, conf ≥ 0.05 | +0.47 | +0.34 |
| Barrier, conf ≥ 0.08 | +0.62 | +0.70 |
| Barrier XAUUSD, conf ≥ 0.08 | +0.81 | +1.30 |
| Barrier GBPUSD, conf ≥ 0.08 | +0.10 | −0.31 |

Mixed: better in some slices, worse in others. **Not adopted.**

### 3. Where the confident barrier trades earn
Split into thirds by the 12-hour efficiency ratio: choppy +0.35 gross (−0.58 net), middle +1.72 (+0.78 net), trending
+0.02 (−0.94 net). The middle third is the only profitable one. This was found by looking at the results, so it is a
hypothesis to confirm on later data, not a rule.

### 4. A warning about noise
The baseline barrier result (16 + higher timeframe, conf ≥ 0.08) was +1.00 bps in the sessions run and +0.62 bps here.
The only change was a slightly shorter sample (the 20-day volatility ratio needs 20 days of history first), which moved
the walk-forward blocks. Differences of a few tenths of a basis point between feature sets are within that noise; only
gains that repeat across runs, pairs and both label types should be trusted.

### Conclusions
1. Use volatility where it is predictable: barrier widths, stop distances, position size, and trading only when the
   expected move is large compared with the cost (see the costs lesson).
2. Regime features as model inputs: not adopted (mixed results within noise).
3. The "middle efficiency" pattern: to re-test on future data before any use.

**Q:** What did CandleCast's data show about predicting volatility versus direction?
**A:** Over the next two hours, recent volatility explains 26–55% of the variation in volatility out of sample, while
the same inputs explain none of the direction; so volatility forecasts belong in sizing, stops and when to trade.
