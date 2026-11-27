# Other algorithms
> Why: LightGBM is one choice among many; the question is whether another kind of model would find an edge these data hold.

## Trees still lead on tabular data
Grinsztajn, Oyallon and Varoquaux, "Why do tree-based models still outperform deep learning on typical tabular data?",
NeurIPS 2022 (Datasets and Benchmarks): on 45 tabular datasets with hyperparameter search for each model, tree
ensembles (XGBoost, random forests) remained state of the art on medium-sized data (about 10,000 samples), even ignoring
their faster training. Neural networks struggle with some patterns trees learn easily and are hurt more by uninformative
features; the gap narrows as data grows (10,000 → 50,000)
([arXiv 2207.08815](https://arxiv.org/abs/2207.08815);
[NeurIPS 2022 paper](https://papers.nips.cc/paper_files/paper/2022/file/0378c7692da36807bdec87ab043cdadc-Paper-Datasets_and_Benchmarks.pdf)).

### What it means for CandleCast
CandleCast's inputs are tabular features with many uninformative or weak columns, the setting where trees do best. The
15-minute data (about 300,000 rows) is large enough for neural networks to be worth a try; the daily data (about 12,000
rows) is not.

**Q:** Would a deep neural network beat LightGBM on CandleCast's features?
**A:** Unlikely on the daily data: on medium-sized tabular data tree ensembles still beat deep learning (Grinsztajn et
al. 2022), especially with uninformative features; on the larger 15-minute data it is worth testing, not assuming.

## Candidates worth testing
1. **Regularised logistic regression:** few parameters, hard to overfit; a strong baseline for the daily model.
2. **Sequence models (LSTM, Transformer) on raw returns:** can learn patterns not in hand-made features, but need much
   data and careful leak-free testing; expect little on these markets.
3. **Ensembles of different model types:** combine as in [22-ensembles.md](22-ensembles.md).

## The limit no algorithm removes
Every model in this knowledge base faced the same ceiling: the inputs carry little information about the next move, and
costs are large. A better algorithm cannot find information the inputs do not contain ([01-target.md](01-target.md),
[15-costs.md](15-costs.md)).

## Status
Researched. Next: logistic regression versus LightGBM on the daily model, on Brier score.
