import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { isFocusSymbol } from '../data/instruments';
import { marketStatus } from '../utils/marketHours';
import type { Market, MarketStatus } from '../types/market';

interface MarketState {
  market: Market;
  /** Only ONE pair at a time — the model runs for this pair alone. null = nothing chosen yet. */
  selected: string | null;
  select: (symbol: string) => void;
  clear: () => void;
  minutes: number;
  setMinutes: (minutes: number) => void;
  status: MarketStatus;
}

const MarketContext = createContext<MarketState | null>(null);
const MARKET: Market = 'forex';

export function MarketProvider({ children }: {children: React.ReactNode;}) {
  const [selected, setSelected] = useState<string | null>(null);
  const [minutes, setMinutes] = useState(15);
  const [status, setStatus] = useState<MarketStatus>(() => marketStatus());

  useEffect(() => {
    const update = () =>
    setStatus((prev) => {
      const next = marketStatus();
      // keep identity stable while open so the live feed doesn't reset every tick
      return prev.open === next.open && prev.label === next.label && (next.open || prev.lastActive === next.lastActive) ?
      prev :
      next;
    });
    const id = setInterval(update, 30_000);
    return () => clearInterval(id);
  }, []);

  const select = useCallback((symbol: string) => {
    if (isFocusSymbol(symbol)) setSelected(symbol);
  }, []);
  const clear = useCallback(() => setSelected(null), []);

  const value = useMemo(
    () => ({ market: MARKET, selected, select, clear, minutes, setMinutes, status }),
    [selected, select, clear, minutes, status]
  );

  return <MarketContext.Provider value={value}>{children}</MarketContext.Provider>;
}

export function useMarket(): MarketState {
  const ctx = useContext(MarketContext);
  if (!ctx) throw new Error('useMarket must be used inside MarketProvider');
  return ctx;
}
