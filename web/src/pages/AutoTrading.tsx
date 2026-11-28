import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, NavLink } from 'react-router-dom';
import { BotIcon, ChevronDownIcon, CircleHelpIcon, GitBranchIcon, HistoryIcon, LayersIcon, LoaderCircleIcon, NewspaperIcon, PauseIcon, PlayIcon, RefreshCwIcon, SearchIcon, ShieldCheckIcon, SlidersHorizontalIcon, WalletIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Dialog } from '../components/Dialog';
import { AutoChecks } from '../components/AutoChecks';
import { useConfirm } from '../components/ConfirmDialog';
import { usePoll } from '../hooks/usePoll';
import { formatRupees } from '../utils/format';
import { autoTime, DEFAULT_STRATEGIES, fetchAutoTrader, safeNewsUrl, scanAutoTrader, searchAutoStocks, startAutoTrader, stateLabel, stopAutoTrader, STRATEGY_NAMES, syncAutoCatalog, type AutoDecision, type AutoView, type StockSearch } from '../utils/autoTrader';
import './auto-trader.css';

export function AutoNavigation() {
  return <nav className="at-nav" aria-label="Automatic trading pages">
    <NavLink to="/auto-trade"><WalletIcon size={17} /> Trading dashboard</NavLink>
    <NavLink to="/model-training"><BotIcon size={17} /> Train & test</NavLink>
    <NavLink to="/trading-flow"><GitBranchIcon size={17} /> How money moves</NavLink>
  </nav>;
}

export function AutoPage({title, description, children}: {title: string; description: string; children: ReactNode}) {
  return <div className="auto-workspace"><header className="at-heading"><div><span className="at-eyebrow"><ShieldCheckIcon size={15} /> Market data · Virtual money</span><h1>{title}</h1><p>{description}</p></div><Link to="/trade" className="at-help"><CircleHelpIcon size={17} /> Learn the basics</Link></header><AutoNavigation />{children}</div>;
}

export function AutoMetric({label, value, note, tone = ''}: {label: string; value: ReactNode; note?: string; tone?: string}) {
  return <div className="at-metric"><span>{label}</span><strong className={tone}>{value}</strong>{note && <small>{note}</small>}</div>;
}

