import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { MenuIcon, XIcon } from 'lucide-react';
import { Brand } from './Brand';
import { useAuth } from '../contexts/AuthContext';

export function PublicLayout() {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const { status } = useAuth();
  const canJoin = !status?.signed_in && !!status?.registration_open;
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    const key = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', key); return () => window.removeEventListener('keydown', key);
  }, []);
  return <div className="public-shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <header className="public-nav"><div className="public-nav-inner">
      <Brand />
      <nav className={'public-links' + (open ? ' expanded' : '')} aria-label="Website" id="public-navigation">
        <a href="/#product" onClick={() => setOpen(false)}>Product</a><NavLink to="/pricing">Pricing</NavLink><NavLink to="/help">Resources</NavLink>
        <Link to={status?.signed_in ? '/dashboard' : '/login'} className="nav-account">{status?.signed_in ? 'Open workspace' : 'Sign in'}</Link>
      </nav>
      <div className="public-actions">
        {/* A second, quieter link only when it goes somewhere the main button does not. */}
        {canJoin && <Link to="/login" className="sign-in-link text-sm font-medium">Sign in</Link>}
        <Link to={status?.signed_in ? '/dashboard' : canJoin ? '/signup' : '/login'} className="primary-button">{status?.signed_in ? 'Open workspace' : canJoin ? 'Create account' : 'Sign in'}</Link>
        <button type="button" className="icon-button mobile-nav-toggle" aria-label={open ? 'Close navigation' : 'Open navigation'} aria-expanded={open} aria-controls="public-navigation" onClick={() => setOpen(!open)}>{open ? <XIcon size={21} /> : <MenuIcon size={21} />}</button>
      </div>
    </div></header>
    <main id="main-content"><Outlet /></main>
    <footer className="public-footer"><div className="public-container">
      <div className="footer-grid"><div className="footer-about"><Brand /><p>A focused workspace for three pairs. From your first chart to your next considered decision.</p></div>
        <nav className="footer-links" aria-label="Product links"><h3>Product</h3><Link to="/dashboard">Workspace</Link><Link to="/pricing">Pricing preview</Link><Link to="/login">Sign in</Link>{canJoin && <Link to="/signup">Create account</Link>}</nav>
        <nav className="footer-links" aria-label="Resource links"><h3>Resources</h3><Link to="/help">Help center</Link><Link to="/privacy">Privacy & data</Link><Link to="/product-notes">Product notes</Link></nav>
      </div>
      <p className="footer-fine-print">Predictions are estimates, not guarantees. Paper trading uses virtual funds. Prices are spot rates from MetaTrader 5.</p>
      <div className="footer-bottom"><span>© {new Date().getFullYear()} CandleCast. A clearer perspective.</span><span>XAU / USD · EUR / USD · GBP / USD</span></div>
    </div></footer>
  </div>;
}
