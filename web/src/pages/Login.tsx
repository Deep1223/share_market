import { useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react';
import { Link, Navigate, useSearchParams } from 'react-router-dom';
import { CheckIcon, CircleAlertIcon, EyeIcon, EyeOffIcon, LoaderCircleIcon, TriangleAlertIcon, WalletIcon, XIcon } from 'lucide-react';
import { login, signup } from '../utils/auth';
import { useAuth } from '../contexts/AuthContext';
import { Brand } from '../components/Brand';
import { Splash } from '../components/AuthGate';
import { ProductPreview } from '../components/ProductPreview';

const NEXT_PATHS = new Set(['/dashboard', '/prediction', '/chart', '/pairs', '/ai', '/trade', '/scores', '/monitor', '/storage', '/settings', '/how', '/billing']);
/** Must match MIN_PASSWORD in app/auth.py. */
const MIN_PASSWORD = 8;
const LEVELS = ['', 'Too short', 'Fair', 'Good', 'Strong'];
type Mode = 'login' | 'signup';

export function Login() { return <AccountPage mode="login" />; }
export function Signup() { return <AccountPage mode="signup" />; }

/** 0 = empty, 1 = shorter than the minimum, 2-4 = fair/good/strong by length and character variety. */
function strength(password: string): number {
  if (!password) return 0;
  if (password.length < MIN_PASSWORD) return 1;
  const kinds = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter(re => re.test(password)).length;
  let level = 2;
  if (password.length >= 12 || kinds >= 3) level++;
  if (password.length >= 16 || (password.length >= 12 && kinds >= 3)) level++;
  return level;
}

/** Two-column account page: a dark brand panel with an illustrative product preview on the left (wide screens only),
 *  the form on the right. */
function AccountPage({ mode }: {mode: Mode;}) {
  const { status, error: connectionError, reload } = useAuth();
  const [params] = useSearchParams();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [again, setAgain] = useState('');
  const [code, setCode] = useState('');
  const [needCode, setNeedCode] = useState(false);
  const [visible, setVisible] = useState(false);
  const [capsLock, setCapsLock] = useState(false);
  const [remember, setRemember] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const joining = mode === 'signup';
  const requested = params.get('next') || '/dashboard';
  const next = NEXT_PATHS.has(requested.split('?')[0]) ? requested : '/dashboard';
  const keepNext = params.get('next') ? '?next=' + encodeURIComponent(next) : '';

  if (status?.signed_in) return <Navigate to={next} replace />;
  if (!status) return <Splash>{connectionError ? <><p role="alert" className="text-down">{connectionError}</p><button type="button" onClick={reload} className="secondary-button mt-4">Try again</button></> : <LoaderCircleIcon size={22} className="animate-spin text-muted" aria-label="Loading" />}</Splash>;
  if (joining && !status.registration_open) return <Navigate to={'/login' + keepNext} replace />;

  const level = strength(password);
  const matches = again.length > 0 && again === password;
  const watchCaps = (event: KeyboardEvent<HTMLInputElement>) => setCapsLock(event.getModifierState('CapsLock'));
  const invalid = { 'aria-invalid': !!error, 'aria-describedby': error ? 'account-error' : undefined };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    if (joining && password.length < MIN_PASSWORD) return setError(`Use a password with at least ${MIN_PASSWORD} characters.`);
    if (joining && password !== again) return setError('The two passwords do not match.');
    setBusy(true);
    try {
      if (joining) await signup(name, email, password);
      else await login(email, password, code, remember);
      await reload();
    } catch (err) {
      const message = err instanceof Error ? err.message : `Could not ${joining ? 'create your account' : 'sign you in'}. Please try again.`;
      // The server asks for the 6-digit code only on accounts with 2-step sign-in turned on.
      if (message.toLowerCase().includes('authenticator')) setNeedCode(true);
      setError(message);
    } finally {
      setBusy(false);
    }
  };

  return <div className="auth-layout">
    <aside className="auth-visual" aria-label="CandleCast">
      <Brand />
      <div className="auth-visual-body">
        <span className="auth-pill"><i />Forex prediction desk</span>
        <h2>Three pairs.<br /><span>One clear call a day.</span></h2>
        <p>Daily predictions for gold, the euro and the pound, scored after every close.</p>
        <div className="auth-shot" aria-hidden="true">
          <ProductPreview />
          <div className="auth-float one"><span><CheckIcon size={14} strokeWidth={3} /></span>Scored after every close</div>
          <div className="auth-float two"><span><WalletIcon size={14} /></span>Paper trading first</div>
        </div>
      </div>
      <div className="auth-pairs" aria-label="Supported pairs"><span><b className="gold">Au</b>XAU/USD</span><span><b className="eur">€</b>EUR/USD</span><span><b className="gbp">£</b>GBP/USD</span></div>
    </aside>

    <main className="auth-main">
      <header className="auth-top"><Brand /></header>

      <div className="auth-panel">
        <div className="auth-head">
          <h1>{joining ? 'Create an account' : 'Sign in to your account'}</h1>
          <p>{joining ? 'Enter your details below to get started.' : 'Enter your email and password to continue.'}</p>
        </div>

        <form className="auth-form" onSubmit={submit}>
          {joining && <Field id="account-name" label="Full name">
            <input id="account-name" autoComplete="name" value={name} onChange={event => setName(event.target.value)} placeholder="Your name" required minLength={2} maxLength={60} />
          </Field>}

          <Field id="account-email" label="Email">
            <input id="account-email" type="email" autoComplete="email" inputMode="email" value={email} onChange={event => setEmail(event.target.value)} placeholder="you@example.com" required maxLength={254} spellCheck={false} {...invalid} />
          </Field>

          <Field id="account-password" label="Password"
            aside={joining && <span className="auth-strength-text" data-level={level} aria-live="polite">{level === 0 ? `Min. ${MIN_PASSWORD} characters` : level === 1 ? `${MIN_PASSWORD - password.length} more to go` : LEVELS[level]}</span>}
            adornment={<button type="button" className="auth-eye" aria-label={visible ? 'Hide password' : 'Show password'} aria-pressed={visible} onClick={() => setVisible(!visible)}>{visible ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}</button>}
            hint={<>
              {joining && <div className="auth-meter" data-level={level} aria-hidden="true">{[1, 2, 3, 4].map(i => <span key={i} className={level >= i ? 'on' : ''} />)}</div>}
              {capsLock && <p className="auth-hint warn"><TriangleAlertIcon size={14} />Caps Lock is on</p>}
            </>}>
            <input id="account-password" type={visible ? 'text' : 'password'} autoComplete={joining ? 'new-password' : 'current-password'} value={password} onChange={event => setPassword(event.target.value)} onKeyDown={watchCaps} onKeyUp={watchCaps} onBlur={() => setCapsLock(false)} required minLength={joining ? MIN_PASSWORD : undefined} maxLength={256} {...invalid} />
          </Field>

          {joining && <Field id="confirm-password" label="Confirm password"
            adornment={again && <span className={'auth-match' + (matches ? ' ok' : '')} aria-hidden="true">{matches ? <CheckIcon size={16} strokeWidth={2.5} /> : <XIcon size={16} />}</span>}
            hint={<span className="sr-only" aria-live="polite">{again ? (matches ? 'Passwords match' : 'Passwords do not match yet') : ''}</span>}>
            <input id="confirm-password" type={visible ? 'text' : 'password'} autoComplete="new-password" value={again} onChange={event => setAgain(event.target.value)} required maxLength={256} />
          </Field>}

          {!joining && needCode && <Field id="auth-code" label="Authenticator code">
            <input id="auth-code" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={event => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))} placeholder="6-digit code" pattern="[0-9]{6}" autoFocus />
          </Field>}

          {!joining && <label className="auth-check"><input type="checkbox" checked={remember} onChange={event => setRemember(event.target.checked)} />Keep me signed in</label>}

          {error && <div className="auth-error" role="alert" id="account-error"><CircleAlertIcon size={16} /><span>{error}</span></div>}

          <button type="submit" className="primary-button auth-submit" disabled={busy}>
            {busy && <LoaderCircleIcon size={16} className="animate-spin" />}
            {busy ? (joining ? 'Creating account…' : 'Signing in…') : (joining ? 'Create account' : 'Sign in')}
          </button>
        </form>

        {status.registration_open && <p className="auth-switch">{joining ? 'Already have an account?' : 'Don’t have an account?'} <Link to={(joining ? '/login' : '/signup') + keepNext}>{joining ? 'Sign in' : 'Sign up'}</Link></p>}
      </div>
    </main>
  </div>;
}

function Field({ id, label, aside, adornment, hint, children }: {id: string;label: string;aside?: ReactNode;adornment?: ReactNode;hint?: ReactNode;children: ReactNode;}) {
  return <div className="auth-field">
    <div className="auth-label-row"><label htmlFor={id}>{label}</label>{aside}</div>
    <div className={'auth-input' + (adornment ? ' has-adornment' : '')}>{children}{adornment}</div>
    {hint}
  </div>;
}
