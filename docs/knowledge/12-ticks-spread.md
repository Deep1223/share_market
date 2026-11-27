# Tick data and spread
> Why: below the 15-minute candle, every quote change carries information about liquidity and pressure: how fast prices update, how wide the spread is, and who is pushing.

## Order flow drives prices
Evans and Lyons, "Order Flow and Exchange Rate Dynamics", *Journal of Political Economy* 110(1): 170–180 (2002): signed
order flow (buyer- minus seller-initiated volume) is the proximate driver of spot FX prices and explains exchange-rate
returns strongly across sampling frequencies ([RePEc via IDEAS search](https://ideas.repec.org/a/eee/jbfina/v36y2012i2p597-612.html);
[Southampton CRR 05-01](https://eprints.soton.ac.uk/36849/1/CRR-05-01.pdf)). Order flow comes from dealers' trade data;
a retail MT5 feed has no signed trades for spot FX, so this cannot be rebuilt from CandleCast's data.

## The spread as a liquidity gauge
In the FX literature the bid–ask spread is a main proxy for illiquidity; Banti, Phylaktis and Sarno use it to measure
global FX liquidity risk, with results robust to a depth-based measure
([Banti, Phylaktis and Sarno: global liquidity risk in FX](https://openaccess.city.ac.uk/13160/1/Banti,Phylaktis,Sarno-Global%20Liquidity%20Risk%20in%20the%20Foreign%20Exchange%20Market.pdf)).
Order flow and spreads interact: if order flow reflects informed trading, it should widen spreads
([Order flow, bid–ask spread and trading density, J. Banking & Finance 2012](https://ideas.repec.org/a/eee/jbfina/v36y2012i2p597-612.html)).

### What CandleCast already saw
The spread widens sharply around the 5 p.m. New York rollover and that creates a fake "rise" in bid-only data
([03-sessions.md](03-sessions.md)): the clearest example of spread behaviour mattering for a model.

## Tick volume
### What it is
In MT5, a bar's tick volume is the number of price updates in it from the broker's feed; for spot forex the `volume` and
`volume_real` fields of ticks are empty unless the broker supplies real volume
([MQL5: what tick volume actually is](https://www.mql5.com/en/blogs/post/774938);
[MQL5 book: MqlTick](https://mql5.com/en/book/applications/timeseries/timeseries_ticks_mqltick)).

### How well it tracks real volume
A 2011 FX Trader magazine study of EURUSD and EURCHF found tick volume rising and falling very much like traded volume,
calling for more work at short horizons ([FX volume study PDF](https://c.mql5.com/forextsd/forum/145/fxvolume_tick_volume_vs_real_volume_study_1.pdf));
EarnForex notes that general trends hold across brokers. No peer-reviewed study was found. Tick counts differ by broker
and by what the broker stores (some keep bid/ask ticks, some do not)
([MQL5 forum: ticks data](https://mql5.com/en/forum/291724/page3)).

### In CandleCast
Since the MT5 switch, every pair's `volume` is a tick count (spot gold is over-the-counter and has no exchange volume);
the model's `vol_ratio` (volume against its 20-bar average) is a relative measure, so it works with tick counts.

## Ideas to test
1. Spread at the bar's close relative to its typical value for that hour: a wide spread flags thin, risky moments.
2. Tick intensity (ticks per minute relative to the hour's norm) as a sign of news or pressure.
3. Raw ticks via `copy_ticks_range` would also let barrier labels resolve which barrier was hit first inside a bar
   ([01-target.md](01-target.md)).

### Caveat for MetaQuotes-Demo
Its bars store a zero spread for EURUSD and GBPUSD ([01-target.md](01-target.md)), so spread features need tick data or
a real broker's feed ([32-broker-data.md](32-broker-data.md)).

**Q:** What is tick volume in MetaTrader 5?
**A:** The number of price updates the broker's feed sent during a bar, not the amount traded; for spot forex it is the
only volume available, and it varies by broker.

## Status
Researched. Not tested: the demo feed's spread data is incomplete; tick-level features are a larger project.
