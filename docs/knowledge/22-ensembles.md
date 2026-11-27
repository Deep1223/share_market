# Ensembles: combining models
> Why: CandleCast has several forecasters (Chart Model, Pair Moves Model, AI Analyst) and the Final Prediction combines them; how to weight them is a decision with a well-studied answer.

## The forecast combination puzzle
Clemen (1989), reviewing the evidence, asked why the **simple average** of forecasts is so robust. Stock and Watson
(2004) named the "forecast combination puzzle": simple combinations repeatedly beat sophisticated, adaptively weighted
ones ([Claeskens et al.: On the forecast combination puzzle, arXiv 1505.00475](https://arxiv.org/pdf/1505.00475);
[Elliott: combination notes](https://econweb.ucsd.edu/~gelliott/Combination.pdf)).

### Why: estimating the weights is costly
Smith and Wallis (2009): the estimated "optimal" weights carry sampling error; when the true optimal weights are close
to equal, the simple average dominates. Claeskens et al. treat the estimated weights as random and derive the
combination accordingly ([arXiv 1505.00475](https://arxiv.org/pdf/1505.00475)).

### Other explanations
Hendry and Clements (2004): when all models are misspecified and there are structural breaks, weights tuned to the past
can do worse than equal ones; Elliott and co-authors show optimal and equal weights can differ a lot while their losses
differ little ([MSSANZ 2015: Chan](https://www.mssanz.org.au/modsim2015/E5/chan.pdf);
[Elliott: forecastability](https://econweb.ucsd.edu/~gelliott/fcforecastability.pdf)).

**Q:** Why does a simple average of forecasts often beat "optimally" weighted combinations?
**A:** The optimal weights must be estimated from limited, noisy data; the estimation error usually costs more than the
small gain from unequal weights, especially when the forecasters are about equally good.

## What it means for CandleCast
1. Start from equal weights (or weights only slightly tilted), and move to record-based weights only when the records
   are long enough to separate the models ([19-statistical-proof.md](19-statistical-proof.md)).
2. Combine **calibrated** probabilities ([21-calibration.md](21-calibration.md)); averaging an overconfident model with
   a calibrated one lets the overconfident one dominate the extremes.
3. A model that is worse than a constant forecast (Brier above 0.25, like today's daily Chart Model,
   [06-momentum-carry.md](06-momentum-carry.md)) should get no weight until it improves.
4. The three pairs' calls on one day are correlated ([16-correlation.md](16-correlation.md)); a combination's record
   grows more slowly than its number of calls suggests.

## Status
Researched. The Final Prediction's weighting can be reviewed against these points once the Scorekeeper's records for
each model are long enough.
