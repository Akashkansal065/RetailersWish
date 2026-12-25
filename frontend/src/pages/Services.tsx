// Work that customers leave with the shop, and goods that they get every day.
import { useEffect, useState } from 'react';
import { get, patch, post, put, type Customer, type Item } from '../api';
import { day, isoDay, plain, quantity, rupees, whatsapp, when } from '../format';
import { printOn, usePrinters } from '../printing';
import { sum, times } from '../taxes';
import {
  Amount, Dialog, Field, Finder, Form, Loading, NumberInput, Page, Pick, Problem, Table, Tag, Text, useAction, useLoad, useMe,
} from '../ui';
import { openOnCounter } from './Counter';
import { ContractsTab } from './SellingMore';

const chosen = (name: string, clear: () => void) => <span className="chosen">{name} <button type="button" className="plain" onClick={clear}>Change</button></span>;

// ---- Repairs and alterations ----

type State = 'received' | 'working' | 'waiting' | 'sent' | 'ready' | 'given_back' | 'cancelled';
interface WorkLine { item_id: string; qty: number; price: number }
interface Work {
  id: string; kind: 'repair' | 'alteration'; number: string; at: string; party_id: string | null; party_name: string; phone: string; thing: string; serial: string;
  wanted: string; measures: [string, string][]; promised: string | null; estimate: number | null; lines: WorkLine[]; state: State; since: string; store: string; made_by: string;
  steps?: { state: State; note: string; at: string; by: string }[];
}
const STATES: Record<State, string> = { received: 'Received', working: 'In work', waiting: 'Waiting for parts', sent: 'Sent to the maker', ready: 'Ready', given_back: 'Given back', cancelled: 'Cancelled' };
const KIND = { repair: 'Repair', alteration: 'Alteration' };
const MEASURES = ['Length', 'Chest', 'Waist', 'Hip', 'Shoulder', 'Sleeve', 'Neck', 'Bottom'];

export function WorkshopPage() {
  const { can, several } = useMe();
  const [over, setOver] = useState(false);
  const { data, error, reload } = useLoad<Work[]>(`workshop?over=${over}`);
  const [open, setOpen] = useState<string | 'new'>();
  const close = () => { setOpen(undefined); reload(); };
  return (
    <Page title="Repairs and alterations" actions={can('services.workshop.edit') && !several && <button className="primary" onClick={() => setOpen('new')}>Take something in</button>}>
      <div className="filters"><Pick label="Show" value={over ? 'over' : 'here'} onChange={(value) => setOver(value === 'over')} options={[['here', 'What is here now'], ['over', 'Finished']]} /></div>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Repairs and alterations" empty={over ? 'Nothing is finished yet.' : 'Nothing is here for repair or alteration.'} columns={[
          { title: 'Number', get: (row) => row.number }, { title: 'What', get: (row) => row.thing, show: (row) => <>{row.thing}<small>{KIND[row.kind]}{row.wanted && `: ${row.wanted.slice(0, 80)}`}</small></> },
          { title: 'Customer', get: (row) => row.party_name, show: (row) => <>{row.party_name}<small>{row.phone}</small></> },
          { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'ready' ? 'good' : ''}>{STATES[row.state]}</Tag> },
          { title: 'Promised', get: (row) => row.promised, kind: 'day', show: (row) => row.promised && <>{day(row.promised)} {!over && row.state !== 'ready' && row.promised < isoDay() && <Tag tone="warn">Late</Tag>}</> },
          { title: 'Estimate', get: (row) => row.estimate, kind: 'money' },
        ]} />)}
      {open === 'new' && <Dialog title="Take something in" wide onClose={() => setOpen(undefined)}><WorkForm onClose={() => setOpen(undefined)} onSaved={(id) => { reload(); setOpen(id); }} /></Dialog>}
      {open && open !== 'new' && <WorkDialog id={open} onClose={close} />}
    </Page>
  );
}

