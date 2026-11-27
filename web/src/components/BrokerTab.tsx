import { useState } from 'react';
import { Link } from 'react-router-dom';
import { CableIcon, ListOrderedIcon } from 'lucide-react';
import { toast } from 'sonner';
import { usePoll } from '../hooks/usePoll';
import { brokerClose, brokerOrder, fetchBroker, type BrokerView, type Contract } from '../utils/broker';
import { formatRupees } from '../utils/format';
import { formatWhen } from '../utils/lessons';
import { Empty, ErrorNote, Panel, tone } from './Bits';

/** The Trading page's broker tab: the OpenAlgo account, the three contracts with buttons, and CandleCast's orders. */
export function BrokerTab() {
  const [version, setVersion] = useState(0);
  const { data, error } = usePoll(fetchBroker, 30_000, [version]);

  const run = async (what: () => Promise<unknown>, done: string) => {
    try {
      await what();
      toast.success(done);
      setVersion((v) => v + 1);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Not done');
    }
  };

  if (error) return <ErrorNote>{error}</ErrorNote>;
  if (!data) return null;
  const st = data.status;
  if (!st.configured) {
    return (
      <Empty>
        No broker connected. Install OpenAlgo, log in to your broker in it, and add its address and API key in{' '}
        <Link to="/settings" className="text-accent hover:underline">Settings</Link>. Until then everything trades on paper.
      </Empty>);

  }

  const live = st.mode === 'live';
  return (
    <div className="flex flex-col gap-6">
      <Panel
        id="broker-account-title"
        icon={CableIcon}
        title={st.connected ? `${st.broker ?? 'Broker'} through OpenAlgo` : 'OpenAlgo isn’t answering'}
        aside={st.connected &&
        <span className={`rounded-md px-2 py-1 text-xs font-bold ring-1 ${live ? 'bg-down/15 text-down ring-down/40' : 'bg-amber-400/15 text-amber-400 ring-amber-400/40'}`}>
            {live ? 'LIVE: real orders' : 'ANALYZE: simulated orders'}
          </span>
        }>

        {!st.connected && <p className="mt-3 text-sm text-down">{st.error}</p>}
        {data.errors.map((e) => <p key={e} className="mt-2 text-sm text-down">{e}</p>)}
        {data.today?.stopped && <p className="mt-3 rounded-lg bg-amber-400/10 px-3 py-2 text-sm text-amber-400">Stopped for today: {data.today.stopped}</p>}
        {live && <p className="mt-3 text-sm text-muted">Live entries require broker-held protection. Existing positions can be reduced or closed.</p>}
        {data.funds &&
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {[['Available cash', 'availablecash'], ['Used margin', 'utiliseddebits'], ['Realized today', 'm2mrealized'], ['Open P&L', 'm2munrealized']].map(([label, key]) => {
            const v = Number(data.funds![key] ?? 0);
            return (
              <div key={key} className="rounded-lg bg-raised/50 px-3 py-2.5">
                  <p className="text-xs text-muted">{label}</p>
                  <p className={`mt-0.5 text-[17px] font-semibold tabular-nums ${key.startsWith('m2m') ? tone(Math.round(v)) : 'text-ink'}`}>{formatRupees(v, key.startsWith('m2m'))}</p>
                </div>);

          })}
          </div>
        }
        <p className="mt-3 text-xs text-muted">
          Auto mode at the broker is {data.settings.auto ? <span className="text-up">on</span> : 'off'} ({data.settings.lots} lot per pair){data.today?.acted ? ', done for today' : ''}.
          Change it in <Link to="/settings" className="text-accent hover:underline">Settings</Link>.
        </p>
      </Panel>

      {data.contracts.length > 0 &&
      <Panel id="broker-contracts-title" title="Contracts">
          <div className="mt-3 grid gap-3 lg:grid-cols-3">
            {data.contracts.map((c) => <ContractCard key={c.pair} c={c} view={data} run={run} />)}
          </div>
        </Panel>
      }

      <Panel id="broker-orders-title" icon={ListOrderedIcon} title="Orders CandleCast sent">
        {data.orders.length === 0 ?
        <Empty>No order yet.</Empty> :

        <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead className="text-xs text-muted">
                <tr className="border-b border-line">
                  <th scope="col" className="py-2 pr-3 text-left font-medium">When</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">Contract</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">Order</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">Why</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">Mode</th>
                  <th scope="col" className="py-2 pl-3 text-right font-medium">Result</th>
                </tr>
              </thead>
              <tbody>
                {data.orders.map((o) =>
              <tr key={o.id} className="border-b border-line/60 last:border-0">
                    <td className="whitespace-nowrap py-2.5 pr-3 text-xs text-muted">{formatWhen(o.at)}</td>
                    <td className="px-3 py-2.5 font-mono text-xs text-ink">{o.symbol}</td>
                    <td className={`px-3 py-2.5 font-medium ${o.side === 'BUY' ? 'text-up' : 'text-down'}`}>{o.side} {o.quantity}</td>
                    <td className="px-3 py-2.5 text-xs text-muted">{o.reason}</td>
                    <td className={`px-3 py-2.5 text-xs ${o.mode === 'live' ? 'font-semibold text-down' : 'text-amber-400'}`}>{o.mode}</td>
                    <td className="py-2.5 pl-3 text-right text-xs" title={o.message ?? undefined}>
                      {o.status === 'sent' ? <span className="text-up">sent #{o.orderid}</span> : <span className="text-down">failed</span>}
                    </td>
                  </tr>
              )}
              </tbody>
            </table>
          </div>
        }
      </Panel>
    </div>);

}

function ContractCard({ c, view, run }: {c: Contract;view: BrokerView;run: (what: () => Promise<unknown>, done: string) => Promise<void>;}) {
  const [lots, setLots] = useState(view.settings.lots);
  const held = view.positions.find((p) => p.symbol === c.symbol && Number(p.quantity) !== 0);
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-line p-3">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="font-semibold text-ink">{c.pair}</p>
          <p className="font-mono text-xs text-muted">{c.symbol}</p>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${c.open ? 'bg-up/10 text-up' : 'bg-raised text-muted'}`}>
          {c.exchange} {c.open ? 'open' : 'closed'}
        </span>
      </div>
      <p className="text-xs text-muted">Expires {c.expiry} · lot size {c.lotsize} · {c.hours}</p>
      <p className="text-sm">
        {held ?
        <>
            <span className={Number(held.quantity) > 0 ? 'text-up' : 'text-down'}>{Number(held.quantity) > 0 ? 'Long' : 'Short'} {Math.abs(Number(held.quantity))}</span>
            <span className="text-muted"> at {held.average_price} · </span>
            <span className={tone(Math.round(Number(held.pnl)))}>{formatRupees(Number(held.pnl), true)}</span>
          </> :
        <span className="text-muted">No position</span>}
      </p>
      <div className="flex items-center gap-2">
        <label className="flex items-center gap-1.5 text-xs text-muted">
          Lots
          <input type="number" min={1} value={lots} onChange={(e) => setLots(Math.max(1, Math.round(Number(e.target.value) || 1)))} className="w-14 rounded-md border border-line bg-canvas px-2 py-1 text-sm text-ink" />
        </label>
        <button type="button" disabled={!c.open || (view.status.mode === 'live' && Number(held?.quantity ?? 0) > -lots * c.lotsize)} onClick={() => run(() => brokerOrder(c.pair, 'buy', lots), `Buy ${lots} lot ${c.symbol} sent`)} className="flex-1 rounded-lg bg-up/15 px-3 py-1.5 text-sm font-semibold text-up hover:bg-up/25 disabled:opacity-40">Buy</button>
        <button type="button" disabled={!c.open || (view.status.mode === 'live' && Number(held?.quantity ?? 0) < lots * c.lotsize)} onClick={() => run(() => brokerOrder(c.pair, 'sell', lots), `Sell ${lots} lot ${c.symbol} sent`)} className="flex-1 rounded-lg bg-down/15 px-3 py-1.5 text-sm font-semibold text-down hover:bg-down/25 disabled:opacity-40">Sell</button>
      </div>
      {held &&
      <button type="button" disabled={!c.open} onClick={() => run(() => brokerClose(c.pair), `${c.symbol} close order submitted`)} className="rounded-lg border border-line px-3 py-1.5 text-xs font-medium text-ink hover:bg-raised disabled:opacity-40">
          Close position
        </button>
      }
    </div>);

}
