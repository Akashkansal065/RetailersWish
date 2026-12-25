import { useState } from 'react';
import { post, type Business } from '../api';
import { day, isoDay, METHODS, percent, rupees, when } from '../format';
import {
  Amount, Confirm, Dialog, Field, Form, Loading, MethodPick, Page, PeriodPick, query, storeColumn, Table, Tag, Text, thisMonth, Tile, today, Problem, useAction, useLoad, useMe, Pick, BankPick,
} from '../ui';
import { LimitsDialog, type ExpenseLimit } from './Cheques';
import { printOwnInvoice } from '../printing';
import { gstinProblem } from '../gst';
import { TdsDialog, TdsFields, type TdsKind, type TdsTaken } from './Tds';

interface Expense { shares: { store: string; amount: number }[] | null; own_number: string | null; taxable: number | null; cgst: number | null; sgst: number | null; igst: number | null; tds: number | null; payee: string | null; id: string; at: string; method: string; amount: number; category: string; note: string; by: string; cancelled: boolean; store: string;
  supplier: string | null; gstin: string | null; bill_number: string | null; bill_day: string | null; gst_bp: number | null; gst: number | null; claimed: boolean | null; reverse: boolean | null }
const CATEGORIES = ['Rent', 'Salaries', 'Electricity', 'Transport', 'Packing', 'Repairs', 'Tea and snacks', 'Phone and internet', 'Cash taken by owner', 'Cash put in the bank'];