function WorkForm({ work, onClose, onSaved }: { work?: Work; onClose: () => void; onSaved: (id: string) => void }) {
  const { can } = useMe();
  const customers = useLoad<Customer[]>(can('customers.list.view') ? 'customers' : null);
  const items = useLoad<Item[]>(can('items.list.view') ? 'items?active_only=true' : null);
  const [id] = useState(() => work?.id ?? crypto.randomUUID());
  const [form, setForm] = useState({
    kind: work?.kind ?? 'repair', party_id: work?.party_id ?? null, party_name: work?.party_name ?? '', phone: work?.phone ?? '', thing: work?.thing ?? '',
    serial: work?.serial ?? '', wanted: work?.wanted ?? '', promised: work?.promised ?? '', estimate: work?.estimate ?? null,
  });
  const [measures, setMeasures] = useState<[string, string][]>(work?.measures ?? []);
  const [lines, setLines] = useState<WorkLine[]>(work?.lines ?? []);
  const set = (part: Partial<typeof form>) => setForm({ ...form, ...part });
  const names = new Map((items.data ?? []).map((item) => [item.id, item]));
  const line = (place: number, part: Partial<WorkLine>) => setLines(lines.map((one, at) => (at === place ? { ...one, ...part } : one)));
  return (
    <Form onCancel={onClose} save={async () => {
      const { kind, ...rest } = form;
      if (lines.some((one) => !one.qty)) throw new Error('Enter how many of each part');
      const body = { ...rest, promised: form.promised || null, measures: measures.filter(([name, value]) => name.trim() && value.trim()), lines };
      await (work ? put(`workshop/${id}`, body) : post('workshop', { ...body, id, kind }));
      onSaved(id);
    }}>
      {!work && <Pick label="Kind" value={form.kind} onChange={(kind) => set({ kind: kind as Work['kind'] })} options={[['repair', 'Repair'], ['alteration', 'Alteration or stitching']]} />}
      {customers.data && !form.party_id && <Finder list={customers.data} label="Find a customer" placeholder="Known customer: name or phone (optional)" onPick={(one) => set({ party_id: one.id, party_name: one.name, phone: one.phone })} />}
      {form.party_id && chosen(form.party_name, () => set({ party_id: null }))}
      <div className="two"><Text label="Customer" value={form.party_name} onChange={(party_name) => set({ party_name })} required maxLength={120} />
        <Text label="Phone" value={form.phone} onChange={(phone) => set({ phone })} type="tel" pattern="[0-9+ \-]{0,20}" /></div>
      <div className="two"><Text label="What they leave" value={form.thing} onChange={(thing) => set({ thing })} required maxLength={120} placeholder={form.kind === 'repair' ? 'Samsung TV 43 inch' : 'Blue trousers'} />
        {form.kind === 'repair' && <Text label="Serial number" value={form.serial} onChange={(serial) => set({ serial })} maxLength={60} />}</div>
      {form.kind === 'repair' && <Warranty serial={form.serial} />}
      <Field label={form.kind === 'repair' ? 'What is wrong, and what came with it' : 'What to do'}><textarea value={form.wanted} maxLength={1000} onChange={(event) => set({ wanted: event.target.value })} /></Field>
      {form.kind === 'alteration' && <fieldset><b>Measurements</b>
        {measures.map(([name, value], place) => <div className="two" key={place}>
          <Text label="Measure" value={name} list="measures" maxLength={60} onChange={(next) => setMeasures(measures.map((one, at) => (at === place ? [next, one[1]] : one)))} />
          <Text label="Size" value={value} maxLength={60} onChange={(next) => setMeasures(measures.map((one, at) => (at === place ? [one[0], next] : one)))} /></div>)}
        <datalist id="measures">{MEASURES.map((one) => <option key={one} value={one} />)}</datalist>
        <button type="button" onClick={() => setMeasures([...measures, [MEASURES[measures.length] ?? '', '']])}>Add a measurement</button></fieldset>}
      <div className="two"><Field label="Promised for"><input type="date" value={form.promised} onChange={(event) => set({ promised: event.target.value })} /></Field>
        <Amount label="Estimate" value={form.estimate} onChange={(estimate) => set({ estimate })} hint="Printed on the slip. The bill is made from the lines below." /></div>
      {items.data && <fieldset><b>Parts and work for the bill</b>
        <Finder list={items.data} label="Add a part or work" placeholder="Scan or type a part, or a service such as “Repair work”" onPick={(item) => setLines([...lines, { item_id: item.id, qty: 1000, price: item.price }])} />
        {lines.length > 0 && <ul className="plain-list">{lines.map((one, place) => <li key={place}><span>{names.get(one.item_id)?.name ?? 'An item no longer on sale'}</span>
          <NumberInput places={3} aria-label="Quantity" value={one.qty} onChange={(qty) => line(place, { qty: qty ?? 0 })} />
          <NumberInput places={2} aria-label="Price" value={one.price} onChange={(price) => line(place, { price: price ?? 0 })} />
          <button type="button" className="plain" aria-label="Remove" onClick={() => setLines(lines.filter((_, at) => at !== place))}>✕</button></li>)}</ul>}
        {lines.length > 0 && <p className="quiet">Together {rupees(sum(lines.map((one) => times(one.price, one.qty))))}</p>}</fieldset>}
    </Form>
  );
}

