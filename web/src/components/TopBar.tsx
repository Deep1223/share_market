import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { BotIcon, ChevronDownIcon, ChevronRightIcon, CircleHelpIcon, CreditCardIcon, ListChecksIcon, LogOutIcon, OctagonXIcon, SearchIcon, SettingsIcon } from 'lucide-react';
import { toast } from 'sonner';
import { usePoll } from '../hooks/usePoll';
import { useProfile } from '../contexts/ProfileContext';
import { SIGNED_OUT } from '../utils/api';
import { logout } from '../utils/auth';
import { fetchAiReview, setAiSwitch, type AiReviewView } from '../utils/aiReview';
import { fetchDesk, type Desk } from '../utils/desk';
import { formatRupees } from '../utils/format';
import { formatIstTime } from '../utils/finalPrediction';
import { setKill } from '../utils/paper';
import { NAV_GROUPS } from '../data/navigation';
import { AiReviewDrawer } from './AiReviewDrawer';
import { AppearanceButton } from './Appearance';
import { CommandPalette } from './CommandPalette';
import { useConfirm } from './ConfirmDialog';

export function TopBar() {
  const confirm = useConfirm();
  const [version, setVersion] = useState(0);
  const [search, setSearch] = useState(false);
  const [killBusy, setKillBusy] = useState(false);
  const { data } = usePoll(fetchDesk, 30_000, [version]);
  const [reviewVersion, setReviewVersion] = useState(0);
  const [reviews, setReviews] = useState(false);
  const { data: review } = usePoll(fetchAiReview, 30_000, [reviewVersion]);
  const { profile } = useProfile();
  const { pathname, search: query } = useLocation();
  const practice = ['/auto-trade', '/model-training', '/trading-flow'].includes(pathname) || pathname === '/trade' && new URLSearchParams(query).get('view') !== 'advanced' && new URLSearchParams(query).get('tab') !== 'broker';
  const account = useRef<HTMLDetailsElement>(null);
  const clock = useIstClock();
  const page = pathname === '/trade' && !practice ? 'Advanced trading tools' : NAV_GROUPS.flatMap(group => group.links).find(link => link.to === pathname)?.label || 'Workflow guide';
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); setSearch(prev => !prev); }
      if (event.key === 'Escape' && account.current) account.current.open = false;
    };
    const outside = (event: MouseEvent) => { if (account.current && !account.current.contains(event.target as Node)) account.current.open = false; };
    window.addEventListener('keydown', key); window.addEventListener('click', outside);
    return () => { window.removeEventListener('keydown', key); window.removeEventListener('click', outside); };
  }, []);
  useEffect(() => { if (account.current) account.current.open = false; }, [pathname]);
  const kill = async () => {
    if (!data || killBusy) return;
    const on = !data.paper.kill;
    if (on && !(await confirm({
      title: 'Turn on the kill switch?',
      message: 'This closes every open paper trade and every broker position in the three contracts now. No new order goes out until you turn it off.',
      confirmLabel: 'Close everything', danger: true,
    }))) return;
    setKillBusy(true);
    try { await setKill(on); toast.success(on ? 'Kill switch on: everything closed' : 'Kill switch off'); setVersion(v => v + 1); }
    catch (err) { toast.error(err instanceof Error ? err.message : 'Could not update the kill switch'); }
    finally { setKillBusy(false); }
  };
  const signOut = async () => {
    try { await logout(); window.dispatchEvent(new Event(SIGNED_OUT)); }
    catch { toast.error('Could not sign out. Please try again.'); }
  };
  return <>
    <header className="app-topbar"><div className="topbar-main"><div className="breadcrumbs"><span className="workspace-crumb">Workspace</span><ChevronRightIcon className="workspace-crumb" size={13} aria-hidden="true" /><b>{page}</b></div>
      <div className="topbar-actions">{!practice && <button type="button" className="search-trigger" aria-label="Search workspace" onClick={() => setSearch(true)}><SearchIcon size={17} /><span>Quick search</span><kbd>Ctrl K</kbd></button>}<AppearanceButton />{practice ? <Link to="/trade#practice-guide" className="icon-button" aria-label="How practice works"><CircleHelpIcon size={19} /></Link> : <Link to="/help" className="icon-button" aria-label="Help center"><CircleHelpIcon size={19} /></Link>}
        <span className="topbar-time mx-3 text-xs tabular-nums text-muted">{clock} IST</span>
        <details className="account-menu" ref={account}><summary aria-label="Account menu"><span className="user-avatar">{profile.displayName.charAt(0).toUpperCase()}</span><ChevronDownIcon size={13} className="text-muted" /></summary><div className="account-dropdown"><div className="border-b border-line px-3 py-3"><p className="max-w-48 truncate text-sm font-semibold">{profile.displayName}</p><p className="mt-1 text-xs text-muted">Workspace owner &middot; Early access</p></div><Link to="/settings?tab=general"><SettingsIcon size={16} /> Account settings</Link><Link to="/billing"><CreditCardIcon size={16} /> Plan & billing</Link><button type="button" onClick={signOut}><LogOutIcon size={16} /> Sign out</button></div></details>
      </div>
    </div>{!practice && <div className="desk-strip"><ModeBadge desk={data} />{data && <><span>Paper equity <strong>{formatRupees(data.paper.equity)}</strong></span><span className="today-equity">Today <b className={data.paper.today > 0 ? 'text-up' : data.paper.today < 0 ? 'text-down' : ''}>{formatRupees(data.paper.today, true)}</b></span><span className="exchange-status">NSE {data.markets.NSE ? 'open' : 'closed'} &middot; MCX {data.markets.MCX ? 'open' : 'closed'}</span>{review?.enabled !== false && <AiChip desk={data} />}</>}
      {review && <AiControls view={review} onOpen={() => setReviews(true)} onChanged={() => setReviewVersion(v => v + 1)} />}
      <button type="button" className="kill-button" disabled={!data || killBusy} aria-pressed={data?.paper.kill || false} onClick={kill}><OctagonXIcon size={13} />{killBusy ? 'Updating...' : data?.paper.kill ? 'Kill switch on - turn off' : 'Kill switch'}</button>
    </div>}{practice && data?.broker.connected && data.broker.mode === 'live' && <div className="desk-strip"><span className="text-down">A real broker account is also connected.</span><Link className="text-button" to="/trade?tab=broker">Review broker account</Link></div>}</header><CommandPalette open={search} onClose={() => setSearch(false)} />
    {review && <AiReviewDrawer open={reviews} onClose={() => setReviews(false)} view={review} onChanged={() => setReviewVersion(v => v + 1)} />}
  </>;
}
/** The AI switch (on: a 1h trade waits for an AI's TAKE; off: the models alone) and the reviews drawer's button,
 * which shows how many trades wait for a reply and until when. */
