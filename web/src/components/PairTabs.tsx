import { useEffect, useState } from 'react';
import { fetchLivePrices, type LivePrices } from '../utils/marketData';
import { formatPct, formatPrice } from '../utils/format';
import { useLocalQuotes } from '../hooks/useLocalQuotes';
import type { Instrument } from '../types/market';

const EVERY = 1_000;
const RETRY = 15_000; // MetaTrader 5 off: ask again now and then, the 60-second quotes fill in meanwhile

/** Every pair's price this second from MetaTrader 5 (app/live.py); null while it is off. */
function useLivePrices(enabled: boolean): LivePrices | null {
  const [prices, setPrices] = useState<LivePrices | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const ctrl = new AbortController();
    let busy = false;
    let nextAt = 0;
    const tick = () => {
      if (busy || Date.now() < nextAt) return;
      busy = true;
      fetchLivePrices(ctrl.signal).
      then((p) => {
        const any = Object.values(p).some((v) => v.live);
        setPrices(any ? p : null);
        if (!any) nextAt = Date.now() + RETRY;
      }).
      catch(() => {
        if (ctrl.signal.aborted) return;
        setPrices(null);
        nextAt = Date.now() + RETRY;
      }).
      finally(() => {busy = false;});
    };
    tick();
    const id = setInterval(tick, EVERY);
    return () => {
      ctrl.abort();
      clearInterval(id);
    };
  }, [enabled]);
  return prices;
}

interface PairTabsProps {
  instruments: Instrument[];
  selected: string;
  /** The open chart's own price, so its tab never disagrees with the chart; null while the chart is loading. */
  selectedPrice: number | null;
  live: boolean;
  onSelect: (symbol: string) => void;
}

/** The three pairs as tabs with their price and today's change, like a terminal's market watch. */
export function PairTabs({ instruments, selected, selectedPrice, live, onSelect }: PairTabsProps) {
  const quotes = useLocalQuotes(true);
  const prices = useLivePrices(live);

  return (
    <div role="tablist" aria-label="Pairs" className="flex min-w-0 gap-1 overflow-x-auto">
      {instruments.map((inst) => {
        const q = quotes.data?.[inst.symbol];
        const active = inst.symbol === selected;
        const livePrice = prices?.[inst.symbol]?.live ? prices[inst.symbol].price : null;
        const price = (active ? selectedPrice : null) ?? livePrice ?? q?.price ?? null;
        // Today's change against the previous day's close the quotes were measured from
        const prevClose = q ? q.price / (1 + q.changePct / 100) : null;
        const change = price !== null && prevClose ? (price / prevClose - 1) * 100 : null;
        return (
          <button
            key={inst.symbol}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onSelect(inst.symbol)}
            title={inst.name}
            className={`flex h-10 shrink-0 items-center gap-2.5 rounded-[6px] px-3 text-[13px] transition-colors duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 ${
            active ? 'bg-accent/10 text-ink ring-1 ring-accent/40' : 'text-muted ring-1 ring-line hover:bg-raised hover:text-ink'}`
            }>

            <span className={`font-semibold ${active ? 'text-accent' : ''}`}>{inst.symbol}</span>
            {price !== null && <span className="tabular-nums text-ink">{formatPrice(price, inst.decimals)}</span>}
            {change !== null &&
            <span title="Today's change" className={`tabular-nums text-xs font-medium ${change >= 0 ? 'text-up' : 'text-down'}`}>{formatPct(change)}</span>
            }
          </button>);

      })}
    </div>);

}
