import { useEffect, useState } from 'react';
import { CheckCircle2Icon, HistoryIcon, OctagonXIcon, SettingsIcon, ShieldCheckIcon, WalletIcon, XCircleIcon } from 'lucide-react';
import { toast } from 'sonner';
import { BrokerTab } from '../components/BrokerTab';
import { useConfirm } from '../components/ConfirmDialog';
import { Chance, Empty, ErrorNote, PageTitle, Panel, tone } from '../components/Bits';
import { Pagination, pageOf, usePageParam } from '../components/Pagination';
import { usePoll } from '../hooks/usePoll';
import { formatMoney, formatRupees } from '../utils/format';
import { formatSession } from '../utils/finalPrediction';
import { formatWhen } from '../utils/lessons';
import {
  closeTrade, fetchPaper, placeOrder, resetAccount, saveSettings, setKill,
  type PaperSettings, type PaperView, type PairRow } from
'../utils/paper';

/** Trading: the paper account (dummy rupees, real lot sizes and charges, manual and auto, the trust check) and, once
 *  OpenAlgo is connected, the broker account. */
export function PaperTrading() {
  const [tab, setTab] = useState<'paper' | 'broker'>(() => new URLSearchParams(window.location.search).get('tab') === 'broker' ? 'broker' : 'paper');
  return (
    <div className="flex flex-col gap-6">
      <PageTitle icon={WalletIcon} title="Trading">
        Paper trading with dummy money until the trust check passes; then the same calls through a broker with OpenAlgo,
        in its Analyze mode first.
      </PageTitle>
      <div role="tablist" aria-label="Where orders go" className="flex gap-1 self-start rounded-xl border border-line bg-surface p-1">
        {([['paper', 'Paper (dummy money)'], ['broker', 'Broker (OpenAlgo)']] as const).map(([key, label]) =>
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={tab === key}
          onClick={() => setTab(key)}
          className={`rounded-lg px-4 py-1.5 text-sm font-medium ${tab === key ? 'bg-raised text-ink' : 'text-muted hover:text-ink'}`}>

            {label}
          </button>
        )}
      </div>
      {tab === 'paper' ? <PaperTab /> : <BrokerTab />}
    </div>);

}