export function AutoTrading() {
  const confirm = useConfirm();
  const [version, setVersion] = useState(0);
  const {data, error} = usePoll(fetchAutoTrader, 8_000, [version]);
  const [capital, setCapital] = useState('10000');
  const [strategies, setStrategies] = useState(DEFAULT_STRATEGIES);
  const [claude, setClaude] = useState(true);
  const [pending, setPending] = useState(false);
  const [modal, setModal] = useState<'details' | 'markets' | 'strategies' | null>(null);
  const [tab, setTab] = useState<'positions' | 'history'>('positions');
  const hydrated = useRef<string | number | null>(null);
  useEffect(() => {
    if (data?.session && hydrated.current !== data.session.id) {
      hydrated.current = data.session.id;
      setCapital(String(data.session.capital)); setStrategies(data.session.strategies); setClaude(data.session.use_claude);
    }
  }, [data?.session]);
  const busy = pending || !!data?.busy;
  const running = data?.session?.state === 'running';
  const decision = data?.decisions?.[0];
  const valid = Number.isFinite(Number(capital)) && Number(capital) >= 1000 && Number(capital) <= 10000000 && strategies.length > 0;
  const action = async (fn: () => Promise<unknown>, message: string) => {
    if (pending) return;
    setPending(true);
    try {await fn(); toast.success(message); setVersion(v => v + 1);} catch (err) {toast.error(err instanceof Error ? err.message : 'The request could not be completed.');} finally {setPending(false);}
  };
  return <AutoPage title="Automatic trading practice" description="Choose an amount. The app checks markets and manages virtual trades.">
    {error && <p className="at-error" role="alert">Your dashboard could not refresh. {error}</p>}
    {!data ? <div className="at-empty" role="status"><LoaderCircleIcon className="at-spin" size={24} /><p>Loading your automatic trading dashboard…</p></div> : <>
      <div className="at-benchmarks" aria-label="Indian market indices">{(data.benchmarks ?? []).map(index => <div className="at-index" key={index.symbol}><div><b>{index.name}</b><span>{index.price == null ? 'Price not received' : `${index.price.toLocaleString('en-IN', {maximumFractionDigits:2})} pts`}</span>{index.change_pct !== null && <strong className={index.change_pct < 0 ? 'text-down' : 'text-up'}>{index.change_pct > 0 ? '+' : ''}{index.change_pct.toFixed(2)}%</strong>}</div><small>{index.market_ts ? `${index.stale || !index.market_open ? 'Last available' : 'Recent'} · ${autoTime(index.market_ts,true)}` : index.received_at ? `Received ${autoTime(index.received_at,true)}; exchange timestamp unavailable` : 'Refresh the market list to check prices.'} · Options & futures considered separately</small></div>)}</div>
      <section className="at-start-panel" aria-labelledby="at-start-title">
        <div className="at-start-copy"><h2 id="at-start-title">Your automatic practice session</h2><p>Only virtual trades. The app can keep money unspent when no opportunity fits.</p></div>
        <label className="at-money-input">Starting amount <span><b>₹</b><input type="number" min={1000} max={10000000} step={1000} value={capital} disabled={running || busy} onChange={event => setCapital(event.target.value)} aria-describedby="at-money-hint" /></span></label>
        <button type="button" className="at-outline" onClick={() => setModal('strategies')} disabled={busy || running}><SlidersHorizontalIcon size={17} /> {strategies.length} trading styles <ChevronDownIcon size={15} /></button>
        {running ? <button type="button" className="at-primary at-pause" disabled={pending} onClick={async () => {if (await confirm({title:'Stop this practice session?',message:'This stops new entries and closes virtual positions when fresh market prices are available. Some exits may have to wait for the market to open.',confirmLabel:'Stop session'})) await action(stopAutoTrader, 'Session stopped; pending virtual exits wait for fresh prices');}}><PauseIcon size={17} />{pending ? 'Please wait…' : 'Stop session'}</button>
          : <button type="button" className="at-primary" disabled={busy || !valid || !!error || data.positions.length > 0} onClick={() => action(() => startAutoTrader({capital:Number(capital), strategies, use_claude:claude}), 'Automatic paper session started')}><PlayIcon size={17} />{busy ? 'Working…' : data.positions.length ? 'Waiting for pending exits' : 'Start automatic practice'}</button>}
        <span id="at-money-hint" className="at-small at-start-hint">Minimum ₹1,000 · Fully funded virtual trades · Planned portfolio loss budget: 1%, daily stop: 2%. Sudden moves can exceed these limits.</span>
      </section>

      <div className="at-metrics">
        <AutoMetric label="Total play money" value={formatRupees(data.account.equity)} note="Cash plus current virtual holdings" />
        <AutoMetric label="Money in trades" value={formatRupees(data.account.invested)} note={`${data.positions.length} trade${data.positions.length === 1 ? '' : 's'} in progress`} />
        <AutoMetric label="Money kept aside" value={formatRupees(data.session?.cash ?? 0)} note={`Includes ${formatRupees(data.account.required_reserve ?? 0)} required cash reserve`} />
        <AutoMetric label="Profit or loss" value={formatRupees(data.account.net, true)} tone={data.account.net < 0 ? 'text-down' : data.account.net > 0 ? 'text-up' : ''} note="Includes estimated costs; open results can change" />
      </div>

      <AutoChecks data={data} onChange={()=>setVersion(v=>v+1)} />
      <div className="at-dashboard-grid">
        <section className="at-card at-decision-card" aria-labelledby="at-decision-title">
          <div className="at-card-heading"><h2 id="at-decision-title">What the app is doing</h2><span className={`at-badge ${running ? 'at-badge-accent' : ''}`}>{busy ? 'Checking' : stateLabel(data.session?.state || 'not_started')}</span></div>
          <div className="at-decision-main"><span className="at-feature-icon"><BotIcon size={25} /></span><div><h3>{busy ? 'Reviewing data and checking the budget' : decision ? stateLabel(decision.state) : running ? 'Waiting for the first market check' : 'Ready when you are'}</h3><p>{decision?.summary || 'Press Start to let the app check available markets, costs, recent news and your virtual budget.'}</p></div></div>
          {data.last_error && <p className="at-warning">{data.last_error}</p>}
          <div className="at-decision-actions"><button type="button" className="at-primary" disabled={!decision} onClick={() => setModal('details')}>View decisions & money split</button><button type="button" className="at-icon-button" aria-label="Check markets now" title="Check markets now" disabled={busy || !running || !!error} onClick={() => action(scanAutoTrader, 'Market check requested')}><RefreshCwIcon size={18} className={busy ? 'at-spin' : ''} /></button></div>
          <p className="at-small">{decision ? `Last decision ${autoTime(decision.at, true)}. ` : ''}There is no fixed daily profit. “Wait” is a valid decision.</p>
        </section>

        <section className="at-card" aria-labelledby="at-ready-title"><div className="at-card-heading"><h2 id="at-ready-title">Connections & information</h2><button type="button" className="at-text-button" onClick={() => setModal('markets')}>Browse markets</button></div>
          <div className="at-provider-list">{([
            ['Kotak Neo market data', data.providers.kotak, LayersIcon], ['News & events', data.providers.news, NewspaperIcon], ['Claude review', data.providers.claude, BotIcon],
          ] as const).map(([label, provider, Icon]) => <div className="at-provider" key={label}><Icon size={18} /><div><details><summary className="at-provider-title"><h3>{label}</h3><span className="at-provider-state">{stateLabel(provider?.state)}</span></summary><p>{provider?.detail || 'Not checked yet.'}</p></details></div></div>)}</div>
          <button type="button" className="at-outline at-sync-button" disabled={busy} onClick={() => action(syncAutoCatalog, 'Market catalogue refresh requested')}><RefreshCwIcon size={15} /> Refresh market list</button>
        </section>
      </div>

      <section className="at-card" aria-labelledby="at-trades-title"><div className="at-card-heading"><div className="at-tabs" role="tablist" aria-label="Your virtual trades"><button type="button" role="tab" aria-selected={tab === 'positions'} onClick={() => setTab('positions')}>In progress <span>{data.positions.length}</span></button><button type="button" role="tab" aria-selected={tab === 'history'} onClick={() => setTab('history')}>Finished <span>{data.trades.length}</span></button></div><Link to="/trading-flow" className="at-text-button"><GitBranchIcon size={15} /> See the money flow</Link></div>
        <h2 id="at-trades-title" className="sr-only">Your virtual trades</h2>
        {tab === 'positions' ? !data.positions.length ? <div className="at-empty at-empty-compact"><WalletIcon size={25} /><h3>Your money is waiting for a suitable trade.</h3><p>No virtual holding has been opened. The app will not fill this list just to meet a profit target.</p></div>
          : <div className="at-table-wrap"><table className="at-table"><thead><tr><th>Stock or market</th><th>Style</th><th className="at-number">Quantity</th><th className="at-number">Money allocated</th><th className="at-number">Current result</th><th>Price status</th></tr></thead><tbody>{data.positions.map(position => <tr key={position.id}><td><b>{position.name || position.symbol}</b><small>{position.symbol}</small></td><td>{STRATEGY_NAMES[position.strategy] || position.strategy}</td><td className="at-number">{position.quantity}</td><td className="at-number">{formatRupees(position.allocated)}</td><td className={`at-number ${position.net < 0 ? 'text-down' : position.net > 0 ? 'text-up' : ''}`}>{formatRupees(position.net, true)}</td><td>{position.stale ? 'Waiting for a fresh price' : 'Recent price'}</td></tr>)}</tbody></table></div>
          : !data.trades.length ? <div className="at-empty at-empty-compact"><HistoryIcon size={25} /><h3>No finished trades yet.</h3><p>Each completed virtual trade will show its result after estimated costs.</p></div>
            : <div className="at-table-wrap"><table className="at-table"><thead><tr><th>Stock or market</th><th>Style</th><th>Finished</th><th className="at-number">Estimated fees</th><th className="at-number">Final result</th></tr></thead><tbody>{data.trades.map(trade => <tr key={trade.id}><td><b>{trade.name}</b><small>{trade.reason}</small></td><td>{STRATEGY_NAMES[trade.strategy] || trade.strategy}</td><td>{autoTime(trade.closed_at, true)}</td><td className="at-number">{formatRupees(trade.fees)}</td><td className={`at-number ${trade.net < 0 ? 'text-down' : trade.net > 0 ? 'text-up' : ''}`}>{formatRupees(trade.net, true)}</td></tr>)}</tbody></table></div>}
      </section>
      <p className="at-footnote">This is an automatic learning simulation. Price feeds, historical tests and AI opinions can be wrong or incomplete. Play money cannot be withdrawn. The system does not send real-money orders.</p>

      <Dialog open={modal === 'strategies'} onClose={() => setModal(null)} title="Choose what the app can consider" description="A selected market still needs usable data, an affordable trade size and a passed risk check." wide><div className="at-modal-body"><div className="at-strategy-grid">{DEFAULT_STRATEGIES.map(id => {const info = data.strategies.find(strategy => strategy.id === id); return <label className={`at-strategy ${strategies.includes(id) ? 'selected' : ''}`} key={id}><div><input type="checkbox" checked={strategies.includes(id)} disabled={running || busy} onChange={event => setStrategies(current => event.target.checked ? [...current, id] : current.filter(value => value !== id))} /><b>{STRATEGY_NAMES[id]}</b></div><p>{info?.description || strategyDescription(id)}</p><small>{info?.reason || stateLabel(info?.state || 'waiting_for_data')}</small></label>;})}</div><label className="at-checkbox"><input type="checkbox" checked={claude} disabled={running || busy} onChange={event => setClaude(event.target.checked)} /><span><b>Ask Claude to review the latest evidence</b><small>Claude can explain or reject a candidate. It does not override the available money or risk rules.</small></span></label><button type="button" className="at-primary" disabled={!strategies.length} onClick={() => setModal(null)}>Use these choices</button></div></Dialog>
      <DecisionDetails open={modal === 'details'} onClose={() => setModal(null)} decision={decision} view={data} />
      <MarketBrowser open={modal === 'markets'} onClose={() => setModal(null)} total={data.providers.kotak.count ?? 0} />
    </>}
  </AutoPage>;
}

