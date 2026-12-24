import { useMemo, useState } from 'react';
import { get, patch, post, type Business, type Customer, type Item } from '../api';
import { quantity, rupees, when, whatsapp } from '../format';
import { Dialog, Form, Loading, Page, PeriodPick, Pick, Problem, query, Table, Tag, Text, thisMonth, useAction, useLoad, useMe, matches, Field } from '../ui';
import { times } from '../taxes';
import { openOnCounter } from './Counter';

// ---- For the shop ----

interface Order {
  id: string; name: string; phone: string; address: string; note: string; total: number; at: string; state: 'new' | 'taken' | 'declined'; by: string | null;
  lines: { item_id: string; name: string; unit: string; qty: number; price: number }[];
}
const STATES = { new: 'New', taken: 'Taken', declined: 'Declined' };

export function OnlineOrdersPage() {
  const { can } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [open, setOpen] = useState<Order>();
  const { data, error, reload } = useLoad<Order[]>(`online-orders?${query(period)}`);
  return (
    <Page title="Online orders" actions={<button onClick={reload}>Refresh</button>}>
      {can('business.details.view') && <OnlineSettings />}
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={setOpen} name="Online orders" empty="No orders yet." columns={[
          { title: 'Customer', get: (row) => row.name },
          { title: 'Phone', get: (row) => row.phone },
          { title: 'Sent', get: (row) => row.at, kind: 'time' },
          { title: 'Items', get: (row) => row.lines.length, kind: 'count' },
          { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'new' ? 'warn' : row.state === 'taken' ? 'good' : ''}>{STATES[row.state]}</Tag> },
          { title: 'Total', get: (row) => row.total, kind: 'money' },
        ]} />
      )}
      {open && <OrderDialog order={open} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

function OnlineSettings() {
  const { me, can } = useMe();
  const { data, reload } = useLoad<Business>('business');
  if (!data) return null;
  const link = `${location.origin}/#/shop/${me.shop_code}`;
  return (
    <div className="card narrow">
      {data.online === 'off' ? <p>Your online page is closed. When it is open, customers see your goods and prices and send orders. They pay when they collect or at the door.</p>
        : <p>Your page: <a href={link} target="_blank" rel="noopener">{link}</a> <button className="plain link" onClick={() => whatsapp('', `Order from ${data.name}: ${link}`)}>Share on WhatsApp</button></p>}
      {can('business.details.edit') && <details><summary>Change the online page</summary><SettingsForm key={data.online + data.online_note} business={data} onSaved={reload} /></details>}
    </div>
  );
}

function SettingsForm({ business, onSaved }: { business: Business; onSaved: () => void }) {
  const [online, setOnline] = useState(business.online);
  const [note, setNote] = useState(business.online_note);
  return (
    <Form save={async () => { await patch('business', { online, online_note: note }); onSaved(); }}>
      <Pick label="The page shows" value={online} onChange={(value) => setOnline(value as Business['online'])} options={[
        ['off', 'Nothing: the page is closed'], ['chosen', 'Items marked “Show on the online page”'], ['all', 'Every item that is on sale']]} />
      <Text label="Message at the top" value={note} onChange={setNote} maxLength={300} placeholder="Free delivery above ₹500 within 3 km" />
    </Form>
  );
}

function OrderDialog({ order, onClose }: { order: Order; onClose: () => void }) {
  const { me, can } = useMe();
  const { busy, error, run } = useAction();
  const edit = can('billing.online.edit');
  const digits = (phone: string) => phone.replace(/\D/g, '').slice(-10);

  async function take() {
    const [items, customers] = await Promise.all([get<Item[]>('items?active_only=true'), can('customers.list.view') ? get<Customer[]>('customers') : []]);
    const lines = order.lines.flatMap(({ item_id, qty, price }) => {
      const item = items.find((one) => one.id === item_id);
      return item ? [{ item, qty, agreed: price, discount: '' }] : [];
    });
    if (!lines.length) throw new Error('None of these items are on sale any more');
    await post(`online-orders/${order.id}/end`, { kind: 'taken' });
    await openOnCounter(me, {
      lines, customer: customers.find((one) => digits(one.phone) === digits(order.phone)) ?? null,
      note: `Online order: ${order.name} ${order.phone}. ${order.note}`.trim().slice(0, 300),
      delivery: order.address ? { address: order.address, phone: order.phone, due: null } : null,
    });
  }
  return (
    <Dialog title={`Order from ${order.name}`} onClose={onClose}>
      <dl className="facts">
        <dt>Sent</dt><dd>{when(order.at)}</dd><dt>Phone</dt><dd><a href={`tel:${order.phone.replaceAll(' ', '')}`}>{order.phone}</a></dd>
        <dt>Deliver to</dt><dd>{order.address || 'The customer collects it'}</dd>
        {order.note && <><dt>Note</dt><dd>{order.note}</dd></>}
        <dt>State</dt><dd>{STATES[order.state]}{order.by && ` by ${order.by}`}</dd>
      </dl>
      <Table rows={order.lines} rowKey={(line) => line.item_id} columns={[
        { title: 'Item', get: (line) => line.name }, { title: 'Quantity', get: (line) => line.qty, kind: 'qty' },
        { title: 'Price', get: (line) => line.price, kind: 'money' }, { title: 'Amount', get: (line) => times(line.price, line.qty), kind: 'money' },
      ]} />
      <div className="grand"><span>Total</span><strong>{rupees(order.total)}</strong></div>
      <Problem text={error} />
      <div className="actions end">
        <button onClick={() => whatsapp(order.phone, `${me.business}: we have your order for ${rupees(order.total)}.`)}>WhatsApp</button>
        {order.state === 'new' && edit && <button disabled={busy} onClick={() => void run(async () => { await post(`online-orders/${order.id}/end`, { kind: 'declined' }); onClose(); })}>Decline</button>}
        {order.state === 'new' && edit && can('billing.counter.edit') && can('items.list.view') && <button className="primary" disabled={busy} onClick={() => void run(take)}>Take it: make the bill</button>}
      </div>
    </Dialog>
  );
}

// ---- For customers, without signing in ----

interface Goods {
  id: string; name: string; unit: string; price: number; mrp: number | null; category: string; brand: string; available: boolean;
}

export function ShopPage({ code }: { code: string }) {
  const { data, error } = useLoad<{ name: string; phone: string; note: string; items: Goods[] }>(`shop/${encodeURIComponent(code)}`);
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [basket, setBasket] = useState<Record<string, number>>({});
  const [ordering, setOrdering] = useState(false);
  const [sent, setSent] = useState<number>();
  const categories = useMemo(() => [...new Set((data?.items ?? []).map((item) => item.category).filter(Boolean))], [data]);
  if (!data) return <main className="shop"><Loading error={error} /></main>;
  document.title = data.name;
  const chosen = data.items.filter((item) => basket[item.id]);
  const total = Math.round(chosen.reduce((all, item) => all + times(item.price, basket[item.id] * 1000), 0) / 100) * 100;
  const shown = (search ? matches(data.items, search) : data.items).filter((item) => !category || item.category === category);
  const change = (id: string, by: number) => setBasket((old) => ({ ...old, [id]: Math.max(0, Math.min(999, (old[id] ?? 0) + by)) }));
  return (
    <main className="shop">
      <header><h1>{data.name}</h1>{data.phone && <a href={`tel:${data.phone.replaceAll(' ', '')}`}>{data.phone}</a>}</header>
      {data.note && <p>{data.note}</p>}
      {sent !== undefined && <div className="done" role="status">Your order for {rupees(sent)} is with the shop. They will call you. You pay when you get the goods.</div>}
      <div className="filters">
        <input type="search" aria-label="Search" placeholder="What are you looking for?" value={search} onChange={(event) => setSearch(event.target.value)} />
        {categories.length > 1 && <Pick label="Category" value={category} onChange={setCategory} options={[['', 'Everything'], ...categories.map((one): [string, string] => [one, one])]} />}
      </div>
      {!shown.length && <p className="quiet empty">Nothing found.</p>}
      <ul className="goods">{shown.slice(0, 300).map((item) => (
        <li key={item.id}>
          <div><b>{item.name}</b><small>{[item.brand, item.unit].filter(Boolean).join(' · ')}</small></div>
          <div className="price"><b>{rupees(item.price)}</b>{item.mrp !== null && item.mrp > item.price && <s>{rupees(item.mrp)}</s>}</div>
          {basket[item.id] ? <div className="step"><button aria-label={`One less ${item.name}`} onClick={() => change(item.id, -1)}>−</button><b>{basket[item.id]}</b>
            <button aria-label={`One more ${item.name}`} onClick={() => change(item.id, 1)}>+</button></div>
            : <button disabled={!item.available} aria-label={`Add ${item.name}`} onClick={() => change(item.id, 1)}>{item.available ? 'Add' : 'Sold out'}</button>}
        </li>
      ))}</ul>
      {shown.length > 300 && <p className="quiet">Search to see the rest.</p>}
      <p><a href={`#/privacy/${code}`}>Privacy notice</a></p>
      {chosen.length > 0 && <footer><span>{chosen.length} {chosen.length === 1 ? 'item' : 'items'}, <b>{rupees(total)}</b></span>
        <button className="primary" onClick={() => setOrdering(true)}>Order</button></footer>}
      {ordering && <Dialog title="Send your order" onClose={() => setOrdering(false)}>
        <ul className="plain-list">{chosen.map((item) => <li key={item.id}><span>{item.name} × {quantity(basket[item.id] * 1000)}</span><b>{rupees(item.price * basket[item.id])}</b></li>)}</ul>
        <SendForm code={code} lines={chosen.map((item) => ({ item_id: item.id, qty: basket[item.id] * 1000 }))} onClose={() => setOrdering(false)}
          onSent={(amount) => { setSent(amount); setBasket({}); setOrdering(false); window.scrollTo(0, 0); }} /></Dialog>}
    </main>
  );
}

function SendForm({ code, lines, onClose, onSent }: { code: string; lines: { item_id: string; qty: number }[]; onClose: () => void; onSent: (total: number) => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [address, setAddress] = useState('');
  const [note, setNote] = useState('');
  return (
    <Form label="Send order" onCancel={onClose} save={async () => onSent((await post<{ total: number }>(`shop/${encodeURIComponent(code)}/orders`, { id, name, phone, address, note, lines })).total)}>
      <Text label="Your name" value={name} onChange={setName} required minLength={2} maxLength={120} autoFocus autoComplete="name" />
      <Text label="Phone" value={phone} onChange={setPhone} required type="tel" pattern="[0-9+ \-]{10,20}" autoComplete="tel" />
      <Field label="Address" hint="Leave it empty to collect from the shop"><textarea value={address} maxLength={500} autoComplete="street-address" onChange={(event) => setAddress(event.target.value)} /></Field>
      <Text label="Note" value={note} onChange={setNote} maxLength={300} />
      <p className="quiet">The shop uses this to prepare and deliver your order, and erases it after a year. <a href={`#/privacy/${code}`} target="_blank" rel="noopener">Privacy notice</a></p>
    </Form>
  );
}
