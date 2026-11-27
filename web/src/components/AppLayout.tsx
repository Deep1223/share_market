import { Link, Outlet } from 'react-router-dom';
import { useWorkspaceTheme } from '../contexts/ThemeContext';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';
export function AppLayout() {
  useWorkspaceTheme();  // the owner's saved theme here; the website and sign-in page stay light
  return <div className="workspace">
    <a href="#workspace-content" className="skip-link">Skip to workspace</a>
    <Sidebar />
    <div className="workspace-main"><TopBar />
      <main id="workspace-content" className="workspace-content"><Outlet />
        <footer className="workspace-footer"><span>&copy; {new Date().getFullYear()} CandleCast &middot; Three pairs. One focused workspace.</span><div className="flex gap-4"><Link to="/help">Help center</Link><Link to="/privacy">Privacy</Link><Link to="/product-notes">Product notes</Link></div><p className="w-full text-xs">Model estimates are not guarantees. Paper trading uses virtual funds. Always check the active trading mode.</p></footer>
      </main>
    </div>
  </div>;
}
