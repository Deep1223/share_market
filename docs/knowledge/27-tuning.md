# Hyperparameter tuning
> Why: LightGBM's settings (learning rate, leaves, minimum leaf size, regularisation) change how much noise it fits; tuning helps, but every setting tried is one more chance to fit luck.

## Random beats grid
Bergstra and Bengio, "Random Search for Hyper-Parameter Optimization", *Journal of Machine Learning Research* 13:
281–305 (2012): randomly chosen trials are more efficient than a grid; with the same budget, random search finds models as
good or better, because only a few settings matter and a grid wastes trials on the unimportant ones. They propose random
search as the baseline for adaptive methods ([JMLR](https://jmlr.org/papers/v13/bergstra12a.html)).

## Adaptive search: Optuna
Akiba et al., "Optuna: A Next-generation Hyperparameter Optimization Framework", KDD 2019 (pp. 2623–2631): a
define-by-run interface (the search space is built while the objective runs), efficient search and pruning of
unpromising trials ([arXiv 1907.10902](https://arxiv.org/abs/1907.10902v1)). Which sampler it uses by default was not
confirmed here.

**Q:** Why did Bergstra and Bengio find random search better than grid search?
**A:** Usually only a few hyperparameters matter; a grid spends most trials repeating values of the unimportant ones,
while random trials try many more distinct values of the important ones.

## What CandleCast does now
The Chart Model (app/chart_model.py) tries two settings each hour: the current best and one random variation, scored by
walk-forward accuracy, and keeps the better one. It is a slow random walk over settings, chosen on accuracy, which is
not the measure that matters after costs.

## Cautions
1. Tune on a validation period and judge on a later, untouched one; tuning on the test blocks overfits them.
2. Count the trials ([19-statistical-proof.md](19-statistical-proof.md)); hourly retuning for months adds up to
   thousands.
3. Score what matters: calibrated Brier score or result after costs, not raw accuracy.
4. Prefer settings that regularise (larger minimum leaf size, stronger L2, fewer leaves) when the signal is weak.

## Status
Researched. Next: score the Chart Model's hourly choice by Brier score on a separate validation period.
