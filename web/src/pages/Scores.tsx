import { ActivityIcon, ListChecksIcon, ScaleIcon, ShieldCheckIcon } from 'lucide-react';
import { DirectionTag, Empty, ErrorNote, MODEL_LABELS, PageTitle, Panel, ResultTag, rightTone, tone } from '../components/Bits';
import { Scorecard } from '../components/ModelPanels';
import { Pagination, pageOf, usePageParam } from '../components/Pagination';
import { usePoll } from '../hooks/usePoll';
import { formatPct } from '../utils/format';
import { fetchScores, type Scores as ScoresData } from '../utils/site';
import { formatSession } from '../utils/finalPrediction';

export function Scores() {
  const { data, error } = usePoll(fetchScores, 5 * 60_000);

  return (
    <div className="flex flex-col gap-6">
      <PageTitle icon={ScaleIcon} title="Scores">
        The Scorekeeper scores every call against what the pair did, once its day is final. Only prices decide a score.
      </PageTitle>
      {error && <ErrorNote>{error}</ErrorNote>}

      {data && (
      <>
          <HistoricalQuality data={data} />
          <OutcomeVerification data={data} />
          {data.total === 0 ?
          <Empty>
            Nothing scored yet on XAUUSD, EURUSD or GBPUSD. The Scorekeeper scores each call once its day is final (09:45
            IST on the next weekday), every hour while the server runs.
          </Empty> :

          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px] lg:gap-8">
            <div className="flex min-w-0 flex-col gap-6">
              <RecentCalls data={data} />
            </div>
            <aside className="flex flex-col gap-4">
              <Scorecard rows={data.models} />
            </aside>
          </div>}
        </>)
      }
    </div>);

}

const qualityLabel = (kind: string, interval: string) => kind === 'pairs' ? 'Pair Moves · daily' : `Chart · ${interval}`;
const metric = (value: number | null, suffix = '%') => value == null ? '—' : `${value.toFixed(2)}${suffix}`;

function HistoricalQuality({ data }: {data: ScoresData;}) {
  const audited = data.quality.models.filter((model) => model.audited_at).length;
  return <Panel id="historical-quality" icon={ActivityIcon} title="Historical out-of-sample quality"
    aside={<span className="text-xs text-muted">{audited}/{data.quality.models.length} audited</span>}>
    {data.quality.models.length === 0 ? <Empty>No active trained models are available for an audit yet.</Empty> :
    <div className="mt-3 overflow-x-auto">
      <table className="w-full min-w-[820px] text-sm">
        <thead className="text-xs text-muted"><tr className="border-b border-line">
          <th className="py-2 pr-3 text-left font-medium">Model</th><th className="px-3 py-2 text-right font-medium">Unseen samples</th>
          <th className="px-3 py-2 text-right font-medium">Accuracy</th><th className="px-3 py-2 text-right font-medium">vs baseline</th>
          <th className="px-3 py-2 text-right font-medium">Confident win rate</th><th className="px-3 py-2 text-right font-medium">Gross drawdown</th>
          <th className="py-2 pl-3 text-right font-medium">Calibration error</th>
        </tr></thead>
        <tbody>{data.quality.models.map((model) => <tr key={`${model.kind}-${model.interval}`} className="border-b border-line/60 last:border-0">
          <td className="py-2.5 pr-3 font-medium text-ink">{qualityLabel(model.kind, model.interval)}</td>
          <td className="px-3 py-2.5 text-right tabular-nums text-muted">{model.n?.toLocaleString() ?? '—'}</td>
          <td className={`px-3 py-2.5 text-right tabular-nums ${rightTone(model.accuracy)}`}>{metric(model.accuracy)}</td>
          <td className={`px-3 py-2.5 text-right tabular-nums ${tone(model.edge_vs_majority_pp)}`}>{model.edge_vs_majority_pp == null ? '—' : `${model.edge_vs_majority_pp > 0 ? '+' : ''}${model.edge_vs_majority_pp.toFixed(2)} pp`}</td>
          <td className={`px-3 py-2.5 text-right tabular-nums ${rightTone(model.win_rate)}`}>{metric(model.win_rate)}</td>
          <td className="px-3 py-2.5 text-right tabular-nums text-ink">{metric(model.max_drawdown_pct)}</td>
          <td className="py-2.5 pl-3 text-right tabular-nums text-ink">{model.calibration_error_pct == null ? 'audit needed' : `${model.calibration_error_pct.toFixed(2)} pp`}</td>
        </tr>)}</tbody>
      </table>
    </div>}
    <p className="mt-3 text-xs leading-relaxed text-muted">
      Each fold trains only on earlier days. Win rate and drawdown use calls at least 5 points away from 50% on an equal-weight gross path; spreads, brokerage and charges are excluded here and tested separately by Paper Trading. Calibration error is the weighted gap between predicted and observed up rates.
    </p>
  </Panel>;
}

