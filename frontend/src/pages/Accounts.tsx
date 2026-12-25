import { useState, type ReactNode } from 'react';
import { patch, post } from '../api';
import { isoDay, rupees } from '../format';
import {
  Amount, Confirm, Dialog, Field, Form, Loading, NumberInput, Page, PeriodPick, Pick, Problem, query, Table, Tag, Text, thisMonth, useAction, useLoad, useMe,
  type Period,
} from '../ui';

interface Account { code: string; name: string; group: string; manual: boolean; own: boolean; active: boolean; balance: number }
interface All { groups: Record<string, { name: string; side: 'asset' | 'liability' | 'income' | 'expense' }>; accounts: Account[] }

export function AccountsPage() {
  const { can } = useMe();
  const [day, setDay] = useState(isoDay);
  const [open, setOpen] = useState<Account>();
  const [adding, setAdding] = useState(false);
  const { data, error, reload } = useLoad<All>(`accounts?day=${day}`);
  const edit = can('money.accounts.edit');
  const shown = data?.accounts.filter((one) => one.balance || one.own) ?? [];
  return (
    <Page title="Accounts" actions={edit && <button onClick={() => setAdding(true)}>Add account</button>}>
      <div className="filters"><Text label="Balances at the end of" type="date" value={day} max={isoDay()} onChange={(value) => value && setDay(value)} /></div>
      <p className="quiet">Bills, payments, expenses and cash closings enter themselves here. All stores together.</p>
      {!data ? <Loading error={error} /> : (
        <Table name="Trial balance" total rows={shown} rowKey={(row) => row.code} onRow={setOpen} empty="Nothing has happened yet." columns={[
          { title: 'Account', get: (row) => row.name, show: (row) => <>{row.name} {!row.active && <Tag>Not used</Tag>} {row.code === 'clearing' && <Tag tone="warn">Look at these</Tag>}</> },
          { title: 'Kind', get: (row) => data.groups[row.group].name },
          { title: 'Debit', get: (row) => (row.balance > 0 ? row.balance : null), kind: 'money' },
          { title: 'Credit', get: (row) => (row.balance < 0 ? -row.balance : null), kind: 'money' },
        ]} />
      )}
      {open && <EntriesDialog code={open.code} name={open.name} onClose={() => setOpen(undefined)}
        more={open.own && edit && <EditAccount account={open} onSaved={() => { setOpen(undefined); reload(); }} />} />}
      {adding && data && <Dialog title="Add account" onClose={() => setAdding(false)}>
        <NewAccount groups={data.groups} onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} /></Dialog>}
    </Page>
  );
}

