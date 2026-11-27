import { Link } from 'react-router-dom';
export function ProductNotes({ privacy = false }: { privacy?: boolean }) {
  const sections = privacy ? [
    ['Your workspace data', 'CandleCast keeps candles, model records, scores and paper trades in the data folder configured on the computer running this installation. The website communicates with that backend to display your workspace.'],
    ['Sign-in and sessions', 'Accounts use an email address and a salted password hash stored in the CandleCast database. Browser cookies contain an opaque session token; only its one-way digest is stored. Authenticator protection is optional, and account security settings let you change your password or end other sessions.'],
    ['Preferences in your browser', 'Appearance, watchlists, recent pairs, your display name and draft plan preferences are saved in browser storage. These local preferences are not a paid subscription or a separate user account.'],
    ['Connections you configure', 'Price data comes from the configured market-data provider. AI Analyst uses answers you paste yourself. If you configure a broker gateway or enable cloud backups, data is exchanged with those services according to that configuration. The site also loads its Inter typeface from Google Fonts.'],
    ['About this notice', 'This page describes the current local product. No advertising analytics or payment checkout has been added with this interface. Review your configured services before exposing the installation outside your own environment.'],
  ] : [
    ['A focused product', 'CandleCast is a personal research and trading workspace for XAU/USD, EUR/USD and GBP/USD. All charts, prediction choices and model scorecards are limited to these three pairs.'],
    ['Know the data', 'All three pairs are spot rates from a MetaTrader 5 terminal (bid prices, tick counts for volume). A demo server quote is not the same as a broker execution quote. The app displays the stored data available to its backend.'],
    ['What the estimates tell you', 'A prediction is a model estimate, not a guaranteed outcome or a promise of returns. The Scores page lets you compare past calls with the corresponding outcomes. Illustrative charts on the public pages are labeled and are not live market data.'],
    ['Trading modes', 'Paper trading uses virtual funds. A broker connection is a separate configuration and can have its own simulated or live mode. The workspace header identifies the connected mode, and trading controls remain in the protected workspace.'],
    ['Early access and pricing', 'The proposed INR plans are a pricing preview. All existing workspace features remain available in this local release. Saving a plan preference does not charge money or create a subscription.'],
  ];
  return <div className="public-container"><header className="public-page-heading"><span className="eyebrow">CLEAR BY DESIGN</span><h1>{privacy ? 'Your data. Your workspace.' : 'Know your workspace.'}</h1><p>{privacy ? 'How this installation handles account information, stored data and preferences.' : 'A practical guide to the scope, data and access behind CandleCast.'}</p></header><div className="product-notes">{sections.map(([title, body]) => <section key={title}><h2>{title}</h2><p>{body}</p></section>)}<Link to="/help" className="secondary-button mt-8">Visit the help center</Link></div></div>;
}