function strategyDescription(id: string) {
  return ({intraday:'Buy and finish stock trades within the market day.',scalping:'Short practice trades using the available price updates, not an exchange-speed trading system.',options:'Nifty and Sensex option contracts, with whole lots and fully paid premiums.',futures:'Nifty and Sensex futures funded at full notional value, without borrowed money.',commodities:'Gold and other available commodity contracts.',forex:'Supported exchange-traded currency instruments.',swing:'Stock trades that may stay open for more than one day.'} as Record<string,string>)[id];
}

function DecisionDetails({open, onClose, decision, view}: {open: boolean; onClose: () => void; decision?: AutoDecision; view: AutoView}) {
  const [section, setSection] = useState<'money' | 'why' | 'news'>('money');
  return <Dialog open={open} onClose={onClose} title="Why the app made this decision" description={decision ? `${autoTime(decision.at, true)} · Virtual money only` : 'No decision yet'} wide>
    <div className="at-modal-body"><div className="at-tabs" role="tablist" aria-label="Decision details">{([['money','Money split'],['why','Reasons & checks'],['news','News & Claude']] as const).map(([key,label]) => <button key={key} type="button" role="tab" aria-selected={section === key} onClick={() => setSection(key)}>{label}</button>)}</div>
      {section === 'money' && <><p>{decision?.summary}</p><div className="at-allocation-list"><div className="at-allocation-row at-reserve"><div><WalletIcon size={20} /><span><b>Money kept aside now</b><small>Includes the required reserve; only the excess is available</small></span></div><strong>{formatRupees(view.session?.cash ?? 0)}</strong></div>{view.positions.map(position => <div className="at-allocation-row" key={position.id}><div><span className="at-letter">{(position.name || position.symbol).slice(0,1)}</span><span><b>{position.name || position.symbol}</b><small>{position.quantity} units · {STRATEGY_NAMES[position.strategy] || position.strategy}</small></span></div><strong>{formatRupees(position.allocated)}</strong></div>)}</div>{!view.positions.length && <p className="at-note">No money is currently allocated to an open trade.</p>}<p className="at-small">This is the current allocation. The decision below records what the app considered at the time of its last check.</p></>}
      {section === 'why' && <><div className="at-reason-list">{decision?.candidates?.map((candidate,index) => <article key={`${candidate.id}-${candidate.strategy}-${index}`}><div><h3>{candidate.name}</h3><span className="at-badge">{candidate.action === 'buy' ? 'Selected for practice' : 'Waiting'}</span></div><p>{candidate.reason}</p><small>{STRATEGY_NAMES[candidate.strategy] || candidate.strategy}{candidate.probability !== null && Number.isFinite(candidate.probability) ? ` · Model estimate ${(candidate.probability * 100).toFixed(1)}% (not a guarantee)` : ''}</small>{candidate.allocated > 0 && <p>{formatRupees(candidate.allocated)} planned for {candidate.quantity} units.</p>}</article>)}</div>{!decision?.candidates?.length && <p className="at-note">No candidate passed the initial checks.</p>}{!!decision?.skipped?.length && <details className="at-details"><summary>Why other opportunities were skipped ({decision.skipped.length})</summary><ul>{decision.skipped.map((skip,index) => <li key={`${skip.name}-${index}`}><b>{skip.name}</b><p>{skip.reason}</p></li>)}</ul></details>}</>}
      {section === 'news' && <><div className="at-claude-note"><BotIcon size={21} /><div><h3>Claude review · {stateLabel(decision?.claude?.state)}</h3><p>{decision?.claude?.summary || 'No Claude review is recorded for this decision.'}</p>{!!decision?.claude?.risks?.length && <ul>{decision.claude.risks.map((risk,index) => <li key={index}>{risk}</li>)}</ul>}</div></div><h3>News available at the decision</h3>{!decision?.news?.length ? <p className="at-note">No news source was recorded. This does not mean there were no important events.</p> : <div className="at-news-list">{decision.news.map((news,index) => <article key={`${news.url}-${index}`}><a href={safeNewsUrl(news.url)} target="_blank" rel="noreferrer">{news.title}</a><small>{news.source} · Published {autoTime(news.published_at,true)} · Received {autoTime(news.observed_at,true)}</small></article>)}</div>}</>}
    </div>
  </Dialog>;
}

