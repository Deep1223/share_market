import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { BookOpenIcon, ChevronDownIcon, CrownIcon, HistoryIcon, MenuIcon, PanelLeftCloseIcon, PanelLeftOpenIcon, RadioIcon, ShieldCheckIcon, SlidersHorizontalIcon, WalletIcon, XIcon } from 'lucide-react';
import { useMarket } from '../contexts/MarketContext';
import { useProfile } from '../contexts/ProfileContext';
import { NAV_GROUPS } from '../data/navigation';
import { Brand } from './Brand';

const FOLDED_KEY = 'cc-sidebar-folded';

/** Whether the desktop sidebar is folded to icons, remembered in this browser (a convenience: unset means open). */
function useFolded(): [boolean, () => void] {
  const [folded, setFolded] = useState(() => {
    try { return localStorage.getItem(FOLDED_KEY) === '1'; } catch { return false; }
  });
  const toggle = () => setFolded(f => {
    try { localStorage.setItem(FOLDED_KEY, f ? '0' : '1'); } catch { /* Some browsers disable storage. */ }
    return !f;
  });
  return [folded, toggle];
}

export function Sidebar() {
  const [open, setOpen] = useState(false);
  const [foldedPref, toggleFolded] = useFolded();
  const [mobile, setMobile] = useState(() => window.matchMedia('(max-width: 1023px)').matches);
  const { pathname, search } = useLocation();
  const practice = ['/auto-trade', '/model-training', '/trading-flow'].includes(pathname) || pathname === '/trade' && new URLSearchParams(search).get('view') !== 'advanced' && new URLSearchParams(search).get('tab') !== 'broker';
  const { status } = useMarket();
  const { profile } = useProfile();
  const aside = useRef<HTMLElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const folded = foldedPref && !mobile;  // phones and tablets use the slide-out menu instead
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    const media = window.matchMedia('(max-width: 1023px)');
    const change = () => { setMobile(media.matches); if (!media.matches) setOpen(false); };
    media.addEventListener('change', change); return () => media.removeEventListener('change', change);
  }, []);
  useEffect(() => { if (aside.current) aside.current.inert = mobile && !open; }, [mobile, open]);
  useEffect(() => {
    if (!open || !mobile) return;
    const node = aside.current;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    node?.querySelector<HTMLButtonElement>('button')?.focus();
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setOpen(false); return; }
      if (event.key === 'Tab' && node) {
        const focusable = Array.from(node.querySelectorAll<HTMLElement>('a, button, [tabindex="0"]'));
        const first = focusable[0], last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
      }
    };
    window.addEventListener('keydown', key);
    return () => { document.body.style.overflow = previousOverflow; window.removeEventListener('keydown', key); opener.current?.focus(); };
  }, [open, mobile]);
  return <>
    <div className="mobile-header"><Brand to={practice ? '/trade' : '/dashboard'} /><button ref={opener} className="icon-button" type="button" aria-label="Open workspace navigation" aria-expanded={open} aria-controls="workspace-navigation" onClick={() => setOpen(true)}><MenuIcon size={21} /></button></div>
    {mobile && open && <div className="sidebar-backdrop" onClick={() => setOpen(false)} aria-hidden="true" />}
    <aside ref={aside} className={'app-sidebar' + (open ? ' open' : '') + (folded ? ' collapsed' : '')} aria-label="Workspace navigation" aria-hidden={mobile && !open ? true : undefined}>
      <div className="sidebar-brand flex items-center justify-between"><Brand to={practice ? '/trade' : '/dashboard'} compact={folded} />
        {mobile ? <button type="button" className="icon-button" onClick={() => setOpen(false)} aria-label="Close workspace navigation"><XIcon size={19} /></button>
          : <button type="button" className="icon-button" onClick={toggleFolded} aria-label={folded ? 'Open the sidebar' : 'Close the sidebar'} title={folded ? 'Open the sidebar' : 'Close the sidebar'}>{folded ? <PanelLeftOpenIcon size={19} /> : <PanelLeftCloseIcon size={19} />}</button>}</div>
      <Link to="/settings?tab=general" className="workspace-switch"><span className="workspace-avatar"><PanelLeftCloseIcon size={16} /></span><div className="min-w-0"><b className="block truncate">{profile.workspaceName}</b><small>Owner workspace</small></div><ChevronDownIcon size={14} className="ml-auto shrink-0" /></Link>
      <nav className="sidebar-nav" id="workspace-navigation">{practice ? <>
        <div className="nav-group"><p className="nav-group-label">Your practice</p>{NAV_GROUPS[0].links.filter(link => ["/auto-trade","/model-training","/trading-flow"].includes(link.to)).map(({to,label,icon:Icon}) => <NavLink key={to} to={to} className="nav-item"><Icon size={18}/><span className="side-text">{label}</span></NavLink>)}
          <NavLink to="/trade" className="nav-item" title={folded ? 'Practice home' : undefined}><WalletIcon size={18} /><span className="side-text">Practice home</span></NavLink>
          <Link to="/trade#practice-guide" className="nav-item" title={folded ? 'Learn the basics' : undefined} onClick={() => setOpen(false)}><BookOpenIcon size={18} /><span className="side-text">Learn the basics</span></Link>
          <Link to="/trade#practice-results" className="nav-item" title={folded ? 'My results' : undefined} onClick={() => setOpen(false)}><HistoryIcon size={18} /><span className="side-text">My results</span></Link>
        </div>
        <div className="practice-sidebar-note side-text">A place to learn with play money, at your own pace.</div>
        {folded ? <Link to="/trade?view=advanced" className="nav-item" aria-label="Advanced tools" title="Advanced tools"><SlidersHorizontalIcon size={18} /></Link> : <details className="practice-nav-more"><summary>Advanced tools</summary><Link to="/trade?view=advanced" className="nav-item"><SlidersHorizontalIcon size={17} /><span>Detailed trading controls</span></Link>{NAV_GROUPS.map(group => <div className="nav-group" key={group.title}>{group.links.filter(link => link.to !== '/trade').map(({to, label, icon: Icon}) => <NavLink to={to} key={to} className="nav-item"><Icon size={17} /><span className="side-text">{label}</span></NavLink>)}</div>)}</details>}
      </> : NAV_GROUPS.map(group => <div className="nav-group" key={group.title}><p className="nav-group-label">{group.title}</p>{group.links.map(({ to, label, icon: Icon }) => <NavLink to={to} key={to} title={folded ? label : undefined} aria-label={folded ? label : undefined} className={({ isActive }) => 'nav-item' + (isActive ? ' active' : '')}><Icon size={17} strokeWidth={1.7} /><span className="side-text">{label}</span></NavLink>)}</div>)}</nav>
      {practice ? <div className="sidebar-bottom"><div className="sidebar-market"><ShieldCheckIcon size={16} /><span className="side-text">Play money only</span></div><p className="side-text mt-2 text-xs" style={{color:'rgb(var(--side-muted))'}}>No deposit needed to practise.</p></div> : <div className="sidebar-bottom"><Link to="/billing" className="sidebar-plan" title={folded ? 'Your early access: plans & pricing' : undefined} aria-label={folded ? 'Plans & pricing' : undefined}><CrownIcon size={20} style={{ color: 'rgb(var(--side-accent))' }} /><div className="side-text"><b className="font-medium">Your early access</b><small>Explore plans & pricing</small></div></Link>
        <p className="sidebar-market" title={folded ? `${status.open ? 'Market open' : 'Market closed'} · ${status.detail}` : undefined}><RadioIcon size={13} className={status.open ? 'text-up' : ''} /><span className="side-text">{status.open ? 'Market open' : 'Market closed'}</span><span className="side-text ml-auto">3 pairs</span></p><p className="side-text mt-1 text-xs" style={{ color: 'rgb(var(--side-muted))' }}>{status.detail}</p>
      </div>}
    </aside>
  </>;
}
