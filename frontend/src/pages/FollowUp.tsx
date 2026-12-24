// Claims to suppliers, sales targets, and crates that customers still have.
import { useState } from 'react';
import { post, type Customer } from '../api';
import { day, isoDay, percent, rupees, whatsapp } from '../format';
import { Amount, Dialog, Field, Finder, Form, Loading, Page, Pick, Table, Tag, Text, Tile, useLoad, useMe } from '../ui';
import { DocumentDialog } from './Bills';

interface Claim { id: string; number: string; at: string; supplier: string; total: number; note: string; purchase: string; purchase_id: string; supplier_ref: string; state: 'waiting' | 'accepted' | 'refused'; answer: string | null; expiry: boolean }
const CLAIM = { waiting: 'Waiting', accepted: 'Accepted', refused: 'Refused' };

export function ClaimsPage() {
  const { can } = useMe();
  const [state, setState] = useState('waiting');
  const { data, error, reload } = useLoad<Claim[]>(`claims?state=${state}`);
  const [open, setOpen] = useState<Claim>();
  const [purchase, setPurchase] = useState<string>();
  const [answer, setAnswer] = useState('accepted');
  const [note, setNote] = useState('');
  const waiting = (data ?? []).filter((one) => one.state === 'waiting');
  return (
    <Page title="Claims to suppliers">
      <p className="quiet">Goods that you sent back, such as expired ones. The amount came off your dues at once. Note here whether the supplier agreed. To send goods back, open the supplier's bill, or go there from <a href="#/batches">Batches and expiry</a>.</p>
      <div className="filters"><Pick label="Show" value={state} onChange={setState} options={[['waiting', 'Waiting for an answer'], ['all', 'All claims']]} /></div>
      {!data ? <Loading error={error} /> : <>
        {waiting.length > 0 && <div className="tiles"><Tile label="Not agreed yet">{rupees(waiting.reduce((all, one) => all + one.total, 0))}<small>{waiting.length} {waiting.length === 1 ? 'claim' : 'claims'}</small></Tile></div>}
        <Table rows={data} rowKey={(row) => row.id} name="Claims" empty="No claims are waiting." columns={[
          { title: 'Sent back', get: (row) => row.at, kind: 'day' }, { title: 'Number', get: (row) => row.number, show: (row) => <>{row.number} {row.expiry && <Tag>Expiry</Tag>}<small>{row.note}</small></> },
          { title: 'Supplier', get: (row) => row.supplier }, { title: 'Their bill', get: (row) => row.supplier_ref, show: (row) => <button className="plain link" onClick={() => setPurchase(row.purchase_id)}>{row.supplier_ref || row.purchase}</button> },
          { title: 'Amount', get: (row) => row.total, kind: 'money' },
          { title: 'State', get: (row) => CLAIM[row.state], show: (row) => <><Tag tone={row.state === 'accepted' ? 'good' : row.state === 'refused' ? 'warn' : ''}>{CLAIM[row.state]}</Tag>{row.state === 'waiting' && row.at.slice(0, 10) < isoDay(-30) && <small>For more than 30 days</small>}<small>{row.answer}</small></> },
          { title: ' ', get: () => '', show: (row) => can('purchases.bills.edit') && <button className="plain link" onClick={() => { setOpen(row); setAnswer(row.state === 'waiting' ? 'accepted' : 'waiting'); setNote(''); }}>{row.state === 'waiting' ? 'Answer came' : 'Change'}</button> },
        ]} /></>}
      {open && <Dialog title={`${open.supplier}, ${open.number}`} onClose={() => setOpen(undefined)}>
        <Form onCancel={() => setOpen(undefined)} save={async () => { await post(`claims/${open.id}`, { state: answer, note }); setOpen(undefined); reload(); }}>
          <Pick label="Answer" value={answer} onChange={setAnswer} options={[['accepted', 'The supplier accepted it'], ['refused', 'The supplier refused it'], ['waiting', 'Still waiting']]} />
          <Text label="Note" value={note} onChange={setNote} maxLength={300} placeholder="Their credit note number" />
          {answer === 'refused' && <p className="warning">Your dues still count this {rupees(open.total)} as taken off. If you have to pay it, open their bill and add a price correction, “Supplier added”.</p>}
        </Form></Dialog>}
      {purchase && <DocumentDialog path={`purchases/${purchase}`} onClose={() => { setPurchase(undefined); reload(); }} />}
    </Page>
  );
}