const KINDS = ['bank', 'expense', 'income', 'fixed', 'loan', 'receivable', 'payable', 'capital'];
function NewAccount({ groups, onClose, onSaved }: { groups: All['groups']; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [name, setName] = useState('');
  const [group, setGroup] = useState('expense');
  return (
    <Form onCancel={onClose} save={async () => { await post('accounts', { id, name, group }); onSaved(); }}>
      <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus />
      <Pick label="Kind" value={group} onChange={setGroup} options={KINDS.map((one) => [one, one === 'bank' ? 'Another bank account' : groups[one].name])} />
    </Form>
  );
}

function EditAccount({ account, onSaved }: { account: Account; onSaved: () => void }) {
  const [name, setName] = useState(account.name);
  const [active, setActive] = useState(account.active);
  return (
    <details><summary>Change this account</summary>
      <Form save={async () => { await patch(`accounts/${account.code}`, { name, active }); onSaved(); }}>
        <Text label="Name" value={name} onChange={setName} required maxLength={120} />
        <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> In use</label>
      </Form>
    </details>
  );
}

const SOURCES: Record<string, string> = {
  sale: 'Bill', sale_return: 'Return', sale_credit: 'Credit note', sale_debit: 'Debit note', purchase: 'Purchase', purchase_return: 'Purchase return',
  purchase_credit: 'Debit note to supplier', purchase_debit: 'Supplier charged more', refund: 'Refund', customer_payment: 'Customer payment',
  supplier_payment: 'Supplier payment', expense: 'Expense', voucher: 'Credit or voucher', points: 'Points', closing: 'Cash closing', opening: 'Start',
  journal: 'Journal entry', payslip: 'Payslip', salary: 'Salary', staff_advance: 'Staff advance', crate_deposit: 'Crate deposit', receipt: 'Goods without a bill', let_go: 'Dues let go',
};
interface Entries { opening: number; closing: number; entries: { at: string; source: string; ref: string; amount: number; note: string; number: string; party: string }[] }

export function EntriesDialog({ code, name, first, onClose, more }: { code: string; name: string; first?: Period; onClose: () => void; more?: ReactNode }) {
  const [period, setPeriod] = useState(first ?? thisMonth);
  const { data, error } = useLoad<Entries>(`account-entries?code=${encodeURIComponent(code)}&${query(period)}`);
  let running = data?.opening ?? 0;
  const rows = data?.entries.map((one) => ({ ...one, balance: (running += one.amount) })) ?? [];
  const side = (amount: number) => `${rupees(Math.abs(amount))}${amount ? (amount > 0 ? ' Dr' : ' Cr') : ''}`;
  return (
    <Dialog title={name} onClose={onClose} wide>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {!data ? <Loading error={error} /> : <>
        <p>Balance before: <b>{side(data.opening)}</b>. After: <b>{side(data.closing)}</b>.</p>
        <Table name={name} rows={rows} rowKey={(_, place) => String(place)} empty="Nothing in this period." columns={[
          { title: 'Date', get: (row) => row.at, kind: 'day' },
          { title: 'From', get: (row) => SOURCES[row.source] ?? row.source },
          { title: 'Number', get: (row) => row.number },
          { title: 'About', get: (row) => [row.party, row.note].filter((one, place, all) => one && all.indexOf(one) === place).join(', ') },
          { title: 'Debit', get: (row) => (row.amount > 0 ? row.amount : null), kind: 'money' },
          { title: 'Credit', get: (row) => (row.amount < 0 ? -row.amount : null), kind: 'money' },
          { title: 'Balance', get: (row) => row.balance, kind: 'money', show: (row) => side(row.balance) },
        ]} />
      </>}
      {more}
    </Dialog>
  );
}

// ---- Journal entries ----

interface Journal {
  id: string; number: string; at: string; note: string; by: string; reverses: string | null; cancelled: boolean;
  lines: { account: string; name: string; amount: number }[];
}

export function JournalsPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [making, setMaking] = useState<'move' | 'entry'>();
  const [cancel, setCancel] = useState<Journal>();
  const [copy, setCopy] = useState<Journal>();
  const [monthly, setMonthly] = useState(false);
  const { data, error, reload } = useLoad<Journal[]>(`journals?${query(period)}`);
  const accounts = useLoad<All>('accounts');
  const edit = can('money.accounts.edit');
  const done = () => { setMaking(undefined); setCopy(undefined); reload(); accounts.reload(); };
  return (
    <Page title="Journal entries" actions={edit && accounts.data && <>
      <button onClick={() => setMonthly(true)}>Every month</button>
      <button onClick={() => setMaking('entry')}>Journal entry</button>
      <button className="primary" onClick={() => setMaking('move')}>Move money</button></>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">For what no other screen records: cash put in the bank, money from or to the owner, loans, equipment, GST paid.</p>
      {several && <p className="quiet">Entries that touch a store's cash need one store chosen at the top of the menu.</p>}
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} name="Journal entries" empty="No entries in this period." columns={[
          { title: 'Number', get: (row) => row.number },
          { title: 'Date', get: (row) => row.at, kind: 'day' },
          { title: 'To (debit)', get: (row) => side(row, 1) },
          { title: 'From (credit)', get: (row) => side(row, -1) },
          { title: 'Note', get: (row) => row.note, show: (row) => <>{row.note} {row.cancelled && <Tag tone="warn">Cancelled</Tag>}</> },
          { title: 'By', get: (row) => row.by },
          { title: 'Amount', get: (row) => row.lines.reduce((all, line) => all + Math.max(0, line.amount), 0), kind: 'money' },
          { title: ' ', get: () => '', show: (row) => edit && !row.reverses && <span className="actions"><button className="plain link" onClick={() => setCopy(row)}>Copy</button>
            {!row.cancelled && <button className="plain link" onClick={() => setCancel(row)}>Cancel</button>}</span> },
        ]} />
      )}
      {monthly && <Dialog title="Entries that repeat every month" wide onClose={() => { setMonthly(false); done(); }}><RepeatingEntries /></Dialog>}
      {copy && accounts.data && <Dialog title="Journal entry" wide onClose={() => setCopy(undefined)}><EntryForm all={accounts.data} from={copy} onClose={() => setCopy(undefined)} onSaved={done} /></Dialog>}
      {making && accounts.data && <Dialog title={making === 'move' ? 'Move money' : 'Journal entry'} wide={making === 'entry'} onClose={() => setMaking(undefined)}>
        {making === 'move' ? <MoveForm all={accounts.data} onClose={() => setMaking(undefined)} onSaved={done} />
          : <EntryForm all={accounts.data} onClose={() => setMaking(undefined)} onSaved={done} />}</Dialog>}
      {cancel && <Confirm title={`Cancel ${cancel.number}?`} label="Cancel entry" onClose={() => setCancel(undefined)}
        text="An opposite entry is made with today's date. Both stay in the books."
        action={async () => { await post(`journals/${cancel.id}/cancel`, { id: crypto.randomUUID() }); setCancel(undefined); done(); }} />}
    </Page>
  );
}
interface Monthly { id: string; note: string; day: number; next_on: string; active: boolean; problem: string; lines: Journal['lines'] }

