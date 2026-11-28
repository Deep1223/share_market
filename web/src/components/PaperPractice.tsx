import { CirclePauseIcon, FlaskConicalIcon, TrendingDownIcon } from 'lucide-react';
import { Empty, Panel, tone } from './Bits';
import { Pagination, pageOf, usePageParam } from './Pagination';
import { formatRupees } from '../utils/format';
import { saveSettings, type PaperView } from '../utils/paper';

type Run = (what: () => Promise<unknown>, done: string) => Promise<void>;

export function PracticeDecision({ view, run }: {view: PaperView; run: Run;}) {
  const ready = view.pairs.filter(pair => pair.setup.ready);
  const hasHistory = view.stats.trades > 0 || view.positions.length > 0;
  return <section className="overflow-hidden rounded-2xl border border-accent/30 bg-surface" aria-labelledby="practice-title">
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-3">
      <span className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-accent">
        <FlaskConicalIcon className="h-4 w-4" aria-hidden="true" /> Paper practice · virtual money
      </span>
      <span className="text-xs text-muted">Starting capital {formatRupees(view.settings.start_balance)}</span>
    </div>
    <div className="p-5 sm:p-6">
      <h2 id="practice-title" className="text-2xl font-semibold tracking-tight text-ink">
        {view.positions.length ? 'Manage your paper positions' : ready.length ? 'Paper setup available' : 'No trade right now'}
      </h2>
      <p className="mt-2 max-w-3xl text-sm leading-relaxed text-muted">
        {ready.length ? 'A setup meets the current signal, cost and virtual-budget rules. It can still lose money in the simulation.'
          : 'No new setup fits all the rules right now. Waiting is a valid result; the app will not force a trade to reach a daily target.'}
      </p>
      <div className="mt-5 grid gap-3 lg:grid-cols-3">
        {view.pairs.map(pair => <div key={pair.symbol} className="rounded-xl border border-line bg-canvas/40 p-3">
          <div className="flex items-center justify-between gap-2 text-sm">
            <span className="font-semibold text-ink">{pair.symbol}</span>
            <span className={pair.setup.ready ? 'text-accent' : 'text-muted'}>
              {pair.setup.ready ? `${pair.setup.side?.toUpperCase()} · ${pair.setup.lots} lot(s)` : 'WAIT'}
            </span>
          </div>
          <p className="mt-2 text-xs leading-relaxed text-muted">{pair.setup.reason}</p>
          {pair.setup.round_trip_cost !== null && <p className="mt-2 text-xs tabular-nums text-muted">
            Est. cost / lot, entry + exit: {formatRupees(pair.setup.round_trip_cost)}
          </p>}
        </div>)}
      </div>
      {view.settings.start_balance !== 1000 && <div className="mt-4 flex flex-wrap items-center gap-3">
        <button type="button" disabled={hasHistory}
          onClick={() => run(() => saveSettings({start_balance: 1000, auto: false}), 'Virtual starting balance set to ₹1,000')}
          className="rounded-lg border border-accent/50 px-3 py-2 text-sm font-medium text-accent disabled:cursor-not-allowed disabled:opacity-40">
          Use ₹1,000 virtual balance
        </button>
        <p className="text-xs text-muted">{hasHistory ? 'Existing history is preserved. Reset in Settings only if you want to start over.' : 'No deposit or broker login needed.'}</p>
      </div>}
      <p className="mt-4 flex items-start gap-2 text-xs leading-relaxed text-muted">
        <CirclePauseIcon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        Real money is not used here. Virtual gains cannot be withdrawn. Past or simulated results do not guarantee future profit.
      </p>
    </div>
  </section>;
}

function Metric({label, value, detail, negative = false}: {label: string; value: string; detail?: string; negative?: boolean;}) {
  return <div className="rounded-xl bg-raised/50 p-3">
    <p className="text-xs text-muted">{label}</p>
    <p className={`mt-1 text-xl font-semibold tabular-nums ${negative ? 'text-down' : 'text-ink'}`}>{value}</p>
    {detail && <p className="mt-1 text-xs text-muted">{detail}</p>}
  </div>;
}

