import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CandlestickChartIcon, PaletteIcon, SearchIcon } from 'lucide-react';
import { NAV_GROUPS } from '../data/navigation';
import { FOCUS } from '../data/instruments';
import { useTheme } from '../contexts/ThemeContext';
import { Dialog } from './Dialog';

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const { openAppearance } = useTheme();
  const commands = [
    ...NAV_GROUPS.flatMap(g => g.links.map(link => ({ ...link, group: g.title, action: () => navigate(link.to) }))),
    ...FOCUS.map(symbol => ({ label: symbol.slice(0, 3) + ' / ' + symbol.slice(3), icon: CandlestickChartIcon, keywords: symbol + ' pair gold euro pound', group: 'Pairs', action: () => navigate('/chart?symbol=' + symbol) })),
    { label: 'Customize appearance', icon: PaletteIcon, keywords: 'theme light dark color', group: 'Preferences', action: () => window.setTimeout(openAppearance, 0) },
  ];
  const filtered = commands.filter(item => (item.label + item.keywords).toLowerCase().replace(/[\s/]/g, '').includes(query.toLowerCase().replace(/[\s/]/g, '')));
  useEffect(() => { if (open) { setQuery(''); setIndex(0); const id = setTimeout(() => input.current?.focus(), 0); return () => clearTimeout(id); } }, [open]);
  useEffect(() => { document.getElementById('command-' + index)?.scrollIntoView({ block: 'nearest' }); }, [index]);
  const choose = (at: number) => { const command = filtered[at]; if (command) { onClose(); command.action(); } };
  return <Dialog open={open} onClose={onClose} title="Find your next step" description="Search pages, pairs and settings.">
    <div className="command-search"><SearchIcon size={20} /><input ref={input} placeholder="Search your workspace…" aria-label="Search your workspace" role="combobox" aria-expanded="true" aria-controls="command-results" aria-activedescendant={filtered[index] ? 'command-' + index : undefined}
      value={query} onChange={e => { setQuery(e.target.value); setIndex(0); }} onKeyDown={e => {
        if (e.key === 'ArrowDown') { e.preventDefault(); setIndex(i => filtered.length ? (i + 1) % filtered.length : 0); }
        if (e.key === 'ArrowUp') { e.preventDefault(); setIndex(i => filtered.length ? (i + filtered.length - 1) % filtered.length : 0); }
        if (e.key === 'Enter') { e.preventDefault(); choose(index); }
      }} /></div>
    <div className="command-results" id="command-results" role="listbox" aria-label="Search results">{filtered.length ? filtered.map((item, i) => <button id={'command-' + i} key={item.label} type="button" role="option" aria-selected={i === index} tabIndex={-1} className={'command-result' + (i === index ? ' active' : '')} onClick={() => choose(i)} onMouseMove={() => setIndex(i)}><item.icon size={18} />{item.label}<small>{item.group}</small></button>) : <p className="p-8 text-center text-sm text-muted">No matches. Try “chart”, “gold” or “theme”.</p>}</div>
    <div className="border-t border-line px-6 py-3 text-xs text-muted">↑ ↓ to navigate · Enter to open · Esc to close</div>
  </Dialog>;
}
