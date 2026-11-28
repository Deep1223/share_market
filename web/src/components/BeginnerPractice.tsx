import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDownIcon, ArrowRightIcon, ArrowUpIcon, BookOpenIcon, CheckIcon, CircleHelpIcon, Clock3Icon, CoinsIcon, HistoryIcon, PauseIcon, PlayIcon, ShieldCheckIcon, SlidersHorizontalIcon, WalletIcon } from 'lucide-react';
import { Dialog } from './Dialog';
import { useConfirm } from './ConfirmDialog';
import { closeTrade, placeOrder, saveSettings, setPaperPaused, type PairRow, type PaperView } from '../utils/paper';
import { formatRupees } from '../utils/format';
import './beginner-practice.css';

type Run = (action: () => Promise<unknown>, message: string) => Promise<unknown>;
const NAMES: Record<string, {name: string; description: string}> = {
  XAUUSD: {name: 'Gold', description: 'Practise how a change in the price of gold affects a trade.'},
  EURUSD: {name: 'Euro / US dollar', description: 'Practise how the value of the euro changes against the US dollar.'},
  GBPUSD: {name: 'British pound / US dollar', description: 'Practise how the value of the pound changes against the US dollar.'},
};
const marketName = (symbol: string) => NAMES[symbol]?.name ?? symbol;
const dayLabel = (value: string) => new Date(value).toLocaleDateString('en-IN', {day:'numeric', month:'short', timeZone:'Asia/Kolkata'});

function simpleReason(pair: PairRow): string {
  if (!pair.open) return 'The market is closed. No new practice trade is available right now.';
  if (pair.setup.ready) return `A practice trade for a price ${pair.setup.side === 'buy' ? 'rise' : 'fall'} meets the app's current rules. It can still lose play money.`;
  const reason = pair.setup.reason.toLowerCase();
  if (reason.includes('paused') || reason.includes('kill')) return 'Practice is paused. New practice trades are switched off.';
  if (reason.includes('loss limit') || reason.includes('stopped for today')) return 'The daily practice loss limit has been reached. Take a break today.';
  if (reason.includes('already open')) return 'You already have a practice trade here. See “Trades in progress” below.';
  if (reason.includes('margin') || reason.includes('risk rule') || reason.includes('at most')) return 'The smallest trade is too large for your available play money or your practice loss limit.';
  if (reason.includes('price') || reason.includes('history')) return 'The app needs more recent market information before you can practise a trade.';
  if (reason.includes('cost')) return 'The estimated trading costs are too high for this practice opportunity.';
  return 'The app is still waiting for a trade that meets its rules. You do not need to take any action.';
}

