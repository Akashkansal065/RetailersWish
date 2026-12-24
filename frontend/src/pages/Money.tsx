import { useState } from 'react';
import { post } from '../api';
import { METHODS, rupees, when } from '../format';
import {
  Amount, Confirm, Dialog, Form, Loading, MethodPick, Page, PeriodPick, query, storeColumn, Table, Tag, Text, thisMonth, Tile, today,
  useLoad, useMe,
} from '../ui';

interface Expense { id: string; at: string; method: string; amount: number; category: string; note: string; by: string; cancelled: boolean; store: string }
const CATEGORIES = ['Rent', 'Salaries', 'Electricity', 'Transport', 'Packing', 'Repairs', 'Tea and snacks', 'Phone and internet', 'Cash taken by owner', 'Cash put in the bank'];

export function ExpensesPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [adding, setAdding] = useState(false);
  const [cancel, setCancel] = useState<Expense>();
  const { data, error, reload } = useLoad<Expense[]>(`expenses?${query(period)}`);
  const edit = can('money.expenses.edit');
  return (
    <Page title="Expenses" actions={edit && <button className="primary" onClick={() => setAdding(true)}>Add expense</button>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} name="Expenses" total empty="No expenses in this period." columns={[
          { title: 'Date', get: (row) => row.at, kind: 'time' },
          { title: 'For', get: (row) => row.category, show: (row) => <>{row.category} {row.cancelled && <Tag tone="warn">Cancelled</Tag>}</> },
          { title: 'Note', get: (row) => row.note },
          { title: 'Paid by', get: (row) => METHODS[row.method] },
          { title: 'Entered by', get: (row) => row.by },
          ...(several ? [storeColumn] : []),
          { title: 'Amount', get: (row) => (row.cancelled ? 0 : row.amount), kind: 'money' },
          { title: ' ', get: () => '', show: (row) => edit && !row.cancelled && <button className="plain link" onClick={() => setCancel(row)}>Cancel</button> },
        ]} />
      )}
      {adding && <Dialog title="Add expense" onClose={() => setAdding(false)}><ExpenseForm onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} /></Dialog>}
      {cancel && <Confirm title="Cancel this expense?" label="Cancel expense" onClose={() => setCancel(undefined)}
        text={`${rupees(cancel.amount)} for ${cancel.category} will be reversed. Both entries stay in the day book.`}
        action={async () => { await post(`expenses/${cancel.id}/cancel`); setCancel(undefined); reload(); }} />}
    </Page>
  );
}