/** Whether this shop sold it, and if the maker still pays. */
function Warranty({ serial }: { serial: string }) {
  const { can } = useMe();
  const [asked, setAsked] = useState('');
  useEffect(() => { const wait = setTimeout(() => setAsked(serial.trim()), 400); return () => clearTimeout(wait); }, [serial]);
  const { data } = useLoad<{ item: string; kind: string | null; document: string; party_name: string; at: string; warranty: string | null }[]>(asked.length > 2 && can('stock.serials.view') ? `serials?number=${encodeURIComponent(asked)}` : null);
  const sold = data?.find((one) => one.kind === 'sale');
  if (!data) return null;
  if (!sold) return <p className="quiet">This shop did not sell this number.</p>;
  return <p>{sold.item}, sold on {day(sold.at)} to {sold.party_name || 'a customer without a name'}, bill {sold.document}. {sold.warranty && <Tag tone={sold.warranty >= isoDay() ? 'good' : 'warn'}>
    {sold.warranty >= isoDay() ? `Warranty until ${day(sold.warranty)}` : `Warranty ended on ${day(sold.warranty)}`}</Tag>}</p>;
}

function WorkDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Work>(`workshop/${id}`);
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState('');
  const [printers] = usePrinters();
  const { busy, error: problem, run } = useAction();
  if (!data) return <Dialog title="Repair or alteration" onClose={onClose}><Loading error={error} /></Dialog>;
  if (editing) return <Dialog title={data.number} wide onClose={() => setEditing(false)}><WorkForm work={data} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); reload(); }} /></Dialog>;
  const edit = can('services.workshop.edit'), over = data.state === 'given_back' || data.state === 'cancelled';
  const step = (state: State) => run(async () => { await post(`workshop/${id}/steps`, { state, note }); setNote(''); reload(); });
  async function bill() {
    const [items, customers] = await Promise.all([get<Item[]>('items?active_only=true'), data!.party_id && can('customers.list.view') ? get<Customer[]>('customers') : []]);
    const lines = data!.lines.flatMap(({ item_id, qty, price }) => { const item = items.find((one) => one.id === item_id); return item ? [{ item, qty, agreed: price, discount: '' }] : []; });
    if (lines.length < data!.lines.length) throw new Error('A part on this list is no longer on sale. Edit the list first.');
    await post(`workshop/${id}/steps`, { state: 'given_back', note: 'Bill opened on the counter' });
    await openOnCounter(me, { lines, customer: customers.find((one) => one.id === data!.party_id) ?? null, from: id, note: `${KIND[data!.kind]} ${data!.number}: ${data!.thing}` });
  }
  return (
    <Dialog title={`${KIND[data.kind]} ${data.number}`} wide onClose={onClose}>
      <dl className="facts">
        <dt>Customer</dt><dd>{data.party_name} {data.phone && <a href={`tel:${data.phone.replaceAll(' ', '')}`}>{data.phone}</a>}</dd>
        <dt>What</dt><dd>{data.thing} {data.serial && `(${data.serial})`}</dd>{data.wanted && <><dt>Work</dt><dd>{data.wanted}</dd></>}
        {data.measures.length > 0 && <><dt>Measurements</dt><dd>{data.measures.map((one) => one.join(' ')).join(', ')}</dd></>}
        <dt>State</dt><dd><Tag tone={data.state === 'ready' ? 'good' : ''}>{STATES[data.state]}</Tag> since {when(data.since)}</dd>
        {data.promised && <><dt>Promised for</dt><dd>{day(data.promised)}</dd></>}{data.estimate != null && <><dt>Estimate</dt><dd>{rupees(data.estimate)}</dd></>}
        {data.lines.length > 0 && <><dt>For the bill</dt><dd>{rupees(sum(data.lines.map((one) => times(one.price, one.qty))))}</dd></>}
      </dl>
      <Problem text={problem} />
      {edit && !over && <><Text label="Note for the next step" value={note} onChange={setNote} maxLength={300} />
        <div className="actions">
          {(['working', 'waiting', 'ready'] as const).filter((one) => one !== data.state).map((one) => <button key={one} disabled={busy} onClick={() => void step(one)}>{STATES[one]}</button>)}
          {data.lines.length > 0 && can('billing.counter.edit') && can('items.list.view') ? <button className="primary" disabled={busy} onClick={() => void run(bill)}>Give back and make the bill</button>
            : <button className="primary" disabled={busy} onClick={() => void step('given_back')}>Give back without a bill</button>}
          <button disabled={busy} onClick={() => void step('cancelled')}>Cancel it</button></div></>}
      <div className="actions">
        <button onClick={() => printSlip(data, me.business, printers.paper === '58')}>Print slip</button>
        {edit && !over && <button onClick={() => setEditing(true)}>Edit</button>}
        {edit && over && <button disabled={busy} onClick={() => void step('working')}>Open it again</button>}
        {data.phone && <button onClick={() => whatsapp(data.phone, `Dear ${data.party_name}, your ${data.thing} (${data.number}) at ${me.business} is ${data.state === 'ready' ? 'ready. Please collect it.' : `${STATES[data.state].toLowerCase()}${data.promised ? `, promised for ${day(data.promised)}` : ''}.`}`)}>WhatsApp</button>}
      </div>
      <Table rows={data.steps ?? []} rowKey={(row) => row.at} columns={[
        { title: 'Date', get: (row) => row.at, kind: 'time' }, { title: 'Step', get: (row) => STATES[row.state], show: (row) => <>{STATES[row.state]}<small>{row.note}</small></> }, { title: 'By', get: (row) => row.by }]} />
    </Dialog>
  );
}

