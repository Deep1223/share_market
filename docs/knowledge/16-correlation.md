# Correlation between the three pairs
> Why: EURUSD, GBPUSD and gold are all priced in dollars, so much of their movement is one movement, the dollar's; three trades in the same direction can be close to one big bet.

## A common dollar factor
Verdelhan, "The Share of Systematic Variation in Bilateral Exchange Rates", *Journal of Finance* 73(1): 375–418 (2018):
two factors explain 18% to 80% of monthly bilateral exchange-rate movements: the **dollar factor** (the average change
of the dollar against all other currencies, close to the first principal component) and the **carry factor** (high- vs
low-interest-rate currencies); the two are largely independent. The regressions are contemporaneous, so this does not
make exchange rates easy to forecast ([RePEc](https://econpapers.repec.org/RePEc:bla:jfinan:v:73:y:2018:i:1:p:375-418)).

**Q:** Why do EURUSD and GBPUSD often move together?
**A:** Both are quoted against the US dollar, and a common dollar factor (the dollar's move against all currencies)
drives a large share of every dollar exchange rate.

## CandleCast's numbers
Daily returns, Dec 2010 – Nov 2026 (MT5 data, 09:30 IST days):

| | XAUUSD | EURUSD | GBPUSD |
|---|---|---|---|
| XAUUSD | 1.00 | 0.34 | 0.27 |
| EURUSD | 0.34 | 1.00 | 0.62 |
| GBPUSD | 0.27 | 0.62 | 1.00 |

### It changes over time
| Year | EURUSD–GBPUSD | XAUUSD–EURUSD | XAUUSD–GBPUSD |
|---|---|---|---|
| 2012 | +0.70 | +0.45 | +0.34 |
| 2016 | +0.53 | +0.34 | −0.16 |
| 2019 | +0.50 | +0.44 | +0.14 |
| 2022 | +0.73 | +0.37 | +0.38 |
| 2023 | +0.83 | +0.53 | +0.54 |
| 2024 | +0.78 | +0.39 | +0.41 |
| 2025 | +0.79 | +0.34 | +0.30 |
| 2026 | +0.86 | +0.44 | +0.45 |

60-day EURUSD–GBPUSD correlation has ranged from 0.20 to 0.92 (median 0.67; 0.83 at the end of the sample); 60-day
gold–EURUSD from −0.39 to 0.78 (median 0.44; 0.21 at the end). In 2016, the year of the Brexit vote, gold and GBPUSD
moved against each other over the year.

### Recent years are more correlated
EURUSD and GBPUSD moved together more since 2022 (0.73–0.86) than in 2015–2020 (about 0.50–0.56, apart from 2018), so
they are closer than ever to one trade.

## What it means for risk
### Three trades, how many bets?
For equal-risk positions, the combined risk of *n* trades all in the same direction is √(Σ correlations) times one
trade's: √3 = 1.73x if independent, 3x if perfectly correlated. With the last 500 days' correlations, three
same-direction trades in XAUUSD, EURUSD and GBPUSD carry **2.46x** the risk of one: closer to one oversized bet than to
three separate ones.

### What Paper Trading does
Pairs correlated above `corr_limit` (default 0.7, measured over 60 days) share one risk budget, and correlated trades in
the same direction may together risk at most `SHARED_RISK` (1.5) single trades' budgets (app/paper.py). At the end of
the sample EURUSD–GBPUSD (0.83) share a budget; gold–EURUSD (0.21) does not.

### Opposite directions hedge
A long EURUSD and a short GBPUSD largely offset each other's dollar exposure; what remains is a bet on EUR against GBP.
That may be intended, but it is not two independent views.

## Rules
1. Count same-direction trades in the three pairs together when sizing ([14-risk-management.md](14-risk-management.md)).
2. Watch the 60-day correlation, not the long-run average: it moves a lot.
3. A model's three "independent" calls on the same day are mostly one call on the dollar; their track records are not
   three independent proofs ([19-statistical-proof.md](19-statistical-proof.md)).

**Q:** How much risk do three equal-risk long trades in XAUUSD, EURUSD and GBPUSD carry together?
**A:** About 2.5 times one trade's risk with recent correlations: more than the 1.7 times of independent bets, because
all three move with the dollar.
