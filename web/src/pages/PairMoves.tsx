import { GlobeIcon } from 'lucide-react';
import { CallTag, Empty, ErrorNote, PageTitle, Panel, tone } from '../components/Bits';
import { usePoll } from '../hooks/usePoll';
import { formatPct } from '../utils/format';
import { fetchPairModel } from '../utils/site';
import { formatWhen } from '../utils/lessons';
import { formatSession } from '../utils/finalPrediction';

/** The only series the Pair Moves Model reads, from the pairs' stored candles. */
const CUES = [
{ key: 'xauusd', label: 'XAUUSD', note: 'Gold / US Dollar' },
{ key: 'eurusd', label: 'EURUSD', note: 'Euro / US Dollar' },
{ key: 'gbpusd', label: 'GBPUSD', note: 'British Pound / US Dollar' }];


export function PairMoves() {
  const { data, error } = usePoll(fetchPairModel, 5 * 60_000);

  return (
    <div className="flex flex-col gap-6">
      <PageTitle icon={GlobeIcon} title="Pair Moves Model">
        Calls each pair's next day from the three pairs' own last daily moves (XAUUSD, EURUSD and GBPUSD). No other
        market feed is downloaded.
      </PageTitle>
      {error && <ErrorNote>{error}</ErrorNote>}

      {data && (
      data.calls.length === 0 ?
      <Empty>
            No call yet. It calls on weekdays from 09:45 IST, once the pairs' last day is final. Keep start.bat running.
          </Empty> :

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start lg:gap-8">
            <Panel
          id="cues-title"
          title={`Pair moves on ${formatSession(data.as_of!)}`}
          aside={data.made_at && <p className="text-xs text-muted">read {formatWhen(data.made_at)}</p>}>

              <dl className="mt-3 grid gap-2 sm:grid-cols-2">
                {CUES.map((c) => {
              const v = data.cues[`${c.key}_ret`];
              return (
                <div key={c.key} className="flex items-start justify-between gap-3 rounded-lg bg-raised/60 px-3 py-2.5">
                      <div className="min-w-0">
                        <dt className="text-sm font-medium text-ink">
                          {c.label} <span className="text-xs font-normal text-muted">{data.tickers[c.key]}</span>
                        </dt>
                        <p className="text-xs text-muted">{c.note}</p>
                      </div>
                      <dd className="text-right">
                        <span className={`text-[15px] font-semibold tabular-nums ${tone(v ?? null)}`}>
                          {v === undefined ? '–' : formatPct(v * 100)}
                        </span>
                      </dd>
                    </div>);

            })}
              </dl>
              <p className="mt-3 text-xs leading-relaxed text-muted">
                Only moves dated before the day called count (a day runs 09:30 to 09:30 IST). Its record is on the
                Scores page.
              </p>
            </Panel>

            <Panel id="pair-calls-title" title="Its call">
              <table className="mt-3 w-full text-sm">
                <thead className="text-xs text-muted">
                  <tr className="border-b border-line">
                    <th scope="col" className="py-2 pr-3 text-left font-medium">Symbol</th>
                    <th scope="col" className="py-2 pl-3 text-right font-medium">Call</th>
                  </tr>
                </thead>
                <tbody>
                  {data.calls.map((c) =>
              <tr key={c.symbol} className="border-b border-line/60 last:border-0">
                      <td className="py-2.5 pr-3 font-medium text-ink">{c.symbol}</td>
                      <td className="py-2.5 pl-3 text-right"><CallTag p={c.prob_up} /></td>
                    </tr>
              )}
                </tbody>
              </table>
              {data.trained_on &&
          <p className="mt-3 text-xs text-muted">Trained this morning on {data.trained_on.toLocaleString()} past pair-days.</p>
          }
            </Panel>
          </div>)
      }
    </div>);

}
