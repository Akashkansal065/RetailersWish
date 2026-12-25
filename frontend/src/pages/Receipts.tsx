import { useEffect, useRef, useState } from 'react';
import { get, post, type Business, type Item } from '../api';
import { forget, read, write } from '../device';
import { day, rupees, when } from '../format';
import { byCode, Confirm, Dialog, Finder, Form, Loading, NumberInput, Page, PeriodPick, Problem, query, storeColumn, Table, Tag, Text, thisMonth, useAction, useLoad, useMe } from '../ui';
import { InCases } from './InCases';
import type { Party } from './Parties';
import { blank, type Draft } from './Purchases';

interface Receipt {
  id: string; number: string; at: string; supplier_id: string; supplier: string; challan: string; order_id: string | null; order_number: string | null; note: string;
  store_id: string; store: string; made_by: string; bill: string | null; state: 'waiting' | 'billed' | 'sent_back';
}
interface Whole extends Receipt { lines: { line: number; item_id: string; name: string; unit: string; qty: number; cost: number | null; batch: string; expires: string | null }[] }
/** What a purchase order hands over. */
interface Started { supplier: { id: string; name: string }; order?: { id: string; number: string }; lines: { item_id: string; qty: number; cost: number | null }[] }
const STATES = { waiting: 'Waits for the bill', billed: 'Billed', sent_back: 'Sent back' };

export function ReceiptsPage() {
  const { me, can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<string>();
  const [adding, setAdding] = useState<Started | true>();
  const [replace, setReplace] = useState(false);
  const { data, error, reload } = useLoad<Receipt[]>(`receipts?${query(period)}`);
  const { error: problem, run } = useAction();
  const edit = can('purchases.bills.edit') && can('items.list.view') && can('suppliers.list.view');
  const key = `receipt:${me.business_id}`;
  useEffect(() => { void read<Started>(key).then((started) => { if (started) { setAdding(started); void forget(key); } }); }, [key]);
  const picked = (data ?? []).filter((row) => chosen.has(row.id) && row.state === 'waiting');
  const mixed = picked.some((row) => row.supplier_id !== picked[0].supplier_id);

  /** Starts the supplier's bill with everything that came on these receipts. */
  async function bill(sure: boolean) {
    const unfinished = await read<Draft>(`purchase:${me.business_id}`);
    if (!sure && unfinished?.lines.length) return setReplace(true);
    const [items, suppliers, business, ...whole] = await Promise.all([get<Item[]>('items'), get<Party[]>('suppliers'), can('business.details.view') ? get<Business>('business') : null,
      ...picked.map((row) => get<Whole>(`receipts/${row.id}`))]);
    const supplier = suppliers.find((one) => one.id === picked[0].supplier_id)!;
    const orders = [...new Set(picked.map((row) => row.order_id))];
    await write(`purchase:${me.business_id}`, {
      ...blank(), supplier, receipts: picked.map(({ id, number }) => ({ id, number })), ref: '', note: '',
      order: orders.length === 1 && orders[0] ? { id: orders[0], number: picked[0].order_number! } : undefined,
      interstate: Boolean(supplier.gstin && business?.state_code && supplier.gstin.slice(0, 2) !== business.state_code),
      lines: whole.flatMap((one) => one.lines).flatMap((line) => {
        const item = items.find((one) => one.id === line.item_id);
        return item ? [{ key: crypto.randomUUID(), item, qty: line.qty, price: line.cost ?? item.cost ?? null, discount: null, gst_bp: item.gst_bp, batch: line.batch, expires: line.expires ?? '', new_price: null, new_mrp: null }] : [];
      }),
    } satisfies Draft);
    location.hash = '#/new-purchase';
  }
  return (
    <Page title="Goods without a bill" actions={edit && !several && <button className="primary" onClick={() => setAdding(true)}>Goods came</button>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">For goods that arrive with only a delivery challan. They can be sold at once. When the bill comes, choose the deliveries that it covers.</p>
      {several && <p className="quiet">Choose one store at the top of the menu to take in goods.</p>}
      {picked.length > 0 && !several && <div className="bar"><span>{mixed ? 'Choose deliveries of one supplier' : `${picked.length} chosen from ${picked[0].supplier}`}</span>
        <button className="primary" disabled={mixed} onClick={() => void run(() => bill(false))}>Enter the bill</button></div>}
      <Problem text={problem} />
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Goods without a bill" empty="Nothing in this period." columns={[
        { title: 'Number', get: (row) => row.number, show: (row) => <span className="item-name">{edit && !several && row.state === 'waiting' && <input type="checkbox" aria-label={`Choose ${row.number}`} checked={chosen.has(row.id)}
          onClick={(event) => event.stopPropagation()} onChange={(event) => setChosen((old) => new Set(event.target.checked ? [...old, row.id] : [...old].filter((id) => id !== row.id)))} />}{row.number}</span> },
        { title: 'Came', get: (row) => row.at, kind: 'time' },
        { title: 'Supplier', get: (row) => row.supplier },
        { title: 'Challan', get: (row) => row.challan },
        { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'waiting' ? 'warn' : row.state === 'billed' ? 'good' : ''}>{STATES[row.state]}</Tag> },
        { title: 'Bill', get: (row) => row.bill },
        ...(several ? [storeColumn] : []),
      ]} />}
      {adding && !several && <ReceiptForm started={adding === true ? undefined : adding} onClose={() => setAdding(undefined)} onSaved={() => { setAdding(undefined); reload(); }} />}
      {open && <ReceiptDialog id={open} onClose={() => { setOpen(undefined); reload(); }} />}
      {replace && <Confirm title="Replace the unfinished supplier bill?" text="A supplier bill was started on this device and not saved. It will be cleared." label="Replace it" onClose={() => setReplace(false)} action={() => bill(true)} />}
    </Page>
  );
}

function ReceiptDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Whole>(`receipts/${id}`);
  const [back, setBack] = useState(false);
  if (!data) return <Dialog title="Loading" onClose={onClose}><Loading error={error} /></Dialog>;
  return (
    <Dialog title={`Delivery ${data.number}`} onClose={onClose} wide>
      <dl className="facts">
        <dt>Supplier</dt><dd>{data.supplier}{data.challan && `, challan ${data.challan}`}</dd>
        <dt>Came</dt><dd>{when(data.at)}, entered by {data.made_by}</dd>
        <dt>State</dt><dd>{STATES[data.state]}{data.bill && ` ${data.bill}`}</dd>
        {data.order_number && <><dt>Order</dt><dd>{data.order_number}</dd></>}
        {data.note && <><dt>Note</dt><dd>{data.note}</dd></>}
      </dl>
      <Table rows={data.lines} rowKey={(line) => String(line.line)} columns={[
        { title: 'Item', get: (line) => line.name }, { title: 'Quantity', get: (line) => line.qty, kind: 'qty' }, { title: 'Unit', get: (line) => line.unit },
        ...(data.lines.some((line) => line.batch) ? [{ title: 'Batch', get: (line: Whole['lines'][number]) => line.batch && `${line.batch}${line.expires ? `, ${day(line.expires)}` : ''}` }] : []),
        { title: 'Expected cost', get: (line) => line.cost, show: (line) => rupees(line.cost) },
      ]} />
      {data.state === 'waiting' && can('purchases.bills.edit') && <div className="actions end"><button onClick={() => setBack(true)}>Goods went back</button></div>}
      {back && <Confirm title="Take these goods off stock?" text="For goods that went back to the supplier, or a delivery that was entered by mistake." label="Take off stock" onClose={() => setBack(false)}
        action={async () => { await post(`receipts/${id}/send-back`); setBack(false); reload(); }} />}
    </Dialog>
  );
}

