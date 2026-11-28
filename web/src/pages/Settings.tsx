import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { CableIcon, KeyRoundIcon, PaletteIcon, SettingsIcon, ShieldCheckIcon, UserRoundIcon } from 'lucide-react';
import { toast } from 'sonner';
import { ErrorNote, PageTitle, Panel } from '../components/Bits';
import { usePoll } from '../hooks/usePoll';
import { SIGNED_OUT } from '../utils/api';
import { changePassword, fetchAuth, logoutEverywhere, totpConfirm, totpDisable, totpStart, type AuthStatus } from '../utils/auth';
import {
  connectBroker, disconnectBroker, fetchBroker, saveBrokerSettings, testBroker,
  type BrokerTest, type BrokerView } from
'../utils/broker';
import { formatRupees } from '../utils/format';
import { fetchKotak, forgetKotak, saveKotak, testKotak, type KotakIn, type KotakTest } from '../utils/kotak';
import { AppearanceControls } from '../components/Appearance';
import { useProfile } from '../contexts/ProfileContext';
import { useConfirm } from '../components/ConfirmDialog';

const field = 'rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink outline-none focus:border-accent';
const button = 'rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-canvas hover:bg-accent/90 disabled:opacity-50';
const ghost = 'rounded-lg border border-line px-3 py-2 text-sm text-ink hover:bg-raised disabled:opacity-50';

export function Settings() {
  const [params, setParams] = useSearchParams();
  const current = params.get('tab') || 'general';
  const tab = ['general', 'appearance', 'security', 'broker'].includes(current) ? current : 'general';
  return (
    <div className="flex flex-col gap-6">
      <PageTitle icon={SettingsIcon} title="Settings">
        Make this workspace yours. Manage your preferences, appearance and account security.
      </PageTitle>
      <nav className="settings-tabs" aria-label="Settings sections">
        {[{ id: 'general', label: 'General', icon: UserRoundIcon }, { id: 'appearance', label: 'Appearance', icon: PaletteIcon },
          { id: 'security', label: 'Security', icon: ShieldCheckIcon }, { id: 'broker', label: 'Broker connection', icon: CableIcon }].map(({ id, label, icon: Icon }) =>
          <button type="button" key={id} className={'settings-tab' + (tab === id ? ' active' : '')} aria-current={tab === id ? 'page' : undefined} onClick={() => setParams({ tab: id }, { replace: true })}><Icon size={17} />{label}</button>)}
      </nav>
      {tab === 'general' && <GeneralSettings />}
      {tab === 'appearance' && <section className="overflow-hidden rounded-xl border border-line bg-surface" aria-label="Appearance settings"><div className="border-b border-line p-6"><h2 className="text-lg font-semibold">Make it feel like yours.</h2><p className="mt-1 text-sm text-muted">Choose your colors and layout. They apply to your workspace, are saved on this device and are still there after you sign out and back in. The website and sign-in page stay light.</p></div><AppearanceControls /></section>}
      {tab === 'security' && <SecurityPanel />}
      {tab === 'broker' && <KotakPanel />}
      {tab === 'broker' && <BrokerPanel />}
      {tab === 'general' &&
      <Panel id="more-title" title="Other settings">
        <ul className="mt-3 flex flex-col gap-2 text-sm text-muted">
          <li><Link to="/trade" className="text-accent hover:underline">Trading desk</Link> — paper account, position sizes and risk limits.</li>
          <li><Link to="/storage" className="text-accent hover:underline">Data & storage</Link> — backups, storage usage and alerts.</li>
          <li><Link to="/billing" className="text-accent hover:underline">Plan & billing</Link> — early access and draft plan preferences.</li>
        </ul>
      </Panel>}
    </div>);

}