function printSlip(work: Work, business: string, narrow: boolean) {
  printOn(<div className={`receipt ${narrow ? 'narrow' : ''}`}><h1>{business}</h1><p>{work.store}</p><h2>{KIND[work.kind]} {work.number}</h2>
    <div className="details"><p>{when(work.at)}</p><p>{work.party_name} {work.phone}</p><p><b>{work.thing}</b> {work.serial}</p><p>{work.wanted}</p>
      {work.measures.map(([name, value]) => <p key={name}>{name}: {value}</p>)}</div>
    {work.promised && <p>Promised for <b>{day(work.promised)}</b></p>}{work.estimate != null && <p>Estimate {rupees(work.estimate)}</p>}
    <p className="footer">Bring this slip when you collect it.</p></div>, narrow ? 58 : 80);
}

// ---- Daily deliveries ----

interface Standing { id: string; party_id: string; customer: string; phone: string; address: string; item: string; unit: string; price: number; qty: number; days: number[]; starts: string; ends: string | null; paused_from: string | null; paused_until: string | null }
interface Drop { id: string; customer: string; phone: string; address: string; item: string; unit: string; agreed: number; qty: number }
interface Due { party_id: string; customer: string; phone: string; since: string; lines: { item_id: string; item: string; unit: string; price: number; qty: number; days: number }[] }
const WEEK = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export function RoundsPage() {
  const [tab, setTab] = useState<'day' | 'orders' | 'bills' | 'months'>('day');
  return (
    <Page title="Daily deliveries">
      <div className="tabs" role="tablist">{([['day', 'Deliveries of a day'], ['orders', 'Who gets what'], ['bills', 'Make bills'], ['months', 'Every few months']] as const).map(([key, label]) => (
        <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}>{label}</button>))}</div>
      {tab === 'day' ? <DayTab /> : tab === 'orders' ? <OrdersTab /> : tab === 'months' ? <ContractsTab /> : <BillsTab />}
    </Page>
  );
}

