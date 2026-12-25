// Charges that come back, turnover discounts, interest for paying late, and what a customer bought lately.
import { useState } from 'react';
import { get, patch, post, remove, type Customer, type Item } from '../api';
import { day, isoDay, percent, quantity, rupees, when } from '../format';
import { sum, times } from '../taxes';
import { Amount, Confirm, Dialog, Field, Finder, Form, Loading, Pick, Problem, Table, Tag, Text, Tile, useAction, useLoad, useMe } from '../ui';
import { openOnCounter } from './Counter';

// ---- Charges that come back ----

interface Visit { id: string; due: string; done_on: string | null }
interface Contract {
  id: string; party_id: string; customer: string; phone: string; item_id: string; item: string; unit: string; qty: number; price: number; every: number;
  next_on: string; ends: string | null; note: string; due: boolean; visits: Visit[];
}

export function ContractsTab() {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Contract[]>('contracts');
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<Contract>();
  const { busy, error: problem, run } = useAction();
  const edit = can('services.rounds.edit');
  const bill = (row: Contract) => run(async () => {
    const [items, customers] = await Promise.all([get<Item[]>('items?active_only=true'), get<Customer[]>('customers')]);
    const item = items.find((one) => one.id === row.item_id);
    if (!item) throw new Error('The item is no longer on sale. Put it back on sale to make this bill.');
    await post(`contracts/${row.id}/billed`, { on: row.next_on });
    await openOnCounter(me, { lines: [{ item, qty: row.qty, discount: '', agreed: row.price }], customer: customers.find((one) => one.id === row.party_id) ?? null, from: row.id, note: `${row.item}, ${day(row.next_on)}` });
  });
  const nextVisit = (row: Contract) => row.visits.find((one) => !one.done_on);
  return <>
    <p>Rent, a tiffin or cable by the month, and service contracts with visits.</p>
    {edit && <button className="primary" onClick={() => setAdding(true)}>Add a charge</button>}
    <Problem text={problem} />
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} name="Charges that come back" empty="Nothing yet." columns={[
      { title: 'Customer', get: (row) => row.customer, show: (row) => <>{row.customer}<small>{row.phone}</small></> },
      { title: 'For', get: (row) => row.item, show: (row) => <>{row.item}<small>{row.note}</small></> },
      { title: 'Amount', get: (row) => times(row.price, row.qty), kind: 'money' }, { title: 'Every', get: (row) => (row.every === 1 ? 'month' : `${row.every} months`) },
      { title: 'Next bill', get: (row) => (row.ends && row.next_on > row.ends ? null : row.next_on), kind: 'day' }, { title: 'Last day', get: (row) => row.ends, kind: 'day' },
      { title: 'Next visit', get: (row) => nextVisit(row)?.due ?? null, show: (row) => { const next = nextVisit(row); return next && <>{day(next.due)} {next.due <= isoDay() && <Tag tone="warn">Due</Tag>}</>; } },
      { title: ' ', get: () => '', show: (row) => row.due && edit && can('billing.counter.edit') && can('customers.list.view') && <button disabled={busy} onClick={(event) => { event.stopPropagation(); void bill(row); }}>Make the bill</button> },
    ]} />}
    {adding && <Dialog title="Add a charge" onClose={() => setAdding(false)}><ContractForm onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} /></Dialog>}
    {open && <ContractDialog row={open} onClose={() => { setOpen(undefined); reload(); }} />}
  </>;
}

function ContractForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const customers = useLoad<Customer[]>('customers'), items = useLoad<Item[]>('items?active_only=true');
  const [id] = useState(() => crypto.randomUUID());
  const [who, setWho] = useState<Customer>();
  const [item, setItem] = useState<Item>();
  const [price, setPrice] = useState<number | null>(null);
  const [every, setEvery] = useState<number | null>(1);
  const [next, setNext] = useState(isoDay);
  const [ends, setEnds] = useState('');
  const [visits, setVisits] = useState<number | null>(null);
  const [note, setNote] = useState('');
  if (!customers.data || !items.data) return <Loading error={customers.error ?? items.error} />;
  const chosen = (name: string, clear: () => void) => <span className="chosen">{name} <button type="button" className="plain" onClick={clear}>Change</button></span>;
  return <Form disabled={!who || !item} onCancel={onClose} save={async () => {
    await post('contracts', { id, party_id: who!.id, item_id: item!.id, price, every, next_on: next, ends: ends || null, visits: visits ?? 0, note });
    onSaved();
  }}>
    <Field label="Customer">{who ? chosen(who.name, () => setWho(undefined)) : <Finder list={customers.data} autoFocus label="Customer" placeholder="Name or phone" onPick={setWho} />}</Field>
    <Field label="Item">{item ? chosen(item.name, () => setItem(undefined)) : <Finder list={items.data} label="Item" placeholder="Scan or type an item" onPick={(one) => { setItem(one); setPrice(one.price); }} />}</Field>
    <div className="two"><Amount label="Price each time (GST included)" value={price} onChange={setPrice} required /><Amount label="Every so many months" places={0} value={every} onChange={setEvery} required max={60} /></div>
    <div className="two"><Text label="First bill" type="date" value={next} onChange={setNext} required /><Text label="Last day" type="date" value={ends} onChange={setEnds} min={next} hint="Empty means no end" /></div>
    <Amount label="Visits until the last day" places={0} value={visits} onChange={setVisits} max={100} hint="For a service contract. They are spread evenly." />
    <Text label="Note" value={note} onChange={setNote} maxLength={300} />
  </Form>;
}

function ContractDialog({ row, onClose }: { row: Contract; onClose: () => void }) {
  const [price, setPrice] = useState<number | null>(row.price);
  const [next, setNext] = useState(row.next_on);
  const [ends, setEnds] = useState(row.ends ?? '');
  const [visits, setVisits] = useState(row.visits);
  const { busy, error, run } = useAction();
  return <Dialog title={`${row.item}, ${row.customer}`} onClose={onClose}>
    {visits.length > 0 && <><h3>Visits</h3><ul className="plain-list">{visits.map((one) => <li key={one.id}><span>{day(one.due)}</span>
      {one.done_on ? <Tag tone="good">Done on {day(one.done_on)}</Tag> : <button type="button" disabled={busy} onClick={() => void run(async () => {
        await patch(`contract-visits/${one.id}`, { done_on: isoDay() });
        setVisits(visits.map((other) => (other.id === one.id ? { ...one, done_on: isoDay() } : other)));
      })}>Done today</button>}</li>)}</ul><Problem text={error} /></>}
    <Form onCancel={onClose} save={async () => { await patch(`contracts/${row.id}`, { price, next_on: next, ends: ends || null }); onClose(); }}>
      <Amount label="Price each time (GST included)" value={price} onChange={setPrice} required />
      <div className="two"><Text label="Next bill" type="date" value={next} onChange={setNext} required /><Text label="Last day" type="date" value={ends} onChange={setEnds} hint="Empty means no end" /></div>
      <p className="quiet">If you threw a bill away on the counter, put its day back here.</p>
    </Form>
  </Dialog>;
}

// ---- Turnover discounts ----

interface Rebate { id: string; name: string; starts: string; ends: string; scope: string; scope_name: string; slabs: [number, number][] }
interface Reached extends Rebate { customers: { id: string; name: string; bought: number; discount: number; given: number | null; next: number | null }[] }