export function BeginnerPractice({view, run, busy, unavailable}: {view: PaperView; run: Run; busy: boolean; unavailable: boolean;}) {
  const [example, setExample] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const confirm = useConfirm();
  const ready = view.pairs.filter(pair => pair.setup.ready);
  const closed = view.pairs.every(pair => !pair.open);
  const paused = view.settings.paused || view.settings.kill;
  const active = view.positions.length;
  const selectedPair = view.pairs.find(pair => pair.symbol === selected);
  const title = unavailable ? 'Waiting for a fresh update' : paused ? 'Your practice is paused' : view.today.stopped ? 'Take a break from trading today'
    : active ? `You have ${active} practice trade${active === 1 ? '' : 's'} in progress` : closed ? 'The markets are closed right now'
    : ready.length ? 'A practice trade is ready to review' : 'There is no trade to take right now';
  const explanation = unavailable ? 'The app could not refresh your account. The figures below are from the last successful update.'
    : paused ? 'New practice trades are switched off. You can still explore the learning example.'
    : view.today.stopped ? 'Your practice account has reached its daily loss limit. There is no need to make another trade.'
    : active ? 'Watch the estimated result below. You can finish a trade to record its profit or loss.'
    : closed ? 'You do not need to buy or sell anything. Try a short example while you wait for the markets to open.'
    : ready.length ? 'Read the explanation and estimated cost before you choose. A practice trade can make a profit or a loss.'
    : 'The app has not found a trade that fits your money and practice limits. Waiting is part of learning.';

  const togglePause = async () => {
    if (!view.settings.paused && !await confirm({title:'Pause practice?', message:'This stops new practice trades. Trades already in progress will finish when the market is open and a recent price is available.', confirmLabel:'Pause practice'})) return;
    await run(() => setPaperPaused(!view.settings.paused), view.settings.paused ? 'Practice resumed' : 'Practice paused');
  };

  return <div className="beginner-practice">
    <div className="practice-heading">
      <div>
        <span className="practice-badge"><ShieldCheckIcon size={15} aria-hidden="true" /> Practice mode · No real money</span>
        <h1>Learn to trade, one step at a time.</h1>
        <p>Start with play money. Understand each step before you try a trade.</p>
      </div>
      <a className="practice-help-link" href="#practice-guide"><CircleHelpIcon size={17} /> New here? Start below</a>
    </div>

    <section className="practice-money" aria-label="Your practice account">
      <div className="practice-money-card practice-money-main">
        <span className="practice-card-icon"><WalletIcon size={20} aria-hidden="true" /></span>
        <div><h2>Your play money</h2><strong>{formatRupees(view.account.equity)}</strong>
          <p>Started with {formatRupees(view.settings.start_balance)}. This is not your bank balance.</p>
          {active > 0 && <p>Includes estimated changes in unfinished trades, before exit costs.</p>}
        </div>
      </div>
      <div className="practice-money-card"><span className="practice-card-icon"><CoinsIcon size={20} aria-hidden="true" /></span>
        <div><h2>Profit or loss so far</h2><strong className={view.stats.net < 0 ? 'text-down' : view.stats.net > 0 ? 'text-up' : ''}>{formatRupees(view.stats.net, true)}</strong>
          <p>{view.stats.trades ? 'From finished trades, after estimated costs.' : 'No finished trades yet. Nothing earned or lost here.'}</p></div>
      </div>
      <div className="practice-money-card"><span className="practice-card-icon"><CheckIcon size={20} aria-hidden="true" /></span>
        <div><h2>Trades you have finished</h2><strong>{view.stats.trades}</strong><p>A trade is finished when you close it and record the result.</p></div>
      </div>
    </section>

    <div className="practice-next-grid">
      <section className="practice-next" aria-labelledby="practice-next-title">
        <span className="practice-eyebrow"><Clock3Icon size={15} aria-hidden="true" /> Your next step</span>
        <h2 id="practice-next-title">{title}</h2>
        <p>{explanation}</p>
        <div className="practice-actions">
          {ready.length > 0 && !paused && !unavailable ? <button className="primary-button" onClick={() => setSelected(ready[0].symbol)} type="button">Review a practice trade <ArrowRightIcon size={17} /></button>
            : <button className="primary-button" onClick={() => setExample(true)} type="button">Try a simple example <ArrowRightIcon size={17} /></button>}
          <a href="#practice-guide" className="text-button">How does practice work?</a>
        </div>
        <p className="practice-small-note">You do not have to trade every day. There is no guaranteed daily income.</p>
      </section>
      <aside className="practice-lesson-card">
        <span className="practice-card-icon"><BookOpenIcon size={21} aria-hidden="true" /></span>
        <h2>What is a trade?</h2>
        <p>A trade means buying or selling something because you think its price will change.</p>
        <div className="practice-mini-example"><span>Buy at <b>₹100</b></span><ArrowRightIcon size={18} /><span>Sell at <b>₹110</b></span></div>
        <p className="practice-example-caption">That is a ₹10 profit before costs. If the price falls to ₹90, you lose ₹10 before costs.</p>
        <button className="text-button" onClick={() => setExample(true)} type="button">See what happens when the price changes <ArrowRightIcon size={15} /></button>
      </aside>
    </div>

    <section id="practice-guide" className="practice-guide" aria-labelledby="practice-guide-title">
      <div className="practice-section-heading"><div><span className="practice-eyebrow">Start here</span><h2 id="practice-guide-title">Your first three steps</h2></div><span className="practice-muted">No market knowledge needed</span></div>
      <ol>
        <li><span className="practice-step-number">1</span><div><h3>Learn with an example</h3><p>See how a price change creates a profit or loss.</p><button type="button" className="text-button" onClick={() => setExample(true)}>Open the example <ArrowRightIcon size={14} /></button></div></li>
        <li><span className="practice-step-number">2</span><div><h3>Wait for a practice opportunity</h3><p>The app checks the market and your limits. If nothing fits, wait.</p></div></li>
        <li><span className="practice-step-number">3</span><div><h3>Review your result</h3><p>Finish a practice trade to see what you gained or lost after costs.</p></div></li>
      </ol>
    </section>

    {active > 0 && <section className="practice-section" aria-labelledby="practice-active-title">
      <h2 id="practice-active-title">Trades in progress</h2><p className="practice-muted">These results are estimates. They can change until you finish the trade.</p>
      <div className="practice-market-grid">{view.positions.map(trade => <article key={trade.id} className="practice-market-card">
        <h3>{marketName(trade.symbol)}</h3><p>You are practising a price {trade.side === 'buy' ? 'rise' : 'fall'}.</p>
        <p className="practice-muted">Estimated result if finished now, after costs</p>
        <strong className={`practice-position-result ${trade.net_if_closed < 0 ? 'text-down' : 'text-up'}`}>{formatRupees(trade.net_if_closed, true)}</strong>
        {trade.price_stale && <p>The last price is old. Wait for an update.</p>}
        <button type="button" className="secondary-button" disabled={busy || unavailable || trade.price_stale || !view.pairs.find(p => p.symbol === trade.symbol)?.open}
          onClick={async () => {if (await confirm({title:`Finish your ${marketName(trade.symbol)} practice trade?`, message:'The app will close this virtual trade using the available price and estimated costs. The final result may differ from the current estimate.', confirmLabel:'Finish practice trade'})) await run(() => closeTrade(trade.id), 'Practice trade finished');}}>Finish this trade</button>
      </article>)}</div>
    </section>}

    <section className="practice-section" aria-labelledby="practice-markets-title">
      <div className="practice-section-heading"><div><h2 id="practice-markets-title">What can I practise?</h2><p>The current simulator covers gold and two currencies. These are not company shares.</p></div></div>
      <div className="practice-market-grid">{view.pairs.map(pair => <article key={pair.symbol} className="practice-market-card">
        <div className="practice-market-top"><h3>{marketName(pair.symbol)}</h3><span className="practice-status">{unavailable ? 'Update needed' : pair.setup.ready ? 'Ready to review' : 'Waiting'}</span></div>
        <p>{NAMES[pair.symbol]?.description}</p>
        <div className="practice-market-reason"><span className={`practice-status-dot ${pair.setup.ready && !unavailable ? 'ready' : ''}`} />{simpleReason(pair)}</div>
        {pair.setup.ready && !unavailable && <button type="button" className="secondary-button" disabled={busy} onClick={() => setSelected(pair.symbol)}>Review practice trade <ArrowRightIcon size={15} /></button>}
      </article>)}</div>
      <p className="practice-small-note">Some markets require a minimum trade size. If it does not fit your play money or practice loss limit, the app will wait.</p>
    </section>

    <section id="practice-results" className="practice-section practice-results-simple" aria-labelledby="practice-results-title">
      <div className="practice-section-heading"><div><h2 id="practice-results-title">Your results</h2><p>A clear record of what happened to your play money.</p></div></div>
      {!view.stats.trades ? <div className="practice-empty"><span className="practice-card-icon"><HistoryIcon size={24} /></span><h3>Your first result will appear here.</h3><p>You have not finished a practice trade yet. The learning example does not change your balance or add a trade here.</p><button className="text-button" type="button" onClick={() => setExample(true)}>Learn with an example <ArrowRightIcon size={15} /></button></div>
      : <>
        <div className="practice-result-summary"><div><span>Days with a loss</span><strong>{view.performance.losing_days}</strong></div><div><span>Largest loss in one trade</span><strong>{formatRupees(view.performance.worst_trade)}</strong></div><div><span>Estimated fees on finished trades</span><strong>{formatRupees(view.stats.charges)}</strong></div></div>
        <div className="practice-result-list">{view.trades.slice(0, 5).map(trade => <div className="practice-result-row" key={trade.id}><div><b>{marketName(trade.symbol)}</b><span>Finished {dayLabel(trade.closed_at)} · {trade.side === 'buy' ? 'Price rise' : 'Price fall'} practice</span></div><strong className={trade.pnl < 0 ? 'text-down' : trade.pnl > 0 ? 'text-up' : ''}>{formatRupees(trade.pnl, true)}</strong></div>)}</div>
        <p className="practice-small-note">Results include estimated trading costs. Days with a loss use the final results of trades closed on that date in India.</p>
        <Link className="text-button" to="/trade?view=advanced#history-title">See all results and daily history <ArrowRightIcon size={15} /></Link>
      </>}
    </section>

    <section className="practice-section practice-definitions" aria-labelledby="practice-words-title">
      <h2 id="practice-words-title">A few words, made simple</h2>
      {[
        ['Practice trade', 'A simulated trade using play money. No money is taken from your bank or broker account.'],
        ['Profit and loss', 'Profit is money gained. Loss is money lost. In this practice account, both are virtual.'],
        ['Trading costs', 'Charges and differences between the displayed price and the price used for a trade. The simulator estimates these costs and subtracts them from your result.'],
        ['Minimum trade size', 'Some markets sell contracts in fixed groups called lots. Even one lot may be too large for a small practice account.'],
        ['Practice loss limit', 'A rule that limits how much play money a planned trade may risk. Actual losses can be larger if the price moves suddenly.'],
      ].map(([term, definition]) => <details key={term}><summary>{term}<CircleHelpIcon size={16} aria-hidden="true" /></summary><p>{definition}</p></details>)}
    </section>

    <details className="practice-controls">
      <summary><span><SlidersHorizontalIcon size={17} /> Practice controls</span><span>Pause or change automatic practice</span></summary>
      <div className="practice-control-body">
        <div><h3>Automatic practice is {view.settings.auto ? 'on' : 'off'}</h3><p>{view.settings.auto ? 'The app can open virtual trades when its daily rules allow them.' : 'The app waits for you to review and choose a practice trade.'}</p>
          <label className="practice-auto-label"><input type="checkbox" checked={view.settings.auto} disabled={busy || unavailable} onChange={event => run(() => saveSettings({auto:event.target.checked}), event.target.checked ? 'Automatic practice switched on' : 'Automatic practice switched off')} /> Let the app open practice trades automatically</label></div>
        <div><button className="secondary-button" type="button" disabled={busy || unavailable || view.settings.kill} onClick={togglePause}>{view.settings.paused ? <PlayIcon size={16} /> : <PauseIcon size={16} />}{view.settings.paused ? 'Resume practice' : 'Pause practice'}</button>
          {view.settings.kill && <p>The global safety switch is on. Review it in Advanced tools.</p>}</div>
      </div>
    </details>

    <div className="practice-bottom-note"><p>This is a learning simulation. Prices and costs are estimates. Play money cannot be withdrawn, and practice results do not promise future earnings.</p><Link to="/trade?view=advanced" className="text-button">Advanced tools <ArrowRightIcon size={15} /></Link></div>

    <LearningExample open={example} onClose={() => setExample(false)} />
    <Dialog open={!!selectedPair} onClose={() => setSelected(null)} title={selectedPair ? `Review a ${marketName(selectedPair.symbol)} practice trade` : ''}>
      {selectedPair && <div className="practice-review">
        <span className="practice-badge">Play money only</span>
        <p>You are practising a price <b>{selectedPair.setup.side === 'buy' ? 'rise' : 'fall'}</b>. If the price moves the other way, this trade loses play money.</p>
        <dl><div><dt>Trade size</dt><dd>1 lot — the smallest available group</dd></div>
          <div><dt>Play money reserved for the trade</dt><dd>{selectedPair.lot_margin === null ? 'Unavailable' : formatRupees(selectedPair.lot_margin)}</dd></div>
          <div><dt>Estimated cost to open and finish</dt><dd>{selectedPair.setup.round_trip_cost === null ? 'Unavailable' : formatRupees(selectedPair.setup.round_trip_cost)}</dd></div></dl>
        <p className="practice-small-note">Reserved money is not a spending cap. The result depends on price movements. Final costs and losses can differ from these estimates.</p>
        {(!selectedPair.setup.ready || unavailable) && <p role="status">This opportunity is no longer available. Wait for another update.</p>}
        <div className="practice-actions"><button type="button" className="secondary-button" onClick={() => setSelected(null)}>Not now</button><button type="button" className="primary-button" disabled={busy || unavailable || !selectedPair.setup.ready || !selectedPair.setup.side || selectedPair.setup.lots < 1}
          onClick={async () => {if (selectedPair.setup.side) {await run(() => placeOrder(selectedPair.symbol, selectedPair.setup.side!, 1), `${marketName(selectedPair.symbol)} practice trade opened`); setSelected(null);}}}>{busy ? 'Opening…' : 'Open practice trade'}</button></div>
      </div>}
    </Dialog>
  </div>;
}

