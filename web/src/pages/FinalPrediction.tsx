import { useState } from 'react';
import { Link } from 'react-router-dom';
import { TargetIcon } from 'lucide-react';
import { LessonDialog } from '../components/LessonDialog';
import { CallTag, Chance, DirectionTag, Empty, ErrorNote, PageTitle, Panel, ResultTag, callPct, tone } from '../components/Bits';
import { Scorecard } from '../components/ModelPanels';
import { Pagination, pageOf, usePageParam } from '../components/Pagination';
import { usePoll } from '../hooks/usePoll';
import { formatMoney, formatPct } from '../utils/format';
import { formatWhen } from '../utils/lessons';
import { fetchPrediction, formatIstTime, formatSession, type FinalCall, type FinalView, type PastCall } from '../utils/finalPrediction';

export function FinalPrediction() {
  const { data: view, error } = usePoll(fetchPrediction, 60_000);
  const [lessonId, setLessonId] = useState<number | null>(null);

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px] lg:gap-8">
      <div className="flex min-w-0 flex-col gap-6">
        <PageTitle icon={TargetIcon} title="Final Prediction">
          The daily call for XAUUSD, EURUSD and GBPUSD. A forward-qualified Autopilot model takes priority when
          available. Otherwise the app uses an eligible AI Analyst answer or the Chart/Pair average.
          The call is fixed at 11:00 IST each weekday.
        </PageTitle>
        {error && <ErrorNote>{error}</ErrorNote>}
        {view && <CallsSection view={view} onOpenLesson={setLessonId} />}
        {view && <PastSection past={view.past} />}
      </div>

      <aside className="flex flex-col gap-4 lg:sticky lg:top-8 lg:self-start">
        {view && <Scorecard rows={view.scorecard} />}
      </aside>
      {lessonId !== null && <LessonDialog id={lessonId} onOpen={setLessonId} onClose={() => setLessonId(null)} />}
    </div>);

}

function CallsSection({ view, onOpenLesson }: {view: FinalView;onOpenLesson: (id: number) => void;}) {
  return (
    <Panel
      id="calls-title"
      title={view.day ? `Call for ${formatSession(view.day)}` : 'Next call'}
      aside={view.made_at &&
      <p className="text-xs text-muted">
          made {formatWhen(view.made_at)}
          {view.fixed_at && <> · {view.fixed ? 'fixed' : 'fixed at'} {formatIstTime(view.fixed_at)} IST</>}
        </p>
      }>

      {view.calls.length === 0 ?
      <Empty>
          No call yet. The Final Prediction calls on weekdays from 09:45 IST, once the Chart Model and the Pair Moves
          Model have called the day. Keep start.bat running.
        </Empty> :

      <>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[600px] text-sm">
              <thead className="text-xs text-muted">
                <tr className="border-b border-line">
                  <th scope="col" className="py-2 pr-3 text-left font-medium">Symbol</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">Now</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">Final call</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">If up / down</th>
                  <th scope="col" className="px-2 py-2 text-right font-medium">AI</th>
                  <th scope="col" className="px-2 py-2 text-right font-medium">Chart</th>
                  <th scope="col" className="px-2 py-2 text-right font-medium">Pairs</th>
                </tr>
              </thead>
              <tbody>
                {view.calls.map((c) => <CallRow key={c.symbol} call={c} onOpenLesson={onOpenLesson} />)}
              </tbody>
            </table>
          </div>
          <p className={`mt-3 rounded-lg px-3 py-2 text-[13px] ${view.ai.first ? 'bg-accent/10 text-ink' : 'bg-amber-400/10 text-amber-400'}`}>
            AI fallback: {view.ai.why} A call labeled Autopilot uses its forward-qualified model instead.
          </p>
          <p className="mt-3 text-xs leading-relaxed text-muted">
            Every call is for a whole day, 09:30 IST to 09:30 IST on the next weekday: will it close above the close it
            was made on? Now is the latest price, with its change since that close. If up / down is where that close goes
            on a typical day's move (the median of the last 60 days; hover for the size). These levels are illustrative.
            AI, Chart and Pairs show the component probabilities of closing up. Optional AI answers can be pasted on
            the <Link to="/ai" className="text-accent hover:underline">AI Analyst</Link> page before 11:00 IST.
            Research Autopilot runs without pasted answers. Gold is spot gold from MetaTrader 5.
          </p>
        </>
      }
    </Panel>);

}