export function ExpensesPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [adding, setAdding] = useState(false);
  const [cancel, setCancel] = useState<Expense>();
  const [monthly, setMonthly] = useState(false);
  const [limiting, setLimiting] = useState(false);
  const [taxing, setTaxing] = useState(false);
  const { data: business } = useLoad<Business>('business');
  const { data, error, reload } = useLoad<Expense[]>(`expenses?${query(period)}`);
  const edit = can('money.expenses.edit');
  return (
    <Page title="Expenses" actions={<>
      <button onClick={() => setLimiting(true)}>Limits</button>
      <button onClick={() => setTaxing(true)}>Income tax (TDS)</button>
      <button onClick={() => setMonthly(true)}>Every month</button>
      {edit && <button className="primary" onClick={() => setAdding(true)}>Add expense</button>}</>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} name="Expenses" total empty="No expenses in this period." columns={[
          { title: 'Date', get: (row) => row.at, kind: 'time' },
          { title: 'For', get: (row) => row.category, show: (row) => <>{row.category} {row.cancelled && <Tag tone="warn">Cancelled</Tag>}</> },
          { title: 'Note', get: (row) => row.note, show: (row) => <>{row.note}{Boolean(row.tds) && <small>{rupees(row.tds)} income tax taken off, {row.payee}</small>}{row.shares && <small>Shared: {row.shares.map((one) => `${one.store} ${rupees(one.amount)}`).join(', ')}</small>}</> },
          ...(data.some((row) => row.supplier) ? [
            { title: 'Supplier bill', get: (row: Expense) => row.supplier && `${row.supplier}, ${row.bill_number}`, show: (row: Expense) => row.supplier && <>{row.supplier}<small>{row.bill_number}, {day(row.bill_day!)}</small></> },
            { title: 'GST', get: (row: Expense) => (row.cancelled ? 0 : row.gst), kind: 'money' as const, show: (row: Expense) => row.gst != null && <>{rupees(row.gst)}<small>{row.reverse ? 'You pay it to the government' : row.claimed ? 'Claimed back' : 'Not claimed'}</small></> },
          ] : []),
          { title: 'Paid by', get: (row) => METHODS[row.method] },
          { title: 'Entered by', get: (row) => row.by },
          ...(several ? [storeColumn] : []),
          { title: 'Amount', get: (row) => (row.cancelled ? 0 : row.amount), kind: 'money' },
          { title: ' ', get: () => '', show: (row) => !row.cancelled && <span className="actions">{row.own_number && business && <button className="plain link" onClick={() => printOwnInvoice({ ...row, own_number: row.own_number! }, business)}>Own invoice</button>}
            {edit && <button className="plain link" onClick={() => setCancel(row)}>Cancel</button>}</span> },
        ]} />
      )}
      {adding && <Dialog title="Add expense" onClose={() => setAdding(false)}><ExpenseForm onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} /></Dialog>}
      {monthly && <Dialog title="Expenses that repeat every month" wide onClose={() => { setMonthly(false); reload(); }}><Repeating edit={edit} /></Dialog>}
      {taxing && <TdsDialog edit={edit} onClose={() => setTaxing(false)} />}
      {limiting && <LimitsDialog edit={edit} onClose={() => setLimiting(false)} />}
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
  const [on, setOn] = useState(isoDay);
  const [note, setNote] = useState('');
  const { data: business } = useLoad<Business>('business');
  const [taxed, setTaxed] = useState(false);
  const { can } = useMe();
  const { data: staff } = useLoad<{ id: string; name: string; left_on: string | null }[]>(can('staff.employees.view') ? 'employees' : null);
  const [who, setWho] = useState('');
  const [account, setAccount] = useState('');
  const [tds, setTds] = useState<TdsTaken | null>(null);
  const [shares, setShares] = useState<Share[] | null>(null);
  const { data: kinds } = useLoad<TdsKind[]>('tds-kinds');
  const { data: limits } = useLoad<ExpenseLimit[]>('expense-limits');
  const limit = limits?.find((one) => one.category.toLowerCase() === category.trim().toLowerCase());
  const [tax, setTax] = useState({ supplier: '', gstin: '', bill_number: '', bill_day: isoDay(), gst_bp: 1800, interstate: false, reverse: false, claim: true });
  const set = (part: Partial<typeof tax>) => setTax({ ...tax, ...part });
  const gst = amount ? (tax.reverse ? Math.round(amount * tax.gst_bp / 10000) : Math.round(amount * tax.gst_bp / (10000 + tax.gst_bp))) : 0;
  const moving = category === 'Cash taken by owner' || category === 'Cash put in the bank';
  return (
    <Form onCancel={onClose} save={async () => {
      await post('expenses', { id, amount, category, method, note, tax: taxed && !moving ? { ...tax, gstin: tax.gstin || null } : null, day: method !== 'cash' && on !== isoDay() ? on : null, employee_id: moving ? null : who || null, account: method === 'cash' || moving ? null : account || null, tds: moving || who ? null : tds, shares: moving ? [] : sharesOf(shares, amount) });
      onSaved();
    }}>
      <Amount label="Amount" value={amount} onChange={setAmount} required autoFocus />
      <Text label="For" value={category} onChange={setCategory} list="categories" required maxLength={120} hint={category === 'Salaries' ? 'Not for people who get a payslip here. Pay them under “Salaries”, or the cost counts twice.' : 'Choose one, or type your own'} />
      <datalist id="categories">{CATEGORIES.map((one) => <option key={one} value={one} />)}</datalist>
      {!moving && !!staff?.length && <Pick label="Paid with" value={who} onChange={(value) => { setWho(value); if (value) setMethod('cash'); }}
        options={[['', 'Money of the shop'], ...staff.filter((one) => !one.left_on || one.left_on >= isoDay()).map((one): [string, string] => [one.id, `${one.name}'s own money`])]} />}
      {who && !moving ? <p className="quiet">It lowers the advance they owe. The rest is added to what the shop owes them, under “Salaries”.</p> : <><MethodPick value={method} onChange={setMethod} />{!moving && <BankPick method={method} value={account} onChange={setAccount} />}</>}
      {Boolean(kinds?.length) && !moving && !who && amount && <TdsFields kinds={kinds!} amount={amount - (taxed && !tax.reverse ? gst : 0)} payee={taxed ? tax.supplier : ''} day={method !== 'cash' ? on : null} onChange={setTds} />}
      {tds && tds.tds > 0 && amount && <p><b>Pay {rupees(amount - tds.tds)}</b>, and {rupees(tds.tds)} to the government.</p>}
      {limit && amount && limit.spent + amount > limit.amount && <div className="warning">With this, {limit.category} comes to {rupees(limit.spent + amount)} this month. You set a limit of {rupees(limit.amount)}.</div>}
      {method !== 'cash' && <Text label="Paid on" type="date" value={on} onChange={setOn} max={isoDay()} required />}
      <Text label="Note" value={note} onChange={setNote} maxLength={300} />
      {!moving && <SharePick amount={amount} value={shares} onChange={setShares} />}
      {business && business.gst_scheme !== 'unregistered' && !moving && (
        <label className="check"><input type="checkbox" checked={taxed} onChange={(event) => setTaxed(event.target.checked)} />There is a GST bill for this</label>)}
      {taxed && !moving && <>
        <Text label="Supplier" value={tax.supplier} onChange={(supplier) => set({ supplier })} required maxLength={120} />
        <Text label="Supplier's GSTIN" value={tax.gstin} onChange={(gstin) => set({ gstin })} required={!tax.reverse} maxLength={15} hint={gstinProblem(tax.gstin)} />
        <div className="two">
          <Text label="Bill number" value={tax.bill_number} onChange={(bill_number) => set({ bill_number })} required maxLength={60} />
          <Field label="Bill date"><input type="date" required max={isoDay()} value={tax.bill_day} onChange={(event) => set({ bill_day: event.target.value })} /></Field>
        </div>
        <Amount label="GST %" value={tax.gst_bp} onChange={(gst_bp) => set({ gst_bp: gst_bp ?? 0 })} required />
        <label className="check"><input type="checkbox" checked={tax.interstate} onChange={(event) => set({ interstate: event.target.checked })} />The supplier is in another state (IGST)</label>
        <label className="check"><input type="checkbox" checked={tax.reverse} onChange={(event) => set({ reverse: event.target.checked })} />Reverse charge: the shop pays the GST itself</label>
        {business?.gst_scheme === 'regular' && <label className="check"><input type="checkbox" checked={tax.claim} onChange={(event) => set({ claim: event.target.checked })} />Claim this GST back</label>}
        {gst > 0 && <p className="quiet">{tax.reverse ? `${rupees(gst)} GST (${percent(tax.gst_bp)}) comes on top. The shop owes it to the government.` : `The amount includes ${rupees(gst)} GST.`}
          {tax.claim && business?.gst_scheme === 'regular' && ' Some GST can never be claimed, such as on food for staff. Ask your accountant.'}</p>}
      </>}
    </Form>
  );
}

