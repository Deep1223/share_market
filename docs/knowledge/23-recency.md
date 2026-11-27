# Weighting recent data
> Why: markets change (central-bank regimes, volatility, who trades); data from 2011 may describe a different market than 2026's, yet throwing it away loses information.

## Concept drift
The relationship between inputs and outcome can change over time ("concept drift"). Gama et al.'s survey classifies
drift-detection methods; CUSUM and its variant Page-Hinkley belong to the sequential-analysis group
([survey summary, Springer](https://link.springer.com/content/pdf/10.1007/s10994-013-5433-9.pdf);
[scikit-multiflow: PageHinkley](https://scikit-multiflow.readthedocs.io/en/stable/api/generated/skmultiflow.drift_detection.PageHinkley.html)).

### Evidence in CandleCast's own data
- EURUSD–GBPUSD correlation rose from about 0.5 (2015–2020) to 0.73–0.86 (2022–2026)
  ([16-correlation.md](16-correlation.md)).
- Gold's link to real yields broke around 2022 ([10-rates-yields.md](10-rates-yields.md)).
- The Fama coefficient on rate differentials changed sign after 2008 ([10-rates-yields.md](10-rates-yields.md)).

## Ways to favour recent data
1. **Rolling window:** train only on the last N years. Simple; loses old data entirely.
2. **Time-decay weights:** every sample gets a weight that shrinks with age (for example exponentially, or linearly as
   López de Prado proposes alongside uniqueness weights in *Advances in Financial Machine Learning*, ch. 4); LightGBM
   accepts per-row weights.
3. **Retrain often:** CandleCast's Chart Model retrains hourly on all data; the Prediction Lab keeps candidates and
   serves only those with forward evidence.

### The trade-off
Shorter memory adapts faster but has fewer samples and noisier estimates; with an edge as small as CandleCast's, noise
dominates quickly ([19-statistical-proof.md](19-statistical-proof.md)). The decay rate is one more setting to tune, with
the multiple-testing risk that brings.

**Q:** Why not train only on the latest year of data?
**A:** Markets do change, but one year of 15-minute data is about 25,000 bars per pair, and with an edge this small the
estimates become too noisy; decaying weights keep old data with less influence instead.

## Status
Researched. Not tested yet: a time-decay test (half-lives of 1, 2 and 4 years) on the 15-minute barrier model is the
natural next experiment.
