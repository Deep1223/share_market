# News sentiment
> Why: markets react to text as well as numbers. Testing central-bank tone and headlines requires timestamped source text; CandleCast currently has no automatic live-news feed.

## Media tone and prices
Tetlock, "Giving Content to Investor Sentiment: The Role of Media in the Stock Market", *Journal of Finance* 62(3):
1139–1168 (2007): a pessimism measure from the Wall Street Journal's "Abreast of the Market" column predicts downward
pressure on stock prices followed by a return toward fundamentals; unusually high or low pessimism predicts high trading
volume; low returns also raise later pessimism. Tetlock reads this as consistent with noise- and liquidity-trader
models, not as the column carrying new information about fundamentals
([RePEc](https://econpapers.repec.org/RePEc:bla:jfinan:v:62:y:2007:i:3:p:1139-1168);
[paper PDF](https://www.columbia.edu/~pt2238/papers/Tetlock_Media_Sentiment_JF.pdf)).

### Where it is strongest
Later work by Garcia finds that return predictability from news content is concentrated in recessions
([Garcia: media v33](https://leeds-faculty.colorado.edu/garcia/media_v33.pdf)).

**Q:** What did Tetlock (2007) find about newspaper pessimism?
**A:** High pessimism in a Wall Street Journal market column was followed by falling stock prices that later reverted,
and extreme pessimism predicted high volume; he read it as sentiment pressure, not new information.

## For currencies and gold
### Central-bank communication
Rate decisions are scheduled ([04-economic-calendar.md](04-economic-calendar.md)); the statement's tone and the press
conference can move currencies as much as the decision itself, because they shift expected future rates. Measuring tone
needs the text of statements and transcripts, which central banks publish.

### Headlines
Unscheduled news (geopolitics, a central-bank official's remark) causes the moves no calendar warns of; gold in
particular reacts to risk events. Reading headlines in real time needs a news feed.

## What CandleCast does
The AI Analyst writes a prompt with each pair's recent candles, indicators and the lessons from this knowledge base,
which the owner pastes into Claude, ChatGPT or DeepSeek; the answer is pasted back by 11:00 IST and feeds the Final
Prediction ((project notes: AI copy-paste)). The app calls no AI service itself. Every answer is scored by the
Scorekeeper, so the AI Analyst's record can be compared with the models'.

### Limits
1. The prompt instructs the AI to use only supplied material and not browse or rely on remembered prices or news.
   The generated prompt currently contains candles, indicators, model records and retrieved lessons, not live headlines.
   Any future news experiment must record the original publication time and when the text became available to the app.
2. Language models can state wrong facts confidently: the lessons and scores are there to anchor and check it.
3. One answer a day: its record builds slowly ([19-statistical-proof.md](19-statistical-proof.md)).

## Ideas to test
1. Paste the day's main headlines and central-bank statements into the AI Analyst's prompt and compare its record with
   and without them.
2. A simple tone score of central-bank statements (hawkish vs dovish word counts) as a slow feature, from the banks'
   published texts.

## Status
Researched, not implemented as an automatic news feature. Lesson retrieval is context for the AI Analyst, not
language-model fine-tuning or a live sentiment feed. A scored AI forecast alone cannot isolate the contribution
of news: that needs a timestamped comparison with and without the same news inputs.
