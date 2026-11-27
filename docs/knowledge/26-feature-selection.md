# Feature selection
> Why: every extra input is a chance for the model to fit noise; with an edge this small, fewer and better inputs often beat more.

## Measuring importance
López de Prado (*Advances in Financial Machine Learning*, ch. 8) compares three methods
([mlfinance: chapter 8](https://sipemu.github.io/mlfinance/examples/ch08_feature_importance/);
[Hudson & Thames](https://hudsonthames.org/?p=3869)):

### MDI: mean decrease impurity
Free with tree models (LightGBM's split gain is similar); computed **in sample**, so it rewards features the model
overfitted to.

### MDA: mean decrease accuracy (permutation)
Shuffle one feature in held-out data and measure the loss of score; works with any model and is out of sample.

### SFI: single feature importance
Train on each feature alone, score out of sample; free of substitution effects but blind to features that only help in
combination.

### Substitution effects
With two highly correlated features, MDI and MDA can call one important and the other redundant, or both unimportant
(shuffling one leaves its twin); clustering correlated features first and scoring clusters fixes much of this
([open-quant: feature diagnostics](https://open-quant.github.io/openquant/modules/feature-diagnostics);
[IBKR Quant: cluster-based feature selection](https://www.interactivebrokers.com/campus/ibkr-quant-news/the-amazing-efficacy-of-cluster-based-feature-selection/)).

**Q:** Why is in-sample feature importance (MDI) misleading for trading models?
**A:** It measures how much the model used a feature while fitting the training data, including fitting noise; only
out-of-sample measures (MDA, SFI) show whether the feature helps on new data.

## What CandleCast's experiments show
Adding feature families one at a time with honest tests: higher-timeframe features helped (same sign in two tests);
session clocks, regime measures, round numbers, momentum and chart patterns did not, and several made results worse
([02](02-multi-timeframe.md), [03](03-sessions.md), [05](05-volatility-regime.md), [06](06-momentum-carry.md),
[07](07-round-numbers.md)). The daily model, with about 12,000 rows and 16–21 features, is worse than a constant
forecast: a case for fewer inputs.

## Status
Researched. Next: clustered permutation importance (MDA by feature cluster) on the 15-minute and daily models, and a
daily model with a handful of inputs.
