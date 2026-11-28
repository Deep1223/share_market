# Range Model for gold options: test result (2026-11-28)

Question (owner): can the Range Model's predictable move size be turned into money with options?
Script: `tools/research/range_options.py` (rules fixed in its docstring before the first run). Output:
`<data folder>/research/world/range_options.json`.

## Method
- Gold daily bars ending 17:00 New York from MT5 XAUUSD 1h, 2015-2026 (hours starting 17:00-18:59 NY left out of
  the volatility inputs). Target: next day's realized volatility from hourly returns.
- The market's expectation: CBOE Gold Volatility Index (FRED GVZCLS, 30-day implied volatility of gold ETF options).
  No option price history exists in the project, so options are synthetic: a 30-day at-the-money straddle priced with
  Black-Scholes at GVZ, bought or sold at one close and closed at the next.
- Forecasts refitted every quarter on earlier days only (test 2017-01-03 to 2026-11-24, 2,481 days):
  `iv_only` (GVZ, calibrated), `har` (1/5/22-day realized volatility), `range` (Range-Model-style LightGBM),
  `range_iv` (range + GVZ). Trade rule: buy if forecast > implied move x 1.10, sell if < x 0.90.

## Results
| Forecast | Correlation with next-day volatility | Error vs GVZ alone | "Will buying a straddle win?" right |
|---|---|---|---|
| GVZ (option prices) | 0.703 | — | 65.1% (same as "never buy") |
| HAR | 0.684 | worse (CI below 0) | 63.5% |
| Range Model style | 0.654 | worse (CI below 0) | 61.4% |
| Range + GVZ | 0.681 | worse (CI below 0) | 62.6% |

Buying a straddle won on 34.9% of days before costs.

| Strategy (mean bps of notional per day) | 0 cost | 0.5% of premium per side | 1% per side |
|---|---|---|---|
| Always sell | +1.81 (CI +0.66 to +3.02) | -2.09 | -5.98 |
| Range + GVZ timed | +1.79 | -0.91 (CI -1.92 to -0.04) | -3.62 |
| Range timed | +1.90 | -0.85 (CI -1.86 to +0.03) | -3.60 |
| Always sell, weekday holds only | +0.59 (CI -0.47 to +1.76) | -2.47 | -5.53 |

Worst single day for sellers: about -2.2% to -2.6% of notional. Both halves of the period are negative at 1% cost.

## Conclusion
No edge. Option prices already contain more information about tomorrow's move than the Range Model (GVZ 0.70 vs
0.65 correlation), and adding the Range Model to GVZ made forecasts worse out of sample. Selling options earns a
small premium before costs, mostly on weekend holds, which calendar-day Black-Scholes overstates. Any realistic cost
(0.5% of premium per side or more; MCX gold options are less liquid than US gold ETF options) turns every variant
negative. The Range Model's 73% "big or small" accuracy is measured against its own median, not against what options
already price, so it does not carry over to options.

Limits: synthetic prices (no MCX option quotes, no smile, spot instead of futures), GVZ is a US gold ETF index.
