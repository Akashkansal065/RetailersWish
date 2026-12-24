// Selling outside the shop: orders on a beat, also without internet, and what the office sees of it.
import { useCallback, useEffect, useState } from 'react';
import { get, Offline, patch, post, type Item, type PriceList } from '../api';
import { dequeue, enqueue, forget, queued, read, sendQueue, write, type Queued } from '../device';
import { day, isoDay, METHODS, quantity, rupees, when } from '../format';
import { freeFor, priceFor } from '../offers';
import { roundOff, sum, times } from '../taxes';
import {
  Amount, Confirm, Dialog, Finder, Form, Loading, matches, NumberInput, Page, PeriodPick, Pick, Problem, query, Table, Tag, Text, thisMonth, today,
  useAction, useLoad, useMe,
} from '../ui';
import type { Party } from './Parties';

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const weekday = () => new Date(`${isoDay()}T00:00:00Z`).getUTCDay() || 7;

interface Beat { id: string; name: string; days: number[] }
interface Shopkeeper {
  id: string; name: string; phone: string; address: string; city: string; beat_id: string; wholesale: boolean; price_list_id: string | null;
  credit_limit: number | null; balance: number; overdue: number; collected: number; last_visit: string | null;
}
type Good = Omit<Item, 'low_stock'>;
interface Round { beats: Beat[]; customers: Shopkeeper[]; price_lists: PriceList[]; items: Good[] }
interface Kept { at: string; round: Round }

/** Where the phone is, or nothing when it does not know soon or the person said no. */
const whereAmI = () => new Promise<{ lat: number; lng: number; within: number } | null>((done) => {
  if (!navigator.geolocation) return done(null);
  navigator.geolocation.getCurrentPosition(({ coords }) => done({ lat: coords.latitude, lng: coords.longitude, within: Math.min(1_000_000, Math.round(coords.accuracy)) }),
    () => done(null), { enableHighAccuracy: true, timeout: 6000, maximumAge: 60_000 });
});

