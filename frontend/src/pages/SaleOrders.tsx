import { useState } from 'react';
import { get, Offline, post, type Business, type Customer, type Item, type Line, type Me } from '../api';
import { billLines, freeOf, priceCart, type CartLine } from '../cart';
import { read, refreshData, sendBills, storeBill, totals, type Counter } from '../device';
import { day, isoDay, quantity, rupees, when, whatsapp } from '../format';
import { printSaleOrder, saleOrderText, shopDetails, usePrinters, type SaleOrder, type WholeSaleOrder } from '../printing';
import { sum, times } from '../taxes';
import {
  Amount, Dialog, Field, Form, Loading, MethodPick, Page, PeriodPick, Pick, Problem, query, storeColumn, Table, Tag, Text, thisMonth,
  useAction, useLoad, useMe,
} from '../ui';
import { openOnCounter } from './Counter';

const STATES = { open: 'Open', partly: 'Partly billed', billed: 'Billed', closed: 'Closed' };
const NAME = { quote: 'Quotation', order: 'Order' };

/** Bills whole orders on credit with this device's bill numbers. Orders that need a look are left out, with the reason. */
async function billOrders(me: Me, ids: string[], mayExceed: boolean): Promise<{ made: string[]; left: string[] }> {
  const counter = await read<Counter>(`counter:${me.business_id}`);
  if (!counter) throw new Error('Open “Make bills” once on this device to set up its counter');
  const data = await refreshData(counter);
  const items = new Map(data.items.map((item) => [item.id, item]));
  const customers = new Map(data.customers.map((one) => [one.id, { ...one }]));
  const stock = new Map(data.items.map((item) => [item.id, item.stock]));
  const made: string[] = [], left: string[] = [];
  for (const id of ids) {
    const order = await get<WholeSaleOrder>(`sale-orders/${id}`);
    const customer = customers.get(order.party_id ?? '');
    const lines = order.lines.filter((line) => line.billed < line.qty).map((line): CartLine & { item: Item } => ({
      item: items.get(line.item_id)!, qty: line.qty - line.billed, agreed: line.price, free: line.billed ? undefined : line.free,
      discount: line.discount ? String(Math.floor((line.discount * (line.qty - line.billed)) / line.qty) / 100) : '',
    }));
    const gone = lines.some((line) => !line.item);
    const short = gone ? undefined : lines.find((line) => {
      const have = stock.get(line.item.id);
      return !line.item.is_service && have != null && have < sum(lines.filter((one) => one.item.id === line.item.id).map((one) => one.qty! + freeOf(one)));
    });
    const bill = gone ? null : billLines(lines, '', data.business.gst_scheme === 'regular', priceCart(lines));
    const place = customer?.gstin && data.business.state_code && customer.gstin.slice(0, 2) !== data.business.state_code ? customer.gstin.slice(0, 2) : '';
    const total = bill ? totals(bill, Boolean(place)).total : 0;
    const why = !['open', 'partly'].includes(order.state) ? 'it is no longer open' : !customer ? 'the customer is not in use' : gone || !bill ? 'an item is no longer sold'
      : order.store !== data.store.name ? `it is for ${order.store}` : order.advance ? 'it has an advance' : lines.some((line) => line.item.tracks_serials) ? 'it needs serial numbers'
        : short ? `there is not enough ${short.item.name}` : data.business.medical && lines.some((line) => line.item.schedule) && !(customer.wholesale && customer.drug_licence) ? 'it has prescription medicines, and the customer has no drug licence entered'
          : !mayExceed && customer.credit_left != null && total > customer.credit_left ? 'it is above the credit limit' : !mayExceed && (customer.overdue ?? 0) > 0 ? `${rupees(customer.overdue)} is overdue` : '';
    if (why || !customer || !bill) { left.push(`${order.number} for ${order.party_name}: ${why}`); continue; }
    await storeBill({
      lines: bill, customer, place, payments: [], credits: [], points: null, offers: [], note: order.note, order: { id }, advance: 0,
      salesperson: order.salesperson_id ?? '', delivery: order.address ? { address: order.address, phone: order.phone, due: order.due } : null,
      goods: lines.map(({ item }) => ({ brand: item.brand, pack: item.pack, schedule: item.schedule })),
    }, counter, data.business, me);
    if (customer.credit_left != null) customer.credit_left -= total;
    for (const line of lines) if (stock.get(line.item.id) != null) stock.set(line.item.id, stock.get(line.item.id)! - line.qty! - freeOf(line));
    made.push(order.number);
  }
  try {
    await sendBills(me);
  } catch (reason) {
    if (!(reason instanceof Offline)) throw reason; // They wait on this device like any other bill.
  }
  return { made, left };
}

