import { Dialog } from './Dialog';
import { type AiReviewView, type ReplaySummary, type Review } from '../utils/aiReview';
import { formatIstTime, formatSession } from '../utils/finalPrediction';
import { formatRupees } from '../utils/format';

const when = (iso: string) => new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata' });
const money = (inr: number | null) => inr === null ? '–' : formatRupees(inr, true);
const tone = (inr: number | null) => inr === null || inr === 0 ? 'text-muted' : inr > 0 ? 'text-up' : 'text-down';

/** The header's AI review drawer: trades being reviewed, the decided ones and the latest replayed day. The reviewers
 * answer by themselves (agy); nothing is pasted here. */
export function AiReviewDrawer({ open, onClose, view }: {open: boolean;onClose: () => void;view: AiReviewView;onChanged: () => void;}) {
  const names = view.sources.map((s) => s.label).join(' and ');
  return (
    <Dialog drawer wide open={open} onClose={onClose} title="AI review"
    description={view.enabled ? `${names} review each 1h trade by themselves. A simulated trade needs every TAKE within ${view.minutes} minutes and valid market data.` : 'Paper decisions use the model alone.'}>
      <div className="cc-drawer-body flex flex-col gap-6">
        {view.enabled && <ul className="text-xs text-muted">{view.providers?.map(p =>
          <li key={p.key}>{p.label} · {!p.installed ? 'agy not installed' : p.detail || ({untested: 'ready, awaiting first trade', running: 'reviewing', expired: 'review closed', received: 'last review received'}[p.status] ?? p.status)}</li>
        )}</ul>}
        {view.enabled && (view.open.length ?
        view.open.map((r) => <Pending key={r.id} review={r} view={view} />) :
        <p className="text-sm text-muted">No trade is being reviewed.</p>)}
        <Decided reviews={view.recent} capital={view.capital} />
        {!!view.comparisons?.length && <section><h3 className="text-sm font-semibold">Forward paper comparison</h3>
          <table className="w-full text-xs"><thead><tr>{['Method','Trades','Priced / total','Mean net (bps)'].map(h => <th key={h}>{h}</th>)}</tr></thead>
            <tbody>{view.comparisons.map(r => <tr key={r.method}><td>{r.method}</td><td>{r.taken}</td><td>{r.priced} / {r.opportunities}</td><td>{r.mean_bps?.toFixed(2) ?? '—'}</td></tr>)}</tbody></table>
          <p className="text-xs text-muted">MT5 quotes. Provider fees excluded.</p></section>}
        {view.replay && <Replay replay={view.replay} />}
      </div>
    </Dialog>);

}

/** A trade under review: each reviewer's vote, or that it is still reviewing, or why it gave none. */
function Pending({ review, view }: {review: Review;view: AiReviewView;}) {
  const status = (key: string) => {
    const vote = review.votes?.[key];
    if (vote) return <span className={vote === 'TAKE' ? 'font-medium text-up' : 'font-medium text-ink'}>{vote}</span>;
    const job = review.jobs?.[key];
    if (!job || job.state === 'running') return 'reviewing…';
    return <span className="text-amber-400">{job.detail || job.state}</span>;
  };
  return (
    <section aria-label={`Review ${review.symbol} ${review.side}`}>
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-semibold text-ink">
          {review.side === 'buy' ? 'BUY' : 'SELL'} {review.symbol}
          <span className="ml-2 font-normal text-muted">{formatIstTime(review.decision_at)} to {formatIstTime(review.exit_at)} IST</span>
        </h3>
        <span className="text-xs font-medium text-amber-400">Decision by {formatIstTime(review.deadline)}</span>
      </div>
      <ul className="mt-2 flex flex-col gap-1 text-xs text-muted">
        {view.sources.map((s) => <li key={s.key}><span className="font-medium text-ink">{s.label}</span> · {status(s.key)}</li>)}
      </ul>
      <details className="mt-2">
        <summary className="cursor-pointer text-xs font-medium text-accent">View prompt</summary>
        <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded-md border border-line bg-canvas p-3 font-mono text-[11px] leading-relaxed text-ink/90">{review.prompt}</pre>
      </details>
    </section>);

}

