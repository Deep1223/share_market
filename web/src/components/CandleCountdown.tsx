import { useEffect, useState } from 'react';
import { TimerIcon } from 'lucide-react';
import { formatClock, formatCountdown } from '../utils/format';

export function CandleCountdown({ closesAt }: {closesAt: number;}) {
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  return (
    <span className="flex items-center gap-1.5 rounded-[6px] bg-accent/10 px-2 py-0.5 text-xs text-accent" aria-live="off">
      <TimerIcon className="h-3.5 w-3.5" aria-hidden="true" />
      Candle closes in <span className="font-semibold tabular-nums">{formatCountdown(closesAt - now)}</span>
      <span className="hidden text-accent/70 xl:inline">({formatClock(closesAt)})</span>
    </span>);

}