function GeneralSettings() {
  const { profile, save } = useProfile();
  const [name, setName] = useState(profile.displayName);
  const [workspace, setWorkspace] = useState(profile.workspaceName);
  return <Panel id="profile-title" title="Your profile" icon={UserRoundIcon} aside={<span className="tag">Workspace owner</span>}>
    <p className="mt-2 text-sm text-muted">Personalize how your workspace looks on this browser.</p>
    <form className="profile-form mt-6" onSubmit={event => {
      event.preventDefault(); if (!name.trim() || !workspace.trim()) return;
      save({ displayName: name.trim(), workspaceName: workspace.trim() }); toast.success('Profile preferences saved on this device.');
    }}>
      <label className="form-field">Display name<input value={name} maxLength={40} required onChange={e => setName(e.target.value)} autoComplete="nickname" /></label>
      <label className="form-field">Workspace name<input value={workspace} maxLength={40} required onChange={e => setWorkspace(e.target.value)} /><small>This label appears in your sidebar. It does not change the account owner.</small></label>
      <div className="rounded-lg border border-line bg-canvas p-4 text-sm"><p className="font-medium">Prediction universe</p><p className="mt-2 text-muted">XAU / USD · EUR / USD · GBP / USD</p><p className="mt-2 text-xs text-muted">Your charts and model calls stay focused on these three pairs.</p></div>
      <button type="submit" className="primary-button self-start" disabled={!name.trim() || !workspace.trim()}>Save preferences</button>
    </form>
  </Panel>;
}

function SecurityPanel() {
  const confirm = useConfirm();
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const reload = () => fetchAuth().then(setStatus).catch(() => undefined);
  useEffect(() => {reload();}, []);
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [setup, setSetup] = useState<{key: string;uri: string;} | null>(null);
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');

  const run = async (what: () => Promise<unknown>, done: string, after?: () => void) => {
    try {
      await what();
      toast.success(done);
      after?.();
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Not done');
    }
  };

  return (
    <Panel id="security-title" icon={ShieldCheckIcon} title="Sign-in and security">
      {status?.user && <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-line bg-canvas px-4 py-3 text-sm">
        <span className="font-medium text-ink">{status.user.name}</span>
        <span className="text-muted">{status.user.email}</span>
        <span className="tag ml-auto capitalize">{status.user.role}</span>
      </div>}
      <form
        className="mt-3 flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          run(() => changePassword(current, next), 'Password changed: every other session is signed out', () => {setCurrent('');setNext('');});
        }}>

        <h3 className="text-sm font-medium text-ink">Change password</h3>
        <input type="password" autoComplete="current-password" placeholder="Current password" value={current} onChange={(e) => setCurrent(e.target.value)} className={field} />
        <input type="password" autoComplete="new-password" placeholder="New password (8+ characters)" value={next} onChange={(e) => setNext(e.target.value)} className={field} />
        <button type="submit" disabled={!current || next.length < 8} className={`${button} self-start`}>Change password</button>
      </form>

      <div className="mt-6 border-t border-line pt-4">
        <h3 className="flex items-center gap-2 text-sm font-medium text-ink">
          <KeyRoundIcon className="h-4 w-4 text-accent" aria-hidden="true" /> Authenticator code (2-step sign-in)
          <span className={`rounded-full px-2 py-0.5 text-xs ${status?.totp ? 'bg-up/10 text-up' : 'bg-raised text-muted'}`}>{status?.totp ? 'On' : 'Off'}</span>
        </h3>
        <p className="mt-1 text-xs leading-relaxed text-muted">
          With it on, signing in also asks the 6-digit code from Google Authenticator, Microsoft Authenticator or any
          TOTP app. Recommended once a broker is connected.
        </p>
        {!status?.totp && !setup &&
        <div className="mt-3 flex flex-wrap gap-2">
            <input type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} className={field} />
            <button type="button" disabled={!password} onClick={() => run(async () => setSetup(await totpStart(password)), 'Add the key to your authenticator app')} className={ghost}>
              Turn on
            </button>
          </div>
        }
        {setup &&
        <div className="mt-3 flex flex-col gap-2 rounded-lg bg-raised/50 p-3 text-sm">
            <p className="text-muted">In the authenticator app choose "Enter a setup key", name it CandleCast, and type this key:</p>
            <code className="select-all rounded-md bg-canvas px-3 py-2 font-mono text-base tracking-wider text-ink">{setup.key}</code>
            <p className="text-muted">Then type the 6-digit code it shows:</p>
            <div className="flex flex-wrap gap-2">
              <input inputMode="numeric" maxLength={7} placeholder="123456" value={code} onChange={(e) => setCode(e.target.value)} className={field} />
              <button type="button" disabled={code.replace(/\D/g, '').length !== 6} onClick={() => run(() => totpConfirm(code), 'Authenticator code is on', () => {setSetup(null);setCode('');setPassword('');})} className={button}>
                Confirm
              </button>
            </div>
          </div>
        }
        {status?.totp &&
        <div className="mt-3 flex flex-wrap gap-2">
            <input type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} className={field} />
            <input inputMode="numeric" maxLength={7} placeholder="Code" value={code} onChange={(e) => setCode(e.target.value)} className={`${field} w-28`} />
            <button type="button" disabled={!password || !code} onClick={() => run(() => totpDisable(password, code), 'Authenticator code is off', () => {setPassword('');setCode('');})} className={ghost}>
              Turn off
            </button>
          </div>
        }
      </div>

      <div className="mt-6 border-t border-line pt-4">
        <button
          type="button"
          onClick={async () => {
            if (await confirm({ title: 'Sign out everywhere?', message: 'Every browser signed in to this account is signed out, this one too.', confirmLabel: 'Sign out everywhere' })) {
              logoutEverywhere().finally(() => window.dispatchEvent(new Event(SIGNED_OUT)));
            }
          }}
          className={ghost}>

          Sign out everywhere
        </button>
      </div>
    </Panel>);

}

