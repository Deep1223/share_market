/** Editable commercial draft. No charges, entitlements or subscriptions are created from these prices. */
export const PRICING = {
  currency: 'INR', billingLive: false,
  plans: [
    { id: 'starter', name: 'Starter', description: 'A focused place to get to know the market.', monthly: 0, yearlyMonthly: 0,
      features: ['All three supported pairs', 'Candlestick chart workspace', 'Watchlists and price alerts', 'Personal themes and layouts'], featured: false },
    { id: 'pro', name: 'Pro', description: 'Build a view. Test it. Learn from the results.', monthly: 999, yearlyMonthly: 799,
      features: ['Everything in Starter', 'Daily model predictions', 'AI Analyst prompt workflow', 'Prediction scorecards', 'Paper trading and risk controls'], featured: true },
    { id: 'desk', name: 'Desk', description: 'The complete toolkit for your personal desk.', monthly: 2499, yearlyMonthly: 1999,
      features: ['Everything in Pro', 'OpenAlgo broker connection', 'Trading automation controls', 'Workspace health monitoring', 'Cloud backup configuration'], featured: false },
  ],
} as const;
export type Plan = typeof PRICING.plans[number];
export const formatINR = (amount: number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(amount);