function RepeatingEntries() {
  const { data, error, reload } = useLoad<Monthly[]>('repeating-journals');
  const { error: problem, run } = useAction();
  if (!data) return <Loading error={error} />;
  return <>
    <p className="quiet">These enter themselves on their day, such as a loan that the bank takes every month. To add one, make a journal entry and tick “Repeat every month”.</p>
    <Problem text={problem} />
    <Table rows={data} rowKey={(row) => row.id} empty="Nothing repeats yet." columns={[
      { title: 'Note', get: (row) => row.note, show: (row) => <>{row.note} {!row.active && <Tag tone="warn">Stopped</Tag>}{row.problem && <small>{row.problem}</small>}</> },
      { title: 'To (debit)', get: (row) => side(row, 1) }, { title: 'From (credit)', get: (row) => side(row, -1) }, { title: 'Next on', get: (row) => (row.active ? row.next_on : null), kind: 'day' },
      { title: 'Amount', get: (row) => row.lines.reduce((all, line) => all + Math.max(0, line.amount), 0), kind: 'money' },
      { title: ' ', get: () => '', show: (row) => <button className="plain link" onClick={() => void run(async () => { await post(`repeating-journals/${row.id}/stop`); reload(); })}>{row.active ? 'Stop' : 'Remove'}</button> },
    ]} /></>;
}

const side = (row: { lines: Journal['lines'] }, sign: 1 | -1) => row.lines.filter((line) => line.amount * sign > 0).map((line) => line.name).join(', ');

/** The accounts that a person may choose, under their headings. */
export function AccountPick({ label, value, onChange, accounts, groups, bare }: {
  label: string; value: string; onChange: (value: string) => void; accounts: { code: string; name: string; group: string }[];
  groups: Record<string, { name: string }>; bare?: boolean;
}) {
  const pick = (
    <select aria-label={bare ? label : undefined} value={value} required onChange={(event) => onChange(event.target.value)}>
      <option value="">Choose</option>
      {Object.entries(groups).map(([key, group]) => {
        const inside = accounts.filter((one) => one.group === key);
        return inside.length > 0 && <optgroup key={key} label={group.name}>{inside.map((one) => <option key={one.code} value={one.code}>{one.name}</option>)}</optgroup>;
      })}
    </select>
  );
  return bare ? pick : <Field label={label}>{pick}</Field>;
}