function AiControls({ view, onOpen, onChanged }: { view: AiReviewView; onOpen: () => void; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const toggle = async () => {
    setBusy(true);
    try { const next = await setAiSwitch(!view.enabled); toast.success(next.enabled ? 'AI review on' : 'AI review off: the models trade alone'); onChanged(); }
    catch (err) { toast.error(err instanceof Error ? err.message : 'Could not change the AI switch'); }
    finally { setBusy(false); }
  };
  const due = view.enabled ? view.open.length : 0;
  return <div className="ai-controls">
    <button type="button" role="switch" aria-checked={view.enabled} disabled={busy} onClick={toggle} className="ai-switch"
      title={view.enabled ? 'Claude and Codex review selected 1h paper trades' : 'Use the model alone'}>
      <BotIcon size={13} aria-hidden="true" />AI review {view.enabled ? 'on' : 'off'}<span className="ai-switch-track" aria-hidden="true" /></button>
    <button type="button" onClick={onOpen} className={'ai-review-open' + (due ? ' due' : '')} aria-label="AI reviews" title="AI reviews">
      <ListChecksIcon size={13} aria-hidden="true" />{due > 0 && <span>{due} to review &middot; by {formatIstTime(view.open[0].deadline)}</span>}</button>
  </div>;
}
function ModeBadge({ desk }: { desk: Desk | null }) {
  const b = desk?.broker;
  const [label, style, title] = !desk ? ['Loading mode', 'bg-raised text-muted', 'Checking your trading mode'] : b?.connected && b.mode === 'live' ? ['LIVE \u00b7 ' + (b.broker || 'broker'), 'bg-down/10 text-down', 'Orders reach the connected broker'] : b?.connected ? ['ANALYZE \u00b7 ' + (b.broker || 'broker'), 'bg-amber-400/10 text-amber-400', 'Broker orders are simulated'] : b?.configured ? ['PAPER \u00b7 broker offline', 'bg-raised text-muted', 'The configured broker is offline'] : ['PAPER', 'bg-accent/10 text-accent', 'Virtual funds; no broker is connected'];
  return <Link to="/trade" title={title} className={'rounded px-2 py-1 text-xs font-semibold tracking-wide ' + style}>{label}</Link>;
}
function AiChip({ desk }: { desk: Desk }) {
  const ai = desk.ai;
  if (!desk.weekday || !ai.for_today) return null;
  const waiting = ai.ready && ai.accepting && ai.answered === 0;
  return <Link to="/ai" className="hidden items-center gap-1.5 text-xs text-accent xl:inline-flex"><BotIcon size={13} />{waiting ? 'AI answer due by ' + formatIstTime(ai.deadline!) : ai.answered ? ai.answered + ' AI answers' : 'AI response pending'}</Link>;
}
function useIstClock() {
  const now = () => new Date().toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false });
  const [clock, setClock] = useState(now);
  useEffect(() => { const id = setInterval(() => setClock(now()), 15_000); return () => clearInterval(id); }, []);
  return clock;
}