export function SaleOrdersPage() {
  const { me, can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [kind, setKind] = useState('');
  const [open, setOpen] = useState<string>();
  const { data, error, reload } = useLoad<SaleOrder[]>(`sale-orders?${query(period)}`);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<{ made: string[]; left: string[] }>();
  const { busy, error: problem, run } = useAction();
  const bulk = me.distributor && can('billing.counter.edit');
  const ready = (row: SaleOrder) => row.kind === 'order' && ['open', 'partly'].includes(row.state);
  const shown = (data ?? []).filter((row) => !kind || row.kind === kind);
  const toggle = (ids: string[], on: boolean) => setChosen((old) => new Set(on ? [...old, ...ids] : [...old].filter((id) => !ids.includes(id))));
  const late = (row: SaleOrder) => row.kind === 'order' && ['open', 'partly'].includes(row.state) && row.due !== null && row.due < isoDay();
  return (
    <Page title="Quotations and orders">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} />
        <Pick label="Show" value={kind} onChange={setKind} options={[['', 'Both'], ['order', 'Orders'], ['quote', 'Quotations']]} /></div>
      {can('billing.orders.edit') && <p className="quiet">To make one, scan the items on the Make bills screen and press “Quotation or order”.</p>}
      {bulk && shown.some(ready) && <div className="bar">
        <label className="check"><input type="checkbox" checked={shown.filter(ready).every((row) => chosen.has(row.id))}
          onChange={(e) => toggle(shown.filter(ready).map((row) => row.id), e.target.checked)} /> Choose all open orders</label>
        <button className="primary" disabled={busy || !chosen.size} onClick={() => void run(async () => {
          setResult(await billOrders(me, shown.filter((row) => chosen.has(row.id)).reverse().map((row) => row.id), can('customers.limits.edit')));
          setChosen(new Set());
          reload();
        })}>{busy ? 'Making bills…' : `Bill ${chosen.size || ''} ${chosen.size === 1 ? 'order' : 'orders'} on credit`}</button>
      </div>}
      <Problem text={problem} />
      {result && <div className={result.left.length ? 'warning' : 'done'} role="status"><div>{result.made.length} {result.made.length === 1 ? 'bill was' : 'bills were'} made.{' '}
        {result.made.length > 0 && can('field.trips.view') && <a href="#/trips">Load them in a vehicle</a>}
        {result.left.length > 0 && <><p>These were left out:</p><ul>{result.left.map((one) => <li key={one}>{one}</li>)}</ul></>}</div></div>}
      {!data ? <Loading error={error} /> : (
        <Table rows={shown} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Quotations and orders" empty="Nothing in this period." columns={[
          { title: 'Number', get: (row) => row.number, show: (row) => <span className="item-name">{bulk && ready(row) && <input type="checkbox" aria-label={`Choose ${row.number}`} checked={chosen.has(row.id)}
            onClick={(e) => e.stopPropagation()} onChange={(e) => toggle([row.id], e.target.checked)} />}{row.number}</span> },
          { title: 'Date', get: (row) => row.at, kind: 'day' },
          { title: 'Customer', get: (row) => row.party_name },
          ...(shown.some((row) => row.beat) ? [{ title: 'Beat', get: (row: SaleOrder) => row.beat }] : []),
          { title: 'Due', get: (row) => row.due, show: (row) => <>{row.due && day(row.due)} {late(row) && <Tag tone="warn">Late</Tag>}</> },
          { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'billed' ? 'good' : row.state === 'closed' ? '' : 'warn'}>{row.expired ? 'Expired' : STATES[row.state]}</Tag> },
          ...(several ? [storeColumn] : []),
          { title: 'Advance', get: (row) => row.advance || null, kind: 'money' },
          { title: 'Total', get: (row) => row.total, kind: 'money' },
        ]} />
      )}
      {open && <SaleOrderDialog id={open} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

function SaleOrderDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<WholeSaleOrder>(`sale-orders/${id}`);
  const [closing, setClosing] = useState(false);
  const [expired, setExpired] = useState(false);
  const [printers] = usePrinters();
  const { busy, error: problem, run } = useAction();
  if (!data) return <Dialog title="Loading" onClose={onClose}><Loading error={error} /></Dialog>;
  const waiting = data.state === 'open' || data.state === 'partly';

  /** Puts what is not billed yet on this device's counter. */
  async function toCounter(oldPrices = true) {
    const [items, customers] = await Promise.all([
      get<Item[]>('items?active_only=true'), data!.party_id && can('customers.list.view') ? get<Customer[]>('customers') : [],
    ]);
    const lines = data!.lines.flatMap((line) => {
      const item = items.find((one) => one.id === line.item_id);
      const left = line.qty - line.billed;
      return item && left > 0 ? [{ key: `${item.id}/${line.line}`, item, qty: left, agreed: oldPrices ? line.price : undefined, free: line.billed || !line.free ? undefined : line.free, discount: line.discount ? String(Math.floor((line.discount * left) / line.qty) / 100) : '' }] : [];
    });
    if (!lines.length) throw new Error('None of these items are on sale any more');
    const customer = customers.find((one) => one.id === data!.party_id)
      ?? (data!.party_id ? { id: data!.party_id, name: data!.party_name, phone: data!.phone, gstin: null } : null);
    const used = data!.bills.reduce((all, one) => all + one.advance, 0);
    await openOnCounter(me, {
      lines, customer, note: data!.note, salesperson: data!.salesperson_id ?? '',
      order: { id, number: data!.number, advance: data!.refunded ? 0 : data!.advance - used }, ref: data!.party_ref,
      delivery: data!.address ? { address: data!.address, phone: data!.phone, due: data!.due } : null,
    });
  }
  return (
    <Dialog title={`${NAME[data.kind]} ${data.number}`} onClose={onClose} wide>
      <dl className="facts">
        <dt>Customer</dt><dd>{data.party_name || 'Not named'} {data.phone}</dd>
        <dt>Made</dt><dd>{when(data.at)} by {data.made_by} at {data.store}</dd>
        <dt>State</dt><dd>{STATES[data.state]}{data.due && `, ${data.kind === 'quote' ? 'valid until' : 'due'} ${day(data.due)}`}</dd>
        {data.hold && waiting && <><dt>Stock</dt><dd>Held for this customer</dd></>}
        {data.address && <><dt>Deliver to</dt><dd>{data.address}</dd></>}
        {data.advance > 0 && <><dt>Advance</dt><dd>{rupees(data.advance)}{data.refunded && ', given back'}</dd></>}
        {data.note && <><dt>Note</dt><dd>{data.note}</dd></>}
        {data.bills.length > 0 && <><dt>Bills</dt><dd>{data.bills.map((one) => <div key={one.id}>{one.number}, {rupees(one.total)}, {when(one.at)}</div>)}</dd></>}
      </dl>
      <Table rows={data.lines} rowKey={(line) => String(line.line)} columns={[
        { title: 'Item', get: (line) => line.name },
        { title: 'Quantity', get: (line) => line.qty, kind: 'qty' },
        ...(data.lines.some((line) => line.free) ? [{ title: 'Free', get: (line: WholeSaleOrder['lines'][number]) => line.free || null, kind: 'qty' as const }] : []),
        ...(data.bills.length ? [{ title: 'Billed', get: (line: WholeSaleOrder['lines'][number]) => line.billed, kind: 'qty' as const }] : []),
        { title: 'Price', get: (line) => line.price, kind: 'money' },
        { title: 'Discount', get: (line) => line.discount || null, kind: 'money' },
        { title: 'Amount', get: (line) => times(line.price, line.qty) - line.discount, kind: 'money' },
      ]} />
      <div className="grand"><span>Total</span><strong>{rupees(data.total)}</strong></div>
      <Problem text={problem} />
      <div className="actions end">
        {waiting && can('billing.orders.edit') && <button onClick={() => setClosing(true)}>{data.kind === 'quote' ? 'Close' : 'Cancel the rest'}</button>}
        <button onClick={() => whatsapp(data.phone, saleOrderText(data, me.business))}>Send on WhatsApp</button>
        {can('business.details.view') && <button disabled={busy} onClick={() => void run(async () => printSaleOrder(data, await shopDetails(me, data), printers.paper))}>Print</button>}
        {waiting && can('billing.counter.edit') && can('items.list.view') && <button className="primary" disabled={busy} onClick={() => (data.expired ? setExpired(true) : void run(() => toCounter()))}>Make the bill</button>}
      </div>
      {expired && <Dialog title="This quotation has expired" onClose={() => setExpired(false)}>
        <p>It was valid until {day(data.due!)}. Prices may have changed since.</p>
        <Problem text={problem} />
        <div className="actions end">
          {can('billing.discounts.edit') && <button disabled={busy} onClick={() => void run(() => toCounter())}>Use the old prices</button>}
          <button className="primary" disabled={busy} onClick={() => void run(() => toCounter(false))}>Use today's prices</button>
        </div></Dialog>}
      {closing && <CloseForm order={data} onClose={() => setClosing(false)} onSaved={() => { setClosing(false); reload(); }} />}
    </Dialog>
  );
}