function CallRow({ call, onOpenLesson }: {call: FinalCall;onOpenLesson: (id: number) => void;}) {
  const [open, setOpen] = useState(false);
  const ai = call.ai_call;
  return (
    <>
    <tr className={open ? '' : 'border-b border-line/60 last:border-0'}>
      <td className="whitespace-nowrap py-2.5 pr-3 font-medium text-ink">{call.symbol}</td>
      <td className="whitespace-nowrap px-3 py-2.5 text-right tabular-nums">
        {call.price == null ? '–' :
        <>
            <span className="text-ink">{formatMoney(call.price, call.symbol)}</span>
            {call.last_close != null &&
          <span className={`block text-xs ${tone(call.price - call.last_close)}`} title={`since the close of ${formatSession(call.as_of)}`}>
                {formatPct((call.price / call.last_close - 1) * 100)}
              </span>
          }
          </>
        }
      </td>
      <td className="whitespace-nowrap px-3 py-2.5">
        <CallTag p={call.prob_up} />
        {call.ai_first && <span className="mt-1 block text-[11px] font-medium text-accent">AI Analyst's call</span>}
        {call.autopilot && <span className="mt-1 block text-sm font-medium text-accent">Forward-qualified Autopilot</span>}
      </td>
      <td
        className="whitespace-nowrap px-3 py-2.5 text-right text-xs tabular-nums"
        title={call.typical_move == null ? undefined : `±${(call.typical_move * 100).toFixed(2)}% on a typical day`}>

        {call.up_to == null || call.down_to == null ? '–' :
        <>
            <span className="block text-up">↑ {formatMoney(call.up_to, call.symbol)}</span>
            <span className="block text-down">↓ {formatMoney(call.down_to, call.symbol)}</span>
          </>
        }
      </td>
      <td className="whitespace-nowrap px-2 py-2.5 text-right">
        {ai ?
        <button
          type="button"
          onClick={() => setOpen(!open)}
          aria-expanded={open}
          className="inline-flex flex-col items-end rounded-md px-1.5 py-0.5 hover:bg-raised">

            <Chance p={ai.prob_up} />
            <span className="text-[11px] text-accent">{open ? 'Hide' : 'Why'}</span>
          </button> :
        <span className="text-xs text-muted" title="No AI answer pasted for this day">–</span>}
      </td>
      <td className="whitespace-nowrap px-2 py-2.5 text-right"><Chance p={call.chart} /></td>
      <td className="whitespace-nowrap px-2 py-2.5 text-right"><Chance p={call.pairs} /></td>
    </tr>
    {open && ai &&
      <tr className="border-b border-line/60 last:border-0">
        <td colSpan={7} className="pb-4 pt-1">
          <div className="flex flex-col gap-3 rounded-lg bg-raised/50 p-3 text-[13px] leading-relaxed">
            {ai.sources.map((s) =>
            <div key={s.source}>
                <p className="text-muted">
                  {s.label}: <span className="font-semibold text-ink">{callPct(s.prob_up)}% {s.prob_up >= 0.5 ? 'up' : 'down'}</span>
                  {s.confidence && <> · {s.confidence} confidence</>} · pasted {formatWhen(s.at)}
                </p>
                {(s.reasons ?? []).length > 0 &&
              <ul className="mt-1 list-disc pl-5 text-ink/90">{s.reasons!.map((r) => <li key={r}>{r}</li>)}</ul>
              }
                {(s.risks ?? []).length > 0 &&
              <>
                    <h4 className="mt-2 font-medium text-ink">What would prove it wrong</h4>
                    <ul className="mt-1 list-disc pl-5 text-ink/90">{s.risks!.map((r) => <li key={r}>{r}</li>)}</ul>
                  </>
              }
                {(s.lessons ?? []).length > 0 &&
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    <span className="text-muted">Lessons it used:</span>
                    {s.lessons!.map((l) =>
                <button
                  key={l.id}
                  type="button"
                  onClick={() => onOpenLesson(l.id)}
                  className="rounded-md border border-line px-2 py-0.5 text-xs text-ink hover:border-accent hover:text-accent">

                        {l.title}
                      </button>
                )}
                  </div>
              }
              </div>
            )}
          </div>
        </td>
      </tr>
      }
    </>);

}

function PastSection({ past }: {past: PastCall[];}) {
  const [page, setPage] = usePageParam('past');
  const view = pageOf(past, page);
  const scored = past.filter((p) => p.hit !== null);
  const hits = scored.filter((p) => p.hit === 1).length;
  return (
    <Panel
      id="past-title"
      title="Past Final Predictions"
      aside={scored.length > 0 &&
      <p className="text-[13px] text-muted">
            <span className="font-semibold tabular-nums text-ink">{hits} of {scored.length}</span> right
          </p>
      }>

      {past.length === 0 ?
      <Empty>Each call appears here as right or wrong once the Scorekeeper scores it, when its day is final (09:45 IST on the next weekday).</Empty> :

      <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[460px] text-sm">
            <thead className="text-xs text-muted">
              <tr className="border-b border-line">
                <th scope="col" className="py-2 pr-3 text-left font-medium">Day</th>
                <th scope="col" className="px-3 py-2 text-left font-medium">Symbol</th>
                <th scope="col" className="px-3 py-2 text-left font-medium">Called</th>
                <th scope="col" className="px-3 py-2 text-left font-medium">Actual</th>
                <th scope="col" className="py-2 pl-3 text-right font-medium">Result</th>
              </tr>
            </thead>
            <tbody>
              {view.rows.map((p) =>
            <tr key={`${p.session}-${p.symbol}`} className="border-b border-line/60 last:border-0">
                  <td className="whitespace-nowrap py-2.5 pr-3 tabular-nums text-ink">{formatSession(p.session)}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-ink">{p.symbol}</td>
                  <td className="whitespace-nowrap px-3 py-2.5">
                    <DirectionTag up={p.prob_up >= 0.5} />
                    <span className="ml-1.5 text-xs tabular-nums text-muted">{callPct(p.prob_up)}%</span>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5">
                    <DirectionTag up={p.move > 0} />
                    <span className="ml-1.5 text-xs tabular-nums text-muted">{formatPct(p.move * 100)}</span>
                  </td>
                  <td className="whitespace-nowrap py-2.5 pl-3 text-right"><ResultTag hit={p.hit} /></td>
                </tr>
            )}
            </tbody>
          </table>
          <Pagination page={view.page} pages={view.pages} total={past.length} onPage={setPage} noun="scored calls" />
        </div>
      }
    </Panel>);

}
