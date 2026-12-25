// A known customer orders goods from the page of their account, at their own prices.
import { useMemo, useState } from 'react';
import { post } from '../api';
import { quantity, rupees, when } from '../format';
import { times } from '../taxes';
import { Dialog, Form, Loading, matches, NumberInput, Pick, Table, Tag, Text, useLoad } from '../ui';

interface Goods {
  id: string; name: string; unit: string; mrp: number | null; category: string; brand: string; pack: number; scheme_buy: number; scheme_free: number; available: boolean;
  price: number; from: { qty: number; price: number } | null; last: number | null; // How much they bought last time.
}
const STATES = { new: 'Sent', taken: 'Taken', declined: 'Declined', packed: 'Packed', on_the_way: 'On the way', delivered: 'Delivered' };

export function LinkOrder({ token, shop, onBack }: { token: string; shop: { name: string; phone: string }; onBack: () => void }) {
  const path = `statement-link/${encodeURIComponent(token)}`;
  const { data, error, reload } = useLoad<{ items: Goods[]; orders: { id: string; at: string; total: number; state: keyof typeof STATES }[] }>(`${path}/goods`);
  const [id, setId] = useState(() => crypto.randomUUID());
  const [basket, setBasket] = useState<Record<string, number | null>>({});
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [note, setNote] = useState('');
  const [ordering, setOrdering] = useState(false);
  const [sent, setSent] = useState<number>();
  // What they usually buy comes first.
  const items = useMemo(() => [...(data?.items ?? [])].sort((a, b) => Number(b.last !== null) - Number(a.last !== null)), [data]);
  const categories = useMemo(() => [...new Set(items.map((item) => item.category).filter(Boolean))], [items]);
  if (!data) return <main className="shop"><Loading error={error} /><button onClick={onBack}>Back to the account</button></main>;
  const priceOf = (item: Goods, qty: number) => (item.from && qty >= item.from.qty ? item.from.price : item.price);
  const chosen = items.flatMap((item) => (basket[item.id] ? [{ item, qty: basket[item.id]!, amount: times(priceOf(item, basket[item.id]!), basket[item.id]!) }] : []));
  const total = Math.round(chosen.reduce((all, one) => all + one.amount, 0) / 100) * 100;
  const shown = (search ? matches(items, search) : items).filter((item) => !category || item.category === category);
  const set = (item: Goods, qty: number | null) => setBasket((old) => ({ ...old, [item.id]: qty && qty > 0 ? qty : null }));
  return (
    <main className="shop">
      <header><h1>{shop.name}</h1>{shop.phone && <a href={`tel:${shop.phone.replaceAll(' ', '')}`}>{shop.phone}</a>}</header>
      <p><button onClick={onBack}>Back to the account</button></p>
      {sent !== undefined && <div className="done" role="status"><div>Your order for {rupees(sent)} is with the shop.</div></div>}
      {data.orders.length > 0 && <Table rows={data.orders} rowKey={(row) => row.id} columns={[
        { title: 'Your orders', get: (row) => row.at, show: (row) => when(row.at) }, { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'declined' ? 'warn' : 'good'}>{STATES[row.state]}</Tag> },
        { title: 'Total', get: (row) => row.total, kind: 'money' }]} />}
      <div className="filters">
        <input type="search" aria-label="Search" placeholder="What are you looking for?" value={search} onChange={(event) => setSearch(event.target.value)} />
        {categories.length > 1 && <Pick label="Category" value={category} onChange={setCategory} options={[['', 'Everything'], ...categories.map((one): [string, string] => [one, one])]} />}
      </div>
      {!shown.length && <p className="quiet empty">Nothing found.</p>}
      <ul className="goods">{shown.slice(0, 300).map((item) => (
        <li key={item.id}>
          <div><b className="item-name">{item.name}</b><small>{[item.brand, item.unit].filter(Boolean).join(' · ')}</small>
            {item.last !== null && <button className="plain link" onClick={() => set(item, item.last)}>Last time {quantity(item.last)}</button>}
            {!item.available && <Tag tone="warn">Not in stock now</Tag>}</div>
          <div className="price"><b>{rupees(item.price)}</b>{item.from && <small>{rupees(item.from.price)} from {quantity(item.from.qty)}</small>}
            {item.scheme_buy > 0 && <small>{item.scheme_buy} + {item.scheme_free} free</small>}</div>
          <NumberInput className="short" places={3} aria-label={`Quantity of ${item.name}`} value={basket[item.id] ?? null} onChange={(qty) => set(item, qty)} />
        </li>
      ))}</ul>
      {shown.length > 300 && <p className="quiet">Search to see the rest.</p>}
      {chosen.length > 0 && <footer><span>{chosen.length} {chosen.length === 1 ? 'item' : 'items'}, <b>{rupees(total)}</b></span>
        <button className="primary" onClick={() => setOrdering(true)}>Order</button></footer>}
      {ordering && <Dialog title="Send your order" onClose={() => setOrdering(false)}>
        <ul className="plain-list">{chosen.map(({ item, qty, amount }) => <li key={item.id}><span>{item.name} × {quantity(qty)}</span><b>{rupees(amount)}</b></li>)}</ul>
        <Form label="Send order" onCancel={() => setOrdering(false)} save={async () => {
          const { total: sum } = await post<{ total: number }>(`${path}/orders`, { id, note, lines: chosen.map(({ item, qty }) => ({ item_id: item.id, qty })) });
          setSent(sum); setBasket({}); setNote(''); setId(crypto.randomUUID()); setOrdering(false); reload(); window.scrollTo(0, 0);
        }}><Text label="Note" value={note} onChange={setNote} maxLength={300} /></Form></Dialog>}
    </main>
  );
}
