import { useRef, useState } from 'react';
import { BotIcon, CopyIcon, ExternalLinkIcon, ListChecksIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Chance, Empty, ErrorNote, MODEL_LABELS, PageTitle, Panel, rightTone } from '../components/Bits';
import { Dialog } from '../components/Dialog';
import { usePoll } from '../hooks/usePoll';
import { fetchAI, sendAnswer, type AIView } from '../utils/ai';
import { formatIstTime, formatSession } from '../utils/finalPrediction';
import { formatWhen } from '../utils/lessons';

/** Where each source's chat opens; the prompt is pasted there by hand. */
const CHATS: Record<string, string> = {
  claude: 'https://claude.ai/new',
  chatgpt: 'https://chatgpt.com/',
  deepseek: 'https://chat.deepseek.com/'
};

/** The AI Analyst: today's prompt to copy into an AI chat, and the reply pasted back. No AI API is used.
 * One screen on a desktop: the prompt and the paste box on the left, the day's answers on the right. */
export function AIAnalyst() {
  const [version, setVersion] = useState(0);
  const { data, error } = usePoll(fetchAI, 60_000, [version]);

  return (
    <div className="flex flex-col gap-4">
      <PageTitle icon={BotIcon} title="AI Analyst">
        {data?.auto?.length ? `${data.auto.map((a) => a.label).join(' and ')} answer by themselves. ` : ''}
        Another AI's reply can be pasted here by {data?.closes_at ?? '11:00'} IST.
      </PageTitle>
      {error && <ErrorNote>{error}</ErrorNote>}

      {data && (
      !data.ready ?
      <Empty>{data.why}</Empty> :

      <div className="grid items-start gap-4 lg:grid-cols-[1.15fr_1fr]">
            <AskPanel view={data} onSaved={() => setVersion((v) => v + 1)} />
            <AnswersPanel view={data} />
          </div>)
      }
    </div>);

}

/** The IST date the next prompt is ready: today if `opensAt` is still ahead on a weekday, else the next weekday. */
function nextPromptDay(opensAt: string): string {
  const ist = new Date(Date.now() + 330 * 60_000); // India's wall clock, read through the UTC getters
  const [h, m] = opensAt.split(':').map(Number);
  const day = new Date(Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate()));
  const weekday = day.getUTCDay() > 0 && day.getUTCDay() < 6;
  if (!weekday || ist.getUTCHours() * 60 + ist.getUTCMinutes() >= h * 60 + m) day.setUTCDate(day.getUTCDate() + 1);
  while (day.getUTCDay() === 0 || day.getUTCDay() === 6) day.setUTCDate(day.getUTCDate() + 1);
  return day.toISOString().slice(0, 10);
}

/** Copy the prompt, open a chat, paste the reply. After the deadline only the prompt stays viewable. */
function AskPanel({ view, onSaved }: {view: AIView;onSaved: () => void;}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const [shown, setShown] = useState(false);
  const title = `Prompt for ${formatSession(view.day!)}`;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(view.prompt!);
    } catch {
      box.current?.select();
      document.execCommand('copy');
    }
    toast.success('Prompt copied: paste it into the AI chat');
  };

  return (
    <Panel
      id="ask-title"
      icon={CopyIcon}
      title={title}
      aside={
      <button type="button" onClick={() => setShown(true)} className="text-[13px] font-medium text-accent hover:underline">
          View prompt
        </button>
      }>

      {view.accepting ?
      <>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button type="button" onClick={copy} className="primary-button">
              <CopyIcon className="h-4 w-4" aria-hidden="true" /> Copy prompt
            </button>
            {view.sources.filter((s) => CHATS[s.key]).map((s) =>
          <a key={s.key} href={CHATS[s.key]} target="_blank" rel="noreferrer" className="secondary-button !px-3">
                {s.label} <ExternalLinkIcon className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
              </a>
          )}
          </div>
          <p className="mt-2 text-xs text-muted">
            <span className="font-medium text-up">Open until {formatIstTime(view.deadline!)} IST</span> · turn the
            chat's web search off, and use a new chat each day.
          </p>
          <PasteForm view={view} onSaved={onSaved} />
        </> :

      <p className="mt-3 rounded-md bg-amber-400/10 px-3 py-2.5 text-[13px] text-amber-400">
          Closed at {formatIstTime(view.deadline!)} IST: no more answers for this day. Next prompt:{' '}
          {formatSession(nextPromptDay(view.opens_at))}, from {view.opens_at} IST.
        </p>
      }

      <textarea ref={box} readOnly value={view.prompt!} aria-hidden="true" tabIndex={-1} className="sr-only" />
      <Dialog
        drawer
        wide
        open={shown}
        onClose={() => setShown(false)}
        title={title}
        footer={view.accepting &&
        <>
            <span className="dialog-footer-note">Open until {formatIstTime(view.deadline!)} IST</span>
            <button type="button" onClick={copy} className="primary-button">
              <CopyIcon className="h-4 w-4" aria-hidden="true" /> Copy prompt
            </button>
          </>
        }>

        <div className="cc-drawer-body"><PromptText text={view.prompt!} /></div>
      </Dialog>
    </Panel>);

}

