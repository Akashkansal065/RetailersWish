import { useMemo, useRef, useState } from 'react';
import { get, post, type Business, type Item } from '../api';
import { read, write } from '../device';
import { day, quantity, rupees, when, whatsapp } from '../format';
import { orderText, printOrder, type Order, type WholeOrder } from '../printing';
import { sum, times } from '../taxes';
import {
  byCode, Confirm, Dialog, Finder, Form, Loading, NumberInput, Page, PeriodPick, Problem, query, storeColumn, Table, Tag, Text, thisMonth,
  useAction, useLoad, useMe,
} from '../ui';
import { InCases } from './InCases';
import { PriceAsks } from './PriceAsks';
import type { Party } from './Parties';
import { blank, type Draft } from './Purchases';

const STATES = { open: 'Waiting', partly: 'Partly received', received: 'Received', closed: 'Closed' };

export function OrdersPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [open, setOpen] = useState<string>();
  const [making, setMaking] = useState(false);
  const [asking, setAsking] = useState(false);
  const [start, setStart] = useState<Start>();
  const { data, error, reload } = useLoad<Order[]>(`orders?${query(period)}`);
  const edit = can('purchases.orders.edit') && can('items.list.view') && can('suppliers.list.view');
  if (making) return <NewOrder start={start} onClose={() => { setMaking(false); setStart(undefined); }} onSaved={(id) => { setMaking(false); setStart(undefined); reload(); setOpen(id); }} />;
  return (
    <Page title="Purchase orders" actions={edit && <><button onClick={() => setAsking(true)}>Ask for prices</button>{!several && <button className="primary" onClick={() => setMaking(true)}>New order</button>}</>}>
      {asking && <PriceAsks onClose={() => setAsking(false)} onOrder={several ? undefined : (supplier, lines) => { setStart({ supplier, lines }); setAsking(false); setMaking(true); }} />}
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {several && <p className="quiet">Choose one store at the top of the menu to order for it.</p>}
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Purchase orders" empty="No orders in this period." columns={[
          { title: 'Number', get: (row) => row.number },
          { title: 'Date', get: (row) => row.at, kind: 'day' },
          { title: 'Supplier', get: (row) => row.supplier },
          { title: 'Needed by', get: (row) => row.expected, kind: 'day' },
          { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'received' ? 'good' : row.state === 'closed' ? '' : 'warn'}>{STATES[row.state]}</Tag> },
          { title: 'By', get: (row) => row.made_by },
          ...(several ? [storeColumn] : []),
          { title: 'Before GST', get: (row) => row.total, kind: 'money' },
        ]} />
      )}
      {open && <OrderDialog id={open} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

interface Suggestion {
  item_id: string; name: string; unit: string; cost?: number | null; low_stock: number; stock: number; sold: number; coming: number; held: number; lead_days: number | null;
  suggested: number; supplier_id: string | null; supplier: string | null;
}
interface Line { item_id: string; name: string; unit: string; qty: number | null; price: number | null }

interface Start { supplier: string; lines: Line[] }

function NewOrder({ start, onClose, onSaved }: { start?: Start; onClose: () => void; onSaved: (id: string) => void }) {
  const { store } = useMe();
  const items = useLoad<Item[]>('items?active_only=true');
  const suppliers = useLoad<Party[]>('suppliers');
  const [days, setDays] = useState<number | null>(30);
  const advice = useLoad<Suggestion[]>(days && days <= 365 ? `orders/suggestions?days=${days}` : null);
  const [id] = useState(() => crypto.randomUUID());
  const [picked, setSupplier] = useState<Party | null>();
  const supplier = picked === undefined ? suppliers.data?.find((one) => one.id === start?.supplier) : picked ?? undefined;
  const [expected, setExpected] = useState('');
  const [note, setNote] = useState('');
  const [lines, setLines] = useState<Line[]>(() => start?.lines.map(({ item_id, name, unit, qty, price }) => ({ item_id, name, unit, qty, price })) ?? []);
  const [problem, setProblem] = useState('');
  const finder = useRef<HTMLInputElement>(null);
  const put = (line: Line, add: boolean) => {
    setProblem('');
    setLines((old) => (old.some((one) => one.item_id === line.item_id)
      ? old.map((one) => (add && one.item_id === line.item_id ? { ...one, qty: (one.qty ?? 0) + (line.qty ?? 0) } : one)) : [...old, line]));
  };
  const add = (item: Item, qty = 1000) => put({ item_id: item.id, name: item.name, unit: item.unit, qty, price: item.cost ?? null }, true);
  const change = (item: string, part: Partial<Line>) => setLines((old) => old.map((line) => (line.item_id === item ? { ...line, ...part } : line)));
  function boxEnter(code?: string) {
    finder.current?.focus();
    if (!code) return;
    const found = byCode(items.data ?? [], code);
    if (found) add(...found); else setProblem(`Nothing found for “${code}”`);
  }
  // What this supplier brought last time comes first, then items nobody has supplied yet.
  const useful = useMemo(() => (advice.data ?? [])
    .filter((row) => (!supplier || !row.supplier_id || row.supplier_id === supplier.id) && !lines.some((line) => line.item_id === row.item_id))
    .sort((a, b) => Number(!a.supplier_id) - Number(!b.supplier_id)), [advice.data, supplier, lines]);
  const take = (rows: Suggestion[]) => rows.forEach((row) => put({ item_id: row.item_id, name: row.name, unit: row.unit, qty: row.suggested, price: row.cost ?? null }, false));
  const title = `New order for ${store!.name}`;
  if (!items.data || !suppliers.data) return <Page title={title}><Loading error={items.error ?? suppliers.error} /></Page>;
  return (
    <Page title={title} actions={<button onClick={onClose}>Back to orders</button>}>
      <Form label="Save order" save={async () => {
        if (!supplier) throw new Error('Choose the supplier');
        if (!lines.length) throw new Error('Add at least one item');
        if (lines.some((line) => !line.qty)) throw new Error('Enter every quantity');
        await post('orders', { id, supplier_id: supplier.id, expected: expected || null, note, lines: lines.map(({ item_id, qty, price }) => ({ item_id, qty, price })) });
        onSaved(id);
      }}>
        <div className="card grid">
          {supplier ? (
            <div className="customer"><div><b>{supplier.name}</b><small>{supplier.phone}</small></div>
              <button type="button" className="plain" onClick={() => setSupplier(null)}>Change</button></div>
          ) : <Finder list={suppliers.data.filter((one) => one.active)} onPick={setSupplier} label="Supplier" placeholder="Supplier name or phone" autoFocus />}
          <Text label="Needed by" type="date" value={expected} onChange={setExpected} />
          <Text label="Note for the supplier" value={note} onChange={setNote} maxLength={300} />
        </div>
        <Finder list={items.data} onPick={add} label="Items to order" placeholder="Scan or type an item" inputRef={finder} />
        <Problem text={problem} />
        {lines.length > 0 && (
          <div className="table-box"><table className="cart">
            <thead><tr><th>Item</th><th>Quantity</th><th>Rate before GST</th><th className="number">Amount</th><th /></tr></thead>
            <tbody>{lines.map((line) => (
              <tr key={line.item_id}>
                <td>{line.name}<small>{line.unit}</small></td>
                <td><NumberInput places={3} aria-label={`Quantity of ${line.name}`} value={line.qty} onChange={(qty) => change(line.item_id, { qty })} onEnter={boxEnter} />
                  {(() => { const item = items.data!.find((one) => one.id === line.item_id); return item && <InCases item={item} onDone={(qty, price) => change(line.item_id, { qty, ...(price === undefined ? {} : { price }) })} />; })()}</td>
                <td><NumberInput places={2} aria-label={`Rate of ${line.name}`} value={line.price} onChange={(price) => change(line.item_id, { price })} onEnter={boxEnter} /></td>
                <td className="number">{rupees(times(line.price ?? 0, line.qty ?? 0))}</td>
                <td><button type="button" className="plain" aria-label={`Remove ${line.name}`} onClick={() => setLines((old) => old.filter((one) => one !== line))}>✕</button></td>
              </tr>
            ))}</tbody>
            <tfoot><tr><td>Total before GST</td><td /><td /><td className="number">{rupees(sum(lines.map((line) => times(line.price ?? 0, line.qty ?? 0))))}</td><td /></tr></tfoot>
          </table></div>
        )}
      </Form>
      <h2>Suggested</h2>
      <div className="filters">
        <label className="check">Enough for <NumberInput className="short" places={0} value={days} onChange={setDays} aria-label="Days to cover" /> days</label>
        {useful.length > 0 && <button type="button" onClick={() => take(useful)}>Add all {useful.length}</button>}
      </div>
      <p className="quiet">Items at their warning level, or that would run out before new goods can come, at the speed of the last 30 days. Set the days for delivery on the item. Otherwise it is a week.</p>
      {!advice.data ? <Loading error={advice.error} /> : (
        <Table rows={useful} rowKey={(row) => row.item_id} empty="Nothing needs ordering." columns={[
          { title: 'Item', get: (row) => row.name },
          { title: 'In stock', get: (row) => row.stock, kind: 'qty' },
          { title: 'Coming', get: (row) => row.coming || null, kind: 'qty' },
          ...(useful.some((row) => row.held) ? [{ title: 'Held for customers', get: (row: Suggestion) => row.held || null, kind: 'qty' as const }] : []),
          { title: 'Sold in 30 days', get: (row) => row.sold || null, kind: 'qty' },
          { title: 'Order', get: (row) => row.suggested, show: (row) => `${quantity(row.suggested)} ${row.unit}`, kind: 'qty' },
          { title: 'Last bought from', get: (row) => row.supplier },
          { title: ' ', get: () => '', show: (row) => <button type="button" className="plain link" onClick={() => take([row])}>Add</button> },
        ]} />
      )}
    </Page>
  );
}

const ONLINE = { new: 'They have it', taken: 'Taken', declined: 'Declined', packed: 'Packed', on_the_way: 'On the way', delivered: 'Delivered' };

function OrderDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { me, store, can } = useMe();
  const { data, error, reload } = useLoad<WholeOrder>(`orders/${id}`);
  const [doing, setDoing] = useState<'close' | 'replace'>();
  const { busy, error: problem, run } = useAction();
  const there = useLoad<{ linked: boolean; state: keyof typeof ONLINE | null; total: number | null }>(`orders/${id}/sent`);
  const [missing, setMissing] = useState<string[]>([]);
  if (!data) return <Dialog title="Loading" onClose={onClose}><Loading error={error} /></Dialog>;
  const waiting = data.state === 'open' || data.state === 'partly';
  const key = `purchase:${me.business_id}`;

  /** Starts a supplier bill with what is still to come. */
  async function receive(sure: boolean) {
    const unfinished = await read<Draft>(key);
    if (!sure && unfinished?.lines.length && unfinished.order?.id !== id) return setDoing('replace');
    const [items, business] = await Promise.all([get<Item[]>('items'), can('business.details.view') ? get<Business>('business') : null]);
    const draft: Draft = {
      ...blank(), order: { id, number: data!.number }, ordered: Object.fromEntries(data!.lines.map((line) => [line.item_id, Math.max(line.qty - line.received, 0)])), supplier: { id: data!.supplier_id, name: data!.supplier, gstin: data!.gstin },
      interstate: Boolean(data!.gstin && business?.state_code && data!.gstin.slice(0, 2) !== business.state_code),
      lines: data!.lines.flatMap((line) => {
        const item = items.find((one) => one.id === line.item_id);
        return item && line.received < line.qty
          ? [{ item, qty: line.qty - line.received, price: line.price ?? item.cost ?? null, discount: null, gst_bp: item.gst_bp, new_price: null, new_mrp: null }] : [];
      }),
    };
    await write(key, draft);
    location.hash = '#/new-purchase';
  }
  return (
    <Dialog title={`Order ${data.number}`} onClose={onClose} wide>
      <dl className="facts">
        <dt>Supplier</dt><dd>{data.supplier} {data.phone}</dd>
        <dt>Made</dt><dd>{when(data.at)} by {data.made_by} for {data.store}</dd>
        <dt>State</dt><dd>{STATES[data.state]}{data.expected && `, needed by ${day(data.expected)}`}</dd>
        {there.data?.state && <><dt>In the supplier's shop</dt><dd><Tag tone={there.data.state === 'declined' ? 'warn' : 'good'}>{ONLINE[there.data.state]}</Tag> {rupees(there.data.total)}</dd></>}
        {data.note && <><dt>Note</dt><dd>{data.note}</dd></>}
        {data.purchases.length > 0 && <><dt>Supplier bills</dt><dd>{data.purchases.map((one) => <div key={one.id}>{one.number}, {rupees(one.total)}, {when(one.at)}</div>)}</dd></>}
      </dl>
      <Table rows={data.lines} rowKey={(line) => String(line.line)} columns={[
        { title: 'Item', get: (line) => line.name },
        { title: 'Ordered', get: (line) => line.qty, kind: 'qty' },
        { title: 'Received', get: (line) => line.received, kind: 'qty' },
        { title: 'Unit', get: (line) => line.unit },
        { title: 'Rate before GST', get: (line) => line.price, kind: 'money' },
      ]} />
      <Problem text={problem || (there.error ?? '')} />
      {missing.length > 0 && <div className="warning" role="status">The supplier's list does not have these for sure, so they are only named in the note: {missing.join(', ')}. Please call them.</div>}
      <div className="actions end">
        {waiting && can('purchases.orders.edit') && <button onClick={() => setDoing('close')}>Nothing more will come</button>}
        {waiting && there.data?.linked && !there.data.state && can('purchases.orders.edit') && <button disabled={busy} onClick={() => void run(async () => {
          setMissing((await post<{ missing: string[] }>(`orders/${id}/send`)).missing);
          there.reload();
        })}>Send to the supplier's shop</button>}
        <button onClick={() => whatsapp(data.phone, orderText(data, me.business))}>Send on WhatsApp</button>
        {can('business.details.view') && <button onClick={() => void run(async () => printOrder(data, await get<Business>('business')))}>Print</button>}
        {waiting && store && can('purchases.bills.edit') && <button onClick={() => void run(async () => {
          await write(`receipt:${me.business_id}`, { supplier: { id: data.supplier_id, name: data.supplier }, order: { id, number: data.number },
            lines: data.lines.filter((line) => line.received < line.qty).map((line) => ({ item_id: line.item_id, qty: line.qty - line.received, cost: line.price })) });
          location.hash = '#/receipts';
        })}>Goods came without a bill</button>}
        {waiting && store && can('purchases.bills.edit') && <button className="primary" onClick={() => void run(() => receive(false))}>Goods arrived</button>}
      </div>
      {doing === 'close' && <Confirm title="Close this order?" text="The rest is no longer expected, and may be suggested for ordering again." label="Close order"
        onClose={() => setDoing(undefined)} action={async () => { await post(`orders/${id}/close`); setDoing(undefined); reload(); }} />}
      {doing === 'replace' && <Confirm title="Replace the unfinished supplier bill?" text="A supplier bill was started on this device and not saved. It will be cleared." label="Replace it"
        onClose={() => setDoing(undefined)} action={() => receive(true)} />}
    </Dialog>
  );
}
