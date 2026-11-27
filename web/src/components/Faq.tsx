import { PlusIcon } from 'lucide-react';
import { HELP } from '../data/help';
export function Faq({ items = HELP.slice(0, 4) }: { items?: typeof HELP }) {
  return <div className="faq-list">{items.map(item => <details className="faq-item" key={item.question}><summary>{item.question}<PlusIcon size={19} aria-hidden="true" /></summary><p>{item.answer}</p></details>)}</div>;
}
