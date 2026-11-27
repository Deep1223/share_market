# Positioning: the CFTC Commitments of Traders report
> Why: the weekly report shows how large speculators and hedgers are positioned in US futures, including euro, pound and gold futures; extreme positioning can mean a crowded trade.

## What it is
The US Commodity Futures Trading Commission publishes the Commitments of Traders (COT) report: open interest in futures
(and options) markets broken down by type of trader ([CFTC: COT reports](https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm)).

### When
Generally **Friday 3:30 p.m. Eastern**, with data as of the preceding **Tuesday**; federal holidays can delay it a day or
two ([CFTC: release schedule](https://cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm)).
A CFTC press release of 27 October 2026 announced a plan to publish twice a week by the end of 2026 (Monday data on
Wednesday, Wednesday data on Friday, both 3:30 p.m. ET); check the current schedule
([CFTC press release 9316-26](https://www.cftc.gov/PressRoom/PressReleases/9316-26)).

### Reports and trader categories
Legacy, disaggregated and Traders in Financial Futures (TFF) versions exist; in TFF, a trader is classified in the same
category across all markets ([CFTC: COT reports](https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm)).
Currency futures (euro, pound) appear in the financial reports; gold (COMEX) in the commodity reports.

## How traders use it
- **Positioning extremes:** when large speculators are near record long or short, a reversal is often argued to be
  likelier (crowded trade); this is a practitioner view, not established here.
- **Changes:** week-on-week changes show who is adding or cutting.

## Limits for CandleCast
1. Weekly and three days old when published: useless for 15-minute or hourly calls, at most an input to a weekly or daily
   view.
2. Futures only: spot FX positions are not included.
3. One observation a week means few data points: about 52 a year, roughly 800 since 2010, too few for a machine-learning
   model with many inputs ([19-statistical-proof.md](19-statistical-proof.md)).

**Q:** When is the COT report published, and for which day?
**A:** Generally Friday at 3:30 p.m. Eastern, covering positions as of the preceding Tuesday (a move to twice-weekly
publication was announced for the end of 2026).

## Status
Researched. Not tested: outside data source (cftc.gov), weekly frequency; worth testing only for a weekly or daily
model, after the owner's OK.