function ExpenseForm({ onSaved, onClose }: { onSaved: () => void; onClose: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [amount, setAmount] = useState<number | null>(null);
  const [category, setCategory] = useState('');
  const [method, setMethod] = useState('cash');
  const [note, setNote] = useState('');
  return (
    <Form onCancel={onClose} save={async () => { await post('expenses', { id, amount, category, method, note }); onSaved(); }}>
      <Amount label="Amount" value={amount} onChange={setAmount} required autoFocus />
      <Text label="For" value={category} onChange={setCategory} list="categories" required maxLength={120} hint={category === 'Salaries' ? 'Not for people who get a payslip here. Pay them under “Salaries”, or the cost counts twice.' : 'Choose one, or type your own'} />
      <datalist id="categories">{CATEGORIES.map((one) => <option key={one} value={one} />)}</datalist>
      <MethodPick value={method} onChange={setMethod} />
      <Text label="Note" value={note} onChange={setNote} maxLength={300} />
    </Form>
  );
}

const KINDS: Record<string, string> = {
  sale: 'Bills', refund: 'Refunds to customers', customer_payment: 'Received from customers', supplier_payment: 'Paid to suppliers',
  purchase: 'Paid with purchases', expense: 'Expenses', voucher: 'Gift vouchers sold', journal: 'Moved, or a journal entry', reversal: 'Cancelled entries', salary: 'Salaries', staff_advance: 'Advances to staff',
};

interface ClosingData {
  now: { since: string | null; opening: number; movements: { kind: string; amount: number }[]; expected: number };
  past: { id: string; at: string; expected: number; counted: number; difference: number; kept: number; note: string; by: string }[];
}
const NOTES = [500, 200, 100, 50, 20, 10, 5, 2, 1];

export function ClosingPage() {
  const { can, several } = useMe();
  const { data, error, reload } = useLoad<ClosingData>(several ? null : 'closing');
  const [counting, setCounting] = useState(false);
  const [done, setDone] = useState<{ expected: number; counted: number; difference: number }>();
  if (several) return <Page title="Cash closing"><p>Each store closes its own cash. Choose one store at the top of the menu.</p></Page>;
  if (!data) return <Page title="Cash closing"><Loading error={error} /></Page>;
  const { now, past } = data;
  return (
    <Page title="Cash closing" actions={<>
      <button onClick={reload}>Refresh</button>
      {can('money.closing.edit') && <button className="primary" onClick={() => setCounting(true)}>Count and close</button>}
    </>}>
      {done && <div className="done" role="status">Closed. {done.difference === 0 ? 'The cash matched exactly.'
        : `The drawer was ${done.difference < 0 ? 'short' : 'over'} by ${rupees(Math.abs(done.difference))}.`}</div>}
      <div className="card narrow">
        <h2>Cash that should be in the drawer</h2>
        <dl className="totals">
          <dt>{now.since ? `Kept at the last closing, ${when(now.since)}` : 'Starting cash'}</dt><dd>{rupees(now.opening)}</dd>
          {now.movements.map((one) => <Row key={one.kind} label={KINDS[one.kind]} amount={one.amount} />)}
          <dt><b>Expected</b></dt><dd><b>{rupees(now.expected)}</b></dd>
        </dl>
        <p className="quiet">Bills that a counter has not sent yet are not included. Check that every counter shows “All bills sent” before closing.</p>
      </div>
      <h2>Earlier closings</h2>
      <Table rows={past} rowKey={(row) => row.id} name="Cash closings" empty="No closings yet." columns={[
        { title: 'Date', get: (row) => row.at, kind: 'time' },
        { title: 'Expected', get: (row) => row.expected, kind: 'money' },
        { title: 'Counted', get: (row) => row.counted, kind: 'money' },
        { title: 'Difference', get: (row) => row.difference, kind: 'money', show: (row) => (row.difference ? <Tag tone="warn">{rupees(row.difference)}</Tag> : 'None') },
        { title: 'Kept in drawer', get: (row) => row.kept, kind: 'money' },
        { title: 'Note', get: (row) => row.note },
        { title: 'By', get: (row) => row.by },
      ]} />
      {counting && <Dialog title="Count the cash" onClose={() => setCounting(false)}>
        <CountForm onClose={() => setCounting(false)} onSaved={(result) => { setDone(result); setCounting(false); reload(); }} />
      </Dialog>}
    </Page>
  );
}
const Row = ({ label, amount }: { label: string; amount: number }) => <><dt>{label}</dt><dd>{rupees(amount)}</dd></>;

function CountForm({ onSaved, onClose }: { onSaved: (result: { expected: number; counted: number; difference: number }) => void; onClose: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [counted, setCounted] = useState<number | null>(null);
  const [kept, setKept] = useState<number | null>(0);
  const [note, setNote] = useState('');
  const count = (value: number, text: string) => {
    const next = { ...notes, [value]: text.replace(/\D/g, '').slice(0, 6) };
    setNotes(next);
    setCounted(NOTES.reduce((all, one) => all + one * 100 * Number(next[one] || 0), 0));
  };
  return (
    <Form label="Close" onCancel={onClose} save={async () => onSaved(await post('closing', { id, counted, kept, note }))}>
      <div className="notes">{NOTES.map((value) => (
        <label key={value}>₹{value} ×<input inputMode="numeric" value={notes[value] ?? ''} aria-label={`Number of ${value} rupee notes or coins`} onChange={(e) => count(value, e.target.value)} /></label>
      ))}</div>
      <Amount label="Cash counted" value={counted} onChange={setCounted} required hint="Filled in from the notes above, or type it" />
      <Amount label="Cash kept in the drawer for tomorrow" value={kept} onChange={setKept} required
        hint={counted != null && kept != null && kept <= counted ? `${rupees(counted - kept)} leaves the drawer, for the bank or the safe` : undefined} />
      <Text label="Note" value={note} onChange={setNote} maxLength={300} />
    </Form>
  );
}

interface Book {
  totals: { method: string; money_in: number; money_out: number }[];
  entries: { id: string; at: string; kind: string; method: string; amount: number; category: string; note: string; by: string; number: string | null; party: string; store: string }[];
}
const ONE: Record<string, string> = {
  sale: 'Bill', refund: 'Refund', customer_payment: 'Customer payment', supplier_payment: 'Supplier payment', purchase: 'Purchase', expense: 'Expense', voucher: 'Gift voucher', journal: 'Journal entry', reversal: 'Cancelled', salary: 'Salary', staff_advance: 'Staff advance',
};

export function DaybookPage() {
  const { several } = useMe();
  const [period, setPeriod] = useState(today);
  const { data, error } = useLoad<Book>(`daybook?${query(period)}`);
  return (
    <Page title="Day book">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {!data ? <Loading error={error} /> : <>
        <div className="tiles">{data.totals.map((one) => (
          <Tile key={one.method} label={METHODS[one.method]}>{rupees(one.money_in - one.money_out)}<small>In {rupees(one.money_in)}, out {rupees(one.money_out)}</small></Tile>
        ))}</div>
        <Table rows={data.entries} rowKey={(row) => row.id} name="Day book" empty="No money moved in this period." columns={[
          { title: 'Time', get: (row) => row.at, kind: 'time' },
          { title: 'Entry', get: (row) => [ONE[row.kind], row.number, row.category].filter(Boolean).join(' ') },
          { title: 'Who', get: (row) => row.party },
          { title: 'Note', get: (row) => row.note },
          { title: 'By', get: (row) => METHODS[row.method] },
          { title: 'In', get: (row) => (row.amount > 0 ? row.amount : null), kind: 'money' },
          { title: 'Out', get: (row) => (row.amount < 0 ? -row.amount : null), kind: 'money' },
          { title: 'Entered by', get: (row) => row.by },
          ...(several ? [storeColumn] : []),
        ]} />
      </>}
    </Page>
  );
}