function CloseForm({ order, onClose, onSaved }: { order: WholeSaleOrder; onClose: () => void; onSaved: () => void }) {
  const [refund, setRefund] = useState(true);
  const may = order.advance > 0 && !order.bills.length && !order.refunded;
  return (
    <Dialog title={`Close ${order.number}?`} onClose={onClose}>
      <Form label="Close it" danger onCancel={onClose} save={async () => { await post(`sale-orders/${order.id}/close`, { refund: may && refund }); onSaved(); }}>
        <p>It can no longer be billed.</p>
        {may && <Pick label={`The advance of ${rupees(order.advance)}`} value={refund ? 'back' : 'keep'} onChange={(value) => setRefund(value === 'back')}
          options={[['back', 'Give it back now, the way it was paid'], ['keep', "Keep it on the customer's account"]]} />}
      </Form>
    </Dialog>
  );
}

/** Saves what is on the counter as a quotation or an order, instead of a bill. */
export function OrderForm({ lines, total, customer, salesperson, onClose, onSaved }: {
  lines: Line[]; total: number; customer: Customer | null; salesperson: string; onClose: () => void; onSaved: () => void;
}) {
  const { me } = useMe();
  const [printers] = usePrinters();
  const [id] = useState(() => crypto.randomUUID());
  const [kind, setKind] = useState<'quote' | 'order'>(customer ? 'order' : 'quote');
  const [name, setName] = useState('');
  const [phone, setPhone] = useState(customer?.phone ?? '');
  const [due, setDue] = useState('');
  const [address, setAddress] = useState('');
  const [note, setNote] = useState('');
  const [advance, setAdvance] = useState<number | null>(null);
  const [method, setMethod] = useState('cash');
  const [hold, setHold] = useState(false);
  const [ref, setRef] = useState('');
  const [over, setOver] = useState<number>();
  const [saved, setSaved] = useState<WholeSaleOrder>();
  const { error, run } = useAction();
  if (saved) {
    return (
      <Dialog title={`${NAME[saved.kind]} ${saved.number} saved`} onClose={onSaved}>
        <p>{quantity(saved.lines.reduce((all, line) => all + line.qty, 0))} pieces for {rupees(saved.total)}{saved.advance > 0 && `, advance ${rupees(saved.advance)}`}.</p>
        {over !== undefined && <div className="warning">With all open orders, {saved.party_name} would be {rupees(over)} above the credit limit.</div>}
        <Problem text={error} />
        <div className="actions end">
          <button onClick={onSaved}>Close</button>
          <button onClick={() => whatsapp(saved.phone, saleOrderText(saved, me.business))}>Send on WhatsApp</button>
          <button className="primary" onClick={() => void run(async () => {
            printSaleOrder(saved, { business: await get<Business>('business'), store: { name: saved.store, address: saved.store_address } }, printers.paper);
          })}>Print</button>
        </div>
      </Dialog>
    );
  }
  return (
    <Dialog title="Quotation or order" onClose={onClose}>
      <Form label="Save" onCancel={onClose} save={async () => {
        if (kind === 'order' && !customer) throw new Error('Choose the customer on the bill first');
        const made = await post<{ over_credit?: number }>('sale-orders', {
          party_ref: ref,
          id, kind, party_id: customer?.id ?? null, party_name: name, phone, due: due || null, address, note, salesperson_id: salesperson || null,
          lines: lines.map(({ item_id, qty, free, price, discount }) => ({ item_id, qty, free: free ?? 0, price, discount })),
          advance: kind === 'order' && advance ? [{ method, amount: advance }] : [], hold: kind === 'order' && hold,
        });
        setOver(made.over_credit);
        setSaved(await get<WholeSaleOrder>(`sale-orders/${id}`));
      }}>
        <Pick label="What to make" value={kind} onChange={(value) => setKind(value as typeof kind)}
          options={[['quote', 'Quotation: only a price'], ['order', 'Order: the customer wants it']]} />
        {customer ? <p>For <b>{customer.name}</b>, {rupees(total)}</p> : <Text label="Customer's name" value={name} onChange={setName} maxLength={120} />}
        <Text label="Phone" value={phone} onChange={setPhone} type="tel" pattern="[0-9+ \-]{0,20}" />
        <Text label={kind === 'quote' ? 'Valid until' : 'Ready by'} type="date" value={due} onChange={setDue} min={isoDay()} />
        {kind === 'order' && <>
          <Text label="The customer's own order number" value={ref} onChange={setRef} maxLength={60} />
          <label className="check"><input type="checkbox" checked={hold} onChange={(e) => setHold(e.target.checked)} /> Keep the goods for this customer. Counters warn before they sell them to someone else.</label>
          <Amount label="Advance" value={advance} onChange={setAdvance} hint="Goes on the customer's account, and comes off the bill" />
          {Boolean(advance) && <MethodPick value={method} onChange={setMethod} />}
          <Field label="Address, for home delivery"><textarea value={address} maxLength={500} onChange={(e) => setAddress(e.target.value)} /></Field>
        </>}
        <Text label="Note" value={note} onChange={setNote} maxLength={300} />
      </Form>
    </Dialog>
  );
}