export function RebatesDialog({ onClose }: { onClose: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Rebate[]>('rebates');
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<Rebate>();
  return <Dialog title="Turnover discounts" wide onClose={onClose}>
    <p>For customers who buy a lot over some months, such as 2% on ₹1,00,000 of one brand. When the period is over, it lowers what they owe. The GST of the bills stays as it is.</p>
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={setOpen} empty="Nothing yet." columns={[
      { title: 'Name', get: (row) => row.name }, { title: 'From', get: (row) => row.starts, kind: 'day' }, { title: 'To', get: (row) => row.ends, kind: 'day' },
      { title: 'On', get: (row) => (row.scope === 'all' ? 'Everything' : row.scope_name) },
      { title: 'Gives', get: (row) => row.slabs.map(([from, rate]) => `${percent(rate)} from ${rupees(from)}`).join(', ') },
    ]} />}
    {can('billing.offers.edit') && !adding && <button className="primary" onClick={() => setAdding(true)}>Add</button>}
    {adding && <RebateForm onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} />}
    {open && <ReachedDialog id={open.id} onClose={() => { setOpen(undefined); reload(); }} />}
  </Dialog>;
}

function RebateForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [name, setName] = useState('');
  const [starts, setStarts] = useState(`${isoDay().slice(0, 7)}-01`);
  const [ends, setEnds] = useState('');
  const [scope, setScope] = useState('all');
  const [group, setGroup] = useState('');
  const [slabs, setSlabs] = useState<[number | null, number | null][]>([[null, null]]);
  const set = (place: number, part: number, value: number | null) => setSlabs(slabs.map((one, i) => (i === place ? (part ? [one[0], value] : [value, one[1]]) : one)));
  return <Form onCancel={onClose} save={async () => { await post('rebates', { id, name, starts, ends, scope, scope_name: group, slabs }); onSaved(); }}>
    <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus placeholder="Yearly discount" />
    <div className="two"><Text label="First day" type="date" value={starts} onChange={setStarts} required /><Text label="Last day" type="date" value={ends} onChange={setEnds} min={starts} required /></div>
    <div className="two"><Pick label="Which items" value={scope} onChange={setScope} options={[['all', 'Everything'], ['brand', 'A brand'], ['category', 'A category']]} />
      {scope !== 'all' && <Text label={scope === 'brand' ? 'Brand' : 'Category'} value={group} onChange={setGroup} required maxLength={60} />}</div>
    {slabs.map(([from, rate], place) => <div className="two" key={place}><Amount label="Bought before GST, from" value={from} onChange={(value) => set(place, 0, value)} required />
      <Amount label="Percent off all of it" value={rate} onChange={(value) => set(place, 1, value)} required /></div>)}
    <button type="button" onClick={() => setSlabs([...slabs, [null, null]])}>Add a step</button>
  </Form>;
}

function ReachedDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Reached>(`rebates/${id}`);
  const { busy, error: problem, run } = useAction();
  const over = data && data.ends < isoDay();
  return <Dialog title={data?.name ?? 'Turnover discount'} wide onClose={onClose}>{!data ? <Loading error={error} /> : <>
    {!over && <p>It can be given after {day(data.ends)}. Until then this shows how far everyone is.</p>}
    <Problem text={problem} />
    <Table rows={data.customers} rowKey={(row) => row.id} name={data.name} total empty="Nobody bought anything yet." columns={[
      { title: 'Customer', get: (row) => row.name }, { title: 'Bought before GST', get: (row) => row.bought, kind: 'money' }, { title: 'Discount', get: (row) => row.discount, kind: 'money' },
      { title: 'To the next step', get: (row) => row.next, kind: 'money' },
      { title: ' ', get: () => '', show: (row) => (row.given ? <Tag tone="good">Given {rupees(row.given)}</Tag> : over && row.discount > 0 && can('customers.limits.edit') && can('billing.offers.edit')
        && <button disabled={busy} onClick={() => void run(async () => { await post(`rebates/${id}/give`, { id: crypto.randomUUID(), party_id: row.id }); reload(); })}>Take it off their dues</button>) },
    ]} />
    {can('billing.offers.edit') && data.customers.every((row) => !row.given) && <button className="plain link" onClick={() => void run(async () => { await remove(`rebates/${id}`); onClose(); })}>Delete this discount</button>}
  </>}</Dialog>;
}

// ---- Interest for paying late ----

interface Late { document_id: string; number: string; due: string; left: number; days: number; interest: number; name: string; phone: string }

