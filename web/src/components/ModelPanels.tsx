import { ScaleIcon } from 'lucide-react';
import { formatPct } from '../utils/format';
import type { ScoreRow } from '../utils/finalPrediction';
import { MODEL_LABELS, Panel, rightTone, tone } from './Bits';

/** The Scorekeeper's scorecard: calls scored, share right and average move in the called direction, per model. */
export function Scorecard({ rows }: {rows: ScoreRow[];}) {
  const ordered = Object.keys(MODEL_LABELS).
  map((m) => rows.find((r) => r.model === m)).
  filter((r): r is ScoreRow => r !== undefined);
  return (
    <Panel id="score-title" icon={ScaleIcon} title="Scorecard">
      {ordered.length === 0 ?
      <p className="mt-3 text-sm leading-relaxed text-muted">
          The Scorekeeper scores calls on XAUUSD, EURUSD and GBPUSD once their day is final, from 09:45 IST on the
          next weekday, while the server runs.
        </p> :

      <>
          <table className="mt-3 w-full text-sm">
            <thead className="text-xs text-muted">
              <tr className="border-b border-line">
                <th scope="col" className="py-1.5 pr-2 text-left font-medium">Model</th>
                <th scope="col" className="px-2 py-1.5 text-right font-medium">Calls</th>
                <th scope="col" className="px-2 py-1.5 text-right font-medium">Right</th>
                <th scope="col" className="py-1.5 pl-2 text-right font-medium">Avg move</th>
              </tr>
            </thead>
            <tbody>
              {ordered.map((r) =>
            <tr key={r.model} className="border-b border-line/60 last:border-0">
                  <td className="py-2 pr-2 text-ink">{MODEL_LABELS[r.model]}</td>
                  <td className="px-2 py-2 text-right tabular-nums text-muted">{r.calls.toLocaleString()}</td>
                  <td className={`px-2 py-2 text-right font-semibold tabular-nums ${rightTone(r.right_pct)}`}>
                    {r.right_pct === null ? '–' : `${r.right_pct}%`}
                  </td>
                  <td className={`py-2 pl-2 text-right tabular-nums ${tone(r.gain_pct)}`}>
                    {r.gain_pct === null ? '–' : formatPct(r.gain_pct)}
                  </td>
                </tr>
            )}
            </tbody>
          </table>
          <p className="mt-3 text-xs leading-relaxed text-muted">
            50% is a coin flip. Avg move is how far the price went in the direction called, before any charges. Only the
            calls on XAUUSD, EURUSD and GBPUSD count.
          </p>
        </>
      }
    </Panel>);

}