export function FieldPage() {
  const { me } = useMe();
  const [kept, setKept] = useState<Kept>();
  const [offline, setOffline] = useState(false);
  const [error, setError] = useState('');
  const [queue, setQueue] = useState<Queued[]>([]);
  const [beat, setBeat] = useState<string>();
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState<string>();
  const key = `field:${me.business_id}/${me.id}`;

  /** Sends what waits, and then brings the newest prices and dues. */
  const sync = useCallback(async () => {
    try {
      await sendQueue(me);
      const fresh = { at: new Date().toISOString(), round: await get<Round>('field') };
      await write(key, fresh);
      setKept(fresh);
      setOffline(false);
      setError('');
    } catch (reason) {
      if (reason instanceof Offline) setOffline(true); else setError((reason as Error).message);
    }
    setQueue(await queued(me));
  }, [me, key]);
  useEffect(() => {
    void (async () => {
      setQueue(await queued(me));
      const saved = await read<Kept>(key);
      if (saved) setKept((now) => now ?? saved);
      await sync();
    })();
    const again = () => void sync();
    const timer = setInterval(() => void queued(me).then((all) => { if (all.some((one) => !one.error)) again(); }), 20_000);
    window.addEventListener('online', again);
    return () => { clearInterval(timer); window.removeEventListener('online', again); };
  }, [me, key, sync]);

  /** Safe on the phone first, then on its way to the office. */
  const add = async (one: Omit<Queued, 'at'>) => {
    const visit = me.visit_places && (one.path === 'field/orders' || one.path === 'field/visits');
    const spot = visit ? await whereAmI() : null;
    await enqueue(me, spot ? { ...one, body: { ...one.body, spot } as Queued['body'] } : one);
    setQueue(await queued(me));
    setOpen(undefined);
    window.scrollTo(0, 0);
    void sync();
  };

  if (!kept) return <Page title="Take orders">{offline ? <><p>This phone needs the internet once to load your customers and items.</p><button className="primary" onClick={() => void sync()}>Try again</button></> : <Loading error={error} />}</Page>;
  const { round } = kept;
  const todays = round.beats.filter((one) => one.days.includes(weekday()));
  const chosen = beat ?? (todays.length === 1 ? todays[0].id : todays.length ? 'today' : '');
  const inBeat = round.customers.filter((one) => !chosen || (chosen === 'today' ? todays.some((other) => other.id === one.beat_id) : one.beat_id === chosen));
  const shown = search ? matches(round.customers, search) : inBeat;
  const seen = (one: Shopkeeper) => queue.some((other) => other.body.party_id === one.id) || (one.last_visit !== null && one.last_visit >= new Date(`${isoDay()}T00:00:00+05:30`).toISOString());
  const customer = round.customers.find((one) => one.id === open);
  const waiting = queue.filter((one) => !one.error), refused = queue.filter((one) => one.error);
  if (customer) return <Visit key={customer.id} customer={customer} round={round} beat={round.beats.find((one) => one.id === customer.beat_id)?.name ?? ''} add={add} onBack={() => setOpen(undefined)} />;
  return (
    <div className="beat">
      <Page title="Take orders" actions={<Tag tone={waiting.length || offline ? 'warn' : 'good'}>{waiting.length ? `${waiting.length} to send` : offline ? 'No internet, orders work' : 'All sent'}</Tag>}>
        <Problem text={error} />
        {offline && <p className="quiet">Prices and dues are from {when(kept.at)}.</p>}
        {refused.map((one) => (
          <div className="warning" key={one.id}><b>{one.title} was not accepted.</b> {one.error}{' '}
            <button className="plain link" onClick={() => void sync()}>Try again</button>{' '}
            <button className="plain link" onClick={() => void dequeue(me, one.id).then(() => queued(me)).then(setQueue)}>Remove it</button></div>
        ))}
        {!round.beats.length ? <p className="quiet empty">You have no beat yet. The office gives you one under “Beats and visits”.</p> : <>
          <div className="filters">
            <Pick label="Beat" value={chosen} onChange={setBeat} options={[...(todays.length > 1 ? [['today', "All of today's beats"] as [string, string]] : []), ['', 'All my beats'],
              ...round.beats.map((one): [string, string] => [one.id, todays.includes(one) ? `${one.name} (today)` : one.name])]} />
            <input type="search" aria-label="Search customers" placeholder="Customer name or phone" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          <p className="quiet">{shown.filter(seen).length} of {shown.length} visited today</p>
          <ul className="visits">{shown.map((one) => (
            <li key={one.id}><button onClick={() => { setOpen(one.id); window.scrollTo(0, 0); }}>
              <span><b>{one.name}</b> {seen(one) && <Tag tone="good">Visited</Tag>}<small>{[one.address, one.city].filter(Boolean).join(', ')}</small></span>
              <span className="right">{one.balance > 0 && rupees(one.balance)}{one.overdue > 0 && <small><Tag tone="warn">Overdue {rupees(one.overdue)}</Tag></small>}</span>
            </button></li>
          ))}</ul>
          {!shown.length && <p className="quiet">No customers here.</p>}
        </>}
      </Page>
    </div>
  );
}

function Visit({ customer, round, beat, add, onBack }: {
  customer: Shopkeeper; round: Round; beat: string; add: (one: Omit<Queued, 'at'>) => Promise<void>; onBack: () => void;
}) {
  const [step, setStep] = useState<'order' | 'collect' | 'visit'>();
  const left = customer.credit_limit === null ? null : customer.credit_limit - customer.balance;
  if (step === 'order') return <OrderPad customer={customer} round={round} add={add} onBack={() => setStep(undefined)} />;
  return (
    <div className="beat">
      <Page title={customer.name} actions={<button onClick={onBack}>All customers</button>}>
        <div className="card">
          <p>{[customer.address, customer.city, beat].filter(Boolean).join(', ')}</p>
          {customer.phone && <p><a href={`tel:${customer.phone.replaceAll(' ', '')}`}>{customer.phone}</a></p>}
          <dl className="totals"><dt>Owes</dt><dd>{rupees(customer.balance)}</dd>
            {customer.overdue > 0 && <><dt>Overdue</dt><dd><Tag tone="warn">{rupees(customer.overdue)}</Tag></dd></>}
            {customer.collected > 0 && <><dt>Collected, not at the office yet</dt><dd>{rupees(customer.collected)}</dd></>}
            {left !== null && <><dt>Credit left</dt><dd>{rupees(Math.max(0, left))}</dd></>}</dl>
        </div>
        <div className="big-actions">
          <button className="primary" onClick={() => setStep('order')}>Take an order</button>
          <button onClick={() => setStep('collect')}>Collect money</button>
          <button onClick={() => setStep('visit')}>No order today</button>
          <button onClick={onBack}>Back</button>
        </div>
      </Page>
      {step === 'collect' && <Collect customer={customer} add={add} onClose={() => setStep(undefined)} />}
      {step === 'visit' && <NoOrder customer={customer} add={add} onClose={() => setStep(undefined)} />}
    </div>
  );
}

