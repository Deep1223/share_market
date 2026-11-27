# Labeling: what the model is asked to predict
> Why: the question a model is trained on decides what it can learn and whether its "accuracy" can ever pay after costs.

A supervised model learns a mapping from features to a **label**. In trading, the label is a design choice, not a given:
"does the next candle close higher?", "is the return over the next N bars above a threshold?", "is the take-profit hit
before the stop-loss?" are three different questions with three different answers on the same data. Marcos López de
Prado devotes chapter 3 of *Advances in Financial Machine Learning* (Wiley, 2018) to this choice
([O'Reilly: chapter 3, Labeling](https://www.oreilly.com/library/view/advances-in-financial/9781119482086/c03.xhtml)).

CandleCast's models (app/features.py) are labeled "next candle closes above this candle's close"; flat closes are left
unlabeled and candles are paired only within the same IST trading day.

## Fixed-horizon labeling and why it is weak
The fixed-time-horizon method labels an observation by its return over a fixed number of bars, often against a constant
threshold. López de Prado notes that most ML papers in finance label this way, and lists its flaws
([O'Reilly: chapter 3](https://www.oreilly.com/library/view/advances-in-financial/9781119482086/c03.xhtml);
summary in [Application of supervised learning models in the Chinese futures market, arXiv 2303.04581](https://arxiv.org/pdf/2303.04581)).

### A constant threshold ignores changing volatility
Volatility changes over time (heteroscedasticity). A fixed threshold of, say, 5 bps is a large move in a quiet Asian
session and noise in the minutes after a US data release, so the same label means different things at different times
([arXiv 2303.04581](https://arxiv.org/pdf/2303.04581)).

### The path is ignored
A fixed-horizon label looks only at the price at the end. A real trade with a stop-loss would have been stopped out if
the price dipped through the stop on the way, even if it ended higher. The label then rewards trades nobody could have
held ([O'Reilly: chapter 3](https://www.oreilly.com/library/view/advances-in-financial/9781119482086/c03.xhtml)).

### Very short horizons are mostly noise
Over a short interval the expected drift of a price is tiny compared with its random variation: the standard deviation
of returns grows with the square root of time, the drift grows linearly, so the shorter the horizon, the more the noise
dominates. This is a general property of random-walk-like prices, not a finding specific to one paper.

#### What it means for a 15-minute "next candle" label
On CandleCast's own data (section "CandleCast experiment" below) the median 15-minute move is about the size of a retail
round-trip cost, so even a correct direction call often earns less than it costs to trade.

## The triple-barrier method
The triple-barrier method replaces the fixed horizon with three exits set when a position would be opened
([Hudson & Thames: triple-barrier labeling](https://hudsonthames.org/does-meta-labeling-add-to-signal-efficacy/);
[O'Reilly: chapter 3](https://www.oreilly.com/library/view/advances-in-financial/9781119482086/c03.xhtml)):

### The three barriers
- **Upper horizontal barrier:** a profit-take level above the entry price.
- **Lower horizontal barrier:** a stop-loss level below the entry price.
- **Vertical barrier:** a time limit, the longest the position may be held. Without it a position could stay open
  indefinitely. One summary describes it as the time horizon *h*, the maximum time the position can be held
  ([quantt: triple barrier method](https://www.quantt.co.uk/resources/triple-barrier-method)).

### Label values
The label is whichever barrier is touched first: +1 for the upper, −1 for the lower. Implementations disagree on the
vertical barrier: some label it 0, others use the sign of the return at the time limit. Which convention the book uses
could not be confirmed from the sources found, so treat this as an open choice
([quantt](https://www.quantt.co.uk/resources/triple-barrier-method);
[R implementation, ExpectedReturns](https://rdrr.io/github/JustinMShea/ExpectedReturns/src/sandbox/triple_barrier.R)).

### Barrier width from volatility
Horizontal barriers are set as a multiple of a volatility estimate rather than a fixed percentage, which answers the
heteroscedasticity flaw. Implementations use a rolling or exponentially weighted standard deviation of returns; a span
of 100 periods is common in open-source code, though the exact estimator in the book could not be confirmed
([5x5x5x5 quant lessons: volatility](https://5x5x5x5.github.io/quant-lessons/measurable/volatility/);
[R implementation](https://rdrr.io/github/JustinMShea/ExpectedReturns/src/sandbox/triple_barrier.R)).

#### No look-ahead in the width
The volatility used for a barrier must be computed only from data before the entry, or the label quietly uses the
future ([The Problem with Fixed Time Horizons](https://alm0stsurely.github.io/2026/03/05/triple-barrier-labeling/)).

#### Scaling with the horizon
If returns were independent, volatility over *h* bars would be about σ·√h, so a barrier of k·σ·√h is "k standard
deviations of the move expected over the holding period". CandleCast's experiment uses this form.

### Both barriers inside one bar
With bar data (open, high, low, close) a single bar can touch both barriers, and the bar does not say which came first.
Options: drop the observation, count it as the stop-loss (conservative), or use finer data (1-minute bars or ticks) to
find the order. CandleCast counts it as a loss.

### Typical settings
One source reports vertical barriers of 5–20 bars for daily data
([The Problem with Fixed Time Horizons](https://alm0stsurely.github.io/2026/03/05/triple-barrier-labeling/)).
There is no universal value: the horizon and width should be tested walk-forward, and every extra setting tried adds
to the risk of a lucky result (see "Many settings, one lucky result" below).

**Q:** Why is "take-profit before stop-loss" a better label than "next candle up"?
**A:** It describes a trade someone could actually hold: it respects the path (a stop would have closed the trade), its
barrier width adapts to volatility, and its moves are larger than one bar, so trading costs are a smaller share of them.

**Q:** What happens to bars where neither barrier is hit before the time limit?
**A:** They are timeouts. They must stay in any honest test of a strategy, because when a trade is opened nobody knows
it will time out; its result is the return at the time limit.

## Meta-labeling
Meta-labeling, also from López de Prado's book, splits a strategy into two models: a **primary model** decides the side
(long or short), and a **secondary model** decides whether to act on that signal and how large to bet
([Wikipedia: Meta-Labeling](https://en.wikipedia.org/wiki/Meta-Labeling)). The secondary model's label is "did the
primary model's trade make money" (1/0).

### Why it helps
It separates direction from sizing, and lets the secondary model learn *when* the primary model is reliable, trading
fewer, better signals. The secondary model can use features the primary one does not
([Wikipedia: Meta-Labeling](https://en.wikipedia.org/wiki/Meta-Labeling);
[Hudson & Thames: meta-labeling repository](https://github.onedrive11.workers.dev/hudson-and-thames/meta-labeling)).

### Key papers
- Joubert, J. F. (2022), "Meta-Labeling: Theory and Framework", *Journal of Financial Data Science* 4(3): 31–44.
- Meyer, Barziy and Joubert (2023), "Meta-Labeling: Calibration and Position Sizing", *Journal of Financial Data
  Science* 5(2): 23–40.

(Bibliographic details as listed by [Wikipedia: Meta-Labeling](https://en.wikipedia.org/wiki/Meta-Labeling).)

### Not a silver bullet
A secondary model cannot create an edge the primary signal does not have; it can only filter. Practitioners caution
against treating it as a fix for a weak primary model
([QuantConnect forum: why meta labeling is not a silver bullet](https://www.quantconnect.com/forum/discussion/14706/why-meta-labeling-is-not-a-silver-bullet/)).

**Q:** What does the secondary model in meta-labeling predict?
**A:** Whether the primary model's signal, taken as a trade, will be profitable; its probability can then size the bet
or veto the trade.

## Event-based sampling: the CUSUM filter
Instead of labeling every bar, sample only bars where something happened. The symmetric CUSUM filter (AFML snippet 2.4)
accumulates returns in two sums, S⁺ = max(0, S⁺ + r) and S⁻ = min(0, S⁻ + r), and records an event when either crosses a
threshold, then resets it ([mlfinpy: data filtering](https://mlfinpy.readthedocs.io/en/latest/Filtering.html)).

### Why it beats band signals
Because the sum resets after an event, a price hovering around a level does not fire again and again, a flaw of
signals such as Bollinger Bands ([mlfinpy: data filtering](https://mlfinpy.readthedocs.io/en/latest/Filtering.html)).

### Threshold choice
The threshold can be fixed or a multiple of current volatility, which makes the filter adapt to regimes
([mlfinpy: data filtering](https://mlfinpy.readthedocs.io/en/latest/Filtering.html);
[finmlkit filters](https://finmlkit.readthedocs.io/en/stable/api/finmlkit.sampling.filters.html)). The sampled events
are then labeled with the triple-barrier method.

## Overlapping labels: sample uniqueness
When labels span several bars, consecutive observations share outcomes: their labels overlap in time, so the samples are
not independent, and a model sees the same market move many times.

### Uniqueness
A bar's uniqueness for a label is 1 / (number of labels whose window covers that bar). A label's **average uniqueness**
is the mean of that over the bars it spans
([mlfinance: chapter 4, sample weights](https://sipemu.github.io/mlfinance/examples/ch04_sample_weights/);
[mlfinpy: sampling](https://mlfinpy.readthedocs.io/en/latest/Sampling.html)).

### Weights and the sequential bootstrap
Weighting each sample by its average uniqueness (rescaled so the weights sum to the number of labels) stops overlapping
labels from counting several times. The sequential bootstrap draws samples with probability proportional to their
uniqueness given those already drawn, so bagged models see less redundant data
([mlfinance: chapter 4](https://sipemu.github.io/mlfinance/examples/ch04_sample_weights/);
[MQL5: label concurrency](https://www.mql5.com/en/articles/19850)).

## Honest testing with overlapping labels: purging and embargo
Purged cross-validation (López de Prado, 2017) removes from the training set every observation whose label window
overlaps the test period; an **embargo** additionally drops a buffer of observations right after the test period,
against leakage through serial correlation
([Wikipedia: Purged cross-validation](https://en.wikipedia.org/wiki/Purged_cross-validation)).

### The price of purging
When label windows are long compared with the test blocks, purging removes a large share of training data; one
practitioner example puts it near 50% for 50-bar labels and 100-bar folds
([5x5x5x5: purging and embargo](https://5x5x5x5.github.io/quant-lessons/backtest/purging-embargo/)).

### Testing on decided labels only is a trap
A test that keeps only the observations where a barrier was hit uses the future: at entry nobody knows whether the
trade will time out. CandleCast's first barrier run made exactly this mistake and looked about 4x better than the honest
run (see below).

## Break-even accuracy and costs
For symmetric barriers of width *w* (as a return), round-trip cost *c* and probability *p* of hitting the profit
barrier first, ignoring timeouts, the expected result per trade is (2p − 1)·w − c. It breaks even at
**p\* = 0.5 + c / (2w)**.

### Example
With CandleCast's 2-hour barriers (median width 13.5 bps) and a 0.97 bps cost: p\* = 0.5 + 0.97/27 ≈ 53.6%. With a
next-candle trade, whose average move is far smaller than its cost, accuracy must be much higher still.

### Asymmetric barriers
With a take-profit of *a* and a stop of *b*, the break-even win rate is (b + c) / (a + b). A 2:1 reward-to-risk lets a
strategy break even below 40% (cost aside).

**Q:** A model is right 62% of the time. Can it still lose money?
**A:** Yes. If its average winning move is smaller than the trading cost, every trade loses on average. CandleCast's
next-candle model is right 62% on its most confident 2.9% of 15-minute candles, yet loses about 0.2 bps per trade after
an assumed retail cost.

## Many settings, one lucky result
Trying many horizons, widths, thresholds and pairs and keeping the best one is a form of overfitting: with enough tries,
some slices look profitable by chance. Any setting chosen this way must be confirmed on data it was not chosen on,
ideally later data (see 4.9 in the roadmap, honest testing).

## CandleCast experiment (2026-11-24)
Code: tools/research/triple_barrier.py. Data: MT5 15-minute candles, XAUUSD, EURUSD, GBPUSD, about 4 years each.
Features: the 16 in app/features.py. Walk-forward as app/train.py (second half of the days in 5 blocks, each predicted
by a model trained on earlier days); the barrier model is purged (no training label may end inside the test block).

### Cost assumption
MetaQuotes-Demo bars store a zero spread for EURUSD and GBPUSD, so costs were **assumed** for a retail account: XAUUSD
$0.35, EURUSD 1.0 pip, GBPUSD 1.3 pips per round trip (median 0.97 bps). Real costs depend on the broker; in India
EURUSD/GBPUSD trade as NSE futures and gold as MCX gold, with different charges.

### Results: next-candle model (today's question)
| Trades taken | Share of candles | Right | Gross bps/trade | After cost bps/trade |
|---|---|---|---|---|
| all | 100% | 51.46% | +0.07 | −0.87 |
| conf ≥ 0.02 | 38.7% | 53.25% | +0.18 | −0.76 |
| conf ≥ 0.05 | 7.9% | 57.29% | +0.48 | −0.45 |
| conf ≥ 0.08 | 2.9% | 62.06% | +0.73 | −0.21 |

The model's confidence does separate better calls from worse ones, but the moves are too small to pay the cost.
**Correction (found in [03-sessions.md](03-sessions.md)):** about 80% of the conf ≥ 0.08 calls sit within 90 minutes
of 5 p.m. New York, where bid-only candles show an untradable spread artifact; without that window the most confident
calls are right about 57%, not 62%.

### Results: barrier model (2-hour limit, 1σ·√h barriers, timeouts counted)
| Trades taken | Share of bars | Gross bps/trade | After cost bps/trade |
|---|---|---|---|
| all | 100% | +0.20 | −0.75 |
| conf ≥ 0.05 | 23.2% | +0.46 | −0.48 |
| conf ≥ 0.08 | 11.8% | +0.47 | −0.47 |

About 52% of bars timed out; 0.2% touched both barriers in one bar. Other settings (1-hour, 4-hour limits; 0.5σ
barriers) gave the same picture: small gross gains, mostly negative after cost. A few slices were positive (for example
GBPUSD at the highest confidence), but among 64 slices tried some are expected to be positive by chance, so none is
evidence of an edge.

### The trap that was caught
The first run tested only bars where a barrier was hit. It showed +1.6 to +2.2 bps per confident trade. Counting
timeouts, as a live trade must, removed most of that.

### Conclusions
1. Changing the question alone does not create an edge; the 16 candle-shape features do not carry enough information.
2. Accuracy is not profit: the most confident next-candle calls are right 62% of the time and still lose after cost.
3. The model's confidence is informative, which is what selective trading (4.1) and calibration (4.2) need.
4. Next: give the model new information (multi-timeframe trend, sessions, news times, volatility regime), then re-run
   this test with timeouts and costs included.

**Q:** Did triple-barrier labels make CandleCast's 15-minute model profitable?
**A:** No. With honest testing (timeouts included, purged walk-forward, assumed retail costs) both the next-candle and
the barrier model lose a fraction of a basis point per trade on average. The barrier label is the better question to
build on, but new information is needed first.
