import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import { BarChart3Icon, BookOpenIcon, CandlestickChartIcon, CheckIcon, ClipboardCheckIcon, LayersIcon, PaletteIcon, ScanLineIcon, ShieldCheckIcon, SparklesIcon, WalletIcon } from 'lucide-react';
import { LANDING_EASE, LandingPreview, LandingReveal } from '../components/LandingMotion';
import { useReducedMotionPreference } from '../hooks/useReducedMotionPreference';
import { Faq } from '../components/Faq';
import { useAuth } from '../contexts/AuthContext';

export function Landing() {
  const reduced = useReducedMotionPreference();
  const { status } = useAuth();
  // Where the main call to action goes: the workspace, sign-up while it is open, otherwise sign-in.
  const cta = status?.signed_in ? { to: '/dashboard', hero: 'Open your workspace', banner: 'Open your workspace' }
    : status?.registration_open ? { to: '/signup', hero: 'Create your account', banner: 'Get started with CandleCast' }
      : { to: '/login', hero: 'Sign in', banner: 'Sign in to CandleCast' };
  const enter = (delay: number) => ({
    initial: reduced ? false as const : { opacity: 0, y: 24 },
    animate: { opacity: 1, y: 0 },
    transition: { duration: reduced ? 0 : .85, delay: reduced ? 0 : delay, ease: LANDING_EASE },
  });
  return <div className="landing-page">
    <section className="hero"><div className="public-container hero-grid">
      <div><motion.span className="eyebrow" {...enter(.05)}><span className="h-px w-6 bg-accent" /> YOUR FOCUSED FOREX WORKSPACE</motion.span>
        <h1>{['Three pairs.', 'A clearer', 'perspective.'].map((line, index) => <span className="hero-title-line" key={line}><motion.span {...enter(.13 + index * .13)}>{line}</motion.span>{index < 2 && ' '}</span>)}</h1>
        <motion.p className="hero-copy" {...enter(.4)}>Turn market noise into a considered next move. Bring your charts, model predictions and paper trades into one calm, connected workspace.</motion.p>
        <motion.div className="hero-buttons" {...enter(.5)}><Link to={cta.to} className="primary-button">{cta.hero}</Link><a href="#product" className="secondary-button"><ScanLineIcon size={17} /> Explore the product</a></motion.div>
        <motion.p className="hero-note" {...enter(.58)}><CheckIcon size={14} /> Early access is free. No payment required.</motion.p>
        <motion.div className="hero-proof" {...enter(.65)}><span><CandlestickChartIcon size={15} /> Three-pair focus</span><span><ShieldCheckIcon size={15} /> Paper trading first</span><span><BarChart3Icon size={15} /> Measurable outcomes</span></motion.div>
      </div>
      <LandingReveal className="hero-visual" delay={.2}><LandingPreview /></LandingReveal>
    </div></section>
    <div className="public-container"><div className="pair-strip"><p>A smaller watchlist.<br />A more focused routine.</p>
      {[['Au', 'XAU / USD', 'Gold · US Dollar', ''], ['€', 'EUR / USD', 'Euro · US Dollar', 'eur'], ['£', 'GBP / USD', 'Pound · US Dollar', 'gbp']].map(([symbol, name, detail, color], index) => <LandingReveal key={name} className="pair-pill" delay={index * .1}><span className={'pair-emblem ' + color}>{symbol}</span><div><b>{name}</b><small>{detail}</small></div></LandingReveal>)}
    </div></div>
    <section className="public-section" id="product"><div className="public-container">
      <LandingReveal className="section-heading"><span className="eyebrow">THE WHOLE PICTURE</span><h2>Less tab switching.<br />More time understanding.</h2><p>One place for the evidence behind a call, the decision you make and what happens next.</p></LandingReveal>
      <div className="feature-grid">
        <LandingReveal as="article" className="feature-card feature-main"><span className="feature-icon"><CandlestickChartIcon size={21} /></span><h3>A view with context.</h3><p>Explore candles and indicators across 15-minute, hourly and daily views. Compare the Chart Model with the Pair Moves Model before reviewing the Final Prediction.</p><div className="feature-tags"><span>15m · 1h · 1D</span><span>Three pairs</span><span>Model context</span></div></LandingReveal>
        <LandingReveal as="article" className="feature-card" delay={.1}><span className="feature-icon"><SparklesIcon size={21} /></span><h3>Bring your own AI.</h3><p>Take a prepared research prompt to the AI you use. Bring the answer back, compare its view and track its calls alongside your models.</p><div className="feature-tags"><span>Copy. Analyze. Compare.</span></div></LandingReveal>
        <LandingReveal as="article" className="feature-card" delay={.2}><span className="feature-icon"><WalletIcon size={21} /></span><h3>Practice with purpose.</h3><p>Test a decision with a virtual balance. Paper positions, risk controls and a clear trade history help you review the process.</p><div className="feature-tags"><span>Virtual funds</span><span>Risk controls</span></div></LandingReveal>
      </div>
    </div></section>
    <section className="public-section workflow-section"><div className="public-container">
      <div className="workflow-grid"><LandingReveal className="section-heading"><span className="eyebrow">A REPEATABLE ROUTINE</span><h2>From a market view<br />to a better question.</h2><p>Good analysis has a record. CandleCast keeps the prediction and the outcome connected, so every review has something to work with.</p><Link to="/help" className="text-button mt-6"><BookOpenIcon size={17} /> Read the getting started guide</Link></LandingReveal>
        <div className="workflow-list">{[
          { icon: ScanLineIcon, title: 'Start with the evidence', text: 'Choose a pair, review the chart and see what each model is saying. Keep the reasoning in view.' },
          { icon: LayersIcon, title: 'Put the views together', text: 'Use the Final Prediction to compare the model inputs, with your pasted AI analysis when available.' },
          { icon: ClipboardCheckIcon, title: 'Close the feedback loop', text: 'Review scored predictions and paper trades. See what happened, not just what was expected.' },
        ].map(({ icon: Icon, title, text }, index) => <LandingReveal as="article" className="workflow-item" key={title} delay={index * .1}><span><Icon size={20} /></span><div><h3>{title}</h3><p>{text}</p></div></LandingReveal>)}</div>
      </div>
      <LandingReveal className="theme-callout"><PaletteIcon size={28} className="text-accent shrink-0" /><div><h3>Your workspace. Your way.</h3><p>Light, dark or a little of both. After you sign in, pick the colors and spacing that work for you; they stay on this device.</p></div><div className="mini-swatches" aria-hidden="true"><i style={{ background: '#5755d9' }} /><i style={{ background: '#0a747a' }} /><i style={{ background: '#b72f75' }} /></div><Link to="/login" className="secondary-button">Sign in</Link></LandingReveal>
    </div></section>
    <section className="public-section"><div className="public-container"><LandingReveal className="section-heading centered"><span className="eyebrow">BEFORE YOU BEGIN</span><h2>A few things, made clear.</h2></LandingReveal><LandingReveal delay={.1}><Faq /></LandingReveal></div></section>
    <div className="public-container"><LandingReveal as="section" className="cta-banner"><div><h2>Make room for a clearer view.</h2><p>Your next research session starts with three pairs and one workspace.</p></div><Link to={cta.to} className="primary-button">{cta.banner}</Link></LandingReveal></div>
  </div>;
}