type Wanted = Record<string, number>;

function OrderPad({ customer, round, add, onBack }: { customer: Shopkeeper; round: Round; add: (one: Omit<Queued, 'at'>) => Promise<void>; onBack: () => void }) {
  const { me } = useMe();
  const draftKey = `fieldorder:${me.id}/${customer.id}`;
  const [wanted, setWanted] = useState<Wanted>();
  const [search, setSearch] = useState('');
  const [due, setDue] = useState('');
  const [note, setNote] = useState('');
  const [id] = useState(() => crypto.randomUUID());
  const [last, setLast] = useState<{ item_id: string; qty: number }[]>([]);
  const { busy, error, run } = useAction();
  useEffect(() => { void read<Wanted>(draftKey).then((saved) => setWanted(saved ?? {})); }, [draftKey]);
  useEffect(() => { if (wanted) void write(draftKey, wanted); }, [draftKey, wanted]); // A closed app must not lose the order.
  useEffect(() => { get<typeof last>(`field/customers/${customer.id}`).then(setLast, () => {}); }, [customer.id]);
  if (!wanted) return null;
  const list = round.price_lists.find((one) => one.id === customer.price_list_id) ?? null;
  const priceOf = (item: Good) => priceFor(item as Item, wanted[item.id] ?? 0, item.price, customer.wholesale, list)[0];
  const lines = round.items.filter((item) => wanted[item.id]);
  const net = sum(lines.map((item) => times(priceOf(item), wanted[item.id])));
  const usual = last.flatMap(({ item_id }) => round.items.filter((item) => item.id === item_id));
  const found = search ? matches(round.items, search).slice(0, 40) : [...lines, ...usual.filter((item) => !lines.includes(item))];
  const set = (item: Good, qty: number) => setWanted((old) => {
    const { [item.id]: _, ...rest } = old!;
    return qty > 0 ? { ...rest, [item.id]: qty } : rest;
  });
  return (
    <div className="beat">
      <Page title={`Order for ${customer.name}`} actions={<button onClick={onBack}>Back</button>}>
        <div className="filters"><input type="search" aria-label="Search items" placeholder="Type an item name" value={search} onChange={(e) => setSearch(e.target.value)} autoFocus /></div>
        {!search && usual.length > 0 && <p className="quiet">What {customer.name} buys. Search for anything else.</p>}
        {!found.length && <p className="quiet empty">{search ? 'Nothing found.' : 'Search for the first item.'}</p>}
        <ul className="goods">{found.map((item) => {
          const qty = wanted[item.id] ?? 0, before = last.find((one) => one.item_id === item.id), free = freeFor(item, qty);
          return (
            <li key={item.id}>
              <div><b>{item.name}</b>
                <small>{[item.scheme_buy > 0 && `${item.scheme_buy} + ${item.scheme_free} free`, item.case_size > 1 && `${item.case_size} in a case`,
                  item.stock != null && (item.stock > 0 ? `${quantity(item.stock)} in stock` : 'Not in stock'), before && `took ${quantity(before.qty)} last time`].filter(Boolean).join(', ')}</small></div>
              <div className="price">{rupees(priceOf(item))}{free > 0 && <small>+ {quantity(free)} free</small>}</div>
              <div className="step">
                <button aria-label={`One less ${item.name}`} disabled={!qty} onClick={() => set(item, qty - 1000)}>−</button>
                <NumberInput places={3} aria-label={`Quantity of ${item.name}`} value={qty || null} onChange={(value) => set(item, value ?? 0)} />
                <button aria-label={`One more ${item.name}`} onClick={() => set(item, qty + 1000)}>+</button>
                {item.case_size > 1 && <button className="case" aria-label={`One more case of ${item.name}`} onClick={() => set(item, qty + item.case_size * 1000)}>Case</button>}
              </div>
            </li>);
        })}</ul>
        {lines.length > 0 && !search && <div className="card form"><Text label="Deliver by" type="date" value={due} onChange={setDue} min={isoDay()} /><Text label="Note" value={note} onChange={setNote} maxLength={300} /></div>}
        <Problem text={error} />
      </Page>
      <footer><span>{lines.length} {lines.length === 1 ? 'item' : 'items'}, <b data-testid="order-total">{rupees(net + roundOff(net))}</b></span>
        {search ? <button onClick={() => setSearch('')}>See the order</button>
          : <button className="primary" disabled={!lines.length || busy} onClick={() => void run(async () => {
            await add({ id, path: 'field/orders', title: `The order of ${customer.name}`,
              body: { id, party_id: customer.id, due: due || null, note, lines: lines.map((item) => ({ item_id: item.id, qty: wanted[item.id] })) } as Queued['body'] });
            await forget(draftKey);
          })}>Save order</button>}</footer>
    </div>
  );
}

