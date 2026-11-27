import type { MarketStatus } from '../types/market';

const DAY = 86_400_000;
const MIN = 60_000;
const OVERLAP_FROM = 12 * 60; // UTC: London and New York both open, the busiest forex hours
const OVERLAP_TO = 16 * 60;

function forexStatus(now: number): MarketStatus {
  const d = new Date(now);
  const dow = d.getUTCDay();
  const mins = d.getUTCHours() * 60 + d.getUTCMinutes();
  const closed = dow === 5 && mins >= 1320 || dow === 6 || dow === 0 && mins < 1320;
  if (!closed) {
    // EURUSD, GBPUSD and gold move most while London and New York overlap (about 12:00–16:00 UTC)
    const overlap = mins >= OVERLAP_FROM && mins < OVERLAP_TO;
    return {
      open: true,
      label: 'Forex open',
      detail: overlap ? 'London–New York overlap: the busiest hours' : 'closes Fri 22:00 UTC (03:30 IST Sat)',
      lastActive: now
    };
  }

  const midnight = Math.floor(now / DAY) * DAY;
  const daysSinceFri = (dow + 2) % 7;
  return {
    open: false,
    label: 'Forex closed',
    detail: 'opens Sun 22:00 UTC',
    lastActive: midnight - daysSinceFri * DAY + 1320 * MIN
  };
}

/** Whether the forex market is open now: Sunday 22:00 UTC to Friday 22:00 UTC. */
export function marketStatus(now = Date.now()): MarketStatus {
  return forexStatus(now);
}