function DayTab() {
  const { can } = useMe();
  const [date, setDate] = useState(isoDay());
  const { data, error, reload } = useLoad<Drop[]>(`rounds?day=${date}`);
  const [open, setOpen] = useState<Drop>();
  const [qty, setQty] = useState<number | null>(null);
  const totals = new Map<string, number>();
  for (const row of data ?? []) totals.set(`${row.item} (${row.unit})`, (totals.get(`${row.item} (${row.unit})`) ?? 0) + row.qty);
  return <>
    <div className="filters"><Field label="Day"><input type="date" value={date} onChange={(event) => event.target.value && setDate(event.target.value)} /></Field></div>
    <p className="quiet">Everything here counts as delivered. Only change what went differently.</p>
    {totals.size > 0 && <p><b>To take along:</b> {[...totals].map(([name, count]) => `${quantity(count)} ${name}`).join(', ')}</p>}
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} name={`Deliveries ${date}`} empty="Nothing to deliver on this day." columns={[
      { title: 'Customer', get: (row) => row.customer, show: (row) => <>{row.customer}<small>{row.phone}</small></> }, { title: 'Address', get: (row) => row.address }, { title: 'Item', get: (row) => row.item },
      { title: 'Quantity', get: (row) => row.qty, kind: 'qty', show: (row) => (row.qty === row.agreed ? quantity(row.qty) : <Tag tone="warn">{row.qty ? `${quantity(row.qty)} instead of ${quantity(row.agreed)}` : 'Nothing'}</Tag>) },
      { title: ' ', get: () => '', show: (row) => can('services.rounds.edit') && <button className="plain link" onClick={() => { setOpen(row); setQty(row.qty); }}>Change</button> },
    ]} />}
    {open && <Dialog title={`${open.customer}, ${day(date)}`} onClose={() => setOpen(undefined)}>
      <Form onCancel={() => setOpen(undefined)} save={async () => { await post('rounds/marks', { order_id: open.id, day: date, qty: qty ?? 0 }); setOpen(undefined); reload(); }}>
        <Amount label={`${open.item} brought (${open.unit})`} places={3} value={qty} onChange={setQty} autoFocus hint="0 when nothing was brought" /></Form></Dialog>}
  </>;
}

function OrdersTab() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Standing[]>('rounds/orders');
  const [open, setOpen] = useState<Standing | 'new'>();
  const edit = can('services.rounds.edit') && can('customers.list.view') && can('items.list.view');
  const done = () => { setOpen(undefined); reload(); };
  const paused = (row: Standing) => row.paused_from && row.paused_until! >= isoDay();
  return <>
    {edit && <button className="primary" onClick={() => setOpen('new')}>Add a customer</button>}
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} name="Daily deliveries" onRow={edit ? setOpen : undefined} empty="Nobody gets daily deliveries yet." columns={[
      { title: 'Customer', get: (row) => row.customer, show: (row) => <>{row.customer}<small>{row.address}</small></> }, { title: 'Item', get: (row) => row.item },
      { title: 'Quantity', get: (row) => row.qty, kind: 'qty' }, { title: 'Days', get: (row) => (row.days.length === 7 ? 'Every day' : row.days.map((one) => WEEK[one - 1]).join(', ')) },
      { title: 'Since', get: (row) => row.starts, kind: 'day' },
      { title: 'State', get: (row) => (row.ends ? `Until ${day(row.ends)}` : paused(row) ? 'Paused' : ''), show: (row) => (row.ends ? `Until ${day(row.ends)}` : paused(row) ? <Tag tone="warn">Paused {day(row.paused_from!)} to {day(row.paused_until!)}</Tag> : '') },
    ]} />}
    {open === 'new' && <Dialog title="Add a customer" onClose={() => setOpen(undefined)}><StandingForm onClose={() => setOpen(undefined)} onSaved={done} /></Dialog>}
    {open && open !== 'new' && <Dialog title={`${open.customer}: ${open.item}`} onClose={() => setOpen(undefined)}><PauseForm order={open} onClose={() => setOpen(undefined)} onSaved={done} /></Dialog>}
  </>;
}

function StandingForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const customers = useLoad<Customer[]>('customers'), items = useLoad<Item[]>('items?active_only=true');
  const [id] = useState(() => crypto.randomUUID());
  const [who, setWho] = useState<Customer>();
  const [item, setItem] = useState<Item>();
  const [qty, setQty] = useState<number | null>(1000);
  const [days, setDays] = useState([1, 2, 3, 4, 5, 6, 7]);
  const [starts, setStarts] = useState(isoDay(1));
  if (!customers.data || !items.data) return <Loading error={customers.error ?? items.error} />;
  return (
    <Form disabled={!who || !item || !days.length} onCancel={onClose} save={async () => { await post('rounds/orders', { id, party_id: who!.id, item_id: item!.id, qty, days, starts }); onSaved(); }}>
      <Field label="Customer">{who ? chosen(who.name, () => setWho(undefined)) : <Finder list={customers.data} autoFocus label="Customer" placeholder="Name or phone" onPick={setWho} />}</Field>
      <Field label="Item">{item ? chosen(`${item.name}, ${rupees(item.price)}`, () => setItem(undefined)) : <Finder list={items.data} label="Item" placeholder="Scan or type an item" onPick={setItem} />}</Field>
      <div className="two"><Amount label="How many a day" places={3} value={qty} onChange={setQty} required /><Field label="First day"><input type="date" required value={starts} onChange={(event) => setStarts(event.target.value)} /></Field></div>
      <div className="days" role="group" aria-label="Days">{WEEK.map((name, place) => <label className="check" key={name}><input type="checkbox" checked={days.includes(place + 1)}
        onChange={(event) => setDays(event.target.checked ? [...days, place + 1] : days.filter((one) => one !== place + 1))} /> {name}</label>)}</div>
      <p className="quiet">The bill uses the item's price on the day you make it.</p>
    </Form>
  );
}