interface Share { store_id: string; amount: number | null }

function sharesOf(shares: Share[] | null, amount: number | null) {
  const found = (shares ?? []).filter((one) => one.amount);
  if (found.length && found.reduce((all, one) => all + one.amount!, 0) !== amount) throw new Error('The shares of the stores must add up to the amount');
  return found;
}

/** Which stores bear a cost, such as the rent of a common godown. It starts with equal parts. */
function SharePick({ amount, value, onChange }: { amount: number | null; value: Share[] | null; onChange: (shares: Share[] | null) => void }) {
  const { me } = useMe();
  if (me.stores.length < 2 || me.store_id) return null;
  const equal = () => me.stores.map((one, place) => {
    const part = Math.floor((amount ?? 0) / me.stores.length);
    return { store_id: one.id, amount: place ? part : (amount ?? 0) - part * (me.stores.length - 1) };
  });
  const left = (amount ?? 0) - (value ?? []).reduce((all, one) => all + (one.amount ?? 0), 0);
  return <>
    <label className="check"><input type="checkbox" checked={Boolean(value)} disabled={!amount && !value} onChange={(event) => onChange(event.target.checked ? equal() : null)} />Several stores share this cost</label>
    {value && <div className="grid">{me.stores.map((store, place) => <Amount key={store.id} label={store.name} value={value[place].amount} onChange={(part) => onChange(value.map((one, at) => (at === place ? { ...one, amount: part } : one)))} />)}</div>}
    {value && left !== 0 && <p className="quiet">{left > 0 ? `${rupees(left)} is not shared out yet.` : `The shares are ${rupees(-left)} more than the amount.`} <button type="button" className="plain link" onClick={() => onChange(equal())}>Share it equally</button></p>}
    {value && <p className="quiet">The money leaves the store that pays. “Profit by store” counts the shares.</p>}
  </>;
}