function OutcomeVerification({ data }: {data: ScoresData;}) {
  const { outcomes, paper, scored } = data.quality;
  const clean = outcomes.status === 'verified' && paper.status !== 'problem';
  return <Panel id="outcome-verification" icon={ShieldCheckIcon} title="Real-outcome & paper-ledger verification"
    aside={<span className={`rounded-full px-2.5 py-1 text-xs font-medium ${outcomes.status === 'waiting' && paper.status === 'waiting' ? 'bg-raised text-muted' : clean ? 'bg-up/10 text-up' : 'bg-down/10 text-down'}`}>
      {outcomes.status === 'waiting' && paper.status === 'waiting' ? 'Waiting for evidence' : clean ? 'Verified' : 'Needs attention'}
    </span>}>
    <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
      <AuditNumber label="Scored calls" value={outcomes.total.toLocaleString()} note={`${outcomes.verified} close-to-close outcomes verified`} />
      <AuditNumber label="Score mismatches" value={(outcomes.mismatched + outcomes.missing_prices).toLocaleString()} note="stored result vs actual daily closes" bad={outcomes.mismatched + outcomes.missing_prices > 0} />
      <AuditNumber label="Closed paper trades" value={paper.closed_trades.toLocaleString()} note={`${paper.auto_trades} auto · ${paper.manual_trades} manual`} />
      <AuditNumber label="Paper win rate" value={metric(paper.win_rate)} note={`net ₹${paper.net_pnl.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`} />
      <AuditNumber label="Paper drawdown" value={metric(paper.max_drawdown_pct)} note={`${paper.pnl_verified} P&L rows recomputed`} bad={paper.pnl_mismatches > 0} />
    </div>
    {outcomes.status === 'waiting' && paper.status === 'waiting' && <p className="mt-3 rounded-lg bg-raised/50 px-3 py-2.5 text-xs leading-relaxed text-muted">
      Historical model tests are ready above, but no Final Prediction has reached a completed real day and no paper trade has closed yet. CandleCast will reconcile them automatically as evidence arrives; it does not manufacture a backfilled score.
    </p>}
    {paper.auto_trades > 0 && <p className="mt-3 text-xs text-muted">
      Auto-trade links: {paper.auto_linked}/{paper.auto_trades}; direction mismatches: {paper.side_mismatches}; probability mismatches: {paper.probability_mismatches}. A profitable intraday paper trade need not always match the daily close direction because entry time, stops, spreads and charges differ.
    </p>}
    {scored.length > 0 && <div className="mt-4 flex flex-wrap gap-2 text-xs text-muted">{scored.map((row) =>
      <span key={row.model} className="rounded-full border border-line bg-raised/40 px-2.5 py-1">
        {MODEL_LABELS[row.model] ?? row.model}: {metric(row.accuracy)} right · {row.calibration_error_pct == null ? 'calibration pending' : `${row.calibration_error_pct.toFixed(2)} pp calibration error`}
      </span>)}</div>}
  </Panel>;
}

function AuditNumber({ label, value, note, bad = false }: {label: string;value: string;note: string;bad?: boolean;}) {
  return <div className="rounded-xl border border-line bg-raised/35 p-3">
    <p className="text-xs text-muted">{label}</p><p className={`mt-1 text-lg font-semibold tabular-nums ${bad ? 'text-down' : 'text-ink'}`}>{value}</p>
    <p className="mt-1 text-[11px] leading-relaxed text-muted">{note}</p>
  </div>;
}

function RecentCalls({ data }: {data: ScoresData;}) {
  const [page, setPage] = usePageParam('page');
  const view = pageOf(data.recent, page);
  return (
    <Panel id="recent-title" icon={ListChecksIcon} title="Latest scored calls" aside={<p className="text-xs text-muted">{data.total.toLocaleString()} scored in all</p>}>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[560px] text-sm">
          <thead className="text-xs text-muted">
            <tr className="border-b border-line">
              <th scope="col" className="py-2 pr-3 text-left font-medium">Day</th>
              <th scope="col" className="px-3 py-2 text-left font-medium">Model</th>
              <th scope="col" className="px-3 py-2 text-left font-medium">Symbol</th>
              <th scope="col" className="px-3 py-2 text-left font-medium">Called</th>
              <th scope="col" className="px-3 py-2 text-left font-medium">Judged on</th>
              <th scope="col" className="py-2 pl-3 text-right font-medium">Result</th>
            </tr>
          </thead>
          <tbody>
            {view.rows.map((c, i) =>
            <tr key={`${c.model}-${c.symbol}-${c.session}-${i}`} className="border-b border-line/60 align-top last:border-0">
                <td className="whitespace-nowrap py-2.5 pr-3 tabular-nums text-ink">{formatSession(c.session)}</td>
                <td className="whitespace-nowrap px-3 py-2.5 text-muted">{MODEL_LABELS[c.model] ?? c.model}</td>
                <td className="whitespace-nowrap px-3 py-2.5 text-ink">{c.symbol}</td>
                <td className="whitespace-nowrap px-3 py-2.5">
                  {c.said === 0 ? <span className="text-muted">neutral</span> : <DirectionTag up={c.said > 0} />}
                  <span className="ml-1.5 text-xs tabular-nums text-muted">{c.said > 0 ? '+' : ''}{c.said.toFixed(2)}</span>
                </td>
                <td className={`whitespace-nowrap px-3 py-2.5 tabular-nums ${tone(c.outcome)}`}>{formatPct(c.outcome * 100)}</td>
                <td className="whitespace-nowrap py-2.5 pl-3 text-right"><ResultTag hit={c.hit} /></td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pagination page={view.page} pages={view.pages} total={data.recent.length} onPage={setPage} noun="latest calls" />
      <p className="mt-3 text-xs leading-relaxed text-muted">
        Every model, and each AI's pasted answers on their own, is judged on the plain up or down move of the day.
      </p>
    </Panel>);

}