function Collect({ customer, add, onClose }: { customer: Shopkeeper; add: (one: Omit<Queued, 'at'>) => Promise<void>; onClose: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [amount, setAmount] = useState<number | null>(null);
  const [method, setMethod] = useState('cash');
  const [reference, setReference] = useState('');
  const [date, setDate] = useState(isoDay());
  const [note, setNote] = useState('');
  const cheque = method === 'cheque';
  return (
    <Dialog title={`Money from ${customer.name}`} onClose={onClose}>
      <Form onCancel={onClose} save={() => add({ id, path: 'field/collections', title: `${rupees(amount)} from ${customer.name}`,
        body: { id, party_id: customer.id, amount, method, reference, cheque_date: cheque ? date : null, note } as Queued['body'] })}>
        <Amount label="Amount" value={amount} onChange={setAmount} required autoFocus hint={customer.balance > 0 ? `${rupees(customer.balance)} is due` : undefined} />
        <Pick label="Paid by" value={method} onChange={setMethod} options={[['cash', 'Cash'], ['upi', 'UPI'], ['cheque', 'Cheque']]} />
        {method !== 'cash' && <Text label={cheque ? 'Cheque number' : 'UPI reference'} value={reference} onChange={setReference} required={cheque} maxLength={60} />}
        {cheque && <Text label="Date on the cheque" type="date" value={date} onChange={setDate} required />}
        <Text label="Note" value={note} onChange={setNote} maxLength={300} />
        <p className="quiet">It comes off the customer's dues when the office confirms that it has the money.</p>
      </Form>
    </Dialog>
  );
}

function NoOrder({ customer, add, onClose }: { customer: Shopkeeper; add: (one: Omit<Queued, 'at'>) => Promise<void>; onClose: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [result, setResult] = useState('no_order');
  const [note, setNote] = useState('');
  return (
    <Dialog title={`Visit to ${customer.name}`} onClose={onClose}>
      <Form onCancel={onClose} save={() => add({ id, path: 'field/visits', title: `The visit to ${customer.name}`, body: { id, party_id: customer.id, result, note } as Queued['body'] })}>
        <Pick label="What happened" value={result} onChange={setResult} options={[['no_order', 'No order today'], ['closed', 'The shop was closed']]} />
        <Text label="Note" value={note} onChange={setNote} maxLength={300} placeholder="Has enough stock until next week" />
      </Form>
    </Dialog>
  );
}

// ---- What the office sees ----

interface BeatRow extends Beat { salesperson_id: string | null; salesperson: string | null; active: boolean; customers: number }
interface VisitRow { id: string; at: string; result: 'order' | 'no_order' | 'closed'; note: string; customer: string; beat: string; salesperson: string; number: string | null; total: number; lat: number | null; lng: number | null; within: number | null }
const RESULTS = { order: 'Order', no_order: 'No order', closed: 'Shop closed' };

export function BeatsPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<BeatRow[]>('beats');
  const [period, setPeriod] = useState(today);
  const visits = useLoad<VisitRow[]>(`visits?${query(period)}`);
  const [open, setOpen] = useState<BeatRow | 'new'>();
  const edit = can('field.beats.edit');
  const close = () => { setOpen(undefined); reload(); };
  return (
    <Page title="Beats and visits" actions={edit && <button className="primary" onClick={() => setOpen('new')}>Add beat</button>}>
      <p className="quiet">A beat is a route of customers that one salesperson visits on fixed days. Salespeople see only the customers of their own beats.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} empty="No beats yet." columns={[
          { title: 'Beat', get: (row) => row.name, show: (row) => <>{row.name} {!row.active && <Tag>Not in use</Tag>}</> },
          { title: 'Days', get: (row) => row.days.map((one) => DAYS[one - 1].slice(0, 3)).join(', ') },
          { title: 'Salesperson', get: (row) => row.salesperson, show: (row) => row.salesperson ?? <Tag tone="warn">Nobody</Tag> },
          { title: 'Customers', get: (row) => row.customers, kind: 'count' },
        ]} />
      )}
      <h2>Visits</h2>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {!visits.data ? <Loading error={visits.error} /> : (
        <Table rows={visits.data} rowKey={(row) => row.id} name="Visits" total empty="No visits in this period." columns={[
          { title: 'Time', get: (row) => row.at, kind: 'time' }, { title: 'Salesperson', get: (row) => row.salesperson },
          { title: 'Beat', get: (row) => row.beat }, { title: 'Customer', get: (row) => row.customer },
          { title: 'Result', get: (row) => `${RESULTS[row.result]} ${row.number ?? ''}`, show: (row) => <><Tag tone={row.result === 'order' ? 'good' : ''}>{RESULTS[row.result]}</Tag>{row.number}<small>{row.note}</small></> },
          ...(visits.data.some((row) => row.lat != null) ? [{ title: 'Where', get: (row: VisitRow) => (row.lat == null ? '' : `${row.lat}, ${row.lng}`), show: (row: VisitRow) => row.lat != null && <><a target="_blank" rel="noopener noreferrer" href={`https://www.openstreetmap.org/?mlat=${row.lat}&mlon=${row.lng}#map=17/${row.lat}/${row.lng}`}>Map</a><small>within {row.within} m</small></> }] : []),
          { title: 'Order worth', get: (row) => row.total || null, kind: 'money' },
        ]} />
      )}
      {open && <Dialog title={open === 'new' ? 'Add beat' : open.name} onClose={close}><BeatForm beat={open === 'new' ? undefined : open} onClose={close} /></Dialog>}
    </Page>
  );
}

