# Economic calendar: scheduled news
> Why: the biggest, fastest moves in EURUSD, GBPUSD and gold come at known times, when economic data or central-bank decisions are published; a model that does not know the clock of news treats those minutes like any others.

## What moves prices: the surprise, not the number
Andersen, Bollerslev, Diebold and Vega, "Micro Effects of Macro Announcements: Real-Time Price Discovery in Foreign
Exchange", *American Economic Review* 93(1): 38–62 (2003). On six years of real-time dollar quotes against the mark,
pound, yen, Swiss franc and euro, with economists' expectations and the announced figures:
([NBER w8959](https://www.nber.org/papers/w8959); [SSRN](https://papers.ssrn.com/abstract=313660);
[Duke scholars](https://scholars.duke.edu/individual/pub712364))

### Surprises make the price jump
The **surprise**, the announced value minus the expected (consensus) value, produces a jump in the exchange rate's
conditional mean: high-frequency moves are tied to fundamentals.

### The adjustment is fast
Prices adjust to the news quickly, mostly within minutes of the release.

### Bad news counts more
The response is asymmetric: bad news moves prices more than good news.

### Standardising the surprise
Because indicators are measured in different units, a surprise is usually divided by the standard deviation of that
indicator's past surprises, so a payrolls surprise and a CPI surprise can be compared.

**Q:** What part of an economic release moves the exchange rate?
**A:** The surprise: how far the published number is from what economists expected. A number in line with the forecast
moves little, however large it is.

## Announcements are a separate source of volatility
Andersen and Bollerslev (1998, *Journal of Finance* 53(1)) separate DM–dollar volatility into the intraday activity
pattern, macroeconomic announcement effects and longer-run volatility persistence; each is measurable and together they
explain a large share of the variability ([NBER w5783](https://www.nber.org/papers/w5783)).

## The events that matter for EURUSD, GBPUSD and gold
### United States (moves all three: each is priced in dollars)
#### Employment Situation (nonfarm payrolls)
Released by the Bureau of Labor Statistics at **8:30 a.m. Eastern**. Usually the first Friday of the month, but not
always: for example 6 Nov 2026, 4 Dec 2026, 8 Jan 2027, 5 Feb 2027. Dates can change (the 2025 calendar warned of
changes after a lapse in government funding), so take dates from the BLS schedule, not a rule
([BLS: Employment Situation schedule](https://www.bls.gov/schedule/news_release/empsit.htm);
[BLS: schedule](https://www.bls.gov/schedule/)).

#### Consumer Price Index
Also **8:30 a.m. Eastern**, usually a few days after the jobs report, on a different weekday; for example Thursday
10 Dec 2026 for November 2026 ([BLS: December 2026 schedule](https://www.bls.gov/schedule/2026/12_sched_list.htm)).

#### FOMC decisions
Eight scheduled meetings a year; the statement is released at **2:00 p.m. Eastern**; four times a year it comes with the
Summary of Economic Projections ("dot plot"). The Chair's press conference starts at **2:30 p.m. Eastern** (stated on
the January 2026 calendar) ([Federal Reserve: FOMC statement, 28 Oct 2026](https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm);
[Federal Reserve: January 2026 calendar](https://www.federalreserve.gov/newsevents/2026-january.htm)).

### Euro area (EURUSD)
#### ECB monetary policy decisions
About every six weeks. The President's press conference starts at **14:45 CET** on decision days, as each ECB decision
release states; the decisions are published before it. A 14:15 CET release time is commonly quoted but was not found
stated on the ECB's own pages ([ECB: monetary policy decisions, 10 Sep 2026](https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.mp260910~314e508016.en.html);
[ECB: decisions, 29 Oct 2026](https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.mp261029~9a493adf17.en.html)).

#### Where rates stand (for context)
On 29 October 2026 the ECB kept the deposit facility, main refinancing and marginal lending rates at 2.50%, 2.65% and
2.90%, after a 25 bp hike on 10 September 2026
([ECB, 29 Oct 2026](https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.mp261029~9a493adf17.en.html)).
On 28 October 2026 the Fed kept its target range at 3¾–4% (vote 10–2)
([Federal Reserve, 28 Oct 2026](https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm)).

### United Kingdom (GBPUSD)
#### Bank of England MPC
Eight announcements a year; an older calendar gives the decision time as **12:00 UK time**
([Avatrade: central bank meetings](https://www.avatrade.com/education/economic-indicators/central-banks/central-banks-meetings)).
Check the Bank of England's own schedule for current times.

**Q:** At what time are US payrolls and CPI published?
**A:** 8:30 a.m. Eastern Time (13:30 London in winter, 12:30 London in US summer time; 19:00 or 18:00 IST); the exact
dates come from the BLS release schedule.

## Gold and US news
### FOMC surprises
Awartani, Hussain and Virk (2024, *International Review of Financial Analysis*), with high-frequency data: gold's
return and volatility respond more to looser-than-expected FOMC rate announcements than to tighter ones, consistent
with gold's safe-haven role, and the adjustment lasts beyond five minutes, suggesting short-lived inefficiency
([MMU e-space 635429](https://e-space.mmu.ac.uk/635429)).

### Payrolls
Informal broker event studies (not peer-reviewed, small samples) report gold reacting more to disappointing payrolls
than to strong ones, with the link fading within about four hours
([FXStreet: gold's reaction to NFP surprises](https://www.fxstreet.com/analysis/us-august-nonfarm-payrolls-preview-analyzing-gold-price-reaction-to-nfp-surprises-202409051000)).
A single case: after the December 2023 jobs report gold swung about $20 in 30 minutes and gave much of it back within
two hours ([Kitco, 5 Jan 2024](https://www.kitco.com/news/article/2024-01-05/stronger-expected-us-jobs-report-results-volatile-price-swing-gold)).
Treat these as illustrations, not evidence.

## Trading around releases
### Costs and slippage
Around a release liquidity is thin for a moment and spreads widen; stops can fill far from their level. The general
spread behaviour at thin moments is described for the daily rollover in [03-sessions.md](03-sessions.md); the same
logic applies to news minutes.

### Two uses for a model
1. **As information:** minutes until the next high-importance release for the pair's currencies, minutes since the
   last one, and the last release's standardised surprise.
2. **As a filter:** no new trade in a window around high-importance releases (and close or widen stops), so a small
   edge is not wiped out by one news spike.

## The calendar in MetaTrader 5
MetaTrader 5 carries an economic calendar that MQL5 programs can read; the Python package has no calendar functions.

### CalendarValueHistory
`int CalendarValueHistory(MqlCalendarValue& values[], datetime datetime_from, datetime datetime_to=0, const string country_code=NULL, const string currency=NULL)`
returns the number of values or −1; `datetime_to = 0` includes future events; NULL or "" means no filter, and filters
combine with AND. **All calendar functions use the trade server's time (TimeTradeServer)**, not UTC
([MQL5: CalendarValueHistory](https://www.mql5.com/en/docs/calendar/calendarvaluehistory)).

### The records
`MqlCalendarValue` holds `time`, `period`, `revision`, `actual_value`, `prev_value`, `revised_prev_value`,
`forecast_value` and `impact_type`. The numbers are stored **multiplied by 1,000,000**, and `LONG_MIN` means "no
value". `MqlCalendarEvent` holds the event's `name`, `importance` (NONE, LOW, MODERATE, HIGH), `type` (event,
indicator, holiday), `time_mode`, `unit`, `multiplier` and `digits`
([MQL5: calendar structures](https://www.mql5.com/en/docs/constants/structures/mqlcalendar);
[MQL5: CalendarEventById](https://www.mql5.com/en/docs/calendar/calendareventbyid)).

### Caveats
Records may come back out of time order and must be sorted; `CalendarValueHistory` does not work in the strategy
tester; each record is available only in its latest state, without a history of changes
([MQL5 forum: calendar in backtesting](https://www.mql5.com/en/forum/476661);
[MQL5 book: calendar records](https://mql5.com/en/book/advanced/calendar/calendar_records_by_country_currency)).

### CandleCast's exporter
tools/mt5/CandleCastCalendar.mq5 (compiled into the terminal's MQL5\Scripts): writes every medium- and high-importance
USD, EUR and GBP event since 2010 to `candlecast_calendar.csv` in the terminals' common Files folder
(%APPDATA%\MetaQuotes\Terminal\Common\Files), with times in server seconds; app/mt5_feed.utc_ms converts them to UTC
(server time is Cyprus time, see the MT5 notes in the project memory). Run it once from the Navigator (Scripts →
CandleCastCalendar).

## CandleCast experiment
Pending: needs the calendar export above. Plan: (1) volatility and spread around high-importance releases on our 15m
data; (2) news-time features (minutes to/since, last standardised surprise) on top of the higher-timeframe set;
(3) a no-trade window around releases; all with the rollover window excluded, timeouts counted and assumed costs.
