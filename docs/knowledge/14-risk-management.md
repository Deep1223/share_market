# Risk management: size, stops and the daily limit
> Why: with an edge of a few basis points, how much is risked per trade decides whether the account survives long enough for the edge to show; most retail traders lose, and bad sizing is how small losses become ruin.

## The base rate: most individual traders lose
SEBI's study of the equity derivatives segment (FY22–FY24): 93% of more than 1 crore individual F&O traders lost
money, a combined net loss of about ₹1.81 lakh crore including transaction costs, about ₹2 lakh per trader on average;
in FY24 alone 91.1% lost. More than 75% of loss-making traders kept trading after consecutive loss years
([SEBI press release, 23 Sep 2024](https://www.sebi.gov.in/media-and-notifications/press-releases/sep-2024/updated-sebi-study-reveals-93-of-individual-traders-incurred-losses-in-equity-fando-between-fy22-and-fy24-aggregate-losses-exceed-1-8-lakh-crores-over-three-years_86906.html)).
A later SEBI study reports 87.7% of individual F&O traders lost money in FY26, about ₹91,685 crore in total
([Business Today, 14 Nov 2026](https://www.businesstoday.in/personal-finance/story/87-7-of-fo-traders-lost-money-in-fy26-despite-sebi-curbs-why-retail-investors-keep-losing-567419-2026-11-14)).
These are equity derivatives, not currency or commodity contracts; no SEBI figure for currency derivatives was found.

**Q:** What share of individual equity F&O traders in India lost money over FY22–FY24?
**A:** About 93%, with combined net losses of about ₹1.81 lakh crore (SEBI, September 2024).

## Losses are not symmetric
After a loss of L (as a fraction), getting back to the start needs a gain of L / (1 − L): a 10% loss needs +11.1%, 25%
needs +33.3%, 50% needs +100%, 80% needs +400%. Deep drawdowns are disproportionately hard to recover from, which is
why limiting the size of losses matters more than maximising the size of wins.

## Sizing each trade
### Fixed-fraction risk
Decide the amount at risk per trade as a fixed share of current equity, then derive the position size from the stop
distance: **size = (equity × risk fraction) / (entry − stop)**. Wider stops mean smaller positions, so every trade risks
the same money. Small fractions (well under a few percent of equity per trade) are the common practitioner convention;
there is no single authoritative number.

### Volatility-based stops
Setting stops as a multiple of recent volatility (for example ATR or the barrier width of [01-target.md](01-target.md))
keeps a stop meaningful in calm and turbulent markets; combined with fixed-fraction risk, the position automatically
shrinks when volatility rises. This is the trade-level version of volatility management
([05-volatility-regime.md](05-volatility-regime.md)).

### The Kelly criterion
J. L. Kelly, "A New Interpretation of Information Rate", *Bell System Technical Journal* 35: 917–926 (1956), written
about communication channels and later applied to betting and investing
([Wikipedia: Kelly criterion](https://www.wikipedia.org/wiki/Kelly_criterion)). For a bet won with probability *p*
that pays *b* times the stake and otherwise loses the stake, the stake that maximises long-run growth of capital is
**f\* = p − (1 − p) / b**.

#### Example with CandleCast's numbers
A 1:1 barrier trade (b = 1) right 53% of the time: f\* = 0.53 − 0.47 = 6% of capital. If the true win rate is 50%,
f\* = 0 and every bet loses money through costs. The Kelly stake is only as good as the estimate of *p*, and our
estimates are uncertain by more than the edge (see [19-statistical-proof.md](19-statistical-proof.md)).

#### Fractional Kelly
Practitioners stake a fraction of f\*, partly as a hedge against overestimating their edge
([Wikipedia: Kelly criterion](https://www.wikipedia.org/wiki/Kelly_criterion);
[Bet sizing at the frontier](https://philippdubach.com/posts/bet-sizing-at-the-frontier/)). For small edges the growth
rate at a fraction *c* of Kelly is about *c*(2 − *c*) of the maximum, so half-Kelly keeps about 75% of the growth with
much lower volatility; betting more than twice Kelly gives negative growth. Claims that half-Kelly halves drawdowns are
rules of thumb, not exact ([Kelly criterion notes, Stanford](https://crypto.stanford.edu/~blynn/pr/kelly.html)).
MacLean, Thorp and Ziemba (2010) is the standard reference on fractional Kelly in practice
([Kelly & Ziemba chapter](https://www.maths.ed.ac.uk/mckinnon/blackouts/StochOptFinanceAndEnergySpringer/Chap1_KellyZiemba.pdf)).

**Q:** What does the Kelly formula recommend when the true win rate of a 1:1 bet is 50%?
**A:** A stake of zero: with no edge every bet only adds risk and costs, so the growth-optimal size is nothing.

## Limits above the trade
### Daily loss limit and kill switch
A maximum loss per day (or week) stops trading after a bad run, before emotion or a broken model makes it worse.
CandleCast's Paper Trading has daily limits and a kill switch (Paper Trading settings).

### Exposure to one bet
EURUSD, GBPUSD and gold all move against the dollar; trades in all three in the same direction are largely one bet on
the dollar (see [16-correlation.md](16-correlation.md)). Count them together when sizing.

### Leverage
Leverage multiplies both gains and losses; the demo account's 1:100 is a broker setting, not a recommendation. In
India, EURUSD and GBPUSD are traded as exchange-listed currency futures and gold as MCX contracts, with exchange margin
rules; dealing with offshore forex brokers is not permitted for residents (see the project's Paper Trading notes).

## Rules CandleCast follows
1. No real money until Paper Trading shows a positive result after costs over enough trades to be convincing
   ([19-statistical-proof.md](19-statistical-proof.md)); the plan is six months of paper trading.
2. Size from a fixed fraction of equity and a volatility-based stop; never from conviction.
3. Daily loss limit and kill switch on; trades in the three pairs counted together.
4. Stake well below Kelly, because the edge estimate is uncertain.
