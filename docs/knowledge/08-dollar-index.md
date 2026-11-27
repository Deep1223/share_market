# Dollar strength: the US Dollar Index (DXY)
> Why: all three CandleCast pairs are priced in dollars; when the dollar strengthens against everything, EURUSD, GBPUSD and gold tend to fall together, so the dollar's own trend is shared information for all three.

## What the index is
The ICE US Dollar Index (USDX, often called DXY) measures the dollar against a fixed basket of six currencies, as a
weighted geometric average. Its composition changed only once, in January 1999, when the euro replaced its legacy
currencies ([ICE: USDX brochure](https://www.ice.com/publicdocs/ICE_USDX_Brochure.pdf);
[ICE data: currency indices](https://developer.ice.com/fixed-income-data-services/catalog/ice-data-indices-currency-indices)).

### Weights
| Currency | Weight |
|---|---|
| Euro (EUR) | 57.6% |
| Japanese yen (JPY) | 13.6% |
| British pound (GBP) | 11.9% |
| Canadian dollar (CAD) | 9.1% |
| Swedish krona (SEK) | 4.2% |
| Swiss franc (CHF) | 3.6% |

([ICE: USDX brochure](https://www.ice.com/publicdocs/ICE_USDX_Brochure.pdf))

### Formula
**USDX = 50.14348112 × EURUSD^−0.576 × USDJPY^0.136 × GBPUSD^−0.119 × USDCAD^0.091 × USDSEK^0.042 × USDCHF^0.036**

The exponents are negative for currencies quoted as dollars per unit (EUR, GBP) and positive for those quoted as units
per dollar ([Wikipedia: U.S. Dollar Index](https://wikipedia.com/wiki/USD_Index);
[EarnForex: DXY](https://earnforex.com/guides/dxy-us-dollar-index)).

### Two consequences for CandleCast
1. EURUSD is 57.6% of the index: DXY and EURUSD move largely as mirror images, so DXY adds little *new* information to a
   EURUSD model beyond the other five currencies.
2. The useful part is the dollar's move against the yen, Canadian dollar, krona and Swiss franc: a broad dollar move
   that shows in those as well is more likely a dollar story than a euro or pound story.

**Q:** What weight does the euro have in the US Dollar Index?
**A:** 57.6%; with the pound's 11.9%, about 70% of the index is the two currencies CandleCast trades against the dollar.

## Why a common dollar factor exists
Verdelhan (2018, *Journal of Finance*): a dollar factor, close to the first principal component of exchange rates,
explains a large share of bilateral exchange-rate moves (see [16-correlation.md](16-correlation.md)). CandleCast's
pairs share it: EURUSD–GBPUSD daily correlation 0.62 over 2010–2026, 0.86 in 2026.

## Building it from MetaTrader 5
MetaQuotes-Demo lists 126 currency pairs but no dollar index (the only "DX" symbol found is a Nasdaq stock), so the
index can be built from the six pairs with the formula above, bar by bar (EURUSD, USDJPY, GBPUSD, USDCAD, USDSEK,
USDCHF are all listed). Reading USDJPY, USDCAD, USDSEK and USDCHF goes beyond CandleCast's three-pair data boundary and
needs the owner's approval.

## Ideas to test once approved
1. The index's own return over the last hour and day (completed bars), as features for all three pairs.
2. A "dollar-ex-euro" index from the other five currencies, to separate a broad dollar move from a euro-specific one.
3. Whether gold's moves follow the dollar's within the hour (gold is priced in dollars, so a stronger dollar makes it
   dearer elsewhere).

**Q:** Does adding DXY to a EURUSD model add much information?
**A:** Less than it seems: EURUSD is 57.6% of DXY. The new information is the dollar's move against the yen, Canadian
dollar, krona and franc.

## CandleCast experiment (2026-11-24)
The owner approved reading the extra pairs on 2026-11-24. Code: tools/research/world_markets.py. It builds the ICE index
bar by bar from MT5's hourly EURUSD, USDJPY, GBPUSD, USDCAD, USDSEK and USDCHF, plus a dollar-ex-euro index from the
other five. The features are the index's and the yen's log returns over 1, 4, 24 and 120 hours of clock time, their
volatility, and the three pairs' own recent returns as cues for each other. Each feature uses only bars closed before
the decision; a leak test that changes every later price moved 0 values. The test follows the Prediction Lab
protocol, with the rollover window left out.

**Prediction Lab, pair-context features with and without the dollar group:**

| Interval | Holdout | Without | With dollar | Range loss without → with |
|---|---|---|---|---|
| 1h | 2026-04-14 to 2026-11-24 | −0.12% skill | −0.13% skill | 2.556 → 2.571 bps (worse) |
| 1d | 2024-06-03 to 2026-11-20 | +0.05% skill | +0.09% skill | 13.30 → 13.46 bps (worse) |

Neither interval made a single confident call (|p − 0.5| ≥ 0.05), and both confidence intervals include zero.

**One feature at a time:** the test took the rank correlation of each feature with the next bar's return, per pair,
in each half of 2010–2026.
- **The biggest "effect" was a data fault.** Gold's next hour seemed to follow the dollar's last hour (correlation
  −0.14 in 2010–2018, +0.01 after). `world_markets.py align` shows that MT5's XAUUSD (and XAGUSD) hourly bars from
  about May 2011 to November 2014 are stamped one hour late compared with EURUSD. The best-fitting offset is +1 hour in
  almost every month of that span and 0 hours from December 2014 on. The Prediction Lab's hourly runs use the last 1,260
  days, so they are not affected. Daily candles from that span close one hour off for gold only.
- **What survives in both halves is tiny.** Each pair's own last-hour return reverses slightly (correlation about
  −0.03). The gap between the top and bottom fifth is about 0.3 bps, against costs of 2–3 bps.
- **Daily:** no dollar feature passed |t| > 3.

**Q:** Did the dollar index make CandleCast's models better?
**A:** No. The models scored no better with it on either the hourly or the daily interval, and its range forecasts got
slightly worse. The one large signal came from gold bars stamped an hour late in 2011–2014.

## Status
Tested 2026-11-24: no edge, not adopted. Rerun with `python tools/research/world_markets.py fetch` and then `test 1h`
or `test 1d`.