function LearningExample({open, onClose}: {open: boolean; onClose: () => void}) {
  const [sellPrice, setSellPrice] = useState(110);
  const result = sellPrice - 100 - 2;
  return <Dialog open={open} onClose={onClose} title="See how a trade works" description="A made-up example. Your practice balance stays the same.">
    <div className="practice-example">
      <div className="practice-example-step"><span className="practice-step-number">1</span><div><h3>You buy one item for ₹100</h3><p>You hope its price will go up so you can sell it for more.</p></div></div>
      <div className="practice-example-step"><span className="practice-step-number">2</span><div><h3>Choose what happens to the price</h3><p>The price can rise, fall, or stay the same.</p></div></div>
      <div className="practice-price-options" role="group" aria-label="Choose an example selling price">{[90, 100, 110].map(price => <button type="button" key={price} aria-pressed={sellPrice === price} onClick={() => setSellPrice(price)}>
        {price < 100 ? <ArrowDownIcon size={17} /> : price > 100 ? <ArrowUpIcon size={17} /> : <ArrowRightIcon size={17} />}<b>₹{price}</b><span>{price < 100 ? 'Price falls' : price > 100 ? 'Price rises' : 'No change'}</span>
      </button>)}</div>
      <div className="practice-example-result" aria-live="polite"><span>Your result after ₹2 in example costs</span><strong className={result < 0 ? 'text-down' : 'text-up'}>{formatRupees(result, true)} {result < 0 ? 'loss' : 'profit'}</strong><p>₹{sellPrice} received − ₹100 paid − ₹2 costs = {formatRupees(result, true)}</p></div>
      <p className="practice-small-note">The ₹2 cost is only for this example. Actual trading costs vary. Even an unchanged price can leave you with a loss after costs.</p>
      <button type="button" className="primary-button" onClick={onClose}>Got it — back to practice <CheckIcon size={16} /></button>
    </div>
  </Dialog>;
}
