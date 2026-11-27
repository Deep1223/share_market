import { WorkflowIcon } from 'lucide-react';
import { PageTitle, Panel } from '../components/Bits';
import { FOCUS } from '../data/instruments';

const MODELS = [
  { name: 'Chart Model', role: 'Candles and indicators',
    does: 'LightGBM models of XAUUSD, EURUSD and GBPUSD on 15-minute, hourly and daily candles. Retrained every hour while the server runs; each weekday its daily model calls every pair’s next day.' },
  { name: 'Pair Moves Model', role: 'The three pairs’ moves',
    does: 'Calls each pair’s next day from the three pairs’ own last daily moves. It downloads no other market feed.' },
  { name: 'AI Analyst', role: 'Your pasted AI answers',
    does: 'The app calls no AI. You copy one prompt (charts, indicators, both models’ calls with their records, matching lessons) into Claude, ChatGPT or DeepSeek and paste the reply back. Each AI is scored on its own; their average is the AI Analyst’s call.' },
  { name: 'Final Prediction', role: 'The call to trade',
    does: 'The AI Analyst’s call first. Without one, or once its record over 150 scored calls is worse than the two models’ average, it is that average. Fixed at 11:00 IST.' },
  { name: 'Scorekeeper', role: 'Scores every call',
    does: 'Compares each call with the pair’s actual next-day move once the day is final. Only prices decide a score.' },
  { name: 'Paper Trading', role: 'Dummy money',
    does: 'A virtual rupee account: XAUUSD as MCX gold, EURUSD and GBPUSD as NSE futures, real lot sizes and charges. Manual buttons, an auto mode that follows the Final Prediction, a stop loss, a daily loss limit and a kill switch.' },
  { name: 'Broker (OpenAlgo)', role: 'Auto trading',
    does: 'Sends the same calls to a broker through OpenAlgo, a free gateway you run yourself that talks to 30+ Indian brokers. In OpenAlgo’s Analyze mode orders are simulated with the broker’s real prices; live mode currently supports position reductions and exits.' },
  { name: 'Sign-in', role: 'Security',
    does: 'Your workspace and every order require sign-in, with an optional authenticator code. The landing page, pricing preview and help center are public. Account credentials stay on the computer running CandleCast.' },
  { name: 'Health Monitor', role: 'Watches everything',
    does: 'Checks every part every 10 minutes, restarts what stopped, and lists what needs you: today’s AI prompt, Paper Trading’s limits, the cloud’s 10 GB.' }
];

const DAY = [
  { when: 'Every hour', what: 'The Chart Model refreshes the pairs’ candles and trains candidate models. The Scorekeeper scores calls whose day is over.' },
  { when: '09:45 IST', what: 'On weekdays, the last day is final: the Chart Model and the Pair Moves Model call the new day and the AI Analyst’s prompt is ready to copy.' },
  { when: 'Until 11:00', what: 'Paste the AI chats’ replies on the AI Analyst page. The Final Prediction takes each one at once.' },
  { when: '11:00 IST', what: 'The Final Prediction is fixed. Paper Trading’s auto mode follows it: buys at 58% or more, sells at 42% or less, keeps a position whose call stays the same.' },
  { when: 'Every 5 min', what: 'Paper Trading checks stops, targets, the daily loss limit and the kill switch.' },
  { when: 'Every 10 min', what: 'The Health Monitor checks every part.' }
];

export function HowItWorks() {
  return (
    <div className="flex flex-col gap-6">
      <PageTitle icon={WorkflowIcon} title="How it works">
        CandleCast downloads, trains, predicts, scores and paper-trades only XAUUSD, EURUSD and GBPUSD.
      </PageTitle>

      <Panel id="pairs-title" title="Prediction pairs">
        <div className="mt-3 flex flex-wrap gap-2">
          {FOCUS.map((symbol) => (
            <span key={symbol} className="rounded-lg border border-accent/40 bg-accent/10 px-3 py-2 text-sm font-semibold text-ink">
              {symbol}
            </span>
          ))}
        </div>
        <p className="mt-3 text-sm leading-relaxed text-muted">
          All three pairs are spot rates from the MetaTrader 5 terminal running beside CandleCast. It is the only
          market-data source CandleCast uses. In India, EURUSD and GBPUSD trade as NSE currency futures;
          no Indian exchange lists XAUUSD, so Paper Trading trades it as MCX gold.
        </p>
      </Panel>

      <section aria-labelledby="models-title">
        <h2 id="models-title" className="text-base font-semibold text-ink">The parts</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {MODELS.map((model) => (
            <article key={model.name} className="flex flex-col gap-2 rounded-xl border border-line bg-surface p-4">
              <h3 className="text-lg font-semibold text-ink">{model.name}</h3>
              <p className="text-sm font-medium text-accent">{model.role}</p>
              <p className="text-sm leading-relaxed text-muted">{model.does}</p>
            </article>
          ))}
        </div>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel id="day-title" title="Daily schedule">
          <ol className="mt-3 flex flex-col gap-3">
            {DAY.map((item) => (
              <li key={item.when} className="grid grid-cols-[110px_minmax(0,1fr)] gap-3 text-sm">
                <span className="font-medium text-accent">{item.when}</span>
                <span className="leading-relaxed text-muted">{item.what}</span>
              </li>
            ))}
          </ol>
        </Panel>
        <Panel id="scores-explained-title" title="Reading the predictions">
          <div className="mt-3 space-y-3 text-sm leading-relaxed text-muted">
            <p>Each daily call estimates whether the day closes above its last close. A day runs from 09:30 IST to 09:30 IST on the next weekday (Friday’s runs to Monday), so a call made in the morning covers hours an Indian exchange can trade.</p>
            <p>The Scorekeeper scores calls against actual prices. Being right more than half the time isn’t enough: the Scores page compares accuracy with the majority baseline, measures confident-call win rate, gross drawdown and probability calibration, then reconciles saved scores and paper P&amp;L with real closes.</p>
            <p>The Chart page offers 15-minute, hourly and daily predictions. Keep start.bat running for downloads, model updates, scoring and paper trades.</p>
          </div>
        </Panel>
      </div>
    </div>
  );
}