const KOTAK_EMPTY: KotakIn = { consumer_key: '', mobile_number: '', ucc: '', mpin: '', totp_secret: '' };

function KotakPanel() {
  const confirm = useConfirm();
  const [version, setVersion] = useState(0);
  const { data, error } = usePoll(fetchKotak, 30_000, [version]);
  const [form, setForm] = useState<KotakIn>(KOTAK_EMPTY);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<KotakTest | null>(null);
  const act = async (what: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try { await what(); toast.success(done); setVersion((v) => v + 1); }
    catch (err) { toast.error(err instanceof Error ? err.message : 'Not done'); }
    finally { setBusy(false); }
  };
  const test = () => act(async () => { const out = await testKotak(); setResult(out); if (!out.ok) throw new Error(out.error || 'Kotak test failed'); }, 'Kotak login works');
  const input = (key: keyof KotakIn, label: string, type = 'text') =>
    <label key={key} className="flex flex-col gap-1 text-xs text-muted">{label}
      <input type={type} autoComplete="off" value={form[key]} onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} className={field} />
    </label>;
  return (
    <Panel id="kotak-title" icon={CableIcon} title="Kotak Neo (MCX gold market data)">
      <p className="mt-2 text-xs leading-relaxed text-muted">
        Streams MCX gold depth (GOLD, GOLDM, GOLDPETAL) into the project's tick files during market hours. Market data
        only: CandleCast never places Kotak orders from here. Details are encrypted for this Windows user and kept outside
        the project, git and the cloud copy. Anyone signed in to this Windows account could use them, so keep it locked.
      </p>
      {error && <div className="mt-3"><ErrorNote>{error}</ErrorNote></div>}
      {data && !data.environment_ready && <p className="mt-3 text-sm text-down">Run setup_kotak.bat once to install the Kotak SDK environment.</p>}
      {data?.configured ?
        <div className="mt-4 flex flex-col gap-2 text-sm">
          <p><span className="text-muted">Saved for</span> <span className="text-ink">{data.ucc ?? 'unreadable'}</span> <span className="text-muted">· mobile {data.mobile_hint ?? '—'}</span></p>
          <p className="text-muted">Feed: {data.feed.state.replace(/_/g, ' ')}{data.feed.error ? ` · ${data.feed.error}` : ''}</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy || !data.environment_ready} onClick={test} className={ghost}>Test login</button>
            <button type="button" disabled={busy} onClick={async () => (await confirm({ title: 'Forget Kotak Neo?', message: 'CandleCast deletes the saved Kotak details on this laptop and stops the Kotak feed.', confirmLabel: 'Forget', danger: true })) && act(forgetKotak, 'Forgotten')} className={ghost}>Forget</button>
          </div>
        </div> :
        <form className="mt-4 grid gap-2 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); act(() => saveKotak(form), 'Saved').then(() => setForm(KOTAK_EMPTY)); }}>
          {input('consumer_key', 'Consumer key (Neo app → More → Trade API)', 'password')}
          {input('mobile_number', 'Registered mobile, e.g. +919876543210')}
          {input('ucc', 'UCC (client code)')}
          {input('mpin', 'MPIN', 'password')}
          {input('totp_secret', 'TOTP secret (the text key shown with the authenticator QR)', 'password')}
          <button type="submit" disabled={busy || Object.values(form).some((v) => !v)} className={`${button} self-end justify-self-start`}>Save</button>
        </form>}
      {result?.contracts && <div className="mt-4 rounded-lg bg-raised/50 p-3 text-sm">
        {result.contracts.map((c) => <p key={c.symbol} className="mt-1 text-muted">{c.base} → <span className="font-mono text-ink">{c.trading_symbol ?? c.symbol}</span> · token {c.token} · expires {c.expiry}</p>)}
      </div>}
    </Panel>);
}