function PauseForm({ order, onClose, onSaved }: { order: Standing; onClose: () => void; onSaved: () => void }) {
  const [from, setFrom] = useState(order.paused_from ?? '');
  const [until, setUntil] = useState(order.paused_until ?? '');
  const [ends, setEnds] = useState(order.ends ?? '');
  return (
    <Form onCancel={onClose} save={async () => { await patch(`rounds/orders/${order.id}`, { paused_from: from || null, paused_until: until || null, ends: ends || null }); onSaved(); }}>
      <p>{quantity(order.qty)} {order.unit} {order.days.length === 7 ? 'every day' : order.days.map((one) => WEEK[one - 1]).join(', ')}, since {day(order.starts)}</p>
      <div className="two"><Field label="Paused from"><input type="date" value={from} onChange={(event) => setFrom(event.target.value)} /></Field>
        <Field label="Paused until" hint="The last day without a delivery"><input type="date" value={until} min={from} onChange={(event) => setUntil(event.target.value)} /></Field></div>
      <Field label="Last delivery" hint="To stop. For another quantity, stop this one and add a new one."><input type="date" value={ends} onChange={(event) => setEnds(event.target.value)} /></Field>
    </Form>
  );
}

function BillsTab() {
  const { me, can } = useMe();
  const [until, setUntil] = useState(isoDay(-1));
  const { data, error, reload } = useLoad<Due[]>(`rounds/to-bill?until=${until}`);
  const { busy, error: problem, run } = useAction();
  const worth = (row: Due) => sum(row.lines.map((line) => times(line.price, line.qty)));
  const bill = (row: Due) => run(async () => {
    const [items, customers] = await Promise.all([get<Item[]>('items?active_only=true'), get<Customer[]>('customers')]);
    const lines = row.lines.flatMap(({ item_id, qty }) => { const item = items.find((one) => one.id === item_id); return item ? [{ item, qty, discount: '' }] : []; });
    if (lines.length < row.lines.length) throw new Error('An item is no longer on sale. Put it back on sale to make this bill.');
    await post('rounds/billed', { party_id: row.party_id, until });
    await openOnCounter(me, { lines, customer: customers.find((one) => one.id === row.party_id) ?? null, note: `Deliveries ${day(row.since)} to ${day(until)}` });
  });
  return <>
    <div className="filters"><Field label="Deliveries up to"><input type="date" max={isoDay()} value={until} onChange={(event) => event.target.value && setUntil(event.target.value)} /></Field></div>
    <Problem text={problem} />
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.party_id} name="Deliveries to bill" total empty="Everything up to this day is on a bill." columns={[
      { title: 'Customer', get: (row) => row.customer, show: (row) => <>{row.customer}<small>{row.phone}</small></> }, { title: 'Since', get: (row) => row.since, kind: 'day' },
      { title: 'Got', get: (row) => row.lines.map((line) => `${plain(line.qty, 3)} ${line.item}`).join(', ') }, { title: 'Worth', get: worth, kind: 'money' },
      { title: ' ', get: () => '', show: (row) => can('services.rounds.edit') && can('billing.counter.edit') && can('customers.list.view') && <button disabled={busy} onClick={() => void bill(row)}>Make the bill</button> },
    ]} />}
    {can('services.rounds.edit') && <UndoBill onDone={reload} />}
  </>;
}

/** The bill opens on the counter. If it is thrown away there, its days have to come back. */
function UndoBill({ onDone }: { onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const { data } = useLoad<Standing[]>(open ? 'rounds/orders' : null);
  const [who, setWho] = useState('');
  const people = [...new Map((data ?? []).map((one) => [one.party_id, one.customer]))];
  return <div>{!open ? <button className="plain link" onClick={() => setOpen(true)}>A bill was not saved after all</button>
    : <Form label="Put the days back" disabled={!who} onCancel={() => setOpen(false)} save={async () => { await post(`rounds/billed/${who}/undo`); setOpen(false); onDone(); }}>
      <Pick label="Customer" value={who} onChange={setWho} options={[['', 'Choose'], ...people]} /></Form>}</div>;
}
