# Silver and stock indices (intermarket links)
> Why: gold rarely moves alone: silver moves with it, and the mood in stock markets (risk-on or risk-off) moves both gold and the dollar; other markets can show a move a little earlier or confirm it.

## Gold and silver
### How closely they move
CME Group: the one-year rolling correlation of daily gold and silver moves has hovered around +0.8 since 2004
([CME Group: four factors driving gold relative to silver, 2024](https://www.cmegroup.com/insights/economic-research/2024/four-factors-driving-gold-prices-relative-to-silver.html));
a later CME note gives a range of 0.68–0.95 and says the two metals recently had their weakest correlation in over two
decades ([CME Group: four major drivers of the gold–silver ratio, 2025](https://www.cmegroup.com/insights/economic-research/2025/four-major-drivers-of-the-gold-silver-price-ratio.html)).

### Silver is gold with more volatility, and more industry
Positive correlation with much higher volatility gives silver a high beta to gold. Short-term changes in the gold–silver
ratio appear to follow China's industrial growth; even when correlation is high the ratio can move a great deal
([CME Group 2024](https://www.cmegroup.com/insights/economic-research/2024/four-factors-driving-gold-prices-relative-to-silver.html);
[Kitco: what's driving the gold:silver ratio, 2025](https://www.kitco.com/news/article/2025-06-25/whats-driving-goldsilver-ratio-cmes-norland)).

### Lead–lag
No source was found showing that silver's intraday moves lead gold's (or the reverse); that would need tick-level study.
Treat any "silver leads gold" claim as untested.

**Q:** Why does silver move more than gold on the same news?
**A:** The two are highly correlated (about 0.7–0.95 on daily moves) but silver is much more volatile and partly an
industrial metal, so it has a high beta to gold.

## Stock indices and risk appetite
### Risk-on, risk-off
When investors turn cautious ("risk-off"), stocks fall, and money often moves to the dollar and to safe havens such as
gold; carry trades unwind suddenly when risk appetite and funding liquidity fall (Brunnermeier, Nagel and Pedersen 2008,
see [06-momentum-carry.md](06-momentum-carry.md)). The direction for gold is not fixed: in a dash for cash, gold can be
sold with everything else.

### What MetaTrader 5 offers
MetaQuotes-Demo lists 26 indices (US500, US30, USTEC, DE40, UK100, JPN225 and others) and metals including XAGUSD
(silver), XPTUSD and XPDUSD. Reading them goes beyond the three-pair data boundary and needs the owner's approval.

## Ideas to test once approved
1. Silver's last-hour and last-day return as features for gold (completed bars only,
   [02-multi-timeframe.md](02-multi-timeframe.md)).
2. The gold–silver ratio's deviation from its recent average.
3. US500's last-day return and drawdown as a risk-mood feature for all three pairs.
4. A leak test for every feature: other markets close and reopen at different times (US500 has its own session breaks),
   so "the last completed bar" must be checked per market.

## CandleCast experiment (2026-11-24)
Code: tools/research/world_markets.py, with the owner's OK of 2026-11-24. These are MT5 hourly bars:

| Symbol | Hourly bars from |
|---|---|
| XAGUSD | 2012 |
| US500, DE40 | 2016 (sparse before) |
| JPN225 | 2019 |
| UK100 | 2020 |
| TLT (US 20-year Treasury ETF, US hours) | 2012 |

There are two feature groups:
- **Silver:** returns over 1, 4, 24 and 120 hours, its volatility, and the gold–silver ratio's z-score.
- **Risk:** the index and TLT returns and volatility, plus month-to-date US500 minus DE40 (the month-end rebalancing
  signal, see below).

Each market's last bar counts only once it has closed, on clock time, so a closed market's gap is not read as one bar.
The leak test moved 0 values. The test uses the Prediction Lab protocol with the rollover window left out.

| Interval | Group | Selection skill | Holdout skill | Range loss vs without |
|---|---|---|---|---|
| 1h | silver | −0.20% | −0.13% | 2.563 vs 2.556 bps |
| 1h | risk | −0.17% | −0.14% | 2.571 vs 2.556 bps |
| 1d | silver | −1.27% | −0.32% | 13.35 vs 13.30 bps |
| 1d | risk | −3.00% | +0.32% | 13.55 vs 13.30 bps |

- **1d risk's holdout gain is noise.** Its confidence interval was [1.5, 14.2]×10⁻⁴, the one positive interval in
  seven groups tried on the same holdout. The selection period, which is what the lab chooses on, rejected it. It made
  no confident call.
- **One feature at a time:** no silver or index feature passed |t| > 3 with the same sign in both halves, hourly or
  daily.

### Month-end rebalancing, tested as a trade
Melvin and Prins, "Equity hedging and exchange rates at the London 4 p.m. fix", *Journal of Financial Markets* 22
(2015) ([RePEc](https://ideas.repec.org/a/eee/finmar/v22y2015icp50-72.html);
[ECB workshop slides](https://ecb.eu/events/pdf/conferences/131216/Third_FX_Workshop_MELVIN_PRINS_Equity%20hedging%20and%20exchange%20rates%20Nov%202013.pdf)).
It found that equity gains over the month predict currency depreciation into the end-of-month fix, as hedged
foreign-equity holders rebalance. The test, run over 2016–2026, takes the sign of month-to-date US500 minus DE40 at
09:00 London on each month's last weekday. It then trades the pair from 09:00 to 16:00 London in the direction the paper
predicts:

| Pair | Months | Mean | t | After cost |
|---|---|---|---|---|
| EURUSD | 69 | −4.1 bps | −0.95 | −6.1 bps |
| GBPUSD | 69 | −3.1 bps | −0.62 | −5.6 bps |
| XAUUSD | 69 | −7.5 bps | −0.95 | −10.5 bps |

The sign is the opposite of the paper's and none is significant. Banks publish their own month-end flow estimates, and
the effect is widely traded, so it may simply be gone.

**Q:** Do silver or stock indices help predict CandleCast's three pairs?
**A:** Not in our tests: no hourly or daily gain, no steady single-feature signal, and the month-end rebalancing trade
lost money.

## Status
Tested 2026-11-24: no edge, not adopted. Rerun: `python tools/research/world_markets.py test 1h|1d`, `effects`.
