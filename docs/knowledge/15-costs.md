# Trading costs and when to trade
> Why: an edge is only real after costs; for CandleCast's Indian route the cost of one round trip is several times larger than the edges the models find on 15-minute bars.

## What a round trip costs
### The parts
1. **Spread:** buy at the ask, sell at the bid; a round trip pays the full spread once.
2. **Brokerage:** per executed order (two per round trip).
3. **Exchange and regulatory charges, GST, stamp duty, CTT** (in India).
4. **Slippage:** fills worse than the quoted price, largest around news and the rollover
   ([03-sessions.md](03-sessions.md), [04-economic-calendar.md](04-economic-calendar.md)).

### The Indian route CandleCast's Paper Trading models
EURUSD and GBPUSD as NSE cross-currency futures; XAUUSD as MCX gold (Petal, Guinea or Mini), because no Indian exchange
lists XAUUSD ([paper.py](../../app/paper.py)).

#### NSE cross-currency futures
One lot is 1,000 EUR (EURUSD) or 1,000 GBP (GBPUSD); trading Monday–Friday 09:00–19:30 IST under an NSE circular of
14 April 2020; 12 serial monthly contracts ([NSE: cross-currency contract specifications](https://www.nseindia.com/products-services/currency-derivatives-contact-specification-cross-currency)).
Tick 0.0001 according to Zerodha Varsity (not confirmed on the NSE page)
([Zerodha Varsity](https://zerodha.com/varsity?p=4887)). Paper Trading uses 09:00–17:00 IST for NSE; the exchange's
page says cross-currency contracts trade until 19:30, so that setting may be stricter than needed.

#### MCX gold
Gold Petal 1 g, Gold Guinea 8 g, Gold Ten 10 g, Gold Mini 100 g, Gold 1 kg; tick ₹1 per quotation unit; sources differ
on purity and quotation basis for the small contracts, so check MCX's current specifications
([Angel One: how to buy MCX gold](https://www.angelone.in/knowledge-center/commodities-trading/how-to-buy-gold-in-mcx);
[ICICI Direct: trading gold](https://www.icicidirect.com/ilearn/currency-commodity/articles/how-to-trade-gold-in-commodity-derivatives-market-in-india-1)).

#### Charges (Zerodha)
Brokerage for currency and commodity futures: 0.03% or ₹20 per executed order, whichever is lower. Exchange
transaction charges: NSE currency futures 0.00035%, MCX futures 0.0021% (revised from 0.0026% on 1 Oct 2024). Stamp
duty on currency futures 0.0001% on the buy side. SEBI fee ₹10 per crore; GST 18% on brokerage, exchange and SEBI
charges. Commodity futures pay CTT on the sell side; published rates for commodity CTT and stamp duty were inconsistent
across Zerodha's pages, so use its calculator for exact figures
([Zerodha: charges](https://zerodha.com/charges);
[Zerodha: exchange transaction charges](https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/exchange-transaction-charges);
[Zerodha: brokerage for currency F&O](https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/what-is-the-brokerage-for-currency-futures-and-options)).

## CandleCast's numbers: cost per round trip
Computed with Paper Trading's own charge and spread settings (app/paper.py: Zerodha rates; NSE spread 0.0002,
MCX spreads ₹1 / ₹0.5 / ₹0.2 per gram for Petal / Guinea / Mini), at EURUSD 1.0888, GBPUSD 1.3020, gold $3,650, ₹92.5
per dollar:

| Contract | 1 lot | 5 lots | 10 lots |
|---|---|---|---|
| EURUSD futures (NSE) | 6.6 bps | 2.9 bps | 2.4 bps |
| GBPUSD futures (NSE) | 5.6 bps | 2.4 bps | 2.0 bps |
| Gold Petal (MCX, 1 g) | 9.7 bps | 9.7 bps | 6.7 bps |
| Gold Guinea (MCX, 8 g) | 7.3 bps | 3.2 bps | 2.7 bps |
| Gold Mini (MCX, 100 g) | 2.3 bps | 2.0 bps | 1.9 bps |

### Why small orders cost so much
Brokerage is 0.03% of the order up to ₹20: on a small order it is 3 bps per side, 6 bps per round trip; only orders
above about ₹66,700 hit the ₹20 cap, after which brokerage shrinks as a share of the trade. The spread settings are
estimates; the real spread on NSE cross-currency futures, which trade far less than EURINR or USDINR, should be checked
on the exchange screen before trusting them.

## Cost against the size of the move
Typical move sizes on CandleCast's MT5 data (see [03-sessions.md](03-sessions.md),
[01-target.md](01-target.md)):

| Horizon | Typical move (EURUSD / gold) | 2 bps cost is | 6–10 bps cost is |
|---|---|---|---|
| 15 minutes | 2–8 bps / 8–19 bps | 25–100% of the move | more than the move |
| 2 hours (barrier width) | about 13.5 bps median | about 15% | 45–75% |
| 1 day | tens of bps / about 100 bps | a few % | 10–25% |

### What it means
1. The 15-minute and 2-hour edges CandleCast measured (at best about +1 bps per trade before costs) cannot pay Indian
   costs of 2–10 bps. Intraday trading on these signals loses money on this route.
2. Costs are a fixed toll per trade: the longer the horizon, the larger the move, the smaller the toll's share. Indian
   costs push CandleCast toward daily or longer holding periods (see [17-horizon.md](17-horizon.md)).
3. Order size matters: one lot of EURUSD costs 6.6 bps, ten lots 2.4 bps. Gold Mini is the cheapest gold contract in
   bps but its 100 g lot is about ₹11.5 lakh of exposure; size it with the risk rules in
   [14-risk-management.md](14-risk-management.md), never to save costs.

## When to trade
- When moves are large relative to the spread: London morning and the London–New York overlap for EURUSD and GBPUSD
  ([03-sessions.md](03-sessions.md)); NSE's and MCX's hours (09:00 IST onward) cover the London session but not the
  New York afternoon.
- Not in the 90 minutes around 5 p.m. New York (rollover) and not right at high-importance releases.
- Fewer, larger-move trades rather than many small ones.

**Q:** What does one round trip of one lot of NSE EURUSD futures cost through a discount broker?
**A:** About 6.6 bps of the contract's value with Paper Trading's settings (₹20 brokerage per order plus charges, GST
and an assumed two-tick spread), falling to about 2.4 bps at ten lots because brokerage is capped per order.

**Q:** Can a 15-minute signal worth 1 bps per trade make money on the Indian route?
**A:** No. The round-trip cost is 2–10 bps, several times the edge; only trades with much larger expected moves, like
daily ones, can absorb it.
