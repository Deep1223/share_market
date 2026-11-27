import { Link } from 'react-router-dom';
import { ScanSearchIcon } from 'lucide-react';
export function NotFound() {
  return <div className="public-container flex min-h-[65vh] flex-col items-center justify-center py-16 text-center"><span className="mb-5 rounded-2xl bg-accent/10 p-5 text-accent"><ScanSearchIcon size={32} /></span><span className="eyebrow">PAGE NOT FOUND</span><h1 className="mt-4 text-4xl font-semibold tracking-tight">Let's get you back on track.</h1><p className="mt-4 max-w-md text-muted">This address doesn't lead to a CandleCast page. Your workspace is just a click away.</p><div className="mt-8 flex flex-wrap justify-center gap-3"><Link to="/" className="secondary-button">Back to website</Link><Link to="/dashboard" className="primary-button">Open workspace</Link></div></div>;
}
