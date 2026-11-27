import React from 'react';
import { Link } from 'react-router-dom';
import { CalendarDaysIcon, CandlestickChartIcon, SparklesIcon } from 'lucide-react';
import { CallTag, Empty, ErrorNote, Panel, tone } from '../components/Bits';
import { Scorecard } from '../components/ModelPanels';
import { usePoll } from '../hooks/usePoll';
import { fetchDesk, type Desk } from '../utils/desk';
import { agoLabel, formatPct, formatPrice, formatRupees } from '../utils/format';
import { INSTRUMENTS } from '../data/instruments';
import { useLocalQuotes } from '../hooks/useLocalQuotes';
import { fetchOverview, type ModelHealth, type ModelState } from '../utils/site';
import { formatIstTime, formatSession } from '../utils/finalPrediction';

const PAGE: Record<string, string> = {
  chart: '/chart',
  pairs: '/pairs',
  ai: '/ai',
  final: '/prediction',
  scorekeeper: '/scores',
  paper: '/trade',
  monitor: '/monitor'
};

const STATES: Record<ModelState, {label: string;className: string;}> = {
  ok: { label: 'Working', className: 'bg-up/10 text-up' },
  waiting: { label: 'Waiting', className: 'bg-raised text-muted' },
  late: { label: 'Late', className: 'bg-amber-400/15 text-amber-400' },
  off: { label: 'Off', className: 'bg-raised text-muted' }
};

export function Overview() {
  const { data, error } = usePoll(fetchOverview, 60_000);
  const desk = usePoll(fetchDesk, 30_000);
  const quotes = useLocalQuotes(true);
  const models = data?.models.filter((m) => m.key in PAGE) ?? [];
  const late = models.filter((m) => m.state === 'late');

  return (
    <div className="flex flex-col gap-6">
      <header className="dashboard-greeting"><div><span className="eyebrow">YOUR DAILY PERSPECTIVE</span><h1 className="mt-2">Market overview</h1><p>Your three pairs, model insights and trading activity. All in one place.</p></div><span className="dashboard-date"><CalendarDaysIcon size={15} />{new Date().toLocaleDateString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric' })}</span></header>
      {error && <ErrorNote>{error}</ErrorNote>}
      {desk.error && <ErrorNote>{desk.error}</ErrorNote>}
      <section aria-label="Your three pairs" className="dashboard-pairs">{INSTRUMENTS.map((pair, index) => {
        const quote = quotes.data?.[pair.symbol];
        return <Link to={'/chart?symbol=' + pair.symbol} className="dashboard-pair" key={pair.symbol}>
          <span className={'pair-emblem ' + ['', 'eur', 'gbp'][index]}>{['Au', '€', '£'][index]}</span>
          <div><b>{pair.symbol.slice(0, 3)} / {pair.symbol.slice(3)}</b><small>{quote ? formatPrice(quote.price, pair.decimals) : quotes.error ? 'Price unavailable' : 'Loading price…'}</small></div>
          <div className="ml-auto text-right">{quote ? <><p className={'text-sm font-medium ' + tone(quote.changePct)}>{formatPct(quote.changePct)}</p><small>Stored session change</small></> : <CandlestickChartIcon size={19} className="text-muted" />}</div>
        </Link>;
      })}</section>
      {!data && !error && <div role="status" className="cc-panel text-sm text-muted">Loading your model activity and latest calls…</div>}
      {desk.data && <DeskPanel desk={desk.data} />}

      {data &&
      <>
          {late.length > 0 &&
        <p className="rounded-xl border border-amber-400/40 bg-amber-400/10 px-4 py-3 text-sm leading-relaxed text-amber-400" role="status">
              {late.map((m) => m.name).join(', ')} {late.length === 1 ? 'is' : 'are'} behind schedule. Usually the laptop was
              asleep (every part picks up again within a minute of waking) or the server (start.bat) isn't running. The
              Health Monitor says what is wrong.
            </p>
        }

          <section aria-labelledby="models-title">
            <div className="dashboard-section-title"><h2 id="models-title">Your research engine</h2><Link to="/monitor" className="text-button">System health</Link></div>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {models.map((m) => <ModelCard key={m.key} model={m} />)}
            </div>
          </section>

          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px] lg:gap-8">
            <div className="flex min-w-0 flex-col gap-6">
              <Panel
              id="strongest-title"
              icon={SparklesIcon}
              title={data.day ? `Strongest Final Predictions for ${formatSession(data.day)}` : 'Strongest calls'}
              aside={<MoreLink to="/prediction">All calls</MoreLink>}>

                {data.strongest.length === 0 ?
              <Empty>No Final Prediction yet. It calls on weekdays from 09:45 IST, once the Chart Model and the Pair Moves Model have called.</Empty> :

              <ul className="mt-3 flex flex-col divide-y divide-line/60">
                    {data.strongest.map((c) =>
                <li key={c.symbol} className="flex items-center justify-between gap-3 py-2.5">
                        <span className="font-medium text-ink">{c.symbol}</span>
                        <CallTag p={c.prob_up} />
                      </li>
                )}
                  </ul>
              }
              </Panel>
            </div>

            <aside className="flex flex-col gap-4">
              <Scorecard rows={data.scorecard} />
            </aside>
          </div>
        </>
      }
    </div>);

}

