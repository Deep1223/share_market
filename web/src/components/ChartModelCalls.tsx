import { CandlestickChartIcon } from 'lucide-react';
import { usePoll } from '../hooks/usePoll';
import type { Market } from '../types/market';
import { fetchChartModel } from '../utils/site';
import { formatWhen } from '../utils/lessons';
import { formatSession } from '../utils/finalPrediction';
import { CallTag, Empty, Panel } from './Bits';

/** The Chart Model's daily call on every pair for its next day; a click opens its chart. */
export function ChartModelCalls({ market, onSelect }: {market: Market;onSelect: (symbol: string) => void;}) {
  const { data, error } = usePoll((signal) => fetchChartModel(market, signal), 5 * 60_000, [market]);

  return (
    <Panel
      id="chart-model-title"
      icon={CandlestickChartIcon}
      title={data?.as_of ? `Chart Model's call for the day after ${formatSession(data.as_of)}` : "Chart Model's daily call"}
      aside={data?.made_at && <p className="text-xs text-muted">made {formatWhen(data.made_at)}</p>}
      className="mt-6">

      {error && <p className="mt-3 text-sm text-down">{error}</p>}
      {data && (
      data.calls.length === 0 ?
      <Empty>
          No call yet. The Chart Model calls each weekday once a pair's day is final (09:45 IST), while the server runs.
        </Empty> :

      <>
            <div className="mt-2 grid gap-x-8 sm:grid-cols-2 lg:grid-cols-3">
              {data.calls.map((c) =>
          <button
            key={c.symbol}
            type="button"
            onClick={() => onSelect(c.symbol)}
            className="flex items-center justify-between gap-3 border-b border-line/60 py-2.5 text-left text-sm hover:bg-raised/40">

                  <span className="font-medium text-ink">{c.symbol}</span>
                  <CallTag p={c.prob_up} />
                </button>
          )}
            </div>
            <p className="mt-3 text-xs leading-relaxed text-muted">
              Chance of closing above the last day's close on the next day (a day runs 09:30 to 09:30 IST), from the daily
              chart model.
              {data.accuracy !== null &&
          <>
                  {' '}Tested on days it never saw: right {data.accuracy}% of the time
                  {data.confident_accuracy !== null && <>, {data.confident_accuracy}% on its confident calls</>}.
                </>
          }{' '}
              The Final Prediction combines it with the Pair Moves Model and your pasted AI answers. Click a pair to open
              its chart. The daily models show no edge yet: treat these calls as experiments.
            </p>
          </>)
      }
    </Panel>);

}