// ---- Sales targets ----

interface Target { id: string; name: string; target: number | null; sold: number }

export function TargetsPage() {
  const { can } = useMe();
  const [month, setMonth] = useState(isoDay().slice(0, 7));
  const { data, error, reload } = useLoad<Target[]>(`targets?month=${month}-01`);
  const [open, setOpen] = useState<Target>();
  const [amount, setAmount] = useState<number | null>(null);
  const reached = (row: Target) => (row.target ? Math.round(row.sold * 10000 / row.target) : null);
  return (
    <Page title="Sales targets">
      <div className="filters"><Field label="Month"><input type="month" value={month} onChange={(event) => event.target.value && setMonth(event.target.value)} /></Field></div>
      <p className="quiet">Sales before GST, less returns.</p>
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} name="Sales targets" total empty="Add salespeople first." columns={[
        { title: 'Salesperson', get: (row) => row.name }, { title: 'Target', get: (row) => row.target, kind: 'money' }, { title: 'Sold', get: (row) => row.sold, kind: 'money' },
        { title: 'Still to sell', get: (row) => (row.target ? Math.max(0, row.target - row.sold) : null), kind: 'money' },
        { title: 'Reached', get: reached, kind: 'rate', show: (row) => reached(row) != null && <Tag tone={reached(row)! >= 10000 ? 'good' : ''}>{percent(Math.round(reached(row)! / 100) * 100)}</Tag> },
        { title: ' ', get: () => '', show: (row) => can('staff.salespeople.edit') && <button className="plain link" onClick={() => { setOpen(row); setAmount(row.target); }}>Set target</button> },
      ]} />}
      {open && <Dialog title={`Target of ${open.name}`} onClose={() => setOpen(undefined)}>
        <Form onCancel={() => setOpen(undefined)} save={async () => { await post('targets', { salesperson_id: open.id, month: `${month}-01`, amount: amount ?? 0 }); setOpen(undefined); reload(); }}>
          <Amount label="Sales before GST in this month" value={amount} onChange={setAmount} required autoFocus /></Form></Dialog>}
    </Page>
  );
}

// ---- Crates ----

interface Crates {
  kinds: { id: string; name: string }[]; held: { party_id: string; customer: string; phone: string; kind_id: string; kind: string; count: number; last_back: string | null }[];
  moves: { id: string; at: string; customer: string; kind: string; count: number; note: string; by: string }[];
}