function MarketBrowser({open,onClose,total}: {open:boolean;onClose:()=>void;total:number}) {
  const [query,setQuery]=useState(''); const [kind,setKind]=useState('');
  const [result,setResult]=useState<StockSearch | null>(null); const [error,setError]=useState<string | null>(null); const [loading,setLoading]=useState(false);
  useEffect(() => {
    if (!open) return;
    const ctrl=new AbortController(); setLoading(true);
    const timer=setTimeout(() => searchAutoStocks(query,kind,ctrl.signal).then(value=>{setResult(value);setError(null);}).catch(err=>{if(!ctrl.signal.aborted)setError(err instanceof Error?err.message:'Search failed');}).finally(()=>{if(!ctrl.signal.aborted)setLoading(false);}),250);
    return ()=>{clearTimeout(timer);ctrl.abort();};
  },[open,query,kind]);
  return <Dialog open={open} onClose={onClose} title="Markets available to the app" description={`${total.toLocaleString('en-IN')} instruments in the local catalogue. Availability does not mean the app will trade them.`} wide><div className="at-modal-body"><div className="at-search-row"><label className="at-search"><SearchIcon size={17} /><input aria-label="Find a company or symbol" placeholder="Search a company or symbol" value={query} onChange={event=>setQuery(event.target.value)} /></label><select aria-label="Market type" value={kind} onChange={event=>setKind(event.target.value)}><option value="">All markets</option><option value="stock">Stocks</option><option value="option">Options</option><option value="future">Futures</option><option value="commodity">Commodities</option><option value="forex">Currency pairs</option></select></div>{error && <p className="at-error">{error}</p>}{loading && <p className="at-small" role="status">Searching…</p>}<div className="at-table-wrap at-catalog-table"><table className="at-table"><thead><tr><th>Company or contract</th><th>Symbol</th><th>Market</th><th className="at-number">Minimum units</th></tr></thead><tbody>{result?.items.map(item=><tr key={item.id}><td>{item.name}</td><td>{item.symbol}</td><td>{stateLabel(item.asset_class)}</td><td className="at-number">{item.lot_size}</td></tr>)}</tbody></table>{!loading && !result?.items.length && <p className="at-note">No matching instruments. Refresh the market list from the dashboard if the catalogue is empty.</p>}</div>{result && <p className="at-small">Showing {result.items.length} of {result.total.toLocaleString('en-IN')} matching instruments.</p>}</div></Dialog>;
}
