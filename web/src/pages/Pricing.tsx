import { CheckIcon } from 'lucide-react';
import { PricingPlans } from '../components/PricingPlans';
import { Faq } from '../components/Faq';
import { HELP } from '../data/help';
export function Pricing() {
  return <div className="public-container"><header className="public-page-heading"><span className="eyebrow">PRICING PREVIEW</span><h1>A focused workspace.<br />A plan for your routine.</h1><p>Start with the essentials. Explore proposed plans for deeper analysis and a complete personal trading desk.</p></header>
    <PricingPlans />
    <div className="plan-comparison" role="region" aria-label="Draft plan comparison" tabIndex={0}><table><caption className="sr-only">Proposed features by plan. All existing features are currently free during early access.</caption><thead><tr><th scope="col">Proposed plan features</th><th scope="col">Starter</th><th scope="col">Pro</th><th scope="col">Desk</th></tr></thead><tbody>
      {[
        ['XAU/USD, EUR/USD, GBP/USD', true, true, true], ['Chart workspace & appearance', true, true, true],
        ['Daily predictions & scorecards', false, true, true], ['AI Analyst & paper trading', false, true, true],
        ['Broker connection & automation', false, false, true], ['Health monitor & cloud controls', false, false, true],
      ].map(([label, ...values]) => <tr key={String(label)}><td>{label}</td>{values.map((included, i) => <td key={i}>{included ? <><CheckIcon size={17} className="text-accent" aria-hidden="true" /><span className="sr-only">Included</span></> : <span aria-label="Not allocated to this draft tier">—</span>}</td>)}</tr>)}
    </tbody></table></div>
    <section className="public-section"><div className="section-heading centered"><span className="eyebrow">NO SURPRISES</span><h2>Questions about the plans.</h2></div><Faq items={HELP.filter(item => item.category === 'Pricing' || item.category === 'Account').slice(0, 4)} /></section>
  </div>;
}
