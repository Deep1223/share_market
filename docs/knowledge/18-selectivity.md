# Trading only strong signals
> Why: a model that is barely better than a coin flip on average can still be clearly better on its most confident calls; skipping the rest trades coverage for accuracy, and saves the cost of every skipped trade.

## Selective classification: the reject option
A classifier may abstain when unsure. C. K. Chow (1970) set out the error–reject trade-off: with a cost for abstaining
below the cost of an error, the optimal rule ("Chow's rule") abstains when the top class probability is below a
threshold set by those costs. This is optimal when the probabilities are accurate (calibrated)
([Optimal strategies for reject option classifiers, arXiv 2101.12523](https://ar5iv.labs.arxiv.org/html/2101.12523)).

### Risk–coverage curves
Geifman and El-Yaniv (2017) turned a model's confidence score into a selective rule that keeps the error rate below a
target with high probability while answering as many cases as possible (coverage); on ImageNet top-5 they guaranteed 2%
error with 99.9% probability at almost 60% coverage ([arXiv 1705.08500](https://arxiv.org/abs/1705.08500)).

### In trading terms
Coverage is the share of bars or days traded; risk is the error rate, or better the loss after costs. Every skipped
trade also skips its cost, which matters more the smaller the edge ([15-costs.md](15-costs.md)).

**Q:** What is the reject option?
**A:** Letting a model abstain when its confidence is below a threshold, trading fewer decisions (coverage) for fewer
errors on the ones it makes.

## It only works if confidence means something
### Calibration first
A threshold of "trade above 58%" assumes that 58% means 58%. Probabilities from boosted trees are often not
calibrated; see [21-calibration.md](21-calibration.md).

### Confidence can come from the wrong place
CandleCast's 15-minute model was most confident where bid-only data shows an untradable rollover pattern: about 80% of
its most confident calls fell within 90 minutes of 5 p.m. New York ([03-sessions.md](03-sessions.md)). Selecting on
confidence selected the artifact. Check *where* the confident calls sit (time of day, news, regime) before trusting them.

## CandleCast's numbers
15-minute models, rollover window left out, walk-forward (16 + higher-timeframe features,
[05-volatility-regime.md](05-volatility-regime.md) run):

| Calls traded | Share of bars | Right (next candle) | Gross bps (barrier model) |
|---|---|---|---|
| all | 100% | about 51% | +0.2 |
| conf ≥ 0.05 | about 4% (next candle) / 23% (barrier) | 53.6% | +0.47 |
| conf ≥ 0.08 | about 0.5% / 9% | 56.9% | +0.62 to +1.00 (varies by run) |

Accuracy and gross edge rise with confidence, so the confidence is informative; but even the top slice is below the
Indian route's cost per trade (2–10 bps), so selectivity alone does not make the 15-minute models tradable.

### What Paper Trading does
Automatic mode takes a call only when it is at least `edge` (default 0.08) away from 50%, i.e. above 58% or below 42%
(app/paper.py).

## Rules
1. Choose the threshold on past data and test it on later data; a threshold picked on the test set is overfitted.
2. Report coverage with accuracy: "62% right" means little without "on 0.5% of bars".
3. Recheck after any change to the data or the model; the confident region moves.

**Q:** CandleCast's 15-minute model is right 57% of the time on its most confident calls. Why not trade them?
**A:** Those calls are only about 0.5% of bars and their average gross gain is around 1 bps, below the Indian route's
2–10 bps cost per trade; higher accuracy on a small move still loses after costs.
