# Trade journal
> Why: a record of every trade and the reason for it turns a run of results into evidence, and exposes the habits that quietly cost money: trading too often, holding losers, breaking one's own rules.

## What the research says about individual traders
### Trading too much
Barber and Odean, "Trading Is Hazardous to Your Wealth: The Common Stock Investment Performance of Individual
Investors", *Journal of Finance* 55(2): 773–806 (2000): in a large discount broker's household accounts, 1991–1996, the
most active traders earned about 11.4% a year against 17.9% for the market; the authors attribute the high trading,
and the poor results, to overconfidence
([RePEc](https://econpapers.repec.org/RePEc:bla:jfinan:v:55:y:2000:i:2:p:773-806);
[paper PDF](https://faculty.haas.berkeley.edu/odean/Papers%20current%20versions/Individual_Investor_Performance_Final.pdf)).

### Holding losers, selling winners
The disposition effect: investors hold losing positions too long and sell winners too soon, which Barber and Odean link
to the wish to avoid regret ([Barber and Odean: The Courage of Misguided Convictions](https://faculty.haas.berkeley.edu/odean/Papers/courage.html)).
Odean's 1998 paper on the reluctance to realise losses is the classic reference; its details were not checked here.

### In India today
More than 75% of individual F&O traders who lost money kept trading after consecutive loss years (SEBI, September 2024;
see [14-risk-management.md](14-risk-management.md)).

**Q:** What did Barber and Odean (2000) find about the most active individual traders?
**A:** They earned about 11.4% a year against the market's 17.9% (1991–1996): trading costs and overconfidence turned
activity into underperformance.

## What to record
### For every trade
1. Date, time, pair, contract, direction, size, entry, stop, target.
2. The model's probability and which model (Chart, Pair Moves, AI Analyst, Final Prediction).
3. The reason in one sentence, written **before** entering.
4. Costs paid (brokerage, charges, spread) and the result after costs.
5. Exit reason: target, stop, time, manual (and why).
6. Rule breaks: size above the limit, trading at the rollover or a news release, moving a stop.

### Weekly review
- Results after costs, by pair, model, time of day and exit reason.
- Rule breaks and what they cost.
- Whether results match the backtest's expectations, given the number of trades
  ([19-statistical-proof.md](19-statistical-proof.md)).

## What CandleCast records already
Paper Trading stores every trade with its prices, size, charges and exit reason, and computes a trust check and risk of
ruin from the closed trades (app/paper.py); the Scorekeeper scores every model call against what happened. What it
cannot record is the trader's reason and rule breaks: that part of the journal is the trader's.

## Rules
1. Write the reason before the trade, not after.
2. Never delete a bad trade from the record; the bad ones are the lesson.
3. Judge the system by the full record over enough trades, not by the last few.
