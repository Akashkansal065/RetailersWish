// Cheques that wait, dues that are set off against each other, and limits for expenses.
import { useState } from 'react';
import { post, put, remove, type Customer } from '../api';
import { day, isoDay, rupees } from '../format';
import { Amount, BankPick, Confirm, Dialog, Field, Finder, Form, Loading, Page, Pick, Problem, Table, Tag, Text, Tile, useAction, useLoad, useMe } from '../ui';

interface Cheque {
  id: string; party_id: string; party: string; kind: 'customer' | 'supplier'; phone: string; number: string; bank: string; day: string; amount: number; note: string;
  state: 'waiting' | 'banked' | 'bounced' | 'cancelled'; changed_on: string | null; store: string;
}
const STATES = { waiting: 'Waiting', banked: 'Paid', bounced: 'Bounced', cancelled: 'Cancelled' };

export function ChequesPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Cheque[]>('cheques');
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<Cheque>();
  const kinds = (['customer', 'supplier'] as const).filter((kind) => can(`${kind}s.payments.edit`) && can(`${kind}s.list.view`));
  const waiting = (data ?? []).filter((one) => one.state === 'waiting');
  const total = (kind: string) => waiting.filter((one) => one.kind === kind).reduce((all, one) => all + one.amount, 0);
  return (
    <Page title="Cheques" actions={kinds.length > 0 && <button className="primary" onClick={() => setAdding(true)}>Add cheque</button>}>
      <p className="quiet">Write a cheque down when it changes hands. The dues change when it goes to the bank, and come back if it bounces.</p>
      {!data ? <Loading error={error} /> : <>
        {waiting.length > 0 && <div className="tiles"><Tile label="From customers, in hand">{rupees(total('customer'))}</Tile><Tile label="Given to suppliers, not paid yet">{rupees(total('supplier'))}</Tile></div>}
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => (kinds.includes(row.kind) && ['waiting', 'banked'].includes(row.state) ? setOpen(row) : undefined)} name="Cheques" empty="No cheques yet." columns={[
          { title: 'Date on it', get: (row) => row.day, kind: 'day', show: (row) => <>{day(row.day)} {row.state === 'waiting' && row.day <= isoDay() && <Tag tone="warn">{row.kind === 'customer' ? 'Take it to the bank' : 'The bank can pay it'}</Tag>}</> },
          { title: 'Name', get: (row) => row.party, show: (row) => <>{row.party}<small>{row.kind === 'customer' ? 'Customer' : 'Supplier'}</small></> },
          { title: 'Cheque', get: (row) => row.number, show: (row) => <>{row.number}<small>{[row.bank, row.note].filter(Boolean).join(', ')}</small></> },
          { title: 'Amount', get: (row) => row.amount, kind: 'money' },
          { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'banked' ? 'good' : row.state === 'bounced' ? 'warn' : ''}>{STATES[row.state]}</Tag> },
        ]} /></>}
      {adding && <Dialog title="Add cheque" onClose={() => setAdding(false)}><ChequeForm kinds={kinds} onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} /></Dialog>}
      {open && <ChequeDialog cheque={open} onClose={() => setOpen(undefined)} onDone={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

function ChequeForm({ kinds, onClose, onSaved }: { kinds: ('customer' | 'supplier')[]; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [kind, setKind] = useState<string>(kinds[0]);
  const { data, error } = useLoad<Customer[]>(`${kind}s`);
  const [who, setWho] = useState<Customer>();
  const [form, setForm] = useState({ number: '', bank: '', day: isoDay(), note: '' });
  const [amount, setAmount] = useState<number | null>(null);
  return <Form disabled={!who} onCancel={onClose} save={async () => { await post('cheques', { id, party_id: who!.id, amount, ...form }); onSaved(); }}>
    {kinds.length > 1 && <Pick label="What is it?" value={kind} onChange={(next) => { setKind(next); setWho(undefined); }} options={[['customer', 'A customer gave it'], ['supplier', 'The shop gave it to a supplier']]} />}
    <Field label={kind === 'customer' ? 'Customer' : 'Supplier'}>{who ? <span className="chosen">{who.name} <button type="button" className="plain" onClick={() => setWho(undefined)}>Change</button></span>
      : data ? <Finder list={data} label={kind === 'customer' ? 'Customer' : 'Supplier'} placeholder="Name or phone" onPick={setWho} /> : <Loading error={error} />}</Field>
    <div className="two"><Amount label="Amount" value={amount} onChange={setAmount} required /><Text label="Date on the cheque" type="date" value={form.day} onChange={(value) => setForm({ ...form, day: value })} required /></div>
    <div className="two"><Text label="Cheque number" value={form.number} onChange={(number) => setForm({ ...form, number })} required maxLength={30} inputMode="numeric" /><Text label="Bank" value={form.bank} onChange={(bank) => setForm({ ...form, bank })} maxLength={60} /></div>
    <Text label="Note" value={form.note} onChange={(note) => setForm({ ...form, note })} maxLength={300} />
  </Form>;
}

function ChequeDialog({ cheque, onClose, onDone }: { cheque: Cheque; onClose: () => void; onDone: () => void }) {
  const [account, setAccount] = useState('');
  const [charge, setCharge] = useState<number | null>(null);
  const { busy, error, run } = useAction();
  const mine = cheque.kind === 'supplier';
  return <Dialog title={`Cheque ${cheque.number}, ${cheque.party}`} onClose={onClose}>
    <p><b>{rupees(cheque.amount)}</b>, for {day(cheque.day)}</p>
    {cheque.state === 'waiting' ? <>
      {cheque.day > isoDay() ? <p>The bank takes it from {day(cheque.day)} on.</p> : <BankPick method="bank" value={account} onChange={setAccount} />}
      <Problem text={error} />
      <div className="actions end"><button disabled={busy} onClick={() => void run(async () => { await post(`cheques/${cheque.id}/cancel`); onDone(); })}>{mine ? 'Cancel it' : 'Give it back'}</button>
        {cheque.day <= isoDay() && <button className="primary" disabled={busy} onClick={() => void run(async () => { await post(`cheques/${cheque.id}/banked`, { account: account || null }); onDone(); })}>{mine ? 'The bank paid it' : 'It went to the bank'}</button>}</div>
    </> : <Form label="It bounced" danger onCancel={onClose} save={async () => { await post(`cheques/${cheque.id}/bounced`, { charge: charge ?? 0 }); onDone(); }}>
      <p>The dues come back, and the money leaves the bank again.</p>
      {!mine && <Amount label="Charge for the customer" value={charge} onChange={setCharge} hint="Such as what your bank takes for it. It is added to their dues." />}
    </Form>}
  </Dialog>;
}

export function SetOffDialog({ id, name, balance, other, onClose, onDone }: {
  id: string; name: string; balance: number; other: { id: string; name: string; balance: number } | null; onClose: () => void; onDone: () => void;
}) {
  const suppliers = useLoad<Customer[]>(other ? null : 'suppliers');
  const [entry] = useState(() => crypto.randomUUID());
  const { busy, error, run } = useAction();
  const amount = other ? Math.min(balance, other.balance) : 0;
  if (!other) return <Dialog title={`${name} is also a supplier`} onClose={onClose}>
    <p>Choose them in the list of suppliers. Then you can set off what each side owes, and pay only the difference.</p>
    <Problem text={error} />
    {suppliers.data ? <Finder list={suppliers.data} autoFocus label="Supplier" placeholder="Name or phone" onPick={(one) => void run(async () => { await put(`customers/${id}/same-as`, { supplier_id: one.id }); onDone(); })} /> : <Loading error={suppliers.error} />}
  </Dialog>;
  return <Dialog title={`${name} and ${other.name}`} onClose={onClose}>
    <dl className="facts"><dt>They owe the shop</dt><dd>{rupees(balance)}</dd><dt>The shop owes them</dt><dd>{rupees(other.balance)}</dd></dl>
    <Problem text={error} />
    <div className="actions end"><button disabled={busy} onClick={() => void run(async () => { await put(`customers/${id}/same-as`, { supplier_id: null }); onDone(); })}>Not the same person</button>
      {amount > 0 && <button className="primary" disabled={busy} onClick={() => void run(async () => { await post(`customers/${id}/set-off`, { id: entry }); onDone(); })}>Set off {rupees(amount)}</button>}</div>
  </Dialog>;
}

export interface ExpenseLimit { id: string; category: string; amount: number; spent: number }

export function LimitsDialog({ edit, onClose }: { edit: boolean; onClose: () => void }) {
  const { data, error, reload } = useLoad<ExpenseLimit[]>('expense-limits');
  const [id, setId] = useState(() => crypto.randomUUID());
  const [category, setCategory] = useState('');
  const [amount, setAmount] = useState<number | null>(null);
  const [gone, setGone] = useState<ExpenseLimit>();
  return <Dialog title="Limits for a month" onClose={onClose}>
    <p>The screen warns when an expense goes above its limit. It stops nothing.</p>
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} empty="No limits yet." columns={[
      { title: 'For', get: (row) => row.category, show: (row) => <>{row.category} {row.spent > row.amount && <Tag tone="warn">Above the limit</Tag>}</> },
      { title: 'Spent this month', get: (row) => row.spent, kind: 'money' }, { title: 'Limit', get: (row) => row.amount, kind: 'money' },
      { title: ' ', get: () => '', show: (row) => edit && <button className="plain" aria-label={`Remove ${row.category}`} onClick={() => setGone(row)}>✕</button> },
    ]} />}
    {edit && <Form label="Set limit" save={async () => { await post('expense-limits', { id, category, amount }); setId(crypto.randomUUID()); setCategory(''); setAmount(null); reload(); }}>
      <div className="two"><Text label="For" value={category} onChange={setCategory} required maxLength={120} list="limit-categories" /><Amount label="At most in a month" value={amount} onChange={setAmount} required /></div>
    </Form>}
    {gone && <Confirm title="Remove this limit?" text={gone.category} label="Remove" onClose={() => setGone(undefined)} action={async () => { await remove(`expense-limits/${gone.id}`); setGone(undefined); reload(); }} />}
  </Dialog>;
}
