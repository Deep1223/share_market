# A real broker's data
> Why: every number in this knowledge base comes from MetaQuotes-Demo, a demo server; before real money, prices, spreads and fills should come from the venue where the trades will actually happen.

## What the demo feed is and isn't
- MetaQuotes-Demo is MetaQuotes' own demo server: free, deep history (about 4 years of 15-minute and 16 of hourly bars),
  bid-based bars with tick counts for volume (project notes on MT5).
- Its bars store a zero spread for EURUSD and GBPUSD, so costs had to be assumed ([01-target.md](01-target.md)).
- Its quotes are not those of the contracts CandleCast would trade in India: NSE cross-currency futures and MCX gold
  ([15-costs.md](15-costs.md)). Futures differ from spot by the interest-rate basis, have their own trading hours
  (NSE cross-currency 09:00–19:30 IST, MCX gold into the night), and gold on MCX includes the rupee and India's import
  duty.

## What to check before real money
1. **Spreads and depth** of NSE EURUSD/GBPUSD futures and the chosen MCX gold contract at the hours CandleCast would
   trade; Paper Trading's spread settings are estimates.
2. **Price differences** between MT5 spot and the futures, so signals computed on spot map correctly to futures
   prices.
3. **Fills:** a few small real orders, or the broker's order history, to measure slippage against the quoted price.
4. **Data from the broker:** OpenAlgo (CandleCast's broker link, app/broker.py) can supply the broker's own quotes for
   the contracts.

## The rule
Paper Trading results computed on demo spot prices are an approximation; the trust check before live trading should be
redone on the broker's own prices for at least the last part of the paper period.

**Q:** Why can't Paper Trading results on MetaQuotes-Demo prices be taken as the real result?
**A:** The demo feed is spot, bid-only, with incomplete spread data; the real trades would be NSE and MCX futures with
their own prices, spreads, hours and fills.

## Status
Researched. Action before live trading: measure real spreads and fills on the broker's contracts.
