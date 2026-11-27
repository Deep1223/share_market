import { CreditCardIcon, CheckCircle2Icon } from 'lucide-react';
import { Link } from 'react-router-dom';
import { PageTitle, Panel } from '../components/Bits';
import { PricingPlans } from '../components/PricingPlans';
export function Billing() {
  return <div className="flex flex-col gap-6"><PageTitle icon={CreditCardIcon} title="Plan & billing">A clear view of your access, with no unexpected charges.</PageTitle>
    <Panel id="current-plan" title="Your current access" aside={<span className="tag">Early access</span>}><div className="mt-4 flex flex-wrap items-center justify-between gap-4"><div className="flex items-center gap-3"><CheckCircle2Icon size={25} className="text-up" /><div><p className="font-semibold">CandleCast workspace · Free</p><p className="mt-1 text-sm text-muted">All existing features are available. No active subscription or payment method.</p></div></div><Link to="/pricing" className="secondary-button">Compare draft plans</Link></div></Panel>
    <div><h2 className="text-lg font-semibold">Explore the proposed plans</h2><p className="mt-2 text-sm text-muted">Save a preference while pricing is being finalized. Your current access stays free.</p><PricingPlans /></div>
  </div>;
}
