import { useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckIcon, BookmarkIcon } from 'lucide-react';
import { toast } from 'sonner';
import { PRICING, formatINR, type Plan } from '../data/pricing';
import { Dialog } from './Dialog';
import { useLocalStorage } from '../hooks/useLocalStorage';

export function PricingPlans() {
  const [annual, setAnnual] = useState(false);
  const [selected, setSelected] = useState<Plan | null>(null);
  const [preference, setPreference] = useLocalStorage<{ plan: string; annual: boolean } | null>('candlecast:plan-preference', null);
  const save = () => {
    if (!selected) return;
    setPreference({ plan: selected.id, annual }); setSelected(null);
    toast.success('Plan preference saved. No subscription or payment was created.');
  };
  return <>
    <div className="pricing-toolbar"><div className="segmented" role="group" aria-label="Billing period">
      <button type="button" aria-pressed={!annual} onClick={() => setAnnual(false)}>Monthly</button><button type="button" aria-pressed={annual} onClick={() => setAnnual(true)}>Yearly</button>
    </div><span className="tag">Yearly pricing saves about 20%</span></div>
    <p className="pricing-draft-note"><b className="text-ink">Launch pricing preview.</b> All existing workspace features are currently available at no charge. These are proposed INR plans; paid subscriptions and checkout are not open.</p>
    <div className="pricing-grid">{PRICING.plans.map(plan => <article key={plan.id} className={'pricing-card' + (plan.featured ? ' featured' : '')}>
      {plan.featured && <span className="plan-recommended">For a daily research routine</span>}
      <h3>{plan.name}</h3><p className="plan-description">{plan.description}</p>
      <p className="plan-price">{formatINR(annual ? plan.yearlyMonthly : plan.monthly)}<small> / month</small></p>
      <p className="plan-billed">{plan.monthly === 0 ? 'No credit card required' : annual ? formatINR(plan.yearlyMonthly * 12) + ' per year · proposed price' : 'Billed monthly · proposed price'}</p>
      <ul>{plan.features.map(feature => <li key={feature}><CheckIcon size={16} />{feature}</li>)}</ul>
      {plan.monthly === 0 ? <Link to="/dashboard" className="secondary-button">Open workspace</Link> : <button type="button" onClick={() => setSelected(plan)} className={plan.featured ? 'primary-button' : 'secondary-button'}>{preference?.plan === plan.id ? 'Review your preference' : 'Preview ' + plan.name}</button>}
      {preference?.plan === plan.id && <p className="mt-3 flex items-center justify-center gap-1.5 text-xs text-muted"><BookmarkIcon size={13} />Saved preference · {preference.annual ? 'yearly' : 'monthly'}</p>}
    </article>)}</div>
    <Dialog open={selected !== null} onClose={() => setSelected(null)} title={selected ? selected.name + ' plan preview' : 'Plan preview'} description="Review a proposed plan. No payment is taken.">
      {selected && <div className="p-6"><p className="plan-price mt-0">{formatINR(annual ? selected.yearlyMonthly : selected.monthly)}<small> / month</small></p>
        <p className="mt-2 text-sm text-muted">{annual ? formatINR(selected.yearlyMonthly * 12) + ' per year, if subscriptions launch at this price.' : 'Proposed monthly pricing. Final prices will be confirmed before billing opens.'}</p>
        <ul className="my-5 flex flex-col gap-3">{selected.features.map(f => <li className="flex items-center gap-2 text-sm" key={f}><CheckIcon size={16} className="text-accent" />{f}</li>)}</ul>
        <p className="mb-5 rounded-[6px] bg-raised p-3 text-sm leading-relaxed text-muted">Saving a preference keeps it on this browser only. It does not upgrade your account or start a subscription.</p>
        <button type="button" className="primary-button w-full" onClick={save}>Save plan preference</button>
      </div>}
    </Dialog>
  </>;
}