export function LateInterest() {
  const { can } = useMe();
  const { data, reload } = useLoad<Late[]>('late-interest');
  const [asking, setAsking] = useState<Late>();
  const [id, setId] = useState(() => crypto.randomUUID());
  if (!data?.length) return null;
  return <>
    <h2>Bills that are paid late</h2>
    <p>At the rate under “Business”. Nothing is added until you say so. It goes on the bill as a debit note, with the GST of the goods.</p>
    <Table rows={data} rowKey={(row) => row.document_id} name="Late bills" total columns={[
      { title: 'Customer', get: (row) => row.name, show: (row) => <>{row.name}<small>{row.phone}</small></> }, { title: 'Bill', get: (row) => row.number }, { title: 'Due on', get: (row) => row.due, kind: 'day' },
      { title: 'Not paid', get: (row) => row.left, kind: 'money' }, { title: 'Days', get: (row) => row.days, kind: 'count' }, { title: 'Interest', get: (row) => row.interest, kind: 'money' },
      { title: ' ', get: () => '', show: (row) => can('customers.instalments.edit') && <button onClick={() => { setId(crypto.randomUUID()); setAsking(row); }}>Add interest</button> },
    ]} />
    {asking && <Confirm title="Add interest?" label="Add interest" onClose={() => setAsking(undefined)} text={`${rupees(asking.interest)} for ${asking.days} days goes on bill ${asking.number} of ${asking.name}.`}
      action={async () => { await post('late-interest', { id, document_id: asking.document_id, amount: asking.interest }); setAsking(undefined); reload(); }} />}
  </>;
}

// ---- What a customer bought lately ----

interface LastBill { id: string; number: string; at: string; total: number; lines: { item_id: string; name: string; unit: string; qty: number; price: number; total: number }[] }

export function LastBills({ customer, onAgain, onClose }: { customer: Customer; onAgain: (lines: { item_id: string; qty: number }[]) => void; onClose: () => void }) {
  const { data, error } = useLoad<LastBill[]>(`customers/${customer.id}/last-bills`);
  return <Dialog title={`Last bills of ${customer.name}`} wide onClose={onClose}>{!data ? <Loading error={error} /> : !data.length ? <p>No bills yet.</p> : data.map((bill) => (
    <section key={bill.id}><div className="summary"><div><b>{bill.number}</b>, {when(bill.at)}</div><div>{rupees(bill.total)} <button onClick={() => onAgain(bill.lines)}>Sell the same again</button></div></div>
      <ul className="plain-list">{bill.lines.map((line, place) => <li key={place}><span>{line.name}</span><span>{quantity(line.qty)} {line.unit} at {rupees(line.price)}</span></li>)}</ul></section>))}</Dialog>;
}

interface OpenBill { at: string; kind: string; number: string | null; supplier_ref?: string | null; due: string | null; left: number; amount: number }
export function OpenBills({ rows }: { rows: OpenBill[] }) {
  if (!rows.length) return null;
  return <details open={rows.length < 6}><summary>Not paid yet ({rows.length})</summary>
    <div className="tiles"><Tile label="Past the due day">{rupees(sum(rows.filter((row) => row.due && row.due < isoDay()).map((row) => row.left)))}</Tile></div>
    <Table rows={rows} rowKey={(_, place) => String(place)} columns={[
      { title: 'Date', get: (row) => row.at, kind: 'day' }, { title: 'Bill', get: (row) => row.supplier_ref || row.number || (row.kind === 'opening' ? 'Opening balance' : 'Other dues') },
      { title: 'Due on', get: (row) => row.due, kind: 'day', show: (row) => row.due && <>{day(row.due)} {row.due < isoDay() && <Tag tone="warn">Late</Tag>}</> },
      { title: 'Amount', get: (row) => row.amount, kind: 'money' }, { title: 'Not paid', get: (row) => row.left, kind: 'money' },
    ]} /><p className="quiet">Payments settle the oldest bills first.</p></details>;
}
