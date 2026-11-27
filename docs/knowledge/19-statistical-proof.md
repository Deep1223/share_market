# Proof: how many trades show a real edge
> Why: a 53% win rate over 50 trades proves nothing; over 5,000 it might. Knowing how much evidence an edge needs stops both premature confidence and premature giving up.

## Win rate: significance is different from detection power
For an observed win rate *p* near 50%, the standard error is approximately 0.5/√n. The rough threshold
**n ≈ (z · 0.5 / (p − 0.5))²** says when that *observed* result reaches a significance boundary under a normal
approximation. It is not a prospective sample-size calculation with a stated probability of detecting a true edge.

| Observed win rate | Approximate one-sided threshold (z = 1.645) | Approximate two-sided threshold (z = 1.96) |
|---|---|---|
| 60% | 68 | 96 |
| 55% | 271 | 384 |
| 53% | 752 | 1,067 |
| 52% | 1,691 | 2,401 |
| 51% | 6,765 | 9,604 |

For planning, specify significance **and power**. To distinguish a true 55% win rate from 50% with 80% power and
5% significance needs approximately **617 independent trades one-sided, or 783 two-sided**, using the normal
approximation. For 53%, it is roughly **1,716 or 2,178**. Exact binomial methods can differ.
The approximation is n ≈ [z_alpha √(p0(1−p0)) + z_power √(p1(1−p1))]² / (p1−p0)², with p0=0.5;
use z_alpha=1.645 one-sided or 1.96 two-sided, and z_power≈0.842 for 80% power.
See [NIST: sample sizes for testing proportions](https://itl.nist.gov/div898/handbook/prc/section2/prc242.htm).

These calculations assume independent trades and a prespecified test. Overlap, unequal payoffs, repeated reviews
and selecting among many strategies need additional treatment; win rate alone does not establish profit after costs.

### What it means for six months of paper trading
About 125 trading days at 2 trades a day is about 250 trades. That is below even the approximate one-sided
significance threshold for an observed 55% rate, and well below the sample needed for 80% power at a true 55% rate.
Six months does not by itself establish an edge.

## Profit per trade: how many trades
When payoffs vary, test the average result instead: with per-trade standard deviation *s* and true mean *m*, a
t-statistic of 2 needs **n ≈ (2s / m)²** trades. CandleCast's 2-hour barrier trades have *s* of roughly 13 bps (the
barrier width); to show a mean of +1 bps needs about (2 × 13 / 1)² ≈ 680 trades, and +0.5 bps about 2,700.

## Sharpe ratio: how many years
An annualised Sharpe ratio SR measured over T years has a t-statistic of about **SR × √T** (independent returns). A
t of 2 needs T ≈ (2 / SR)²: SR 2 → 1 year, SR 1 → 4 years, SR 0.5 → 16 years. A modest strategy needs a long
record to be distinguishable from luck.

### Minimum track record length
Bailey and López de Prado's probabilistic Sharpe ratio gives the track-record length needed to reject "the true Sharpe
ratio is below a threshold" at a chosen confidence; the more skewed or fat-tailed the returns, the longer it must be
([Journal of Risk: The Sharpe ratio efficient frontier](https://www.risk.net/journal-risk/2223785/sharpe-ratio-efficient-frontier)).

## Many tries inflate the best result
### The problem
Testing many strategies, settings or features and keeping the best one selects luck: among enough random strategies,
one will look excellent in a backtest. CandleCast's own experiments tried dozens of slices; a few looked profitable by
chance ([01-target.md](01-target.md), [05-volatility-regime.md](05-volatility-regime.md)).

### Deflated Sharpe ratio
Bailey and López de Prado, "The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest Overfitting and
Non-Normality", *Journal of Portfolio Management* 40(5): 94–107 (2014): adjusts a Sharpe ratio for the number of trials
behind it and for non-normal returns ([SSRN 2460551](https://papers.ssrn.com/abstract=2460551)).

### Probability of backtest overfitting
Bailey, Borwein, López de Prado and Zhu, "The Probability of Backtest Overfitting", *Journal of Computational Finance*
(2017): estimates the chance that the configuration chosen as best in-sample underperforms out of sample, and gives a
minimum backtest length for a number of trials ([eScholarship PDF](https://escholarship.org/content/qt2329p290/qt2329p290.pdf)).

### Practical defences
1. Count and record every variant tried, not just the winner.
2. Confirm a chosen setting on data it was not chosen on, ideally later data (forward testing, paper trading).
3. Prefer effects that repeat across pairs, periods and label definitions (as the higher-timeframe features did in
   [02-multi-timeframe.md](02-multi-timeframe.md)) over one strong slice.

**Q:** How many trades are needed to show that a 53% win rate is better than a coin flip?
**A:** An *observed* 53% reaches a rough 5% significance boundary around 750 independent trades one-sided
(1,070 two-sided). To plan for an 80% chance of detecting a *true* 53% rate instead needs approximately 1,716
one-sided or 2,178 two-sided. Neither calculation accounts for strategy selection or trading costs.

**Q:** Why can't the best of many backtests be trusted at face value?
**A:** Picking the best of many tries selects the luckiest; its true performance is lower. The deflated Sharpe ratio and
the probability of backtest overfitting correct for the number of tries.