function MoveForm({ all, onClose, onSaved }: { all: All; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [from, setFrom] = useState('safe');
  const [to, setTo] = useState('bank');
  const [amount, setAmount] = useState<number | null>(null);
  const [day, setDay] = useState(isoDay);
  const [note, setNote] = useState('');
  const accounts = all.accounts.filter((one) => one.manual && one.active);
  return (
    <Form onCancel={onClose} save={async () => {
      if (from === to) throw new Error('Choose two different accounts');
      await post('journals', { id, day, note, lines: [{ account: to, amount }, { account: from, amount: -amount! }] });
      onSaved();
    }}>
      <Amount label="Amount" value={amount} onChange={setAmount} required autoFocus />
      <AccountPick label="From" value={from} onChange={setFrom} accounts={accounts} groups={all.groups} />
      <AccountPick label="To" value={to} onChange={setTo} accounts={accounts} groups={all.groups} />
      <Text label="Date" type="date" value={day} onChange={setDay} max={isoDay()} required />
      <Text label="Note" value={note} onChange={setNote} maxLength={300} />
    </Form>
  );
}

interface Row { account: string; debit: number | null; credit: number | null }
const BLANK: Row = { account: '', debit: null, credit: null };

function EntryForm({ all, from, onClose, onSaved }: { all: All; from?: Journal; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [rows, setRows] = useState<Row[]>(() => from?.lines.map((line) => ({ ...BLANK, account: line.account, debit: line.amount > 0 ? line.amount : null, credit: line.amount < 0 ? -line.amount : null })) ?? [BLANK, BLANK]);
  const [day, setDay] = useState(isoDay);
  const [note, setNote] = useState(from?.note ?? '');
  const [repeat, setRepeat] = useState(false);
  const accounts = all.accounts.filter((one) => one.manual && one.active);
  const change = (place: number, part: Partial<Row>) => setRows(rows.map((row, i) => (i === place ? { ...row, ...part } : row)));
  const total = (key: 'debit' | 'credit') => rows.reduce((sum, row) => sum + (row[key] ?? 0), 0);
  const apart = total('debit') - total('credit');
  return (
    <Form onCancel={onClose} save={async () => {
      if (apart) throw new Error('The debits and credits must be the same');
      const lines = rows.filter((row) => row.account).map((row) => ({ account: row.account, amount: (row.debit ?? 0) - (row.credit ?? 0) }));
      await post('journals', { id, day, note, lines });
      if (repeat) await post('repeating-journals', { id, note, lines, day: Number(day.slice(8)), after: day });
      onSaved();
    }}>
      <Text label="Date" type="date" value={day} onChange={setDay} max={isoDay()} required />
      <div className="table-box"><table>
        <thead><tr><th>Account</th><th className="number">Debit</th><th className="number">Credit</th><th /></tr></thead>
        <tbody>{rows.map((row, place) => (
          <tr key={place}>
            <td><AccountPick bare label={`Account ${place + 1}`} value={row.account} onChange={(account) => change(place, { account })} accounts={accounts} groups={all.groups} /></td>
            <td><NumberInput places={2} aria-label={`Debit ${place + 1}`} value={row.debit} onChange={(debit) => change(place, { debit, credit: debit ? null : row.credit })} /></td>
            <td><NumberInput places={2} aria-label={`Credit ${place + 1}`} value={row.credit} onChange={(credit) => change(place, { credit, debit: credit ? null : row.debit })} /></td>
            <td>{rows.length > 2 && <button type="button" className="plain" aria-label={`Remove line ${place + 1}`} onClick={() => setRows(rows.filter((_, i) => i !== place))}>✕</button>}</td>
          </tr>
        ))}</tbody>
        <tfoot><tr><td>Total</td><td className="number">{rupees(total('debit'))}</td><td className="number">{rupees(total('credit'))}</td><td /></tr></tfoot>
      </table></div>
      {apart !== 0 && <p className="quiet">{rupees(Math.abs(apart))} more {apart > 0 ? 'credit' : 'debit'} is needed.</p>}
      <div><button type="button" onClick={() => setRows([...rows, BLANK])}>Add line</button></div>
      <Text label="Note" value={note} onChange={setNote} maxLength={300} required={repeat} />
      <label className="check"><input type="checkbox" checked={repeat} onChange={(event) => setRepeat(event.target.checked)} /> Repeat every month on this day</label>
    </Form>
  );
}
