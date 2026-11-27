# Interest rates and bond yields
> Why: a currency's return includes the interest it pays, central banks set the short end of rates, and gold, which pays nothing, competes with what bonds pay after inflation.

## Interest rates and exchange rates
### Uncovered interest parity and the Fama puzzle
Uncovered interest parity (UIP) says a high-interest currency should depreciate by about the rate difference, leaving no
gain from holding it. Fama (1984) regressed exchange-rate changes on the forward premium (the interest differential)
and found the opposite sign: high-rate currencies tended to *appreciate*, rejecting UIP together with rational
expectations. Fama attributed it to a time-varying risk premium; the "puzzle" label came later
([NBER w24342: The New Fama Puzzle](https://nber.org/papers/w24342);
[Chinn: The New Fama Puzzle PDF](https://users.ssc.wisc.edu/~mchinn/New_Fama_Puzzle.pdf)).

### The puzzle flipped
Bussière, Chinn, Ferrara and Heipertz ("The New Fama Puzzle", *IMF Economic Review* 2022; NBER w24342): after the global
financial crisis the coefficient on the interest differential became large and positive, mainly because of a change in
how expectation errors and interest differentials move together. Engel and co-authors (2022) argue that econometric
problems may bias the conventional Fama test for the dollar
([BCFH 2022 PDF](https://users.ssc.wisc.edu/~mchinn/BCFH_IMFER_2022.pdf);
[Engel: reconsideration](https://www.ssc.wisc.edu/~cengel/PublishedPapers/Reconsideration.pdf)).

### What it means
The link between rate differentials and exchange rates is real but unstable over decades; it is a slow driver
(weeks to months), not an intraday signal, and it behaves differently across regimes.

**Q:** What is the forward premium (Fama) puzzle?
**A:** Under uncovered interest parity, high-interest currencies should weaken by the rate difference; Fama (1984)
found they tended to strengthen instead, which he attributed to a time-varying risk premium.

## Rates in force now (for context)
Federal Reserve target range 3¾–4% (28 Oct 2026, vote 10–2); ECB deposit facility 2.50% (29 Oct 2026, unchanged after a
25 bp hike on 10 Sep 2026) ([Federal Reserve](https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm);
[ECB](https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.mp261029~9a493adf17.en.html)). See
[04-economic-calendar.md](04-economic-calendar.md) for decision times.

## Gold and real yields
### The old relationship
For decades gold moved inversely to US real interest rates (TIPS yields): gold pays no interest, so higher real yields
raise the cost of holding it. RBC Wealth Management describes a relatively stable relationship from the late 1990s to
2021, with a 69% correlation coefficient between 1997 and 2004
([RBC: Gold's regime change?](https://www.rbcwealthmanagement.com/en-us/insights/golds-regime-change)).

### The break since 2022
Gold stayed strong while real yields rose sharply in 2022–2023; T. Rowe Price dates the decoupling to late 2022.
Explanations offered: central banks, especially in emerging markets, buying gold at the fastest pace in decades (about
1,000 tonnes a year in 2022–2024 against about 500 in the prior decade, per one source), partly after Russia's
foreign-currency reserves were frozen in 2022; fiscal policy and currency-debasement worries; later, ETF buying. Janus
Henderson's view: real yields still drive direction over short horizons but no longer set the level
([RBC](https://www.rbcwealthmanagement.com/en-us/insights/golds-regime-change);
[T. Rowe Price](https://troweprice.com/personal-investing/resources/insights/what-is-driving-gold-prices-to-all-time-record-highs.html);
[Janus Henderson](https://www.janushenderson.com/hub/article/chart-to-watch-whats-behind-the-divergence-between-gold-and-real-treasury-yields/)).
These are asset managers' research notes; the central-bank tonnage should be checked against World Gold Council data.

**Q:** Why did gold rise in 2022–2023 even though US real yields rose?
**A:** The usual inverse link broke: record central-bank gold buying (partly after Russia's reserves were frozen in
2022), fiscal and debasement worries and later ETF demand outweighed the higher cost of holding a non-yielding asset.

## Data
MetaTrader 5 gives no interest-rate history (only today's swap rates). US Treasury yields, TIPS yields and central-bank
rates are published by FRED (St. Louis Fed) and the central banks; using them means adding an outside data feed.

## CandleCast experiment (2026-11-24)
The owner approved outside data on 2026-11-24. FRED's CSV download needs no key
(`https://fred.stlouisfed.org/graph/fredgraph.csv?id=<series>`; it answered curl's user agent and left others hanging).
The series are:

| Series | What it is |
|---|---|
| DFII10 | 10-year TIPS (real) yield |
| DGS2, DGS10 | 2- and 10-year Treasury yields |
| T10YIE | 10-year breakeven inflation |
| VIXCLS | VIX |

The features are the real yield's 1- and 5-day changes, the 2-year's 5-day change, the 10y−2y curve, the breakeven's
5-day change, and VIX and its 5-day change. On 2026-11-23 FRED's latest values were 2–3 weekdays old, so a value dated D
counts as known only 2 weekdays later at 23:00 UTC.

The Prediction Lab protocol (tools/research/world_markets.py) gave these results:

| Interval | Selection skill without → with | Holdout skill without → with | Range loss without → with |
|---|---|---|---|
| 1h | −0.08% → −0.32% | −0.12% → −0.03% | 2.556 → 2.561 bps |
| 1d | −1.53% → −2.44% | +0.05% → +0.04% | 13.30 → 13.49 bps |

There were no confident calls. One feature at a time, the strongest daily link was gold against the 2-year yield's
5-day change: correlation −0.035, t −2.3, same sign in both halves. That is below the |t| > 3 bar this many tests need.

**Q:** Do US yields, real yields or VIX help CandleCast's daily calls?
**A:** No measurable gain. Their link with gold works over weeks to months, and since 2022 even that link has been
broken, as above.

## Status
Tested 2026-11-24 at hourly and daily horizons: no edge, not adopted. Weekly or monthly horizons are untested.
