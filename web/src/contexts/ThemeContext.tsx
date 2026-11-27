import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useState, type ReactNode } from 'react';

export const ACCENTS = [
  { id: 'default', name: 'Default', light: '87 85 217', dark: '155 153 255', hex: '#5755d9' },
  { id: 'indigo', name: 'Indigo', light: '69 81 196', dark: '146 160 255', hex: '#4551c4' },
  { id: 'violet', name: 'Violet', light: '137 57 189', dark: '207 153 255', hex: '#8939bd' },
  { id: 'purple', name: 'Purple', light: '112 65 197', dark: '183 155 255', hex: '#7041c5' },
  { id: 'blue', name: 'Blue', light: '29 104 193', dark: '116 185 255', hex: '#1d68c1' },
  { id: 'pink', name: 'Pink', light: '183 47 117', dark: '249 154 199', hex: '#b72f75' },
  { id: 'orange', name: 'Orange', light: '177 77 17', dark: '255 176 112', hex: '#b14d11' },
  { id: 'teal', name: 'Teal', light: '10 116 122', dark: '86 211 213', hex: '#0a747a' },
  { id: 'bronze', name: 'Bronze', light: '136 94 76', dark: '207 173 152', hex: '#885e4c' },
  { id: 'mint', name: 'Mint', light: '25 120 91', dark: '109 219 171', hex: '#19785b' },
  { id: 'graphite', name: 'Graphite', light: '85 94 113', dark: '179 189 207', hex: '#555e71' },
  { id: 'midnight', name: 'Midnight', light: '49 59 133', dark: '155 166 245', hex: '#313b85' },
  { id: 'ocean', name: 'Ocean', light: '12 110 106', dark: '93 213 201', hex: '#0c6e6a' },
  { id: 'burgundy', name: 'Burgundy', light: '155 34 72', dark: '243 153 182', hex: '#9b2248' },
  { id: 'copper', name: 'Copper', light: '150 94 16', dark: '239 190 106', hex: '#965e10' },
  { id: 'pine', name: 'Pine', light: '65 104 40', dark: '162 201 123', hex: '#416828' },
  { id: 'royal-blue', name: 'Royal Blue', light: '25 72 137', dark: '133 181 245', hex: '#194889' },
] as const;

export type ThemeMode = 'light' | 'dark' | 'semi-dark' | 'system';
export type Appearance = { mode: ThemeMode; accent: string; density: 'comfortable' | 'compact'; reduceMotion: boolean };
const DEFAULT: Appearance = { mode: 'light', accent: 'default', density: 'comfortable', reduceMotion: false };
const KEY = 'candlecast:appearance';
function read(): Appearance {
  try {
    const value = JSON.parse(localStorage.getItem(KEY) || '{}');
    return {
      mode: ['light', 'dark', 'semi-dark', 'system'].includes(value.mode) ? value.mode : DEFAULT.mode,
      accent: ACCENTS.some(a => a.id === value.accent) ? value.accent : DEFAULT.accent,
      density: value.density === 'compact' ? 'compact' : 'comfortable', reduceMotion: value.reduceMotion === true,
    };
  } catch { return DEFAULT; }
}
type ThemeState = {
  appearance: Appearance; resolvedMode: 'light' | 'dark' | 'semi-dark';
  update: (change: Partial<Appearance>) => void; reset: () => void;
  panelOpen: boolean; openAppearance: () => void; closeAppearance: () => void;
  setWorkspace: (inside: boolean) => void;
};
const ThemeContext = createContext<ThemeState | null>(null);

/** The website and the sign-in page always show the default light theme. Inside the workspace (after signing in)
 *  the owner's own appearance shows: it is saved in this browser's localStorage, so it is there again after signing
 *  out and back in. The public pages never write to it. */
export function ThemeProvider({ children }: { children: ReactNode }) {
  const [appearance, setAppearance] = useState(read);
  const [systemDark, setSystemDark] = useState(() => window.matchMedia('(prefers-color-scheme: dark)').matches);
  const [panelOpen, setPanelOpen] = useState(false);
  const [workspace, setWorkspace] = useState(false);
  // Shown now: the saved appearance inside the workspace, the default outside it (motion stays the owner's choice)
  const shown: Appearance = workspace ? appearance : { ...DEFAULT, reduceMotion: appearance.reduceMotion };
  const resolvedMode = shown.mode === 'system' ? (systemDark ? 'dark' : 'light') : shown.mode;
  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => setSystemDark(mq.matches);
    const onStorage = (event: StorageEvent) => { if (event.key === KEY) setAppearance(read()); };
    mq.addEventListener('change', onChange); window.addEventListener('storage', onStorage);
    return () => { mq.removeEventListener('change', onChange); window.removeEventListener('storage', onStorage); };
  }, []);
  useLayoutEffect(() => {
    const root = document.documentElement;
    const accent = ACCENTS.find(a => a.id === shown.accent) || ACCENTS[0];
    root.dataset.theme = resolvedMode; root.dataset.density = shown.density;
    root.dataset.motion = shown.reduceMotion ? 'reduced' : 'full';
    root.style.setProperty('--accent', resolvedMode === 'dark' ? accent.dark : accent.light);
    root.style.setProperty('--primary', accent.light);
    root.style.setProperty('--side-accent', resolvedMode === 'light' ? accent.light : accent.dark);
    root.style.colorScheme = resolvedMode === 'dark' ? 'dark' : 'light';
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', resolvedMode === 'dark' ? '#10131c' : '#f7f8fc');
  }, [shown.accent, shown.density, shown.reduceMotion, resolvedMode]);
  useEffect(() => {  // only the owner's own choice is saved, never the public pages' default
    try { localStorage.setItem(KEY, JSON.stringify(appearance)); } catch { /* Some browsers disable storage. */ }
  }, [appearance]);
  const update = useCallback((change: Partial<Appearance>) => setAppearance(prev => ({ ...prev, ...change })), []);
  const reset = useCallback(() => setAppearance(DEFAULT), []);
  const openAppearance = useCallback(() => setPanelOpen(true), []);
  const closeAppearance = useCallback(() => setPanelOpen(false), []);
  const value = useMemo(() => ({ appearance, resolvedMode, update, reset, panelOpen, openAppearance, closeAppearance, setWorkspace }),
    [appearance, resolvedMode, update, reset, panelOpen, openAppearance, closeAppearance]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}
export function useTheme() {
  const context = useContext(ThemeContext);
  if (!context) throw new Error('useTheme must be used within ThemeProvider');
  return context;
}

/** For the workspace's layout: while it is on screen the owner's saved appearance shows; once it is gone (signed
 *  out, back on the website) the default light theme does. */
export function useWorkspaceTheme() {
  const { setWorkspace } = useTheme();
  useLayoutEffect(() => {
    setWorkspace(true);
    return () => setWorkspace(false);
  }, [setWorkspace]);
}
