# Order book (market depth)
> Why: the queue of limit orders at each price shows where supply and demand sit right now; it is the most direct view of short-term pressure.

## In spot FX there is no single book
Spot FX is over the counter: trading happens across inter-dealer platforms, banks' own platforms and brokers, so no one
order book shows the whole market. Order flow, the signed sum of trades, is what drives prices
([Evans and Lyons 2002](https://ideas.repec.org/a/eee/jbfina/v36y2012i2p597-612.html), see
[12-ticks-spread.md](12-ticks-spread.md)), and it is seen in full only by dealers and platforms.

## Where depth is visible
- **Exchange futures:** CME's euro, pound and gold futures, and in India NSE's cross-currency futures and MCX gold, have
  central order books; their depth is visible to trading members and through paid feeds.
- **A broker's own book:** MT5 can show market depth (DOM) when the broker provides it; it reflects that broker's
  liquidity, not the market's. MetaQuotes-Demo does not provide a meaningful book for these symbols.

## What it could add
Imbalance between bid and ask depth near the best prices is a common short-horizon signal in exchange-traded markets,
measured in seconds to minutes: far below CandleCast's horizons and far smaller than Indian round-trip costs
([15-costs.md](15-costs.md)).

**Q:** Why can't a retail trader see the full order book for EURUSD?
**A:** Spot EURUSD trades over the counter across many venues with no central exchange; each venue or broker sees only
its own orders.

## Status
Researched. Not planned: not available in useful form, and its signal horizon is far shorter than CandleCast's.
