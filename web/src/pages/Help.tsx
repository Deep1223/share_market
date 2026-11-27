import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { BookOpenIcon, ChartNoAxesCombinedIcon, SearchIcon, ShieldCheckIcon } from 'lucide-react';
import { HELP } from '../data/help';
import { Faq } from '../components/Faq';
export function Help() {
  const [params] = useSearchParams();
  const [query, setQuery] = useState(params.get('q') || '');
  const filtered = HELP.filter(item => (item.question + item.answer + item.category).toLowerCase().includes(query.trim().toLowerCase()));
  return <div className="public-container"><header className="public-page-heading"><span className="eyebrow">CANDLECAST HELP CENTER</span><h1>A little guidance.<br />A clearer next step.</h1><p>Find your way around the workspace, your account and the three-pair workflow.</p></header>
    <label className="help-search"><SearchIcon size={21} /><span className="sr-only">Search help articles</span><input type="search" placeholder="Search topics, like appearance or predictions…" value={query} onChange={e => setQuery(e.target.value)} /></label>
    {!query && <div className="help-categories">{[
      { icon: BookOpenIcon, title: 'Getting started', text: 'Your first sign-in and your workspace.', query: 'Getting started' },
      { icon: ChartNoAxesCombinedIcon, title: 'Models & predictions', text: 'Understand the inputs and outcomes.', query: 'Analysis' },
      { icon: ShieldCheckIcon, title: 'Account & security', text: 'Passwords, sessions and authenticators.', query: 'Account' },
    ].map(({ icon: Icon, title, text, query: term }) => <button type="button" key={title} className="help-category text-left" onClick={() => setQuery(term)}><Icon className="text-accent" size={22} /><h2>{title}</h2><p>{text}</p></button>)}</div>}
    <div className="pb-24"><p className="text-center text-sm text-muted" role="status">{query ? filtered.length + ' matching articles' : 'Browse common questions'}</p>{filtered.length ? <Faq items={filtered} /> : <div className="py-12 text-center"><p>No matching topics yet. Try “account”, “theme” or “pricing”.</p><button className="text-button mt-4" onClick={() => setQuery('')}>Show all articles</button></div>}
      <div className="help-callout"><h2 className="font-semibold">Need to check the workspace itself?</h2><p className="mt-2 text-sm leading-relaxed text-muted">The Health Monitor shows current data, model and connection issues. The workflow guide explains how each part works.</p><div className="mt-4 flex flex-wrap gap-3"><Link to="/monitor" className="secondary-button">Open Health Monitor</Link><Link to="/how" className="secondary-button">Read workflow guide</Link></div></div>
    </div>
  </div>;
}