export function CratesPage() {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Crates>('crates');
  const [open, setOpen] = useState<'move' | 'kind'>();
  const [name, setName] = useState('');
  const edit = can('field.crates.edit');
  const done = () => { setOpen(undefined); setName(''); reload(); };
  return (
    <Page title="Crates and bottles" actions={edit && <><button onClick={() => setOpen('kind')}>Add a kind</button>
      {can('customers.list.view') && <button className="primary" disabled={!data?.kinds.length} onClick={() => setOpen('move')}>Given or taken back</button>}</>}>
      <p className="quiet">Things that go out with the goods and have to come back. They are only counted: a deposit in money is not kept here.</p>
      {!data ? <Loading error={error} /> : <>
        <h2>With customers</h2>
        <Table rows={data.held} rowKey={(row) => row.party_id + row.kind_id} name="Crates with customers" empty={data.kinds.length ? 'Everything came back.' : 'First add a kind, such as “Blue crate”.'} columns={[
          { title: 'Customer', get: (row) => row.customer, show: (row) => <>{row.customer}<small>{row.phone}</small></> }, { title: 'Kind', get: (row) => row.kind }, { title: 'Has', get: (row) => row.count, kind: 'count' },
          { title: 'Last brought back', get: (row) => row.last_back, kind: 'day' },
          { title: ' ', get: () => '', show: (row) => row.phone && row.count > 0 && <button className="plain link" onClick={() => whatsapp(row.phone, `Dear ${row.customer}, you still have ${row.count} × ${row.kind} of ${me.business}. Please give them back with the next delivery. Thank you.`)}>Remind</button> },
        ]} />
        <h2>Last movements</h2>
        <Table rows={data.moves} rowKey={(row) => row.id} columns={[
          { title: 'Date', get: (row) => row.at, kind: 'time' }, { title: 'Customer', get: (row) => row.customer }, { title: 'Kind', get: (row) => row.kind },
          { title: 'Given', get: (row) => (row.count > 0 ? row.count : null), kind: 'count' }, { title: 'Taken back', get: (row) => (row.count < 0 ? -row.count : null), kind: 'count' }, { title: 'Note', get: (row) => row.note }, { title: 'By', get: (row) => row.by }]} />
      </>}
      {open === 'kind' && <Dialog title="Add a kind" onClose={() => setOpen(undefined)}><Form onCancel={() => setOpen(undefined)} save={async () => { await post('crates/kinds', { id: crypto.randomUUID(), name }); done(); }}>
        <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus placeholder="Blue crate, 20 litre can" /></Form></Dialog>}
      {open === 'move' && data && <Dialog title="Given or taken back" onClose={() => setOpen(undefined)}><MoveForm kinds={data.kinds} onClose={() => setOpen(undefined)} onSaved={done} /></Dialog>}
    </Page>
  );
}

function MoveForm({ kinds, onClose, onSaved }: { kinds: Crates['kinds']; onClose: () => void; onSaved: () => void }) {
  const customers = useLoad<Customer[]>('customers');
  const [id] = useState(() => crypto.randomUUID());
  const [who, setWho] = useState<Customer>();
  const [kind, setKind] = useState(kinds[0].id);
  const [way, setWay] = useState('back');
  const [count, setCount] = useState<number | null>(null);
  const [note, setNote] = useState('');
  if (!customers.data) return <Loading error={customers.error} />;
  return (
    <Form disabled={!who} onCancel={onClose} save={async () => { await post('crates', { id, party_id: who!.id, kind_id: kind, count: way === 'back' ? -count! : count, note }); onSaved(); }}>
      <Field label="Customer">{who ? <span className="chosen">{who.name} <button type="button" className="plain" onClick={() => setWho(undefined)}>Change</button></span>
        : <Finder list={customers.data} autoFocus label="Customer" placeholder="Name or phone" onPick={setWho} />}</Field>
      <div className="two"><Pick label="What happened" value={way} onChange={setWay} options={[['back', 'Taken back'], ['given', 'Given to the customer']]} />
        <Pick label="Kind" value={kind} onChange={setKind} options={kinds.map((one): [string, string] => [one.id, one.name])} /></div>
      <Amount label="How many" places={0} value={count} onChange={setCount} required /><Text label="Note" value={note} onChange={setNote} maxLength={300} />
    </Form>
  );
}

/** On the page of the day: licences that end soon. */
export interface Licence { of: 'store' | 'customer' | 'supplier'; id: string; name: string; what: string; until: string }
export function LicenceNotice({ rows }: { rows?: Licence[] }) {
  if (!rows?.length) return null;
  return <div className="warning" role="status"><div><b>Licences to renew</b><ul>{rows.slice(0, 10).map((one) => (
    <li key={one.of + one.id + one.what}>{one.what} of {one.name} {one.until < isoDay() ? 'ended' : 'ends'} on {day(one.until)}</li>))}</ul>{rows.length > 10 && `and ${rows.length - 10} more`}</div></div>;
}