function BrokerPanel() {
  const confirm = useConfirm();
  const [version, setVersion] = useState(0);
  const { data, error } = usePoll(fetchBroker, 60_000, [version]);
  const [host, setHost] = useState('http://127.0.0.1:5000');
  const [apikey, setApikey] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<BrokerTest | null>(null);

  const act = async (what: () => Promise<BrokerTest | BrokerView>, done: string) => {
    setBusy(true);
    try {
      const out = await what();
      if ('errors' in out && !('settings' in out)) setResult(out as BrokerTest);
      toast.success(done);
      setVersion((v) => v + 1);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Not done');
    } finally {
      setBusy(false);
    }
  };

  const st = data?.status;
  return (
    <Panel id="broker-title" icon={CableIcon} title="Broker (auto trading through OpenAlgo)">
      <p className="mt-2 text-xs leading-relaxed text-muted">
        CandleCast sends orders to <a className="text-accent hover:underline" href="https://github.com/marketcalls/openalgo" target="_blank" rel="noreferrer">OpenAlgo</a>,
        a free open-source gateway you run yourself that talks to 30+ Indian brokers (Zerodha, Dhan, Fyers, Angel One,
        Upstox…). Log in to the broker inside OpenAlgo each day, and keep OpenAlgo in <b>Analyze mode</b> to test with the
        broker's real prices and virtual money. SEBI's rules: API orders must come from the static IP your broker has
        whitelisted, so run OpenAlgo on that machine.
      </p>
      {error && <div className="mt-3"><ErrorNote>{error}</ErrorNote></div>}

      {st?.configured ?
      <div className="mt-4 flex flex-col gap-2 text-sm">
          <p>
            <span className="text-muted">OpenAlgo at</span> <span className="text-ink">{st.host}</span>{' '}
            <span className="text-muted">· key {st.key_hint}</span>
          </p>
          <p>
            {st.connected ?
          <span className={st.mode === 'live' ? 'font-semibold text-down' : 'font-semibold text-amber-400'}>
                Connected to {st.broker ?? 'the broker'} · {st.mode === 'live' ? 'LIVE: orders reach the exchange' : 'Analyze mode: orders are simulated'}
              </span> :
          <span className="text-down">{st.error}</span>}
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy} onClick={() => act(testBroker, 'Asked OpenAlgo')} className={ghost}>Test connection</button>
            <button type="button" disabled={busy} onClick={async () => (await confirm({ title: 'Disconnect OpenAlgo?', message: 'CandleCast forgets OpenAlgo’s address and API key on this laptop. You can connect again later.', confirmLabel: 'Disconnect', danger: true })) && act(disconnectBroker, 'Disconnected')} className={ghost}>
              Disconnect
            </button>
          </div>
        </div> :

      <form
        className="mt-4 flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          act(() => connectBroker(host, apikey), 'Saved; asked OpenAlgo').then(() => setApikey(''));
        }}>

          <label className="flex flex-col gap-1 text-xs text-muted">
            OpenAlgo address
            <input value={host} onChange={(e) => setHost(e.target.value)} className={field} />
          </label>
          <label className="flex flex-col gap-1 text-xs text-muted">
            OpenAlgo API key (OpenAlgo → API Key). Kept only on this laptop, never in git or the cloud copy.
            <input type="password" value={apikey} onChange={(e) => setApikey(e.target.value)} className={field} />
          </label>
          <button type="submit" disabled={busy || !apikey} className={`${button} self-start`}>Connect and test</button>
        </form>
      }

      {(result?.contracts.length ?? 0) + (result?.errors.length ?? 0) > 0 &&
      <div className="mt-4 rounded-lg bg-raised/50 p-3 text-sm">
          <h3 className="font-medium text-ink">What OpenAlgo says</h3>
          {result!.contracts.map((c) =>
        <p key={c.pair} className="mt-1 text-muted">
              {c.pair} → <span className="font-mono text-ink">{c.symbol}</span> on {c.exchange}, expires {c.expiry}, lot size {c.lotsize}
            </p>
        )}
          {result!.errors.map((e) => <p key={e} className="mt-1 text-down">{e}</p>)}
        </div>
      }

      {data && <BrokerRules view={data} onSaved={() => setVersion((v) => v + 1)} />}
    </Panel>);

}