function BeatForm({ beat, onClose }: { beat?: BeatRow; onClose: () => void }) {
  const { can } = useMe();
  const people = useLoad<{ id: string; name: string; active: boolean }[]>(can('staff.salespeople.view') ? 'salespeople' : null);
  const customers = useLoad<Party[]>(beat && can('customers.list.view') ? 'customers' : null);
  const [id] = useState(() => beat?.id ?? crypto.randomUUID());
  const [name, setName] = useState(beat?.name ?? '');
  const [days, setDays] = useState<number[]>(beat?.days ?? []);
  const [person, setPerson] = useState(beat?.salesperson_id ?? '');
  const [active, setActive] = useState(beat?.active ?? true);
  const { error, run } = useAction();
  const mine = customers.data?.filter((one) => one.beat_id === id && one.active) ?? [];
  const move = (party: { id: string }, to: string | null) => void run(async () => { await patch(`customers/${party.id}`, { beat_id: to }); customers.reload(); });
  return (
    <>
      <Form onCancel={onClose} save={async () => {
        const body = { name, days, ...(people.data ? { salesperson_id: person || null } : {}) };
        await (beat ? patch(`beats/${id}`, { ...body, active }) : post('beats', { ...body, id }));
        onClose();
      }}>
        <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus placeholder="Station Road" />
        <div className="kinds" role="group" aria-label="Days"><span>Days</span><span className="days">{DAYS.map((one, place) => (
          <label className="check" key={one}><input type="checkbox" checked={days.includes(place + 1)}
            onChange={(e) => setDays(e.target.checked ? [...days, place + 1] : days.filter((other) => other !== place + 1))} /> {one}</label>))}</span></div>
        {people.data && <Pick label="Salesperson" value={person} onChange={setPerson} options={[['', 'Nobody yet'], ...people.data.filter((one) => one.active || one.id === person).map((one): [string, string] => [one.id, one.name])]} />}
        {beat && <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> In use</label>}
        {!beat && <p className="quiet">Save it, then open it to add its customers.</p>}
      </Form>
      {customers.data && can('customers.list.edit') && <>
        <h3>Customers on this beat</h3>
        <Finder list={customers.data.filter((one) => one.active && one.beat_id !== id)} label="Add a customer to this beat" placeholder="Add a customer by name or phone" onPick={(one) => move(one, id)} />
        <Problem text={error} />
        <ul className="plain-list">{mine.map((one) => <li key={one.id}><span>{one.name}<small> {[one.address, one.city].filter(Boolean).join(', ')}</small></span>
          <button className="plain" aria-label={`Remove ${one.name}`} onClick={() => move(one, null)}>✕</button></li>)}</ul>
      </>}
    </>
  );
}

