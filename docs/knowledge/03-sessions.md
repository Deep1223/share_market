# Trading sessions: Asia, London, New York and the fixes
> Why: spot FX and gold trade around the clock, but not evenly: who is at their desk decides how much prices move, how wide spreads are, and when benchmark fixes pull prices.

## The 24-hour market and its daily edge
### When the FX day starts and ends
Retail FX trades from Sunday 5 p.m. New York time to Friday 5 p.m. New York time
([Benzinga: forex trading hours](https://benzinga.com/money/forex-trading-hours);
[BabyPips: forex market hours](https://www.babypips.com/learn/forex/market-hours)). Brokers differ slightly on the
Friday close: FXCM gives about 4:55 p.m. ET, CMC Markets 4 p.m.
([FXCM: when is FXCM open](https://www.fxcm.com/uk/insights/fxcm-open-trading/);
[CMC Markets: forex market hours](https://www.cmcmarkets.com/en/forex/forex-market-hours)).

### 5 p.m. New York: the rollover
5 p.m. New York is the end and start of the FX trading day; a position open at that moment is held overnight and pays or
earns rollover. Wednesday's rollover is booked three times to cover the weekend
([FXCM: when is rollover booked](https://www.fxcm.com/uk/help/rollover-when-is-rollover-booked/)).

#### Spreads blow out around the rollover
CME describes the hour after 5 p.m. New York as the FX day's reset: over-the-counter liquidity thins and quotes widen; a
spread of a fraction of a pip in liquid hours can become several pips. Its advice: size for the worst spread seen at
rollover, and do not leave tight stops in place into 5 p.m. New York
([CME Group: when FX futures pause](https://www.cmegroup.com/articles/2026/when-fx-futures-pause.html)).

#### Session times move with summer time
Each centre keeps local business hours, so in UTC or IST its open and close shift when its clocks change, and London and
New York change on different dates
([BabyPips: forex market hours](https://www.babypips.com/learn/forex/market-hours)). A model that reads the time on a
fixed clock (CandleCast's `minute_of_day` is IST, UTC+5:30) sees each session an hour earlier or later for part of the year.

**Q:** Why should a trader avoid tight stops at 5 p.m. New York?
**A:** Liquidity thins at the FX day's rollover and spreads widen to several pips, so a tight stop can be hit by the
spread alone, without a real price move.

## Where FX is traded
The BIS Triennial Survey (April 2022): the United Kingdom stays the largest FX trading centre with 38% of global
turnover, down from 43% in 2019; global turnover averaged $7.5 trillion a day
([BIS press release, 27 Oct 2022](https://www.bis.org/press/p221027.htm);
[BIS media release](https://www.bis.org/media-releases/20221027-triennial-survey-shows-global-foreign-exchange-trading-averaged-75-trillion-day-april-2022-otc)).
The US share for 2022 is in the BIS annex tables ([BIS statistics: rpfx22](https://www.bis.org/statistics/rpfx22_fx.htm));
it was not confirmed here.

### What it means
London hours carry the most volume; London's morning and the London–New York overlap (London afternoon) are the busiest
part of the day for EURUSD and GBPUSD.

## Activity patterns within the day
Andersen and Bollerslev, "Deutsche Mark–Dollar Volatility: Intraday Activity Patterns, Macroeconomic Announcements, and
Longer Run Dependencies", *Journal of Finance* 53(1): 219–265 (1998): on a year of five-minute DM–dollar returns, the
intraday activity pattern, macroeconomic announcements and volatility persistence are separately measurable and explain
a large share of return variability, intraday and daily
([NBER w5783](https://www.nber.org/papers/w5783);
[Duke scholars](https://scholars.duke.edu/publication/761296)).

### Volatility by London hour on CandleCast's data
Standard deviation of 15-minute returns, basis points, about 4 years of MT5 data (tools/research/sessions.py --tables):

| London hour | 00 | 04 | 07 | 08 | 10 | 13 | 14 | 15 | 16 | 21 |
|---|---|---|---|---|---|---|---|---|---|---|
| EURUSD | 3.2 | 2.3 | 4.7 | 5.8 | 4.2 | 8.3 | 6.4 | 7.4 | 5.3 | 2.6 |
| GBPUSD | 3.0 | 2.3 | 5.7 | 6.1 | 4.7 | 8.6 | 6.8 | 7.9 | 5.6 | 2.5 |
| XAUUSD | 10.6 | 7.6 | 11.1 | 11.3 | 9.1 | 18.8 | 18.3 | 19.0 | 14.1 | 7.5 |

#### Reading it
- Quietest: London 04:00 (Asia's afternoon) and 21:00 (after New York's close), about a third of the peak.
- London open (07:00–08:00) roughly doubles volatility.
- Peak: 13:00–15:00 London, the New York morning (US data at 8:30 New York falls at 13:30 London most of the year) and
  the run-up to the 16:00 London fix. Gold is about 2.5 times as volatile as the pairs throughout.
- For trading costs this is the useful part: the same spread is a much smaller share of a London-afternoon move than of
  an Asian-afternoon move.

## Currencies weaken during their home hours
Breedon and Ranaldo, "Intraday Patterns in FX Returns and Order Flow", *Journal of Money, Credit and Banking* 45(5):
953–965 (2013): currencies tend to depreciate during their own local trading hours, across many currencies and time
zones; the same pattern shows in order flow, and the authors link it to dealers being net buyers of foreign currency in
their own hours. For EURUSD the SNB summary says it supports a simple profitable strategy
([RePEc](https://econpapers.repec.org/RePEc:wly:jmoncb:v:45:y:2013:i:5:p:953-965);
[SNB working paper 2011-04](https://www.snb.ch/en/publications/research/working-papers/2011/working_paper_2011_04)).

### On CandleCast's data
Mean 15-minute EURUSD return by London hour, before any cost, is small and mostly not significant (|t| < 2); the
pattern, if present in 2022–2026, is far smaller than a retail spread. The earlier draft of the paper used EBS data from
1997–2007 ([AEA 2009 draft](https://swlb1.aeaweb.org/conference/2009/retrieve.php?pdfid=301)); markets and spreads have
changed since.

On hourly bars over 2010–2026 (`python tools/research/world_markets.py effects`, 2026-11-24), EURUSD fell during
London's morning (07:00–13:00 UTC) by an average of −1.50 bps a day. That is t −3.08, and the euro rose in only 3 of 17
years, so it fits the paper: the euro weakens in its home hours. It is still below the 2 bps EURUSD round-trip cost
(−3.50 bps after cost). GBPUSD in the same window averaged −0.76 bps (t −1.44).

### Gold rises in Asian hours
Blose, Gondhalekar and Kort, *Journal of Economics and Finance* 42(3) (2018): gold's overnight returns are significantly
positive and its daytime returns significantly negative, in COMEX futures, the London fix, gold miners and gold funds
([RePEc](https://ideas.repec.org/a/spr/jecfin/v42y2018i3d10.1007_s12197-017-9403-0.html)). A CBS master's thesis finds
the same split between eastern and western trading hours
([CBS](https://research.cbs.dk/en/studentProjects/gold-price-dynamics-around-the-clock/)).

On CandleCast's hourly XAUUSD over 2010–2026, measured with the same command:

| Window (UTC) | Mean per day | t | Years up | After the 3 bps cost |
|---|---|---|---|---|
| Asia, 00:00–07:00 | +1.69 bps | +2.29 | 12 of 17 | −1.31 bps |
| London, 07:00–13:00 | −1.08 bps | −1.31 | 9 of 17 | — |
| New York, 13:00–19:00 | −1.14 bps | −1.08 | 7 of 17 | — |

The pattern is real in our data, but one round trip costs more than it pays.

**Q:** Can CandleCast trade gold's Asian-hours rise?
**A:** Not profitably. It averages about +1.7 bps a day against a round-trip cost of about 3 bps. At most it is a
reason not to sell gold in the Asian morning.

## Benchmark fixes
### The WM/Reuters 4 p.m. London fix
The most-used FX benchmark. Since February 2015 its calculation window is five minutes, 15:57:30–16:02:30 London; before
that it was one minute, 15:59:30–16:00:30
([arXiv 1501.07778: FX microstructure and the WM/R 4 pm fix](https://ar5iv.arxiv.org/html/1501.07778);
[FCA occasional paper 46](https://www.fca.org.uk/publication/occasional-papers/occasional-paper-46.pdf)).

#### Price behaviour around it
- Trading frequency rises in the run-up to the window and drops back right after it
  ([LSEG: WMR spot rates market analysis](https://www.lseg.com/content/dam/ftse-russell/en_us/documents/factsheets/wmr-spot-rates-market-analysis.pdf), a vendor document).
- Rates that rise into the fix tend to fall back after it, and the reverse
  ([Evans, NYU microstructure meeting paper](https://pages.stern.nyu.edu/~jh4/SternMicroMtg/Old/SternMicroMtg2015/Papers/4ExEvans.pdf)).
- After the 2015 reform banks changed their conduct and the volume spike inside the window disappeared
  ([NBER w23327](https://www.nber.org/papers/w23327.pdf)); the FCA finds the longer window halves the effect of outlier
  trades, which was already under 1 basis point
  ([FCA occasional paper 46](https://www.fca.org.uk/publication/occasional-papers/occasional-paper-46.pdf)).

#### The dollar around the fixes
Krohn, Mueller and Whelan, "Foreign Exchange Fixings and Returns Around the Clock", Bank of Canada Staff Working Paper
2021-48: on inter-dealer data, the US dollar on average appreciates in the hours before the major fixes and depreciates
after them; they attribute it to dealers hedging a pre-fix demand for dollars under balance-sheet constraints; futures
order imbalances do not explain it
([Bank of Canada SWP 2021-48](https://www.bankofcanada.ca/2021/10/staff-working-paper-2021-48/)).

### The LBMA Gold Price
Set twice each London business day in electronic auctions run by ICE Benchmark Administration, starting at 10:30 and
15:00 London time; the final price is published in USD, EUR and GBP. These are start times: since the price comes from
the final auction round, there is no fixed publication time, and there are non-publication days
([LBMA: gold price](https://www.lbma.org.uk/prices-and-data/lbma-gold-price/lbma-gold-price);
[IBA methodology](https://www.ice.com/publicdocs/LBMA_Gold_Price_and_LBMA_Silver_Price_Calculation_Methodology.pdf)).

**Q:** When are the LBMA gold auctions held?
**A:** Starting at 10:30 and 15:00 London time on London business days (ICE Benchmark Administration runs them); the
price is final only when the last auction round clears.

## The rollover artifact in bid-only data
### What happens
MT5 candles are built from **bid** prices. When the spread widens around 5 p.m. New York, the bid drops even if the mid
price does not move; when the spread narrows again, the bid jumps back. In bid candles this looks like a sharp,
reliable rise in the hour after the rollover.

### How big it is in CandleCast's data
Mean next-15-minute return in London hour 23 (just after the rollover in winter): EURUSD +0.33 bps (t = 6.9), GBPUSD
+0.38 bps (t = 8.3), XAUUSD +0.55 bps (t = 3.0). By far the most "significant" pattern of the day, and not tradable: to
catch it you would buy at the ask while the spread is wide.

### It fooled the production model
About 80% of the 15-minute model's most confident calls (|p − 0.5| ≥ 0.08) fell within 90 minutes of 5 p.m. New York.
With that window left out of the test, the model's confident accuracy fell from 62.6% to about 57%. The headline
"confident calls are right 62% of the time" was mostly this artifact. (Paper Trading was not affected: NSE and MCX are
closed at that hour.)

### The rule
Leave the 90 minutes either side of 5 p.m. New York out of training labels and out of every test, and do not trade it.

**Q:** Why does bid-based data show prices rising right after the FX rollover?
**A:** The spread widens at rollover, pushing the bid down, then narrows, pulling it back up; the mid price barely
moved. The "rise" exists only in the bid and cannot be traded, because buying pays the wide ask.

## CandleCast experiment (2026-11-24)
Code: tools/research/sessions.py. Features added on top of the higher-timeframe set ([02](02-multi-timeframe.md)),
all on DST-aware local clocks at each bar's close: minutes since midnight in London, New York and Tokyo; minutes to the
WM/R fix, to the nearer LBMA auction and to the 5 p.m. New York rollover (capped at ±3 hours); London–New York overlap.

### With the rollover window included (misleading)
Sessions looked useful for the next-candle model (most confident calls: 65.0% right vs 62.6%), but most of those calls
sat at the rollover.

### With the rollover window left out of training and testing (honest)
Most confident calls (|p − 0.5| ≥ 0.08), gross basis points per trade before costs:

| Feature set | Next-candle model | Barrier model (2 h) |
|---|---|---|
| 16 features (today) | +0.41 (508 trades) | −0.33 (7,995 trades) |
| + higher timeframe | +0.71 (698) | **+1.00** (11,845) |
| + higher timeframe + sessions | +0.31 (626) | +0.18 (13,559) |

### Conclusions
1. Session clock features did not help; with the artifact removed they made both models worse. Not adopted.
2. The higher-timeframe gain survives the rollover correction (barrier model −0.33 → +1.00 bps gross), so it is real
   on this test.
3. Adopt the rollover rule for training, testing and trading.
4. The volatility map is still valuable for the trader: trade when moves are large relative to the spread (London
   morning, New York morning), not in the Asian afternoon or around the rollover (see the costs lesson).

**Q:** Did session-time features improve CandleCast's 15-minute models?
**A:** No. They only appeared to, through the untradable rollover pattern in bid data; tested honestly they made the
models slightly worse. What sessions teach is when costs are lowest and when to stay out.