interface Row { key: string; item: Item; qty: number | null; cost: number | null; batch: string; expires: string }
function ReceiptForm({ started, onClose, onSaved }: { started?: Started; onClose: () => void; onSaved: () => void }) {
  const items = useLoad<Item[]>('items?active_only=true');
  const suppliers = useLoad<Party[]>('suppliers');
  const [id] = useState(() => crypto.randomUUID());
  const [supplier, setSupplier] = useState(started?.supplier);
  const [challan, setChallan] = useState('');
  const [note, setNote] = useState('');
  const [rows, setRows] = useState<Row[]>();
  const [problem, setProblem] = useState('');
  const finder = useRef<HTMLInputElement>(null);
  const goods = (items.data ?? []).filter((one) => !one.is_service);
  const row = (item: Item, qty: number, cost: number | null): Row => ({ key: crypto.randomUUID(), item, qty, cost, batch: '', expires: '' });
  const lines = rows ?? started?.lines.flatMap((line) => {
    const item = goods.find((one) => one.id === line.item_id);
    return item ? [{ ...row(item, line.qty, line.cost ?? item.cost ?? null), key: line.item_id }] : [];
  }) ?? [];
  const change = (key: string, part: Partial<Row>) => setRows(lines.map((one) => (one.key === key ? { ...one, ...part } : one)));
  const add = (item: Item, qty = 1000) => {
    setProblem('');
    const known = lines.findLast((one) => one.item.id === item.id);
    setRows(known ? lines.map((one) => (one === known ? { ...one, qty: (one.qty ?? 0) + qty } : one)) : [...lines, row(item, qty, item.cost ?? null)]);
  };
  const boxEnter = (code?: string) => {
    finder.current?.focus();
    const found = code && byCode(goods, code);
    if (found) add(...found); else if (code) setProblem(`Nothing found for “${code}”`);
  };
  return (
    <Dialog title="Goods that came without a bill" onClose={onClose} wide>
      {!items.data || !suppliers.data ? <Loading error={items.error ?? suppliers.error} /> : (
        <Form label="Take into stock" onCancel={onClose} save={async () => {
          if (!supplier) throw new Error('Choose the supplier');
          if (!lines.length) throw new Error('Add at least one item');
          await post('receipts', { id, supplier_id: supplier.id, challan, order_id: started?.order?.id ?? null, note, lines: lines.map((one) => ({
            item_id: one.item.id, qty: one.qty, cost: one.cost, batch: one.item.tracks_batches && one.batch.trim() ? { number: one.batch, expires: one.expires || null } : null })) });
          onSaved();
        }}>
          {started?.order && <p>For order <b>{started.order.number}</b>. Change the quantities to what really arrived.</p>}
          {supplier ? <div className="customer"><div><b>{supplier.name}</b></div>{!started && <button type="button" className="plain" onClick={() => setSupplier(undefined)}>Change</button>}</div>
            : <Finder list={suppliers.data.filter((one) => one.active)} autoFocus label="Supplier" placeholder="Supplier name or phone" onPick={(one) => setSupplier(one)} />}
          <Text label="Number on the delivery challan" value={challan} onChange={setChallan} maxLength={60} />
          <Finder list={goods} inputRef={finder} label="Items that came" placeholder="Scan each item, or type its name" onPick={add} />
          <Problem text={problem} />
          {lines.length > 0 && <div className="table-box"><table className="cart">
            <thead><tr><th>Item</th><th>Quantity</th><th>Expected rate before GST</th><th /></tr></thead>
            <tbody>{lines.map((one) => (
              <tr key={one.key}><td>{one.item.name}<small>{one.item.unit}</small>
                {one.item.tracks_batches && <div className="batch"><input aria-label={`Batch of ${one.item.name}`} placeholder="Batch number" maxLength={60} value={one.batch} onChange={(event) => change(one.key, { batch: event.target.value })} />
                  <label><small>Expires</small><input type="date" aria-label={`Expiry of ${one.item.name}`} value={one.expires} onChange={(event) => change(one.key, { expires: event.target.value })} /></label></div>}
                {one.item.tracks_serials && <small>Scan the serial numbers when you enter the bill</small>}</td>
                <td><NumberInput places={3} required aria-label={`Quantity of ${one.item.name}`} value={one.qty} onChange={(qty) => change(one.key, { qty })} onEnter={boxEnter} />
                  <InCases item={one.item} onDone={(qty, cost) => change(one.key, { qty, ...(cost === undefined ? {} : { cost }) })} /></td>
                <td><NumberInput places={2} aria-label={`Rate of ${one.item.name}`} value={one.cost} onChange={(cost) => change(one.key, { cost })} onEnter={boxEnter} /></td>
                <td><button type="button" className="plain" aria-label={`Remove ${one.item.name}`} onClick={() => setRows(lines.filter((other) => other !== one))}>✕</button></td></tr>
            ))}</tbody></table></div>}
          <Text label="Note" value={note} onChange={setNote} maxLength={300} />
        </Form>
      )}
    </Dialog>
  );
}
