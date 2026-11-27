# Round numbers
> Why: traders place their orders at round prices (1.1000, 3,600), so order books are lumpy there; that can make prices stall, turn or accelerate near those levels.

## Support and resistance that work: Osler (2000)
Carol Osler, "Support for Resistance: Technical Analysis and Intraday Exchange Rates", *FRBNY Economic Policy Review*
(July 2000): support and resistance levels published by six FX firms were compared with 10,000 sets of arbitrary
levels, using one-minute rates between 9 a.m. and 4 p.m. New York. Rates bounced off the published levels more often
than off arbitrary ones (arbitrary levels: 56.2% of the time on average); the predictive power lasted at least five
business days after publication and varied across currencies and firms
([FRBNY EPR, Osler 2000](https://www.newyorkfed.org/research/epr/00v06n2/0007osle.html)).

### The method is the lesson
Comparing against randomly placed levels is what makes the result credible: prices "bounce" off any level some of the
time, so a level only matters if it beats arbitrary ones. CandleCast's test below uses the same idea.

## Why round numbers: where orders cluster, Osler (2003)
Osler, "Currency Orders and Exchange Rate Dynamics: An Explanation for the Predictive Success of Technical Analysis",
*Journal of Finance* 58(5): 1791–1820 (2003), using the first available data on individual stop-loss and take-profit
orders, from a large FX dealing bank
([RePEc](https://econpapers.repec.org/RePEc:bla:jfinan:v:58:y:2003:i:5:p:1791-1819);
[FRBNY staff report 125](https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr125.pdf)):

### Take-profit orders sit at the round number
They cluster strongly at round numbers, which can explain why trends reverse at support and resistance.

### Stop-loss orders sit just beyond it
They cluster just past round numbers (stop-loss buys just above, stop-loss sells just below), which can explain why
trends speed up once a level is crossed.

### Buys and sells differ
The clustering patterns of stop-loss and take-profit orders differ, as do those of stop-loss buys and sells.

**Q:** According to Osler (2003), where do take-profit and stop-loss orders cluster?
**A:** Take-profit orders at round numbers themselves; stop-loss orders just beyond them (stop buys just above, stop
sells just below).

## Stop-loss cascades: Osler (2005)
Osler, "Stop-loss orders and price cascades in currency markets", *Journal of International Money and Finance* 24(2):
219–241 (2005): when the price reaches the levels where stop-loss orders cluster, trends run unusually fast; the
response to stop-loss orders is larger and lasts longer than the response to take-profit orders, significant for hours
but not days. Stop-loss orders propagate trends, sometimes in waves, which may contribute to fat tails in exchange-rate
returns; the author does not claim they are the main cause of large moves
([FRBNY staff report 150](https://www.newyorkfed.org/research/staff_reports/sr150.html);
[IDEAS](https://ideas.repec.org/p/fip/fednsr/150.html)).

**Q:** What is a price cascade?
**A:** A move that triggers stop-loss orders, whose execution pushes the price further into more stop-loss orders, so
the move feeds on itself for a while.

## CandleCast experiment (2026-11-24)
Code: tools/research/round_numbers.py. 15-minute MT5 candles, about 4 years, rollover window left out. Levels: every
$10 and $50 for gold; every 50 and 100 pips for EURUSD and GBPUSD. Control: the same grids shifted by 37% of a step.

### Event study
At a bar's close: a **touch** means the bar reached a level and closed back (Osler predicts a reversal); a **cross**
means the close went through (Osler predicts continuation). Result: the next hour's return, signed so that + is
Osler's prediction.

| Pair, level | Touch: round / control | Cross: round / control |
|---|---|---|
| XAUUSD $10 | −0.24 bps (t −0.9) / −0.03 | −0.03 (t −0.1) / +0.09 |
| XAUUSD $50 | −0.66 (t −0.9) / −0.41 | +0.57 (t +0.8) / −0.19 |
| EURUSD 50 pips | −0.14 (t −0.9) / −0.09 | −0.23 (t −1.4) / −0.25 |
| EURUSD 100 pips | **−0.49 (t −2.2)** / +0.07 | −0.24 (t −1.1) / +0.01 |
| GBPUSD 50 pips | **−0.44 (t −2.9)** / +0.08 | −0.26 (t −1.7) / −0.34 |
| GBPUSD 100 pips | **−0.67 (t −2.9)** / +0.18 | −0.29 (t −1.3) / 0.00 |

### Reading it
1. **Touches at round FX levels do the opposite of a bounce.** After EURUSD or GBPUSD tests a round level and closes
   back, the next hour tends to move back toward and through it, while control levels show nothing. A "magnet"
   rather than a wall in 2022–2026 data, consistent with stop-loss orders just beyond the level pulling the price.
2. **No continuation after crosses**, and nothing at all in gold.
3. **Too small to trade alone:** 0.4–0.7 bps per event against an assumed cost of about 1 bps. With 12 tests, a few
   |t| > 2 results can happen by chance; the consistent sign across the four FX touch tests makes it more believable.

### As model features
Signed distance to the nearest 100-pip / $50 level in volatility units, and the touch flag, added to the
16 + higher-timeframe set (barrier model, most confident trades): +1.00 → +0.77 bps gross; less confident: +0.42 →
+0.45. **Not adopted.**

**Q:** Do round numbers act as support and resistance in CandleCast's recent data?
**A:** Not as a bounce. For EURUSD and GBPUSD a touch of a round level is followed, on average, by a small move back
through it (about half a basis point in an hour), and nothing for gold; too small to trade on its own.