export function PracticeResults({view}: {view: PaperView;}) {
  const p = view.performance;
  const [page, setPage] = usePageParam('paper-days');
  const days = pageOf(p.days, page);
  const completeImpact = p.impact_trades === view.stats.trades;
  return <Panel id="practice-results" icon={TrendingDownIcon} title="What the practice actually earned">
    <p className="mt-2 text-sm text-muted">Closed trades only, after estimated charges, spread and slippage. No results are invented when there are no trades.</p>
    <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-3">
      <Metric label="Net paper P&L" value={formatRupees(view.stats.net, true)} negative={view.stats.net < 0} detail={`${view.stats.trades} closed trades`} />
      <Metric label="Losing days" value={String(p.losing_days)} detail="Net closed-trade P&L below zero" />
      <Metric label="Largest daily loss" value={formatRupees(p.worst_day)} negative={p.worst_day < 0} />
      <Metric label="Largest single-trade loss" value={formatRupees(p.worst_trade)} negative={p.worst_trade < 0} />
      <Metric label="Largest fall from a peak" value={formatRupees(p.max_drawdown)} detail={`${p.max_drawdown_pct.toFixed(2)}% · closed trades`} />
      <Metric label="Estimated charges paid" value={formatRupees(view.stats.charges)} detail="Entry + exit fees on closed trades" />
    </div>
    <div className="mt-4 rounded-xl border border-line p-3 text-xs leading-relaxed text-muted">
      <p>Recorded spread + slippage: <span className="font-semibold text-ink">{formatRupees(p.execution_impact)}</span>. Already included in net P&L; not deducted again.</p>
      {!completeImpact && <p className="mt-1">Impact recorded for {p.impact_trades} of {view.stats.trades} trades. Older trades keep their original fills; their missing cost breakdown is not reconstructed.</p>}
      <p className="mt-2">{view.simulation.fee_model}. Slippage assumption: {view.simulation.slippage_bps} bps per fill (1 bp = 0.01%), plus a modelled spread.</p>
      <p className="mt-1">{view.simulation.price_model}. Margin, fees and fills are estimates and can differ from actual trading.</p>
    </div>
    {p.strategies.length > 0 && <div className="mt-4 flex flex-wrap gap-3">
      {p.strategies.map(strategy => <div key={strategy.mode} className="rounded-lg border border-line px-3 py-2 text-sm">
        <p className="font-medium text-ink">{strategy.mode === 'auto' ? 'Automatic signal following' : 'Manual setup practice'}</p>
        <p className="mt-1 text-xs text-muted">{strategy.trades} trades · {strategy.wins} wins · <span className={tone(strategy.net)}>{formatRupees(strategy.net, true)} net</span></p>
      </div>)}
    </div>}
    <h3 className="mt-5 text-sm font-semibold text-ink">Daily journal · IST</h3>
    <p className="mt-1 text-xs text-muted">Each trade's full net result is assigned to its closing day. This excludes open-position changes and is not daily account equity.</p>
    {!p.days.length ? <Empty>No practice days recorded yet.</Empty> : <div className="mt-3 overflow-x-auto">
      <table className="w-full min-w-[430px] text-sm">
        <thead className="text-xs text-muted"><tr className="border-b border-line">
          <th scope="col" className="py-2 text-left font-medium">Day</th>
          <th scope="col" className="py-2 text-right font-medium">Closed trades</th>
          <th scope="col" className="py-2 text-right font-medium">Net P&L</th>
          <th scope="col" className="py-2 text-right font-medium">Result</th>
        </tr></thead>
        <tbody>{days.rows.map(day => <tr key={day.day} className="border-b border-line/60 last:border-0">
          <td className="py-2.5 text-ink">{day.day}</td><td className="text-right tabular-nums text-muted">{day.trades}</td>
          <td className={`text-right tabular-nums ${tone(day.net)}`}>{formatRupees(day.net, true)}</td>
          <td className="text-right text-xs text-muted">{!day.trades ? 'No trades closed' : day.net < -0.005 ? 'Loss' : day.net > 0.005 ? 'Profit' : 'Flat'}</td>
        </tr>)}</tbody>
      </table>
      <Pagination page={days.page} pages={days.pages} total={p.days.length} onPage={setPage} noun="days" />
    </div>}
  </Panel>;
}
