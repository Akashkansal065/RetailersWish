// Questions about the shop, answered from its own reports.
import { useState } from 'react';
import { post, put } from '../api';
import { day, isoDay, METHODS, rupees } from '../format';
import { Loading, Page, Problem, Tag, useAction, useLoad, useMe } from '../ui';

export interface AssistantState { on: boolean; ready: boolean }
interface Prepared { id: string; kind: 'customer' | 'supplier' | 'expense'; party_id: string | null; name: string; amount: number; method: string; day: string; note: string }
interface Answer { answer: string; looked_at: string[]; prepared: Prepared[] }
const REPORTS: Record<string, string> = {
  sales: 'Sales', profit: 'Gross profit', stock: 'Stock on hand', slow_stock: 'Slow stock', who_owes: 'Dues by age', expenses: 'Expenses', supplier_prices: 'Supplier prices',
};
const IDEAS = ['How were sales this month compared with last month?', 'Which items made a loss last month?', 'What should I reorder this week?', 'Who owes me the most, and for how long?', 'Tea and snacks 120 in cash', 'इस महीने सबसे ज़्यादा क्या बिका?'];

export function AssistantSwitch({ state, onChanged }: { state: AssistantState; onChanged: () => void }) {
  const { can } = useMe();
  const { busy, error, run } = useAction();
  const flip = (on: boolean) => run(async () => { await put('assistant', { on }); onChanged(); });
  if (!state.ready) return <p className="quiet">The assistant is not set up in this service yet. Ask the people who run it for you.</p>;
  if (state.on) return can('business.connections.edit') ? <button disabled={busy} onClick={() => void flip(false)}>Turn the assistant off</button> : null;
  return <div className="card narrow"><h2>Turn the assistant on?</h2>
    <p>It reads photos of supplier bills, and answers questions about your shop. For that, the bill or the figures that a question needs go to Anthropic, a company in the United States, which may keep them for 30 days.</p>
    <p>The names of customers and suppliers can be among them. Phone numbers, addresses, prescriptions and salaries never are. It saves nothing by itself. A payment or expense that you tell it about waits until you press Save.</p>
    <Problem text={error} />
    {can('business.connections.edit') ? <button className="primary" disabled={busy} onClick={() => void flip(true)}>Turn it on</button> : <p>Ask the owner to turn it on.</p>}</div>;
}

const WHAT = { customer: 'Payment from a customer', supplier: 'Payment to a supplier', expense: 'Expense' };

/** What the assistant understood. It is saved like any other entry, with the rights of the person who presses Save. */
function Entry({ entry }: { entry: Prepared }) {
  const { several } = useMe();
  const { busy, error, run } = useAction();
  const [state, setState] = useState<'saved' | 'dropped'>();
  if (state === 'dropped') return null;
  const { id, amount, method, day: paid, note } = entry;
  const save = () => run(async () => {
    const body = { id, amount, method, note, day: paid === isoDay() ? null : paid };
    await post(entry.kind === 'expense' ? 'expenses' : `${entry.kind}s/${entry.party_id}/payments`, entry.kind === 'expense' ? { ...body, category: entry.name } : body);
    setState('saved');
  });
  return <div className="card narrow" role="group" aria-label={WHAT[entry.kind]}><h3>{WHAT[entry.kind]}</h3>
    <dl className="facts"><dt>{entry.kind === 'expense' ? 'For' : 'Name'}</dt><dd>{entry.name}</dd><dt>Amount</dt><dd><b>{rupees(amount)}</b></dd><dt>Paid by</dt><dd>{METHODS[method]}</dd><dt>Date</dt><dd>{day(paid)}</dd>
      {note && <><dt>Note</dt><dd>{note}</dd></>}</dl>
    <Problem text={error} />
    {state === 'saved' ? <Tag tone="good">Saved</Tag> : several ? <p>Choose a store at the top of the menu first, and tell it again.</p>
      : <div className="actions"><button className="primary" disabled={busy} onClick={() => void save()}>Save</button><button onClick={() => setState('dropped')}>Not right</button></div>}</div>;
}

export function AssistantPage() {
  const { data, error, reload } = useLoad<AssistantState>('assistant');
  const [text, setText] = useState('');
  const [said, setSaid] = useState<({ question: string } & Answer)[]>([]);
  const { busy, error: problem, run } = useAction();
  const ask = (question: string) => run(async () => {
    const found = await post<Answer>('assistant', { text: question }, 100_000);
    setSaid((old) => [{ question, ...found }, ...old]);
    setText('');
  });
  if (!data) return <Page title="Ask about your shop"><Loading error={error} /></Page>;
  return (
    <Page title="Ask about your shop" actions={data.on && <AssistantSwitch state={data} onChanged={reload} />}>
      {!data.on || !data.ready ? <AssistantSwitch state={data} onChanged={reload} /> : <>
        <form className="ask" onSubmit={(event) => { event.preventDefault(); void ask(text); }}>
          <textarea aria-label="Your question" placeholder="Ask in English, Hindi or your own language" value={text} required minLength={3} maxLength={1000} onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); event.currentTarget.form!.requestSubmit(); } }} />
          <button className="primary" disabled={busy}>{busy ? 'Looking…' : 'Ask'}</button>
        </form>
        <Problem text={problem} />
        {busy && <p className="quiet" role="status">Looking through the reports. This can take half a minute.</p>}
        {!said.length && !busy && <div className="choices">{IDEAS.map((one) => <button key={one} onClick={() => void ask(one)}>{one}</button>)}</div>}
        <ul className="messages">{said.map((one, place) => <li key={said.length - place}><b>{one.question}</b><p>{one.answer}</p>{one.prepared.map((entry) => <Entry key={entry.id} entry={entry} />)}
          {one.looked_at.length > 0 && <small>From: {one.looked_at.map((name) => REPORTS[name] ?? name).join(', ')}</small>}</li>)}</ul>
        <p className="quiet">Each question stands alone. The assistant can be wrong, so check the report before you decide something important.</p>
      </>}
    </Page>
  );
}
