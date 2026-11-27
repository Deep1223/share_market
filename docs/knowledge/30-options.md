# Options data: implied volatility and risk reversals
> Why: option prices show what traders pay to protect against moves; their implied volatility and skew are the market's own forecast of how big, and which way, the risk is.

## Terms
- **Implied volatility:** the volatility that makes an option's model price equal its market price; the market's
  forecast of future volatility.
- **Risk reversal:** price of an out-of-the-money call minus an equally out-of-the-money put. Negative when the
  market's (risk-neutral) distribution is skewed down, positive when skewed up
  ([Brunnermeier, Nagel and Pedersen, NBER w14473](https://www.nber.org/papers/w14473)).

## What the research shows
### Crash risk in currencies
Farhi, Fraiberger, Gabaix, Ranciere and Verdelhan, "Crash Risk in Currency Markets" (NBER w15062): from currency option
smiles, a disaster-risk premium accounts for more than a third of currency risk premia in advanced economies;
out-of-the-money options price large expected depreciations of high-rate currencies
([NBER w15062](https://nber.org/papers/w15062)).

### Skewness risk premia
Li, Sarno and Zinna (*Journal of Financial and Quantitative Analysis*, forthcoming), monthly 1998–2021, up to 28
currencies against the dollar: a portfolio sorted on the gap between option-implied and realised skewness earns
negatively skewed returns, mostly from interest differentials rather than spot moves
([Cambridge CEAM summary](https://www.jbs.cam.ac.uk/centres/ceam/research/the-cambridge-foreign-exchange-initiative/fx-initiative-research/skewness-risk-premia-and-the-cross-section-of-currency-returns/);
[paper PDF](https://www.bayes.citystgeorges.ac.uk/__data/assets/pdf_file/0011/889229/Li-Sarno-and-Zinna.pdf)).

### Risk reversals and positioning
A 2013 *Journal of Banking and Finance* paper finds risk reversals closely linked to speculative futures positions in
the yen ([paper PDF](https://people.ucsc.edu/~hutch/WebArticles/Carry%20Trade%20and%20Risk%20Reversals%20Journal%20of%20Banking%20and%20Finance%202013.pdf)).

### What is not established
No direct out-of-sample test of risk reversals forecasting spot exchange-rate moves was found; the evidence is about risk
premia and carry returns, not short-term direction.

**Q:** What does a negative risk reversal say?
**A:** Puts are dearer than equally distant calls: the market pays more to protect against a fall, i.e. its expected
distribution is skewed downward.

## For CandleCast
Implied volatility would be a forward-looking volatility input for sizing and barriers
([05-volatility-regime.md](05-volatility-regime.md)); FX and gold option data are mostly paid (CME, Bloomberg).
MetaQuotes-Demo has none.

## Status
Researched. Not planned: paid data, and its value is in risk and slow premia rather than short-term direction.