function Decided({ reviews, capital }: {reviews: Review[];capital: number;}) {
  if (!reviews.length) return null;
  return (
    <section aria-label="Decided trades">
      <h3 className="text-sm font-semibold text-ink">Decided <span className="font-normal text-muted">· result on {formatRupees(capital)}</span></h3>
      <table className="mt-2 w-full text-sm">
        <thead className="text-xs text-muted">
          <tr className="border-b border-line">
            <th scope="col" className="py-2 pr-3 text-left font-medium">Decision</th>
            <th scope="col" className="px-3 py-2 text-left font-medium">Trade</th>
            <th scope="col" className="px-3 py-2 text-left font-medium">AI</th>
            <th scope="col" className="px-3 py-2 text-right font-medium">Model alone</th>
            <th scope="col" className="py-2 pl-3 text-right font-medium">With AI</th>
          </tr>
        </thead>
        <tbody>
          {reviews.map((r) =>
          <tr key={r.id} className="border-b border-line/60">
              <td className="py-2 pr-3 tabular-nums text-muted">{when(r.decision_at)}</td>
              <td className="px-3 py-2">{r.side === 'buy' ? 'BUY' : 'SELL'} {r.symbol}</td>
              <td className="px-3 py-2">{r.decision === 'NONE' ? <span className="text-muted">no reply</span> : <>{r.decision}{r.decided_by && <span className="text-xs text-muted"> · {r.decided_by}</span>}</>}</td>
              <td className={`px-3 py-2 text-right tabular-nums ${tone(r.model_inr)}`}>{money(r.model_inr)}</td>
              <td className={`py-2 pl-3 text-right tabular-nums ${tone(r.inr)}`}>{money(r.inr)}</td>
            </tr>
          )}
        </tbody>
      </table>
    </section>);

}

function Replay({ replay }: {replay: ReplaySummary;}) {
  const rows: [string, string, number | null][] = [
  [`Model alone · ${replay.model.trades} trades, ${replay.model.right} right`, formatRupees(replay.model.end_inr), replay.model.pnl_inr],
  ...(replay.dual ? (['claude','codex','both'] as const).map(m =>
    [`${{claude: 'Claude Opus', codex: 'Codex', both: 'Both approvals'}[m]} · ${replay.dual!.trades[m]} trades`,
      formatRupees(replay.dual!.end_inr[m]), replay.dual!.end_inr[m] - replay.capital_inr] as [string,string,number])
    : replay.ai ? [[`Retrospective reviewer · ${replay.ai.take} of ${replay.ai.reviewed} taken`, formatRupees(replay.ai.end_inr), replay.ai.pnl_inr] as [string, string, number]] : []),
  ['Best possible, knowing every hour', formatRupees(replay.hindsight_best_inr), replay.hindsight_best_inr - replay.capital_inr],
  ['Target', formatRupees(replay.target_inr), null]];

  return (
    <section aria-label="Replayed day">
      <h3 className="text-sm font-semibold text-ink">
        {formatSession(replay.day)} replayed <span className="font-normal text-muted">· 1h, {formatRupees(replay.capital_inr)} start, no leverage</span>
      </h3>
      <dl className="mt-2 divide-y divide-line/60 text-sm">
        {rows.map(([label, value, change]) =>
        <div key={label} className="flex items-baseline justify-between gap-3 py-2">
            <dt className="text-muted">{label}</dt>
            <dd className="tabular-nums text-ink">{value}{change !== null && <span className={`ml-2 text-xs ${tone(change)}`}>{formatRupees(change, true)}</span>}</dd>
          </div>
        )}
      </dl>
      {replay.dual && <p className="mt-2 text-xs text-muted">Historical reviews · Claude {replay.dual.claude_votes}/{replay.dual.selected}, Codex {replay.dual.codex_votes}/{replay.dual.selected}. Estimated trading costs included. AI fees excluded.</p>}
    </section>);

}
