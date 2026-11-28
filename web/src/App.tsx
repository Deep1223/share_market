import { lazy, Suspense, useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Toaster } from 'sonner';
import { MotionConfig } from 'framer-motion';
import { MarketProvider } from './contexts/MarketContext';
import { PreferencesProvider } from './contexts/PreferencesContext';
import { ThemeProvider, useTheme } from './contexts/ThemeContext';
import { AuthProvider } from './contexts/AuthContext';
import { ProfileProvider } from './contexts/ProfileContext';
import { ConfirmProvider } from './components/ConfirmDialog';
import { AppLayout } from './components/AppLayout';
import { AuthGate } from './components/AuthGate';
import { AppearanceDialog } from './components/Appearance';
import { PublicLayout } from './components/PublicLayout';
import { Landing } from './pages/Landing';
import { Login, Signup } from './pages/Login';

const AIAnalyst = lazy(() => import('./pages/AIAnalyst').then(module => ({ default: module.AIAnalyst })));
const FinalPrediction = lazy(() => import('./pages/FinalPrediction').then(module => ({ default: module.FinalPrediction })));
const HowItWorks = lazy(() => import('./pages/HowItWorks').then(module => ({ default: module.HowItWorks })));
const Monitor = lazy(() => import('./pages/Monitor').then(module => ({ default: module.Monitor })));
const Overview = lazy(() => import('./pages/Overview').then(module => ({ default: module.Overview })));
const PairMoves = lazy(() => import('./pages/PairMoves').then(module => ({ default: module.PairMoves })));
const PaperTrading = lazy(() => import('./pages/PaperTrading').then(module => ({ default: module.PaperTrading })));
const Predict = lazy(() => import('./pages/Predict').then(module => ({ default: module.Predict })));
const Scores = lazy(() => import('./pages/Scores').then(module => ({ default: module.Scores })));
const Research = lazy(() => import('./pages/Research').then(module => ({ default: module.Research })));
const PredictionData = lazy(() => import('./pages/PredictionData').then(module => ({ default: module.PredictionData })));
const Settings = lazy(() => import('./pages/Settings').then(module => ({ default: module.Settings })));
const Storage = lazy(() => import('./pages/Storage').then(module => ({ default: module.Storage })));
const Pricing = lazy(() => import('./pages/Pricing').then(module => ({ default: module.Pricing })));
const Help = lazy(() => import('./pages/Help').then(module => ({ default: module.Help })));
const ProductNotes = lazy(() => import('./pages/ProductNotes').then(module => ({ default: module.ProductNotes })));
const Billing = lazy(() => import('./pages/Billing').then(module => ({ default: module.Billing })));
const NotFound = lazy(() => import('./pages/NotFound').then(module => ({ default: module.NotFound })));
const AutoTrading = lazy(() => import('./pages/AutoTrading').then(module => ({ default: module.AutoTrading })));
const AutoTraining = lazy(() => import('./pages/AutoTraining').then(module => ({ default: module.AutoTraining })));
const TradingFlow = lazy(() => import('./pages/TradingFlow').then(module => ({ default: module.TradingFlow })));

const TITLES: Record<string, string> = { '/': 'A clearer perspective', '/dashboard': 'Dashboard', '/login': 'Sign in', '/signup': 'Create account', '/pricing': 'Pricing', '/help': 'Help center', '/privacy': 'Privacy & data', '/product-notes': 'Product notes', '/prediction': 'Final Prediction', '/ai': 'AI Analyst', '/trade': 'Paper trading', '/chart': 'Chart workspace', '/pairs': 'Pair Moves', '/scores': 'Scores', '/monitor': 'Health Monitor', '/storage': 'Storage', '/settings': 'Settings', '/how': 'Workflow guide', '/billing': 'Plan & billing' };
function PageMeta() {
  const { pathname, hash } = useLocation();
  useEffect(() => {
    Object.assign(TITLES, {'/auto-trade': 'Automatic practice', '/model-training': 'Train & test', '/trading-flow': 'How money moves'});
    document.title = (pathname === '/prediction-data' ? 'Prediction Data' : pathname === '/research' ? 'Prediction Lab' : TITLES[pathname] || 'Page not found') + ' \u00b7 CandleCast';
    if (hash) requestAnimationFrame(() => document.getElementById(hash.slice(1))?.scrollIntoView());
    else window.scrollTo({ top: 0, behavior: 'instant' });
  }, [pathname, hash]);
  return null;
}
function Experience() {
  const { appearance, resolvedMode } = useTheme();
  return <MotionConfig reducedMotion={appearance.reduceMotion ? 'always' : 'user'}>
    <PageMeta />
    <Suspense fallback={<div className="flex min-h-[60vh] items-center justify-center text-sm text-muted" role="status">Loading your view...</div>}>
    <Routes>
      <Route element={<PublicLayout />}><Route path="/" element={<Landing />} /><Route path="/pricing" element={<Pricing />} /><Route path="/help" element={<Help />} /><Route path="/privacy" element={<ProductNotes privacy />} /><Route path="/product-notes" element={<ProductNotes />} /><Route path="*" element={<NotFound />} /></Route>
      <Route path="/login" element={<Login />} />
      <Route path="/signup" element={<Signup />} />
      <Route element={<AuthGate><PreferencesProvider><MarketProvider><AppLayout /></MarketProvider></PreferencesProvider></AuthGate>}>
        <Route path="/research" element={<Research />} />
        <Route path="/auto-trade" element={<AutoTrading />} />
        <Route path="/model-training" element={<AutoTraining />} />
        <Route path="/trading-flow" element={<TradingFlow />} />
        <Route path="/prediction-data" element={<PredictionData />} />
        <Route path="/dashboard" element={<Overview />} /><Route path="/prediction" element={<FinalPrediction />} /><Route path="/ai" element={<AIAnalyst />} /><Route path="/trade" element={<PaperTrading />} /><Route path="/chart" element={<Predict />} /><Route path="/pairs" element={<PairMoves />} /><Route path="/scores" element={<Scores />} /><Route path="/monitor" element={<Monitor />} /><Route path="/storage" element={<Storage />} /><Route path="/settings" element={<Settings />} /><Route path="/how" element={<HowItWorks />} /><Route path="/billing" element={<Billing />} />
        <Route path="/trikal" element={<Navigate to="/prediction" replace />} /><Route path="/world" element={<Navigate to="/pairs" replace />} /><Route path="/krishna" element={<Navigate to="/monitor" replace />} />
        {['news', 'teacher', 'keys', 'data', 'backtest'].map(path => <Route key={path} path={'/' + path} element={<Navigate to="/dashboard" replace />} />)}
      </Route>
    </Routes>
    </Suspense>
    <AppearanceDialog />
    <Toaster theme={resolvedMode === 'dark' ? 'dark' : 'light'} position="bottom-right" richColors toastOptions={{ style: { fontFamily: 'Inter, system-ui, sans-serif' } }} />
  </MotionConfig>;
}
export function App() {
  return <BrowserRouter><ThemeProvider><ProfileProvider><AuthProvider><ConfirmProvider><Experience /></ConfirmProvider></AuthProvider></ProfileProvider></ThemeProvider></BrowserRouter>;
}