/** The prompt, easier to scan than a plain block: each pair's part under its own heading, the label lines
 * ("Rules:", "Lessons:") in bold and the candle rows in tabular figures. The text itself is unchanged. */
function PromptText({ text }: {text: string;}) {
  return (
    <div className="text-[13px] leading-relaxed text-ink/90">
      {text.split('\n').map((line, i) => {
        const pair = /^=== (\w+): (.+) ===$/.exec(line);
        if (pair) {
          return (
            <h3 key={i} className="mt-5 border-t border-line pt-4 text-sm font-semibold text-ink first:mt-0">
              {pair[1]} <span className="font-normal text-muted">· {pair[2]}</span>
            </h3>);

        }
        if (!line.trim()) return <div key={i} className="h-3" aria-hidden="true" />;
        const label = line.endsWith(':') && line.length < 60;
        const candle = /^\d{4}-\d{2}-\d{2}: /.test(line);
        return (
          <p key={i} className={`whitespace-pre-wrap break-words ${label ? 'mt-1 font-semibold text-ink' : ''} ${candle ? 'font-mono text-xs tabular-nums' : ''}`}>
            {line}
          </p>);

      })}
    </div>);

}

function PasteForm({ view, onSaved }: {view: AIView;onSaved: () => void;}) {
  const [source, setSource] = useState('chatgpt');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const pasted = new Set(view.answers.map((a) => a.source));
  const automatic = new Set((view.auto ?? []).map((a) => a.source));

  const save = async () => {
    setBusy(true);
    try {
      const after = await sendAnswer(source, text);
      const mine = after.answers.find((a) => a.source === source);
      toast.success(`Saved: ${mine?.calls.map((c) => `${c.symbol} ${Math.round(c.prob_up * 100)}% up`).join(', ') ?? 'answer'}`);
      setText('');
      onSaved();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not save the answer');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-4 border-t border-line pt-4">
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={'Paste the AI\'s whole reply here (the JSON with "calls")'}
        aria-label="The AI's reply"
        className="h-24 w-full resize-y rounded-md border border-line bg-canvas p-3 font-mono text-xs text-ink placeholder:text-muted" />

      <div className="mt-2 flex flex-wrap items-center gap-2">
        <div role="radiogroup" aria-label="Which AI wrote it" className="inline-flex h-10 items-center gap-1 rounded-md border border-line bg-canvas p-1">
          {view.sources.filter((s) => !automatic.has(s.key)).map((s) =>
          <button
            key={s.key}
            type="button"
            role="radio"
            aria-checked={source === s.key}
            onClick={() => setSource(s.key)}
            className={`h-8 rounded-md px-3 text-[13px] ${source === s.key ? 'bg-surface font-medium text-ink shadow-sm' : 'text-muted hover:text-ink'}`}>

              {s.label}{pasted.has(s.key) && <span className="ml-1 text-up" title="Already pasted">✓</span>}
            </button>
          )}
        </div>
        <button type="button" onClick={save} disabled={busy || !text.trim()} className="primary-button ml-auto disabled:opacity-50">
          {busy ? 'Saving…' : pasted.has(source) ? 'Replace answer' : 'Save answer'}
        </button>
      </div>
    </div>);

}

/** The automatic sources that haven't answered yet: asking, answering, or why not. Answered ones are in the table. */
function AutoStatus({ view }: {view: AIView;}) {
  const pending = (view.auto ?? []).filter((a) => a.state !== 'done');
  if (!pending.length) return null;
  const words = (a: AIView['auto'][number]) =>
  a.state === 'running' ? 'answering…' :
  a.state === 'waiting' ? view.accepting ? 'asks within a minute' : 'not asked' :
  a.detail;
  return (
    <ul className="mt-3 flex flex-col gap-1 text-xs">
      {pending.map((a) =>
      <li key={a.source} className={a.state === 'failed' || a.state === 'missing' ? 'text-amber-400' : 'text-muted'}>
          <span className="font-medium">{a.label}</span> · {words(a)}
        </li>
      )}
    </ul>);

}

function AnswersPanel({ view }: {view: AIView;}) {
  const symbols = view.combined.length ? view.combined.map((c) => c.symbol) : ['XAUUSD', 'EURUSD', 'GBPUSD'];
  return (
    <Panel id="answers-title" icon={ListChecksIcon} title="Today's answers">
      {view.answers.length === 0 ?
      <Empty>
          No answer yet. Without one by {view.closes_at} IST, the Final Prediction uses the Chart Model and Pair Moves
          Model average.
        </Empty> :

      <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[420px] text-sm">
            <thead className="text-xs text-muted">
              <tr className="border-b border-line">
                <th scope="col" className="py-2 pr-3 text-left font-medium">AI</th>
                {symbols.map((s) => <th key={s} scope="col" className="px-3 py-2 text-right font-medium">{s}</th>)}
                <th scope="col" className="py-2 pl-3 text-right font-medium">Record</th>
              </tr>
            </thead>
            <tbody>
              {view.answers.map((a) => {
              const record = view.records[`ai_${a.source}`];
              return (
                <tr key={a.source} className="border-b border-line/60">
                    <td className="py-2 pr-3">
                      <span className="font-medium text-ink">{a.label}</span>
                      <span className="block text-xs text-muted">{formatWhen(a.at)}</span>
                    </td>
                    {symbols.map((s) => {
                    const c = a.calls.find((x) => x.symbol === s);
                    return <td key={s} className="px-3 py-2 text-right">{c ? <Chance p={c.prob_up} /> : <span className="text-muted">–</span>}</td>;
                  })}
                    <td className={`py-2 pl-3 text-right text-xs tabular-nums ${rightTone(record?.right_pct ?? null)}`}>
                      {record ? `${record.right_pct}% of ${record.calls}` : 'not scored yet'}
                    </td>
                  </tr>);

            })}
              <tr className="font-semibold">
                <td className="py-2 pr-3 text-ink">{MODEL_LABELS.ai} (average)</td>
                {symbols.map((s) => {
                const c = view.combined.find((x) => x.symbol === s);
                return <td key={s} className="px-3 py-2 text-right">{c ? <Chance p={c.prob_up} /> : <span className="text-muted">–</span>}</td>;
              })}
                <td className={`py-2 pl-3 text-right text-xs tabular-nums ${rightTone(view.records.ai?.right_pct ?? null)}`}>
                  {view.records.ai ? `${view.records.ai.right_pct}% of ${view.records.ai.calls}` : 'not scored yet'}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      }
      <AutoStatus view={view} />
      <p className={`mt-3 rounded-md px-3 py-2 text-xs leading-relaxed ${view.trusted.first ? 'bg-accent/10 text-ink' : 'bg-amber-400/10 text-amber-400'}`}>
        {view.trusted.why}
      </p>
    </Panel>);

}