function Kpi({ label, value, sub, to, className = 'text-ink' }: {label: string;value: string;sub?: React.ReactNode;to: string;className?: string;}) {
  return (
    <Link to={to} className="rounded-xl border border-line bg-surface p-4 shadow-panel hover:border-accent/60">
      <p className="text-xs text-muted">{label}</p>
      <p className={`mt-1 text-xl font-semibold tabular-nums ${className}`}>{value}</p>
      {sub && <p className="mt-0.5 text-xs text-muted">{sub}</p>}
    </Link>);

}

function DeskPanel({ desk }: {desk: Desk;}) {
  const p = desk.paper;
  const b = desk.broker;
  const waiting = desk.ai.for_today && desk.ai.ready && desk.ai.accepting && desk.ai.answered === 0;
  return (
    <section aria-labelledby="desk-title" className="flex flex-col gap-4">
      <h2 id="desk-title" className="sr-only">Today's desk</h2>
      {waiting &&
      <Link to="/ai" className="flex items-center justify-between gap-3 rounded-xl border border-accent/50 bg-accent/10 px-4 py-3 text-sm text-ink hover:bg-accent/15">
          <span><b>Today's AI prompt is ready.</b> Copy it into Claude, ChatGPT or DeepSeek and paste the reply back before {formatIstTime(desk.ai.deadline!)} IST.</span>
        </Link>
      }
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Kpi label="Paper equity" value={formatRupees(p.equity)} sub={<>started at {formatRupees(p.start)}</>} to="/trade" />
        <Kpi label="Today" value={formatRupees(p.today, true)} className={tone(Math.round(p.today))} sub={`${p.open} open position${p.open === 1 ? '' : 's'}`} to="/trade" />
        <Kpi label="Auto mode (paper)" value={p.kill ? 'Killed' : p.auto ? 'On' : 'Off'} className={p.kill ? 'text-down' : p.auto ? 'text-up' : 'text-muted'} sub="follows the Final Prediction at 11:00" to="/trade" />
        <Kpi label="Trust check" value={desk.trust_passed ? 'Passed' : 'Not yet'} className={desk.trust_passed ? 'text-up' : 'text-muted'} sub="before any real money" to="/trade" />
        <Kpi
          label="Broker"
          value={!b.configured ? 'Not connected' : !b.connected ? 'Offline' : b.mode === 'live' ? 'LIVE' : 'Analyze'}
          className={b.connected && b.mode === 'live' ? 'text-down' : b.connected ? 'text-amber-400' : 'text-muted'}
          sub={b.broker ? `${b.broker} via OpenAlgo` : 'OpenAlgo, in Settings'}
          to={b.configured ? '/trade?tab=broker' : '/settings'} />

      </div>
      {desk.schedule.length > 0 &&
      <ol className="grid gap-2 rounded-xl border border-line bg-surface p-4 sm:grid-cols-2 lg:grid-cols-4">
          {desk.schedule.map((s) =>
        <li key={`${s.at}-${s.label}`} className="flex items-start gap-2.5 text-sm">
              <span className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-bold ${s.done ? 'bg-up/15 text-up' : s.due ? 'bg-amber-400/15 text-amber-400' : 'bg-raised text-muted'}`}>
                {s.done ? '✓' : s.due ? '!' : '·'}
              </span>
              <span>
                <span className="font-semibold tabular-nums text-ink">{s.at}</span>{' '}
                <span className={s.done ? 'text-muted' : 'text-ink/90'}>{s.label}</span>
              </span>
            </li>
        )}
        </ol>
      }
    </section>);

}

function ModelCard({ model: m }: {model: ModelHealth;}) {
  const state = STATES[m.state];
  return (
    <Link to={PAGE[m.key] ?? '/dashboard'} className="model-status-card group flex flex-col gap-2 focus-visible:border-accent">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-[15px] font-semibold text-ink group-hover:text-accent">{m.name}</p>
          <p className="text-xs text-muted">{m.role}</p>
        </div>
        <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${state.className}`}>{state.label}</span>
      </div>
      <p className="line-clamp-2 text-[13px] leading-snug text-ink/85">{m.detail}</p>
      <p className="text-xs text-muted">{m.last ? `last active ${agoLabel(Date.parse(m.last))}` : 'never active yet'}</p>
    </Link>);

}

function MoreLink({ to, children }: {to: string;children: React.ReactNode;}) {
  return (
    <Link to={to} className="inline-flex items-center gap-1 text-[13px] font-medium text-accent hover:underline">
      {children}
    </Link>);

}