interface Monthly { shared: number; id: string; category: string; amount: number; method: string; note: string; day: number; next_on: string; store: string }

function Repeating({ edit }: { edit: boolean }) {
  const { several } = useMe();
  const { data, error, reload } = useLoad<Monthly[]>('repeating-expenses');
  const [round, setRound] = useState(0);
  const { error: problem, run } = useAction();
  if (!data) return <Loading error={error} />;
  return <>
    <p className="quiet">These enter themselves on their day. Only put things here that are always the same and always paid.</p>
    <Problem text={problem} />
    <Table rows={data} rowKey={(row) => row.id} empty="Nothing repeats yet." columns={[
      { title: 'For', get: (row) => row.category, show: (row) => <>{row.category}<small>{row.note}</small>{row.shared > 0 && <small>Shared by {row.shared} stores</small>}</> }, { title: 'Next on', get: (row) => row.next_on, kind: 'day' },
      { title: 'Paid by', get: (row) => METHODS[row.method] }, ...(several ? [storeColumn] : []), { title: 'Amount', get: (row) => row.amount, kind: 'money' },
      { title: ' ', get: () => '', show: (row) => edit && <button className="plain link" onClick={() => void run(async () => { await post(`repeating-expenses/${row.id}/stop`); reload(); })}>Stop</button> },
    ]} />
    {edit && (several ? <p className="quiet">Choose one store at the top of the menu to add one.</p> : <MonthlyForm key={round} onSaved={() => { setRound(round + 1); reload(); }} />)}
  </>;
}

function MonthlyForm({ onSaved }: { onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [amount, setAmount] = useState<number | null>(null);
  const [category, setCategory] = useState('');
  const [method, setMethod] = useState('bank');
  const [note, setNote] = useState('');
  const [on, setOn] = useState<number | null>(1);
  const [shares, setShares] = useState<Share[] | null>(null);
  return (
    <Form label="Add" save={async () => { await post('repeating-expenses', { id, amount, category, method, note, day: on, shares: sharesOf(shares, amount) }); onSaved(); }}>
      <h3>Add one</h3>
      <Text label="For" value={category} onChange={setCategory} list="monthly" required maxLength={120} />
      <datalist id="monthly">{CATEGORIES.map((one) => <option key={one} value={one} />)}</datalist>
      <Amount label="Amount" value={amount} onChange={setAmount} required />
      <Amount label="Day of the month" places={0} value={on} onChange={setOn} required hint="1 to 31. In a shorter month it is the last day." />
      <MethodPick value={method} onChange={setMethod} />
      <Text label="Note" value={note} onChange={setNote} maxLength={300} />
      <SharePick amount={amount} value={shares} onChange={setShares} />
    </Form>
  );
}

const KINDS: Record<string, string> = {
  sale: 'Bills', refund: 'Refunds to customers', customer_payment: 'Received from customers', supplier_payment: 'Paid to suppliers',
  purchase: 'Paid with purchases', expense: 'Expenses', voucher: 'Gift vouchers sold', journal: 'Moved, or a journal entry', reversal: 'Cancelled entries', salary: 'Salaries', staff_advance: 'Advances to staff', crate_deposit: 'Deposits for crates',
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
  sale: 'Bill', refund: 'Refund', customer_payment: 'Customer payment', supplier_payment: 'Supplier payment', purchase: 'Purchase', expense: 'Expense', voucher: 'Gift voucher', journal: 'Journal entry', reversal: 'Cancelled', salary: 'Salary', staff_advance: 'Staff advance', crate_deposit: 'Crate deposit',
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