function BrokerRules({ view, onSaved }: {view: BrokerView;onSaved: () => void;}) {
  const s = view.settings;
  const [lots, setLots] = useState(String(s.lots));
  const [capital, setCapital] = useState(String(s.capital));
  const [roll, setRoll] = useState(String(s.roll_days));
  useEffect(() => {setLots(String(s.lots));setCapital(String(s.capital));setRoll(String(s.roll_days));}, [s.lots, s.capital, s.roll_days]);

  const save = async (change: Record<string, unknown>, done: string) => {
    try {
      await saveBrokerSettings(change);
      toast.success(done);
      onSaved();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Not saved');
    }
  };

  return (
    <div className="mt-6 border-t border-line pt-4">
      <h3 className="text-sm font-medium text-ink">Broker trading rules</h3>
      <label className="mt-3 flex items-center gap-2 text-sm">
        <input type="checkbox" checked={s.auto} onChange={(e) => save({ auto: e.target.checked }, e.target.checked ? 'Broker auto mode on' : 'Broker auto mode off')} className="accent-accent" />
        Auto mode at the broker: at 11:00 IST follow the Final Prediction (same edge as paper)
      </label>
      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        <label className="flex flex-col gap-1 text-xs text-muted">Lots per pair<input type="number" min={1} value={lots} onChange={(e) => setLots(e.target.value)} className={field} /></label>
        <label className="flex flex-col gap-1 text-xs text-muted">Capital (₹, daily loss limit)<input type="number" step={1000} value={capital} onChange={(e) => setCapital(e.target.value)} className={field} /></label>
        <label className="flex flex-col gap-1 text-xs text-muted">Roll before expiry (days)<input type="number" min={0} value={roll} onChange={(e) => setRoll(e.target.value)} className={field} /></label>
      </div>
      <button type="button" onClick={() => save({ lots: Number(lots), capital: Number(capital), roll_days: Number(roll) }, 'Saved')} className={`${ghost} mt-3`}>Save rules</button>
      <p className="mt-3 text-xs leading-relaxed text-muted">
        The daily loss limit is Trading's % of {formatRupees(s.capital)}; the kill switch flattens the three contracts at
        the broker too. Orders are at market, product NRML, for the nearest contract at least {s.roll_days} days from expiry.
      </p>
      <p className="mt-4 text-sm text-muted">Live mode permits position reductions and exits. New entries require verified broker-held protection.</p>
    </div>);

}
