import { useId } from 'react';
import { CheckIcon, LayoutDashboardIcon, MoonIcon, MonitorIcon, PaletteIcon, RotateCcwIcon, SunIcon } from 'lucide-react';
import { ACCENTS, useTheme, type ThemeMode } from '../contexts/ThemeContext';
import { Dialog } from './Dialog';

const MODES = [
  { id: 'light', name: 'Light', icon: SunIcon }, { id: 'dark', name: 'Dark', icon: MoonIcon },
  { id: 'semi-dark', name: 'Semi dark', icon: LayoutDashboardIcon },
] as const;
export function AppearanceControls() {
  const { appearance, update, reset } = useTheme();
  const id = useId();
  return <>
    <div className="appearance-grid">
      <section className="appearance-modes" aria-labelledby={id + '-mode'}>
        <h3 id={id + '-mode'} className="overline">Display mode</h3>
        <div className="mode-options" role="group" aria-label="Display mode">
          {MODES.map(({ id, name, icon: Icon }) => <button key={id} type="button"
            className={'theme-choice' + (appearance.mode === id ? ' selected' : '')}
            aria-label={name} aria-pressed={appearance.mode === id} onClick={() => update({ mode: id as ThemeMode })}>
            <span className={'theme-preview preview-' + id} aria-hidden="true">
              <span className="preview-sidebar"><LayoutDashboardIcon size={12} /><span /><span /></span>
              <span className="preview-content"><b>Dashboard</b><span className="preview-line" /><span className="preview-cards"><i /><i /></span><span className="preview-button" /></span>
            </span>
            <span className="flex items-center gap-2"><Icon size={16} />{name}{appearance.mode === id && <CheckIcon size={17} className="ml-auto text-accent" />}</span>
          </button>)}
          <button type="button" onClick={() => update({ mode: 'system' })} aria-pressed={appearance.mode === 'system'}
            className={'system-mode' + (appearance.mode === 'system' ? ' selected' : '')}>
            <MonitorIcon size={17} /> Match device {appearance.mode === 'system' && <CheckIcon size={17} className="ml-auto" />}
          </button>
        </div>
      </section>
      <section className="appearance-colors" aria-labelledby={id + '-accent'}>
        <h3 id={id + '-accent'} className="overline">Accent color</h3>
        <div className="color-options" role="group" aria-label="Accent color">
          {ACCENTS.map(color => <button key={color.id} type="button" aria-pressed={appearance.accent === color.id}
            className={'color-choice' + (appearance.accent === color.id ? ' selected' : '')} onClick={() => update({ accent: color.id })}>
            <span className="color-swatch" style={{ background: color.hex }} aria-hidden="true">{appearance.accent === color.id && <CheckIcon size={15} />}</span>{color.name}
          </button>)}
        </div>
        <div className="appearance-extra">
          <div><h4>Workspace density</h4><p>A little more room, or a little more detail.</p></div>
          <div className="segmented" role="group" aria-label="Workspace density">
            {(['comfortable', 'compact'] as const).map(density => <button type="button" key={density}
              aria-pressed={appearance.density === density} onClick={() => update({ density })}>{density === 'comfortable' ? 'Comfortable' : 'Compact'}</button>)}
          </div>
        </div>
        <label className="motion-option"><span><b>Reduce motion</b><small>Keep transitions and animations minimal.</small></span>
          <input type="checkbox" role="switch" checked={appearance.reduceMotion} onChange={e => update({ reduceMotion: e.target.checked })} /></label>
      </section>
    </div>
    <footer className="appearance-footer"><span><CheckIcon size={16} /> Saved automatically on this device</span>
      <button type="button" className="text-button" onClick={reset}><RotateCcwIcon size={15} /> Reset defaults</button>
    </footer>
  </>;
}
export function AppearanceDialog() {
  const { panelOpen, closeAppearance } = useTheme();
  return <Dialog open={panelOpen} onClose={closeAppearance} title="Make it feel like yours."
    description="Choose your display mode, accent color and workspace density." wide><AppearanceControls /></Dialog>;
}
export function AppearanceButton({ label = false }: { label?: boolean }) {
  const { openAppearance } = useTheme();
  return <button type="button" className={label ? 'secondary-button' : 'icon-button'} onClick={openAppearance} aria-label="Customize appearance" title="Appearance">
    <PaletteIcon size={19} />{label && 'Appearance'}
  </button>;
}