function PaperTab() {
  const [version, setVersion] = useState(0);
  const { data, error } = usePoll(fetchPaper, 30_000, [version]);
  const refresh = () => setVersion((v) => v + 1);

  const run = async (what: () => Promise<unknown>, done: string) => {
    try {
      await what();
      toast.success(done);
      refresh();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Not done');
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <p className="-mt-2 text-sm text-muted">
        Dummy money only. XAUUSD trades as MCX gold, EURUSD and GBPUSD as NSE futures, with their real lot sizes, a
        discount broker's charges and the exchanges' hours.
      </p>
      {error && <ErrorNote>{error}</ErrorNote>}
      {data &&
      <>
          <AccountPanel view={data} run={run} />
          <PairsPanel view={data} run={run} />
          <PositionsPanel view={data} run={run} />
          <div className="grid gap-6 lg:grid-cols-2">
            <TrustPanel view={data} />
            <SettingsPanel view={data} run={run} />
          </div>
          <HistoryPanel view={data} />
        </>
      }
    </div>);

}

type Run = (what: () => Promise<unknown>, done: string) => Promise<void>;

function Card({ label, value, className = 'text-ink' }: {label: string;value: string;className?: string;}) {
  return (
    <div className="rounded-lg bg-raised/50 px-3 py-2.5">
      <p className="text-xs text-muted">{label}</p>
      <p className={`mt-0.5 text-[17px] font-semibold tabular-nums ${className}`}>{value}</p>
    </div>);

}

function AccountPanel({ view, run }: {view: PaperView;run: Run;}) {
  const confirm = useConfirm();
  const { account: a, settings: s, today } = view;
  const day = a.equity - today.start_equity;
  return (
    <Panel
      id="account-title"
      icon={WalletIcon}
      title="Account"
      aside={
      <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-line px-3 py-1.5 text-sm">
            <input
            type="checkbox"
            checked={s.auto}
            onChange={(e) => run(() => saveSettings({ auto: e.target.checked }), e.target.checked ? 'Auto mode on' : 'Auto mode off')}
            className="accent-accent" />

            Auto mode <span className="text-xs text-muted">(follows the Final Prediction at {view.auto_at} IST)</span>
          </label>
          <button
          type="button"
          onClick={async () => {
            if (s.kill || await confirm({ title: 'Turn on the kill switch?', message: 'This closes every open paper trade now. No new trade opens until you turn it off.', confirmLabel: 'Close everything', danger: true })) {
              run(() => setKill(!s.kill), s.kill ? 'Kill switch off' : 'Kill switch on: everything closed');
            }
          }}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-semibold ${s.kill ? 'bg-down text-canvas' : 'border border-down/60 text-down hover:bg-down/10'}`}>

            <OctagonXIcon className="h-4 w-4" aria-hidden="true" /> {s.kill ? 'Kill switch ON — turn off' : 'Kill switch'}
          </button>
        </div>
      }>

      {s.kill && <p className="mt-3 rounded-lg bg-down/10 px-3 py-2 text-sm text-down">The kill switch is on: every trade is closed and no new one is taken, manual or auto.</p>}
      {today.stopped && <p className="mt-3 rounded-lg bg-amber-400/10 px-3 py-2 text-sm text-amber-400">Stopped for today: {today.stopped}. Trading starts again tomorrow.</p>}
      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        <Card label="Equity" value={formatRupees(a.equity)} />
        <Card label="Today" value={formatRupees(day, true)} className={tone(Math.round(day))} />
        <Card label="Open trades" value={formatRupees(a.unrealized, true)} className={tone(Math.round(a.unrealized))} />
        <Card label="Closed trades" value={formatRupees(a.realized, true)} className={tone(Math.round(a.realized))} />
        <Card label="Margin blocked" value={formatRupees(a.margin)} />
        <Card label="Free margin" value={formatRupees(a.free)} />
      </div>
      <p className="mt-3 text-xs leading-relaxed text-muted">
        Started with {formatRupees(s.start_balance)} of dummy money{view.stats.since && <> on {formatSession(view.stats.since)}</>}. Amounts use
        ₹{s.usdinr} per US dollar (a setting: no rupee feed is downloaded). Prices are MetaTrader 5's spot rates, close to the
        exchange's but not the same.
      </p>
    </Panel>);

}

function PairsPanel({ view, run }: {view: PaperView;run: Run;}) {
  return (
    <Panel id="pairs-title" title="Trade by hand">
      <div className="mt-3 grid gap-3 lg:grid-cols-3">
        {view.pairs.map((p) => <PairCard key={p.symbol} pair={p} view={view} run={run} />)}
      </div>
    </Panel>);

}

function PairCard({ pair: p, view, run }: {pair: PairRow;view: PaperView;run: Run;}) {
  const [lots, setLots] = useState(view.settings.lots);
  const order = (side: 'buy' | 'sell') =>
  run(() => placeOrder(p.symbol, side, lots), `${side === 'buy' ? 'Bought' : 'Sold'} ${lots} lot ${p.contract}`);
  const stale = p.price_age_min !== null && p.price_age_min > 40;
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-line p-3">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="font-semibold text-ink">{p.symbol}</p>
          <p className="text-xs text-muted">{p.contract_name}</p>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${p.open ? 'bg-up/10 text-up' : 'bg-raised text-muted'}`}>
          {p.exchange} {p.open ? 'open' : 'closed'}
        </span>
      </div>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[13px]">
        <dt className="text-muted">Price</dt>
        <dd className={`text-right tabular-nums ${stale ? 'text-amber-400' : 'text-ink'}`} title={p.price_age_min !== null ? `${p.price_age_min} min old` : undefined}>
          {p.price === null ? '–' : formatMoney(p.price, p.symbol)}
        </dd>
        <dt className="text-muted">{p.call_today ? "Today's call" : 'Last call'}</dt>
        <dd className="text-right">{p.call === null ? <span className="text-muted">–</span> : <Chance p={p.call} />}</dd>
        <dt className="text-muted">1 lot</dt>
        <dd className="text-right tabular-nums text-ink">{p.lot_value === null ? '–' : formatRupees(p.lot_value)}</dd>
        <dt className="text-muted">Margin / lot</dt>
        <dd className="text-right tabular-nums text-ink">{p.lot_margin === null ? '–' : formatRupees(p.lot_margin)}</dd>
        <dt className="text-muted">Typical day</dt>
        <dd className="text-right tabular-nums text-ink">
          {p.typical_move_pct === null || p.lot_value === null ? '–' : `±${formatRupees(p.lot_value * p.typical_move_pct / 100)}`}
        </dd>
        <dt className="text-muted">Lots at {view.settings.risk_pct}% risk</dt>
        <dd className="text-right tabular-nums text-ink" title={p.lot_risk === null ? undefined : `${formatRupees(p.lot_risk)} lost per lot at the stop loss`}>
          {p.risk_lots === null ? '–' : p.risk_lots}
        </dd>
      </dl>
      <div className="mt-1 flex items-center gap-2">
        <label className="flex items-center gap-1.5 text-xs text-muted">
          Lots
          <input
            type="number"
            min={1}
            max={view.settings.max_lots}
            value={lots}
            onChange={(e) => setLots(Math.max(1, Math.round(Number(e.target.value) || 1)))}
            className="w-14 rounded-md border border-line bg-canvas px-2 py-1 text-sm text-ink" />

        </label>
        <button type="button" onClick={() => order('buy')} disabled={!p.open || view.settings.kill} className="flex-1 rounded-lg bg-up/15 px-3 py-1.5 text-sm font-semibold text-up hover:bg-up/25 disabled:opacity-40">Buy</button>
        <button type="button" onClick={() => order('sell')} disabled={!p.open || view.settings.kill} className="flex-1 rounded-lg bg-down/15 px-3 py-1.5 text-sm font-semibold text-down hover:bg-down/25 disabled:opacity-40">Sell</button>
      </div>
      <p className="text-[11px] text-muted">{p.exchange} trades {p.hours} on weekdays · {p.lots_open} lot{p.lots_open === 1 ? '' : 's'} open</p>
    </div>);

}

function PositionsPanel({ view, run }: {view: PaperView;run: Run;}) {
  return (
    <Panel id="positions-title" title={`Open positions (${view.positions.length})`}>
      {view.positions.length === 0 ?
      <Empty>No open trade. Buy or sell above, or turn on auto mode.</Empty> :

      <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="text-xs text-muted">
              <tr className="border-b border-line">
                <th scope="col" className="py-2 pr-3 text-left font-medium">Contract</th>
                <th scope="col" className="px-3 py-2 text-left font-medium">Side</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Entry</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Now</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Stop / target</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Result</th>
                <th scope="col" className="py-2 pl-3 text-right font-medium"><span className="sr-only">Close</span></th>
              </tr>
            </thead>
            <tbody>
              {view.positions.map((t) =>
            <tr key={t.id} className="border-b border-line/60 last:border-0">
                  <td className="py-2.5 pr-3">
                    <span className="font-medium text-ink">{t.contract}</span>
                    <span className="block text-xs text-muted">{t.mode}{t.call_day && <> · call for {formatSession(t.call_day)}</>} · {formatWhen(t.opened_at)}</span>
                  </td>
                  <td className={`px-3 py-2.5 font-semibold ${t.side === 'buy' ? 'text-up' : 'text-down'}`}>{t.side} {t.lots}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums text-ink">{formatMoney(t.open_price, t.symbol)}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums text-ink">{formatMoney(t.price, t.symbol)}</td>
                  <td className="px-3 py-2.5 text-right text-xs tabular-nums text-muted">
                    {t.stop_price === null ? '–' : formatMoney(t.stop_price, t.symbol)} / {t.target_price === null ? '–' : formatMoney(t.target_price, t.symbol)}
                  </td>
                  <td className={`px-3 py-2.5 text-right font-semibold tabular-nums ${tone(Math.round(t.pnl))}`}>{formatRupees(t.pnl, true)}</td>
                  <td className="py-2.5 pl-3 text-right">
                    <button
                  type="button"
                  onClick={() => run(() => closeTrade(t.id), `Closed ${t.contract}`)}
                  className="rounded-md border border-line px-2.5 py-1 text-xs font-medium text-ink hover:bg-raised">

                      Close
                    </button>
                  </td>
                </tr>
            )}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-muted">Result is after the opening charges; closing pays half the spread and its own charges.</p>
        </div>
      }
    </Panel>);

}

function Curve({ points, start }: {points: {equity: number;}[];start: number;}) {
  if (points.length < 2) return null;
  const values = [start, ...points.map((p) => p.equity)];
  const lo = Math.min(...values), hi = Math.max(...values);
  const span = hi - lo || 1;
  const path = values.map((v, i) => `${i === 0 ? 'M' : 'L'}${(i / (values.length - 1) * 100).toFixed(2)},${(38 - (v - lo) / span * 36).toFixed(2)}`).join(' ');
  return (
    <svg viewBox="0 0 100 40" preserveAspectRatio="none" className="mt-3 h-16 w-full" role="img" aria-label="Equity after each closed trade">
      <path d={path} fill="none" stroke="currentColor" strokeWidth="1.2" vectorEffect="non-scaling-stroke" className={values[values.length - 1] >= start ? 'text-up' : 'text-down'} />
    </svg>);

}

function TrustPanel({ view }: {view: PaperView;}) {
  const { trust, stats } = view;
  return (
    <Panel
      id="trust-title"
      icon={ShieldCheckIcon}
      title="Trust check"
      aside={<span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${trust.passed ? 'bg-up/10 text-up' : 'bg-raised text-muted'}`}>{trust.passed ? 'Passed' : 'Not yet'}</span>}>

      <ul className="mt-3 flex flex-col gap-2">
        {trust.checks.map((c) =>
        <li key={c.key} className="flex gap-2.5 text-sm">
            {c.ok ?
          <CheckCircle2Icon className="mt-0.5 h-4 w-4 shrink-0 text-up" aria-label="passed" /> :
          <XCircleIcon className="mt-0.5 h-4 w-4 shrink-0 text-muted" aria-label="not yet" />}
            <div>
              <p className="text-ink">{c.label}</p>
              <p className="text-xs text-muted">{c.value}</p>
            </div>
          </li>
        )}
      </ul>
      <Curve points={stats.curve} start={view.settings.start_balance} />
      <p className="mt-3 text-xs leading-relaxed text-muted">
        {stats.trades} closed trades, {stats.win_rate === null ? '–' : `${stats.win_rate.toFixed(0)}%`} in profit, net{' '}
        <span className={tone(Math.round(stats.net))}>{formatRupees(stats.net, true)}</span> after {formatRupees(stats.charges)} of charges.
        Break-even is the share of calls that must be right just to cover one lot's charges and spread on a typical
        day: {Object.entries(trust.pairs).map(([s, p]) => `${s} ${p.break_even.toFixed(1)}%`).join(', ') || '–'}.
        Only real money after every check passes.
      </p>
    </Panel>);

}

const FIELDS: {key: keyof PaperSettings;label: string;hint: string;step: number;}[] = [
{ key: 'start_balance', label: 'Starting balance (₹)', hint: 'Dummy money the account began with', step: 1000 },
{ key: 'usdinr', label: 'USDINR', hint: 'Rupees per US dollar, for the amounts', step: 0.1 },
{ key: 'edge', label: 'Auto edge', hint: 'Auto trades calls at least this far from 0.5 (0.08 = 58% / 42%)', step: 0.01 },
{ key: 'risk_pct', label: 'Risk per trade (%)', hint: 'Most of equity one trade may lose at its stop loss; auto sizes lots by it. 0 = off', step: 0.25 },
{ key: 'corr_limit', label: 'Correlation limit', hint: 'Pairs this correlated, traded the same way, share one risk budget. 0 = off', step: 0.05 },
{ key: 'lots', label: 'Lots per auto trade', hint: 'Used when risk % is 0 or there is no stop loss', step: 1 },
{ key: 'max_lots', label: 'Most lots per pair', hint: 'Manual and auto together', step: 1 },
{ key: 'day_loss_pct', label: 'Daily loss limit (%)', hint: 'Closes everything and stops for the day', step: 0.5 },
{ key: 'stop_days', label: 'Stop loss (typical days)', hint: '0 = none; 2 = twice a typical day’s move away', step: 0.5 },
{ key: 'target_days', label: 'Target (typical days)', hint: '0 = none', step: 0.5 }];


function SettingsPanel({ view, run }: {view: PaperView;run: Run;}) {
  const confirm = useConfirm();
  const [form, setForm] = useState<Record<string, string>>({});
  useEffect(() => setForm(Object.fromEntries(FIELDS.map((f) => [f.key, String(view.settings[f.key])]))), [view.settings]);
  const [gold, setGold] = useState(view.settings.gold);
  useEffect(() => setGold(view.settings.gold), [view.settings.gold]);

  const save = () => run(() => saveSettings({ ...Object.fromEntries(FIELDS.map((f) => [f.key, Number(form[f.key])])), gold }), 'Settings saved');

  return (
    <Panel id="settings-title" icon={SettingsIcon} title="Settings">
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1 text-xs text-muted sm:col-span-2">
          XAUUSD trades as
          <select value={gold} onChange={(e) => setGold(e.target.value)} className="rounded-md border border-line bg-canvas px-2 py-1.5 text-sm text-ink">
            {view.gold_contracts.map((c) => <option key={c} value={c}>{view.contracts[c]}</option>)}
          </select>
        </label>
        {FIELDS.map((f) =>
        <label key={f.key} className="flex flex-col gap-1 text-xs text-muted">
            {f.label}
            <input
            type="number"
            step={f.step}
            value={form[f.key] ?? ''}
            onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
            className="rounded-md border border-line bg-canvas px-2 py-1.5 text-sm text-ink" />

            {f.hint && <span className="text-[11px]">{f.hint}</span>}
            {f.key === 'corr_limit' && Object.keys(view.correlations).length > 0 &&
          <span className="text-[11px] tabular-nums">
                Now: {Object.entries(view.correlations).map(([k, r]) => `${k} ${r >= 0 ? '+' : ''}${r.toFixed(2)}`).join(', ')}
              </span>}
          </label>
        )}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button type="button" onClick={save} className="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-canvas hover:bg-accent/90">Save settings</button>
        <button
          type="button"
          onClick={async () => {
            if (await confirm({ title: 'Reset the paper account?', message: 'Every paper trade is deleted and the trust check starts again from zero. This cannot be undone.', confirmLabel: 'Delete and reset', danger: true })) {
              run(resetAccount, 'Account reset');
            }
          }}
          className="rounded-lg border border-down/50 px-3 py-2 text-sm text-down hover:bg-down/10">

          Reset account
        </button>
      </div>
    </Panel>);

}

function HistoryPanel({ view }: {view: PaperView;}) {
  const [page, setPage] = usePageParam('trades');
  const rows = pageOf(view.trades, page);
  return (
    <Panel id="history-title" icon={HistoryIcon} title="Closed trades">
      {view.trades.length === 0 ?
      <Empty>No closed trade yet.</Empty> :

      <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="text-xs text-muted">
              <tr className="border-b border-line">
                <th scope="col" className="py-2 pr-3 text-left font-medium">Closed</th>
                <th scope="col" className="px-3 py-2 text-left font-medium">Contract</th>
                <th scope="col" className="px-3 py-2 text-left font-medium">Side</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Entry / exit</th>
                <th scope="col" className="px-3 py-2 text-left font-medium">Why closed</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Charges</th>
                <th scope="col" className="py-2 pl-3 text-right font-medium">Result</th>
              </tr>
            </thead>
            <tbody>
              {rows.rows.map((t) =>
            <tr key={t.id} className="border-b border-line/60 last:border-0">
                  <td className="whitespace-nowrap py-2.5 pr-3 text-xs text-muted">{formatWhen(t.closed_at)}</td>
                  <td className="px-3 py-2.5 text-ink">{t.contract} <span className="text-xs text-muted">{t.mode}</span></td>
                  <td className={`px-3 py-2.5 font-medium ${t.side === 'buy' ? 'text-up' : 'text-down'}`}>{t.side} {t.lots}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right text-xs tabular-nums text-ink">
                    {formatMoney(t.open_price, t.symbol)} → {formatMoney(t.close_price, t.symbol)}
                  </td>
                  <td className="px-3 py-2.5 text-xs text-muted">{t.reason}</td>
                  <td className="px-3 py-2.5 text-right text-xs tabular-nums text-muted">{formatRupees(t.open_charges + t.close_charges)}</td>
                  <td className={`py-2.5 pl-3 text-right font-semibold tabular-nums ${tone(Math.round(t.pnl))}`}>{formatRupees(t.pnl, true)}</td>
                </tr>
            )}
            </tbody>
          </table>
          <Pagination page={rows.page} pages={rows.pages} total={view.trades.length} onPage={setPage} noun="trades" />
        </div>
      }
    </Panel>);

}
