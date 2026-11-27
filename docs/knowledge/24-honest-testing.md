# Honest testing
> Why: every mistake CandleCast's research caught made a model look better than it was; a test is only worth its weakest assumption.

## The rules, each with the mistake it prevents
### 1. Walk forward, never shuffle
Train only on data before the test period; random k-fold mixes future and past. app/train.py tests the second half of
the days in five blocks, each predicted by a model trained only on earlier days.

### 2. Purge overlapping labels; embargo after the test block
When a label spans several bars, training rows whose label window reaches into the test period leak its outcome
(López de Prado's purged cross-validation; [Wikipedia](https://en.wikipedia.org/wiki/Purged_cross-validation)). See
[01-target.md](01-target.md).

### 3. Test every bar a trade could be opened on
Dropping bars whose outcome was undecided (timeouts) uses the future; it inflated CandleCast's first barrier result
about fourfold ([01-target.md](01-target.md)).

### 4. Higher-timeframe data only once it is final
Join hourly and daily values by the time they become known, and prove it with a leak test that wrecks every later value
([02-multi-timeframe.md](02-multi-timeframe.md)).

### 5. Know what the data really is
MT5 bars are bid prices: around the 5 p.m. New York rollover the spread creates a "move" that cannot be traded; about
80% of the 15-minute model's most confident calls sat there ([03-sessions.md](03-sessions.md)). The rollover band is
now excluded from training and testing (app/train.py, app/research_features.py).

### 6. Charge realistic costs
Spot costs of about 1 bps understate the Indian route's 2–10 bps ([15-costs.md](15-costs.md)); the cost assumption
changes the conclusion more than any feature did.

### 7. Compare with simple baselines
A momentum rule's Sharpe ratio of 0.5 on gold was no better than holding gold ([06-momentum-carry.md](06-momentum-carry.md));
a Brier score must beat 0.25, a constant 50% forecast ([21-calibration.md](21-calibration.md)).

### 8. Count the tries
Keep a record of every variant tested; the best of many is biased upward (deflated Sharpe ratio, probability of
backtest overfitting: [19-statistical-proof.md](19-statistical-proof.md)).

### 9. Expect noise between runs
Shifting the sample start by about 20 days moved a result from +1.00 to +0.62 bps ([05-volatility-regime.md](05-volatility-regime.md));
trust only effects that repeat across runs, pairs and label types.

### 10. Confirm forward
The final test is data that did not exist when the model was chosen: the Prediction Lab's forward forecasts, the
Scorekeeper's record and Paper Trading.

**Q:** Name three mistakes that made CandleCast's models look better than they were.
**A:** Testing only bars whose barrier outcome was decided (ignoring timeouts), training on the untradable rollover
spread artifact in bid-only data, and assuming spot trading costs of about 1 bps instead of the Indian route's 2–10 bps.

## Status
Applied: walk-forward, purging, timeouts, leak tests, rollover exclusion (Chart Model and Prediction Lab). Pending:
calibration of published probabilities ([21-calibration.md](21-calibration.md)).