interface Collection {
  id: string; at: string; customer: string; salesperson: string; method: 'cash' | 'upi' | 'cheque'; amount: number; reference: string; cheque_date: string | null;
  note: string; state: 'waiting' | 'received' | 'declined'; ended_at: string | null; ended_note: string;
}
const HANDED = { waiting: 'Not handed over', received: 'Received', declined: 'Never came' };

export function CollectionsPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const { data, error, reload } = useLoad<Collection[]>(`collections?${query(period)}`);
  const [declining, setDeclining] = useState<Collection>();
  const { busy, error: problem, run } = useAction();
  const end = async (row: Collection, kind: 'received' | 'declined') => { await post(`collections/${row.id}/end`, { kind }); setDeclining(undefined); reload(); };
  const waiting = (data ?? []).filter((row) => row.state === 'waiting');
  const people = [...new Set(waiting.map((row) => row.salesperson))];
  return (
    <Page title="Collections">
      <p className="quiet">Money that salespeople took from customers. It comes off the customer's dues, and into the shop's cash or bank, once you confirm that you have it. If a cheque bounces later, cancel the payment on the customer's page.</p>
      {people.length > 0 && <div className="bar">{people.map((person) => <span key={person}><b>{person}</b> still has {rupees(sum(waiting.filter((row) => row.salesperson === person).map((row) => row.amount)))}</span>)}</div>}
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {several && waiting.length > 0 && <p className="quiet">Choose one store at the top of the menu to receive the money there.</p>}
      <Problem text={problem} />
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} name="Collections" total empty="Nothing collected in this period." columns={[
          { title: 'Time', get: (row) => row.at, kind: 'time' }, { title: 'Salesperson', get: (row) => row.salesperson }, { title: 'Customer', get: (row) => row.customer },
          { title: 'By', get: (row) => [METHODS[row.method] ?? 'Cheque', row.reference, row.cheque_date && day(row.cheque_date)].filter(Boolean).join(' '),
            show: (row) => <>{METHODS[row.method] ?? 'Cheque'}<small>{[row.reference, row.cheque_date && `dated ${day(row.cheque_date)}`, row.note].filter(Boolean).join(', ')}</small></> },
          { title: 'State', get: (row) => HANDED[row.state], show: (row) => <Tag tone={row.state === 'received' ? 'good' : 'warn'}>{HANDED[row.state]}</Tag> },
          { title: 'Amount', get: (row) => row.amount, kind: 'money' },
          ...(can('field.collections.edit') && !several && waiting.length ? [{ title: ' ', get: () => '', show: (row: Collection) => row.state === 'waiting' && <div className="actions">
            <button disabled={busy} onClick={() => void run(() => end(row, 'received'))}>Received</button><button className="plain link" onClick={() => setDeclining(row)}>Never came</button></div> }] : []),
        ]} />
      )}
      {declining && <Confirm title="This money never came?" label="It never came" onClose={() => setDeclining(undefined)} action={() => end(declining, 'declined')}
        text={`${rupees(declining.amount)} from ${declining.customer} will be marked as not received. The customer still owes it.`} />}
    </Page>
  );
}
