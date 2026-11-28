import { BotIcon, ChartNoAxesCombinedIcon, CreditCardIcon, DatabaseIcon, FlaskConicalIcon, HeartPulseIcon, LayoutDashboardIcon, LayersIcon, SettingsIcon, TargetIcon, WalletIcon, BookOpenIcon, type LucideIcon } from 'lucide-react';
export const NAV_GROUPS: { title: string; links: { to: string; label: string; icon: LucideIcon; keywords: string }[] }[] = [
  { title: 'Workspace', links: [
    { to: '/auto-trade', label: 'Automatic practice', icon: WalletIcon, keywords: 'auto trading stocks kotak virtual money split' },
    { to: '/model-training', label: 'Train & test', icon: FlaskConicalIcon, keywords: 'past date backtest train replay model' },
    { to: '/trading-flow', label: 'How money moves', icon: LayersIcon, keywords: 'flow tree allocation decision' },
    { to: '/dashboard', label: 'Overview', icon: LayoutDashboardIcon, keywords: 'home dashboard summary' },
    { to: '/prediction', label: 'Final Prediction', icon: TargetIcon, keywords: 'daily calls signals' },
    { to: '/chart', label: 'Chart workspace', icon: ChartNoAxesCombinedIcon, keywords: 'candles model technical' },
    { to: '/prediction-data', label: 'Prediction Data', icon: DatabaseIcon, keywords: 'saved forecasts archive historical local storage mongodb capacity' },
    { to: '/pairs', label: 'Pair Moves', icon: LayersIcon, keywords: 'context model' },
    { to: '/ai', label: 'AI Analyst', icon: BotIcon, keywords: 'prompt paste research' },
    { to: '/trade', label: 'Practice home', icon: WalletIcon, keywords: 'paper trading positions broker beginner learn play money' },
    { to: '/scores', label: 'Scorecards', icon: ChartNoAxesCombinedIcon, keywords: 'results accuracy history' },
    { to: '/research', label: 'Prediction Lab', icon: FlaskConicalIcon, keywords: 'research experiments calibration forecasts model comparison' },
  ] },
  { title: 'Manage', links: [
    { to: '/monitor', label: 'Health Monitor', icon: HeartPulseIcon, keywords: 'status health errors' },
    { to: '/storage', label: 'Data & storage', icon: DatabaseIcon, keywords: 'cloud backup' },
    { to: '/billing', label: 'Plan & billing', icon: CreditCardIcon, keywords: 'pricing subscription draft' },
    { to: '/settings', label: 'Settings', icon: SettingsIcon, keywords: 'appearance theme password account security broker' },
  ] },
  { title: 'Resources', links: [
    { to: '/help', label: 'Help center', icon: BookOpenIcon, keywords: 'support guide questions' },
  ] },
];
