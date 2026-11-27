# Choosing the horizon
> Why: the holding period decides how big a move a trade can catch, and so how much of it the fixed cost per trade eats; it also decides how many trades, and how long it takes to prove anything.

## The cost share falls with the horizon
Median absolute move over each horizon on CandleCast's MT5 data (2022–2026 for 15m-based horizons; the same period for
daily), against the Indian round-trip cost from [15-costs.md](15-costs.md) (best case: 10 lots or Gold Mini; worst
case: 1 lot or Gold Petal):

| Pair | Horizon | Median move | Cost as % of the move (best / worst) |
|---|---|---|---|
| EURUSD | 15 min | 1.9 bps | 125% / 344% |
| EURUSD | 1 hour | 3.8 bps | 62% / 172% |
| EURUSD | 4 hours | 8.1 bps | 30% / 81% |
| EURUSD | 1 day | 23.6 bps | 10% / 28% |
| EURUSD | 5 days | 57.1 bps | 4% / 12% |
| GBPUSD | 15 min | 2.1 bps | 94% / 262% |
| GBPUSD | 1 day | 26.5 bps | 8% / 21% |
| GBPUSD | 5 days | 62.6 bps | 3% / 9% |
| XAUUSD | 15 min | 4.8 bps | 39% / 201% |
| XAUUSD | 1 hour | 9.8 bps | 19% / 99% |
| XAUUSD | 1 day | 59.7 bps | 3% / 16% |
| XAUUSD | 5 days | 154.2 bps | 1% / 6% |

Moves grow roughly with the square root of time (about √4 = 2 from 15 minutes to 1 hour, and 1h→4h likewise), while
the cost per trade stays the same, so its share falls steadily.

### Break-even accuracy by horizon
With a symmetric trade whose typical move is *m* and cost *c*, break-even accuracy is about 0.5 + c / (2m)
([01-target.md](01-target.md)). For EURUSD at 1 lot: 15 minutes → 0.5 + 6.6/3.8 > 100% (impossible); 1 day →
0.5 + 6.6/47.2 ≈ 64%; 5 days → 0.5 + 6.6/114 ≈ 56%. With 10 lots (2.4 bps): 1 day ≈ 55%, 5 days ≈ 52%.

## The price of a longer horizon
### Fewer trades, slower proof
A daily strategy makes about 250 decisions a year per pair (and the three pairs are correlated, see
[16-correlation.md](16-correlation.md)); proving a 55% edge needs about 270–380 independent trades
([19-statistical-proof.md](19-statistical-proof.md)), so roughly a year or more of daily trading per pair.

### Less data for models
CandleCast's daily data has about 4,000 days per pair (about 12,000 rows in all), against about 99,000 15-minute bars
per pair. The daily LightGBM model overfits it and scores worse than a constant forecast
([06-momentum-carry.md](06-momentum-carry.md)): longer horizons need simpler models with fewer inputs.

### Overnight and weekend risk
Holding past the day means carrying positions through news, weekends and the rollover; the risk rules in
[14-risk-management.md](14-risk-management.md) and the swap or futures basis apply.

## What CandleCast does today
- Paper Trading's automatic mode follows the **Final Prediction**, a daily call fixed at 11:00 IST: already a daily
  horizon, which suits Indian costs.
- The 15-minute and 1-hour Chart Models serve the chart page; on the Indian route their calls should be read as context,
  not as trades.

## Conclusion
On NSE and MCX contracts, trade the daily (or longer) horizon, in sizes that keep costs near 2 bps; use the intraday
models for timing and context only. Improving the daily call, with simple and well-tested inputs, is where effort pays.

**Q:** Why does CandleCast's Indian route favour daily trades over 15-minute trades?
**A:** A round trip costs 2–10 bps whatever the holding time, while the median 15-minute move in EURUSD is about 2 bps
and the median daily move about 24 bps; on daily trades the cost is a small share of the move, on 15-minute trades it
is larger than the move.
