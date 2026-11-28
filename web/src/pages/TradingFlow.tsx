import { useState } from 'react';
import { Link } from 'react-router-dom';
import { BotIcon, CheckCircle2Icon, ChevronRightIcon, GitBranchIcon, LayersIcon, NewspaperIcon, ShieldCheckIcon, WalletIcon, type LucideIcon } from 'lucide-react';
import { usePoll } from '../hooks/usePoll';
import { formatRupees } from '../utils/format';
import { autoTime, fetchAutoTrader, stateLabel, STRATEGY_NAMES } from '../utils/autoTrader';
import { AutoPage } from './AutoTrading';

const STEPS: {id:string;title:string;description:string;icon:LucideIcon}[] = [
  {id:'market',title:'Collect market information',description:'Read available Kotak prices and earlier candles. Old or incomplete prices do not qualify for a new trade.',icon:LayersIcon},
  {id:'news',title:'Check news and events',description:'Record the source and receipt time of news. A missing news feed is shown explicitly, not treated as proof that nothing happened.',icon:NewspaperIcon},
  {id:'model',title:'Compare possible trades',description:'The numerical model scores eligible instruments. Claude can review the evidence and explain concerns when enabled.',icon:BotIcon},
  {id:'risk',title:'Check costs and possible losses',description:'Respect minimum quantities, available play money and the loss budget. A high score cannot override these checks.',icon:ShieldCheckIcon},
  {id:'allocate',title:'Split the virtual money',description:'Open only eligible virtual trades. Unused money remains cash. The app may wait without buying anything.',icon:WalletIcon},
  {id:'result',title:'Follow and record the result',description:'Monitor current virtual positions, apply exit rules and record estimated costs, gains and losses.',icon:CheckCircle2Icon},
];

export function TradingFlow() {
  const {data,error}=usePoll(fetchAutoTrader,10_000);
  const [selected,setSelected]=useState('allocate');
  const step=STEPS.find(item=>item.id===selected)!;
  const decision=data?.decisions?.[0];
  const allocated=data?.positions.reduce((sum,position)=>sum+position.allocated,0) ?? 0;
  const cash=data?.session?.cash ?? 0;
  const denominator=allocated+cash;
  return <AutoPage title="See every step your money takes." description="Follow the decision process and inspect the current split of your virtual money.">
    {error && <p className="at-error" role="alert">The flow could not refresh. {error}</p>}
    <div className="at-flow-layout">
      <section className="at-card at-process" aria-labelledby="at-process-title"><div className="at-card-heading"><h2 id="at-process-title">How automatic practice works</h2><GitBranchIcon size={19} /></div>
        <ol className="at-process-tree">{STEPS.map(item=><li key={item.id}><button type="button" className={selected===item.id?'selected':''} aria-pressed={selected===item.id} onClick={()=>setSelected(item.id)}><item.icon size={19} /><span>{item.title}</span><ChevronRightIcon size={15} /></button></li>)}</ol>
        <div className="at-step-explanation" aria-live="polite"><h3>{step.title}</h3><p>{step.description}</p>{selected==='market' && <small>{data?.providers.kotak.detail || 'The provider has not been checked yet.'}</small>}{selected==='news' && <small>{data?.providers.news.detail || 'No news check is recorded yet.'}</small>}{selected==='model' && <small>{decision?.claude.summary || data?.providers.claude.detail || 'No AI review is recorded yet.'}</small>}</div>
      </section>

      <section className="at-card at-money-tree-panel" aria-labelledby="at-money-tree-title"><div className="at-card-heading"><h2 id="at-money-tree-title">Where your play money is now</h2><span className="at-badge">{stateLabel(data?.session?.state || 'not_started')}</span></div>
        {!data?.session ? <div className="at-empty"><WalletIcon size={28} /><h3>No practice session yet.</h3><p>Start a session to see real allocations from the simulator in this tree.</p><Link className="at-primary" to="/auto-trade">Open trading dashboard</Link></div>
          : <div className="at-money-tree">
            <div className="at-tree-root"><WalletIcon size={24} /><div><span>Your starting play money</span><strong>{formatRupees(data.session.capital)}</strong><small>Session started {autoTime(data.session.started_at,true)}</small></div></div>
            <div className="at-tree-branches">
              <section className="at-tree-branch"><div className="at-branch-heading"><b>Cash kept aside</b><strong>{formatRupees(cash)}</strong></div><div className="at-fund-bar"><span style={{width:`${denominator>0?Math.max(0,Math.min(100,cash/denominator*100)):0}%`}} /></div><p>Required reserve: {formatRupees(data.account.required_reserve ?? 0)}. Free cash: {formatRupees(data.account.free_cash ?? 0)}. Waiting does not cost a trading fee.</p></section>
              <section className="at-tree-branch"><div className="at-branch-heading"><b>In open virtual trades</b><strong>{formatRupees(allocated)}</strong></div><div className="at-fund-bar"><span style={{width:`${denominator>0?Math.max(0,Math.min(100,allocated/denominator*100)):0}%`}} /></div><p>{data.positions.length} position{data.positions.length===1?'':'s'} · Original allocated amounts</p>
                {!data.positions.length ? <div className="at-leaf-empty">No money has been assigned to an open trade.</div> : <ul className="at-allocation-tree">{data.positions.map(position=><li key={position.id}><div><span><b>{position.name || position.symbol}</b><small>{STRATEGY_NAMES[position.strategy] || position.strategy} · {position.quantity} units</small></span><strong>{formatRupees(position.allocated)}</strong></div><details><summary>Why this allocation?</summary><p>{position.reason || 'See the recorded decision for this virtual position.'}</p><p>Entry {formatRupees(position.entry_price)} · {position.stale?'Latest price needs an update':`Current price ${formatRupees(position.current_price)}`}</p><p>Current estimated result: {formatRupees(position.net,true)}</p></details></li>)}</ul>}
              </section>
            </div>
            <div className="at-tree-result"><div><span>Current total, including price changes</span><strong>{formatRupees(data.account.equity)}</strong></div><div><span>Profit or loss</span><strong className={data.account.net<0?'text-down':data.account.net>0?'text-up':''}>{formatRupees(data.account.net,true)}</strong></div><div><span>Estimated costs recorded</span><strong>{formatRupees(data.account.fees)}</strong></div></div>
            <p className="at-small">The allocation branches show committed amounts and available cash. They may differ from the starting amount because fees and finished trades change the balance. Current total includes changes in open positions.</p>
          </div>}
      </section>
    </div>
    <section className="at-flow-final-note"><ShieldCheckIcon size={22} /><div><h2>Every branch ends in a virtual result.</h2><p>{decision?.summary || 'The app must have fresh data and pass its checks before allocating money.'} The trading flow never sends a real order to Kotak Neo.</p></div><Link className="at-outline" to="/auto-trade">Back to dashboard</Link></section>
  </AutoPage>;
}
