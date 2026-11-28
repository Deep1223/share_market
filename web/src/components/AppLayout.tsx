import { Link, Outlet, useLocation } from 'react-router-dom';
import { useWorkspaceTheme } from '../contexts/ThemeContext';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';
export function AppLayout() {
  useWorkspaceTheme();  // the owner's saved theme here; the website and sign-in page stay light
  const {pathname, search} = useLocation();
  const practice = ['/auto-trade', '/model-training', '/trading-flow'].includes(pathname) || pathname === '/trade' && new URLSearchParams(search).get('view') !== 'advanced' && new URLSearchParams(search).get('tab') !== 'broker';
  return <div className="workspace">
    <a href="#workspace-content" className="skip-link">Skip to workspace</a>
    <Sidebar />
    <div className="workspace-main"><TopBar />
      <main id="workspace-content" className="workspace-content"><Outlet />
        <footer className="workspace-footer"><span>&copy; {new Date().getFullYear()} CandleCast{!practice && ' · Three pairs. One focused workspace.'}</span><div className="flex gap-4">{practice ? <Link to="/trade#practice-guide">Learn the basics</Link> : <Link to="/help">Help center</Link>}<Link to="/privacy">Privacy</Link>{!practice && <Link to="/product-notes">Product notes</Link>}</div>{!practice && <p className="w-full text-xs">Model estimates are not guarantees. Paper trading uses virtual funds. Always check the active trading mode.</p>}</footer>
      </main>
    </div>
  </div>;
}
