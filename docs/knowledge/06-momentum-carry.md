# Momentum over weeks and months, and carry
> Why: trend persistence over months is the best-documented return pattern across futures and currencies; carry is the other classic currency premium. Both work on long horizons, and both can fail badly.

## Time-series momentum
Moskowitz, Ooi and Pedersen, "Time series momentum", *Journal of Financial Economics* 104(2): 228–250 (2012). Across 58
liquid equity-index, currency, commodity and bond futures, an instrument's own past return predicts its future return:
returns persist for 1 to 12 months and partially reverse over longer horizons, which the authors link to initial
under-reaction and delayed over-reaction. A diversified portfolio of these strategies earns substantial abnormal returns
with little exposure to standard factors and does best in extreme markets
([RePEc](https://econpapers.repec.org/RePEc:eee:jfinec:v:104:y:2012:i:2:p:228-250);
[SSRN](https://papers.ssrn.com/abstract=2089463);
[paper PDF](https://fairmodel.econ.yale.edu/ec439/jpde.pdf)).

### The rule
Long an instrument whose past-year return is positive, short one whose return is negative
([Manchester: The Trend is Your Friend](https://pure.manchester.ac.uk/ws/portalfiles/portal/39718724/The_Trend_is_Your_Friend_Time_Series_Momentum_Strategies_Across_Equity_and_Commodity_Markets.pdf)),
with positions scaled so each instrument contributes similar volatility. The exact holding periods tested are in the
paper; a one-month holding period was not confirmed from the sources found.

### A century of evidence
Hurst, Ooi and Pedersen, "A Century of Evidence on Trend-Following Investing", *Journal of Portfolio Management*
(Fall 2017): a time-series momentum strategy built from 1880 onward on 67 markets (29 commodities, 11 equity indices,
15 bond markets and currency pairs) was consistently profitable over the following 110+ years
([AQR](https://www.aqr.com/insights/research/journal-article/a-century-of-evidence-on-trend-following-investing);
[paper PDF](https://fairmodel.econ.yale.edu/ec439/hurst.pdf)).

### Why diversification matters
The documented returns come from many instruments at once: each single market's trend signal is noisy, and the
portfolio's strength is that trends in different markets are partly independent. With only three instruments, two of
them closely related (EURUSD and GBPUSD), that benefit is mostly missing.

**Q:** What is time-series momentum?
**A:** Holding an asset long when its own return over the past months is positive and short when it is negative; it
differs from cross-sectional momentum, which ranks assets against each other.

## Currency momentum (cross-sectional)
Menkhoff, Sarno, Schmeling and Schrimpf, "Currency momentum strategies", *Journal of Financial Economics* 106(3):
660–684 (2012): past-winner currencies beat past losers by up to about 10% a year; the returns behave differently from
carry trades, are not explained by standard risk factors, are only partly explained by transaction costs, and are hard
to exploit because of limits to arbitrage
([RePEc](https://econpapers.repec.org/RePEc:eee:jfinec:v:106:y:2012:i:3:p:660-684);
[BIS working paper 366](https://www.bis.org/publ/work366.pdf)). This needs many currencies to rank; with two currency
pairs it cannot be applied.

## Carry
### The trade
Borrow in a low-interest currency, invest in a high-interest one, and earn the rate difference, as long as the
exchange rate does not move against you by more. In spot FX the difference shows up as the daily rollover (swap)
credited or charged at 5 p.m. New York ([03-sessions.md](03-sessions.md)).

### Crash risk
Brunnermeier, Nagel and Pedersen, "Carry Trades and Currency Crashes", *NBER Macroeconomics Annual 2008* (vol. 23,
2009; NBER w14473): exchange-rate moves between high- and low-rate currencies are negatively skewed, carry trades
unwind suddenly when risk appetite and funding liquidity fall, and funding-liquidity measures help predict currency
moves ([NBER w14473](https://www.nber.org/papers/w14473)). In plain words: carry earns small steady gains and
occasionally loses a lot at once.

### Where it applies to CandleCast
- EURUSD and GBPUSD: carry is the US rate versus the euro-area or UK rate; it matters for positions held for days, through
  the swap, and as a slow-moving driver (10-rates-yields.md covers the rates).
- Gold pays no interest, so holding it long against dollars costs roughly the dollar rate (less the gold lease rate);
  higher real US rates are commonly linked to weaker gold (see the rates lesson).
- MT5 gives today's swap rates, not their history, so carry cannot be back-tested from MT5 alone.

**Q:** Why can a carry trade lose years of gains in days?
**A:** Its payoff is negatively skewed: when risk appetite or funding dries up, many carry traders unwind at once and the
high-rate currency falls sharply (Brunnermeier, Nagel and Pedersen 2008).

## CandleCast experiment (2026-11-24)
Code: tools/research/momentum.py. Daily candles (09:30 IST days, from MT5 hourly bars): XAUUSD from Dec 2009 (4,400
days), EURUSD and GBPUSD from Dec 2010 (4,151 days). Costs as assumed in [01-target.md](01-target.md), charged on every
change of position.

### 1. Time-series momentum, vol-scaled to 10% a year
Hold the sign of the past L-day return, sized by 60-day volatility (capped at 3x); annual return and Sharpe ratio after
cost (full period / since 2022):

| Lookback | XAUUSD | EURUSD | GBPUSD |
|---|---|---|---|
| 20 days | +4.8% SR 0.45 / SR 0.74 | −1.7% SR −0.16 / SR 0.32 | −1.7% SR −0.17 / SR −0.03 |
| 60 days | +6.2% SR 0.59 / SR 1.01 | −0.4% SR −0.04 / SR −0.22 | +3.3% SR 0.32 / SR −0.11 |
| 120 days | +5.7% SR 0.54 / SR 1.22 | +2.2% SR 0.21 / SR 0.17 | −1.2% SR −0.12 / SR −0.40 |
| 250 days | +4.9% SR 0.47 / SR 0.91 | 0.0% SR 0.00 / SR 0.32 | −1.2% SR −0.12 / SR −0.04 |

### 2. The check that changes the reading: buy-and-hold
| | Buy-and-hold, vol-scaled (full / since 2022) | Momentum (120 days) long share | Momentum's short days |
|---|---|---|---|
| XAUUSD | +6.9% SR 0.65 / +13.0% SR 1.23 | long 64% of days | lost (−0.7% a year) |
| EURUSD | −2.6% SR −0.25 / −2.9% SR −0.28 | long 44% | earned +4.8% a year |
| GBPUSD | −2.4% SR −0.23 / −3.3% SR −0.32 | long 50% | earned +1.7% a year |

Gold's momentum profits are no better than simply holding gold, which rose through most of these 16 years; its
short positions lost. On EURUSD, momentum caught part of the dollar's long rise (its short days earned), but the
overall Sharpe stays small (0.21 at best). Three instruments and one dominant trend each are too little to separate a
momentum effect from the period's direction.

### 3. Momentum features in the daily LightGBM model
11,936 daily rows, walk-forward over the second half:

| Features | Right | Brier score | Avg net per day |
|---|---|---|---|
| 16 (today) | 49.65% | 0.2546 | −2.05 bps |
| 16 + momentum | 49.49% | 0.2547 | −0.87 bps |

Both are worse than a coin flip (a constant 50% forecast scores Brier 0.2500). The daily ML model has too little data
(about 12,000 rows) for 16–21 features and overfits; momentum features do not rescue it.

### Conclusions
1. Long-horizon trend is real in the literature, but its strength comes from diversification across many markets; on
   three related instruments our data cannot confirm it beyond each market's long trend.
2. Always compare a trend rule with buy-and-hold over the same period: a rule that is mostly long a rising asset
   looks like skill.
3. The daily chart model is not useful as it stands (Brier above 0.25). For daily calls, fewer inputs and simpler,
   regularised models are the direction to test (see the methods lessons); momentum features alone: not adopted.

**Q:** CandleCast's momentum rule earned a Sharpe ratio of about 0.5 on gold since 2009. Is that a momentum edge?
**A:** No. Holding gold scaled to the same volatility earned a Sharpe of 0.65 over the same years, and the momentum
rule's short trades lost money; the result reflects gold's long rise, not trend timing.
