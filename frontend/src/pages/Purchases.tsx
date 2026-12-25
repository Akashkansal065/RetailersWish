import { useEffect, useRef, useState } from 'react';
import { get, post, type Business, type Item } from '../api';
import { read, write } from '../device';
import { day, isoDay, monthEnd, monthOf, percent, quantity, rupees } from '../format';
import { dearer } from '../margin';
import { onTop, roundOff, sum, taxOf, times } from '../taxes';
import {
  Amount, byCode, Dialog, Finder, Form, Loading, MethodPick, NumberInput, Page, PeriodPick, Pick, query, storeColumn, Table, Tag, Text, thisMonth,
  useLoad, useMe,
} from '../ui';
import { InCases } from './InCases';
import { DocumentDialog } from './Bills';
import { FileButton, PhotoButton, Unmatched, type ReadBill, type ReadLine } from './BillPhoto';
import { ItemForm } from './Items';
import { toLabels } from './Labels';
import { PartyForm, type Party } from './Parties';

interface Row {
  id: string; kind: 'purchase' | 'purchase_return' | 'purchase_credit' | 'purchase_debit'; number: string; at: string; party_name: string; supplier_ref: string;
  supplier_date: string | null; total: number; made_by: string; original_number: string | null; store: string;
}

const CHANGES = { purchase_return: 'Return of', purchase_credit: 'Less for', purchase_debit: 'More for' };

export function PurchasesPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [open, setOpen] = useState<Row>();
  const [charge, setCharge] = useState<string>();
  const { data, error, reload } = useLoad<Row[]>(`purchases?${query(period)}`);
  return (
    <Page title="Purchases" actions={can('purchases.bills.edit') && <a className="button primary" href="#/new-purchase">Add supplier bill</a>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={setOpen} name="Purchases" empty="No purchases in this period." columns={[
          { title: 'Number', get: (row) => row.number },
          { title: 'Entered', get: (row) => row.at, kind: 'time' },
          { title: 'Supplier', get: (row) => row.party_name },
          { title: 'Supplier bill', get: (row) => row.supplier_ref },
          { title: 'Kind', get: (row) => (row.kind === 'purchase' ? 'Purchase' : `${CHANGES[row.kind]} ${row.original_number}`),
            show: (row) => (row.kind === 'purchase' ? 'Purchase' : <Tag>{CHANGES[row.kind]} {row.original_number}</Tag>) },
          { title: 'By', get: (row) => row.made_by },
          ...(several ? [storeColumn] : []),
          { title: 'Total', get: (row) => (row.kind === 'purchase' || row.kind === 'purchase_debit' ? row.total : -row.total), kind: 'money' },
        ]} total />
      )}
      {open && <DocumentDialog path={`${open.kind === 'purchase' ? 'purchases' : 'purchase-returns'}/${open.id}`}
        onClose={() => { setOpen(undefined); reload(); }}
        extra={(doc) => doc.kind === 'purchase' && <>
          {can('purchases.bills.edit') && <button onClick={() => setCharge(doc.id)}>Add freight of another bill</button>}
          {can('items.list.view') && <button onClick={() => toLabels(doc.lines.map((line) => ({ id: line.item_id, count: Math.max(1, Math.ceil((line.qty + (line.free ?? 0)) / 1000)) })))}>Print barcode labels</button>}
        </>} />}
      {charge && <LaterCharge id={charge} onClose={() => setCharge(undefined)} />}
    </Page>
  );
}

const CHARGES = ['Freight', 'Loading and unloading', 'Packing', 'Insurance'];

/** A charge is an item without stock, so it is on the bill like everything else. */
function ChargeForm({ items, mayAdd, onPicked, onClose }: { items: Item[]; mayAdd: boolean; onPicked: (item: Item, amount: number, gst: number) => void; onClose: () => void }) {
  const services = items.filter((one) => one.is_service && one.active && !one.parts?.length);
  const names = [...new Set([...(mayAdd ? CHARGES : []), ...services.map((one) => one.name)])];
  const [name, setName] = useState(names[0] ?? '');
  const [amount, setAmount] = useState<number | null>(null);
  const [gst, setGst] = useState<number | null>(0);
  return (
    <Dialog title="Freight or another charge" onClose={onClose}>
      <Form label="Add" onCancel={onClose} save={async () => {
        let item = services.find((one) => one.name === name);
        if (!item) {
          const id = crypto.randomUUID();
          await post('items', { id, name, price: 0, gst_bp: gst ?? 0, is_service: true });
          item = (await get<Item[]>('items')).find((one) => one.id === id)!;
        }
        onPicked(item, amount!, gst ?? 0);
      }}>
        <Pick label="Charge" value={name} onChange={setName} options={names.map((one) => [one, one])} required />
        <Amount label="Amount before GST" value={amount} onChange={setAmount} required autoFocus />
        <Amount label="GST %" value={gst} onChange={setGst} max={100} />
      </Form>
    </Dialog>
  );
}

function LaterCharge({ id, onClose }: { id: string; onClose: () => void }) {
  const [charge] = useState(() => crypto.randomUUID());
  const [name, setName] = useState('Freight');
  const [amount, setAmount] = useState<number | null>(null);
  const [by, setBy] = useState('value');
  return (
    <Dialog title="Freight of another bill" onClose={onClose}>
      <Form onCancel={onClose} save={async () => { await post(`purchases/${id}/charges`, { id: charge, name, amount, by_what: by }); onClose(); }}>
        <p>Raises what these goods cost, such as when the transporter's bill comes later. Enter the transporter's bill itself under Expenses.</p>
        <Text label="Charge" value={name} onChange={setName} required maxLength={120} />
        <Amount label="Amount, without GST that you claim" value={amount} onChange={setAmount} required autoFocus />
        <Pick label="Share it" value={by} onChange={setBy} options={[['value', 'By the value of the goods'], ['qty', 'By quantity']]} />
      </Form>
    </Dialog>
  );
}

export interface DraftLine { key?: string; called?: string; their_item?: string | null; // As on the supplier's bill.
  batch?: string; expires?: string; serials?: string; item: Item; qty: number | null; price: number | null; discount: number | null; gst_bp: number | null; free?: number | null; new_price: number | null; new_mrp: number | null }
export interface Draft {
  id: string; order?: { id: string; number: string }; receipts?: { id: string; number: string }[]; spread?: string; ordered?: Record<string, number>; supplier: Pick<Party, 'id' | 'name' | 'gstin'> | null; ref: string; date: string; interstate: boolean; lines: DraftLine[];
  total: number | null; paid: number | null; method: string; note: string;
  unmatched?: ReadLine[]; unsure?: string[]; read?: { name: string; gstin: string; from?: From }; // From a photo, a file or the supplier's shop.
  bill?: ReadBill; // Not filled in yet.
}
type From = 'photo' | 'file' | 'shop';
const SOURCE: Record<From, string> = { photo: 'This was read from a picture.', file: 'This was read from a file.', shop: "This came from the supplier's shop." };
const keyOf = (line: DraftLine) => line.key ?? line.item.id;
/** Serial numbers may be scanned one after another, or pasted with commas. */
export const serialsIn = (text = '') => text.split(/[\n,]+/).map((one) => one.trim()).filter(Boolean);

export const blank = (): Draft => ({
  id: crypto.randomUUID(), supplier: null, ref: '', date: isoDay(), interstate: false, lines: [], total: null, paid: null, method: 'bank', note: '',
});

/** A supplier who charges more eats up what the shop earns, unless the price goes up as well. */
function CostsMore({ line, claims, onPrice }: { line: DraftLine; claims: boolean; onPrice?: (price: number) => void }) {
  const found = dearer(line.item, line, claims);
  if (!found) return null;
  return <div className="dearer"><Tag tone="warn">Was {rupees(line.item.cost!)}, now {rupees(found.cost)}</Tag>
    <small>{found.now < 0 ? 'You lose money at this price.' : found.now < found.before ? `You earn ${percent(found.now)} instead of ${percent(found.before)}.` : `You still earn ${percent(found.now)}.`}</small>
    {onPrice && found.now < found.before && (found.suggested !== null ? <button type="button" className="plain link" onClick={() => onPrice(found.suggested!)}>Sell at {rupees(found.suggested)}</button>
      : <small>The price is at the MRP already.</small>)}</div>;
}

/** Medicine packs print only the month, and the medicine is good until its last day. */
function Expiry({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const [text, setText] = useState(value && monthOf(value));
  return <label><small>Expires</small><input className="month" aria-label={label} placeholder="MM/YY" inputMode="numeric" value={text} maxLength={7}
    onChange={(e) => {
      const typed = e.target.value, last = monthEnd(typed);
      setText(typed);
      e.target.setCustomValidity(typed.trim() && !last ? 'Enter the month and year, such as 03/27' : '');
      onChange(last ?? '');
    }} onBlur={() => value && setText(monthOf(value))} /></label>;
}

export function NewPurchasePage() {
  const { me, can, several } = useMe();
  const trade = me.medical || me.distributor;
  const items = useLoad<Item[]>('items');
  const suppliers = useLoad<Party[]>(can('suppliers.list.view') ? 'suppliers' : null);
  const shop = useLoad<Business>(can('business.details.view') ? 'business' : null);
  const locked = useLoad<{ until: string | null }>('books-lock').data?.until;
  const [draft, setDraft] = useState<Draft>();
  const [dialog, setDialog] = useState<'supplier' | 'charge' | { barcode: string } | { read: ReadLine } | null>(null);
  const editPrices = can('items.list.edit');
  const finder = useRef<HTMLInputElement>(null);
  const key = `purchase:${me.business_id}`;
  useEffect(() => { void read<Draft>(key).then((saved) => setDraft(saved ?? blank())); }, [key]);
  useEffect(() => { if (draft) void write(key, draft); }, [draft, key]);

  if (!can('suppliers.list.view') || !can('items.list.view')) {
    return <Page title="Add supplier bill"><p>Your role also needs to see items and suppliers to add a supplier bill.</p></Page>;
  }
  if (several) return <Page title="Add supplier bill"><p>The goods go into one store. Choose that store at the top of the menu.</p></Page>;
  if (!draft || !items.data || !suppliers.data) return <Page title="Add supplier bill"><Loading error={items.error ?? suppliers.error} /></Page>;
  const set = (part: Partial<Draft>) => setDraft((old) => ({ ...old!, ...part }));
  const change = (key: string, part: Partial<DraftLine>) =>
    setDraft((old) => ({ ...old!, lines: old!.lines.map((line) => (keyOf(line) === key ? { ...line, ...part } : line)) }));
  const add = (item: Item, count = 1000) => setDraft((old) => {
    const known = old!.lines.findLast((line) => line.item.id === item.id);
    const lines = known
      ? old!.lines.map((line) => (line === known ? { ...line, qty: (line.qty ?? 0) + count } : line))
      : [...old!.lines, { key: crypto.randomUUID(), item, qty: count, price: item.cost ?? null, discount: null, gst_bp: item.gst_bp, new_price: null, new_mrp: null }];
    return { ...old!, lines };
  });
  const fromPhoto = (line: ReadLine, item: Item): DraftLine => ({
    key: crypto.randomUUID(), called: line.name, their_item: line.their_item ?? undefined, serials: line.serials?.join('\n'), item, qty: line.qty, free: line.free, price: line.price, discount: line.discount || null, gst_bp: line.gst_bp,
    batch: line.batch, expires: line.expires ?? '', new_price: null, new_mrp: editPrices && line.mrp !== null && line.mrp !== item.mrp ? line.mrp : null,
  });
  const fill = (bill: ReadBill, from: From) => {
    const known = bill.lines.map((line) => ({ line, item: items.data!.find((one) => one.id === line.item_id) }));
    setDraft({
      ...blank(), supplier: bill.supplier, ref: bill.number, date: bill.day ?? isoDay(), interstate: bill.interstate, total: bill.total,
      lines: known.flatMap(({ line, item }) => (item ? [fromPhoto(line, item)] : [])), unmatched: known.flatMap(({ line, item }) => (item ? [] : [line])),
      unsure: bill.day ? bill.unsure : ['The date was not clear, so today is filled in.', ...bill.unsure], read: { name: bill.supplier_name, gstin: bill.supplier_gstin, from },
    });
  };
  if (draft.bill) { fill(draft.bill, 'shop'); return null; }
  const settle = (line: ReadLine, item?: Item) => setDraft((old) => ({
    ...old!, unmatched: old!.unmatched?.filter((one) => one !== line), lines: item ? [...old!.lines, fromPhoto(line, item)] : old!.lines,
  }));
  const unknown = (barcode: string) => { if (editPrices) setDialog({ barcode }); };
  /** The next scan often comes while the cursor is still in a box of the last item. */
  function boxEnter(code?: string) {
    finder.current?.focus();
    if (!code) return;
    const found = byCode(items.data!, code);
    if (found) add(...found); else unknown(code);
  }
  const chooseSupplier = (supplier: Draft['supplier']) => set({
    supplier, interstate: Boolean(supplier?.gstin && shop.data?.state_code && supplier.gstin.slice(0, 2) !== shop.data.state_code),
  });

  const withFree = trade || draft.lines.some((line) => line.free);
  const sums = draft.lines.map((line) => {
    const net = times(line.price ?? 0, line.qty ?? 0) - (line.discount ?? 0);
    const tax = onTop(Math.max(net, 0), line.gst_bp ?? 0, draft.interstate);
    return { ...tax, total: tax.taxable + taxOf(tax) };
  });
  const exact = sum(sums.map((one) => one.total));
  const expected = exact + roundOff(exact);
  const total = draft.total ?? expected;
  const charges = draft.lines.some((line) => line.item.is_service) && draft.lines.some((line) => !line.item.is_service);

  return (
    <Page title="Add supplier bill" actions={<><FileButton onRead={(bill) => fill(bill, 'file')} /><PhotoButton onRead={(bill) => fill(bill, 'photo')} /><a className="button" href="#/purchases">Back to purchases</a></>}>
      {draft.read && <div className="warning"><div><b>{SOURCE[draft.read.from ?? 'photo']}</b> Compare every line with the bill before you save.
        {!draft.supplier && draft.read.name && <p>Supplier on the bill: {draft.read.name} {draft.read.gstin}</p>}
        {Boolean(draft.unsure?.length) && <ul>{draft.unsure!.map((one) => <li key={one}>{one}</li>)}</ul>}</div></div>}
      <Form label="Save purchase" save={async () => {
        if (!draft.supplier) throw new Error('Choose the supplier');
        if (draft.unmatched?.length) throw new Error('Choose the item for every line of the bill, or leave the line out');
        if (!draft.lines.length) throw new Error('Add at least one item');
        await post('purchases', {
          id: draft.id, supplier_id: draft.supplier.id, supplier_ref: draft.ref, supplier_date: draft.date, interstate: draft.interstate,
          lines: draft.lines.map(({ item, discount, free, key: _, batch, expires, serials, ...line }) => ({
            ...line, item_id: item.id, discount: discount ?? 0, free: free ?? 0,
            batch: item.tracks_batches && batch?.trim() ? { number: batch, expires: expires || null } : null,
            serials: item.tracks_serials ? serialsIn(serials) : [],
          })),
          order_id: draft.order?.id ?? null, receipt_ids: draft.receipts?.map((one) => one.id) ?? [], spread: charges && draft.spread !== 'none' ? draft.spread || 'value' : null, total, payments: draft.paid ? [{ method: draft.method, amount: draft.paid }] : [], note: draft.note,
        });
        await write(key, blank());
        setDraft(undefined);
        location.hash = '#/purchases';
      }}>
        {draft.order && <p>Goods for order <b>{draft.order.number}</b>. Change the quantities to what really arrived.{' '}
          <button type="button" className="plain link" onClick={() => set({ order: undefined })}>Not for this order</button></p>}
        {Boolean(draft.receipts?.length) && <p>The bill for goods that came earlier: <b>{draft.receipts!.map((one) => one.number).join(', ')}</b>. Enter what the bill says.{' '}
          <button type="button" className="plain link" onClick={() => set({ receipts: undefined })}>Not for these</button></p>}
        <div className="card grid">
          {draft.supplier ? (
            <div className="customer"><div><b>{draft.supplier.name}</b><small>{draft.supplier.gstin}</small></div>
              <button type="button" className="plain" onClick={() => { chooseSupplier(null); set({ order: undefined, receipts: undefined }); }}>Change</button></div>
          ) : (
            <div><Finder list={suppliers.data.filter((one) => one.active)} onPick={chooseSupplier} label="Supplier" placeholder="Supplier name or phone" autoFocus />
              {can('suppliers.list.edit') && <button type="button" className="plain link" onClick={() => setDialog('supplier')}>New supplier</button>}</div>
          )}
          <Text label="Supplier's bill number" value={draft.ref} onChange={(ref) => set({ ref })} required maxLength={60} />
          <Text label="Date on the bill" type="date" value={draft.date} onChange={(date) => set({ date })} required max={isoDay()}
            hint={locked && draft.date <= locked ? `The books are locked up to ${day(locked)}, so the GST of this bill counts from today.` : undefined} />
          <label className="check"><input type="checkbox" checked={draft.interstate} onChange={(e) => set({ interstate: e.target.checked })} /> From another state (IGST)</label>
        </div>
        <Unmatched lines={draft.unmatched ?? []} items={items.data} onPick={settle} onDrop={(line) => settle(line)} onNew={editPrices ? (read) => setDialog({ read }) : undefined} />
        {shop.data?.gst_scheme === 'regular' && draft.supplier && !draft.supplier.gstin && draft.lines.some((line) => line.gst_bp) && <div className="warning">{draft.supplier.name} has no GSTIN, so there is no GST to claim.
          Enter the GSTIN under Suppliers, or 0% GST with the full price as the rate.</div>}
        <Finder list={items.data.filter((item) => !item.parts?.length)} onPick={add} label="Scan or search items" placeholder="Scan each item, or type its name"
          inputRef={finder} onUnknown={unknown} />
        {draft.lines.length > 0 && (
          <div className="table-box"><table className="cart">
            <thead><tr><th>Item</th><th>Quantity</th>{withFree && <th>Free</th>}<th>Rate before tax</th><th>Discount ₹</th><th>GST %</th>
              {editPrices && <><th>New selling price</th><th>New MRP</th></>}<th className="number">Amount</th><th /></tr></thead>
            <tbody>{draft.lines.map((line, place) => {
              const box = (title: string, field: 'qty' | 'free' | 'price' | 'discount' | 'gst_bp' | 'new_price' | 'new_mrp', more: { places?: number; required?: boolean; placeholder?: string } = {}) => (
                <td><NumberInput places={2} aria-label={`${title} of ${line.item.name}`} value={line[field] ?? null} {...more}
                  onChange={(value) => change(keyOf(line), { [field]: value })} onEnter={boxEnter} /></td>
              );
              return (
                <tr key={keyOf(line)}>
                  <td>{line.item.name}<small>{line.item.unit}</small>
                    {!line.item.is_service && <CostsMore line={line} claims={shop.data ? shop.data.gst_scheme === 'regular' : true}
                      onPrice={editPrices ? (new_price) => change(keyOf(line), { new_price }) : undefined} />}
                    {draft.ordered?.[line.item.id] !== undefined && (line.qty ?? 0) > draft.ordered[line.item.id] && <Tag tone="warn">Only {quantity(draft.ordered[line.item.id])} still to come on the order</Tag>}
                    {line.item.tracks_batches && <div className="batch">
                      <input aria-label={`Batch of ${line.item.name}`} placeholder="Batch number" maxLength={60} value={line.batch ?? ''} onChange={(e) => change(keyOf(line), { batch: e.target.value })} />
                      {me.medical ? <Expiry label={`Expiry of ${line.item.name}`} value={line.expires ?? ''} onChange={(expires) => change(keyOf(line), { expires })} />
                        : <label><small>Expires</small><input type="date" aria-label={`Expiry of ${line.item.name}`} value={line.expires ?? ''} required={Boolean(line.expires)} onChange={(e) => change(keyOf(line), { expires: e.target.value })} /></label>}
                      <button type="button" className="plain link" onClick={() => setDraft((old) => ({ ...old!, lines: old!.lines.flatMap((one) => (keyOf(one) === keyOf(line)
                        ? [one, { ...one, key: crypto.randomUUID(), qty: null, free: null, batch: '', expires: '', serials: '' }] : [one])) }))}>Another batch</button></div>}
                    {line.item.tracks_serials && <textarea rows={2} aria-label={`Serial numbers of ${line.item.name}`} placeholder="Scan each serial number"
                      value={line.serials ?? ''} onChange={(e) => change(keyOf(line), { serials: e.target.value, qty: serialsIn(e.target.value).length * 1000 || null })} />}
                  </td>
                  <td><NumberInput places={3} required aria-label={`Quantity of ${line.item.name}`} value={line.qty} onChange={(qty) => change(keyOf(line), { qty })} onEnter={boxEnter} />
                    <InCases item={line.item} onDone={(qty, price, discount) => change(keyOf(line), { qty, ...(price === undefined ? {} : { price, discount: discount || null }) })} /></td>
                  {withFree && box('Free', 'free', { places: 3 })}
                  {box('Rate', 'price', { required: true })}
                  {box('Discount', 'discount')}
                  {box('GST', 'gst_bp', { required: true, placeholder: percent(line.item.gst_bp) })}
                  {editPrices && box('New selling price', 'new_price', { placeholder: String(line.item.price / 100) })}
                  {editPrices && box('New MRP', 'new_mrp', { placeholder: line.item.mrp == null ? '' : String(line.item.mrp / 100) })}
                  <td className="number">{rupees(sums[place].total)}</td>
                  <td><button type="button" className="plain" aria-label={`Remove ${line.item.name}`}
                    onClick={() => set({ lines: draft.lines.filter((one) => one !== line) })}>✕</button></td>
                </tr>
              );
            })}</tbody>
          </table></div>
        )}
        <p><button type="button" className="plain link" onClick={() => setDialog('charge')}>Add freight or another charge on this bill</button></p>
        <div className="card grid">
          {charges && <Pick label="Charges are part of what the goods cost" value={draft.spread || 'value'} onChange={(spread) => set({ spread })}
            options={[['value', 'Shared by the value of the goods'], ['qty', 'Shared by quantity'], ['none', 'No, they are an expense']]} />}
          <dl className="totals">
            <dt>Before tax</dt><dd>{rupees(sum(sums.map((one) => one.taxable)))}</dd>
            <dt>GST</dt><dd>{rupees(sum(sums.map(taxOf)))}</dd>
            <dt><b>Lines add up to</b></dt><dd><b>{rupees(expected)}</b></dd>
          </dl>
          <Amount label="Total printed on the bill" value={total} onChange={(value) => set({ total: value })} required
            hint={Math.abs(total - exact) > 1000 ? 'This does not match the lines. Check the rates and quantities.' : 'Change it if the supplier rounded differently'} />
          <Amount label="Paid now" value={draft.paid} onChange={(paid) => set({ paid })} hint={`${rupees(Math.max(total - (draft.paid ?? 0), 0))} goes to the supplier's dues`} />
          <MethodPick value={draft.method} onChange={(method) => set({ method })} />
          <Text label="Note" value={draft.note} onChange={(note) => set({ note })} maxLength={300} />
        </div>
      </Form>
      {dialog === 'charge' && <ChargeForm items={items.data} mayAdd={editPrices} onClose={() => setDialog(null)} onPicked={(item, price, gst_bp) => {
        set({ lines: [...draft.lines, { key: crypto.randomUUID(), item, qty: 1000, price, discount: null, gst_bp, new_price: null, new_mrp: null }] });
        setDialog(null);
        items.reload();
      }} />}
      {dialog === 'supplier' && (
        <Dialog title="New supplier" onClose={() => setDialog(null)}>
          <PartyForm kind="supplier" onClose={() => setDialog(null)} onSaved={(supplier) => { chooseSupplier(supplier); setDialog(null); suppliers.reload(); }} />
        </Dialog>
      )}
      {dialog && typeof dialog === 'object' && 'read' in dialog && (
        <Dialog title="Add this item" onClose={() => setDialog(null)}>
          <ItemForm name={dialog.read.name} hsn={dialog.read.hsn} gst={dialog.read.gst_bp} mrp={dialog.read.mrp}
            onClose={() => setDialog(null)} onSaved={(item) => { settle(dialog.read, item); setDialog(null); items.reload(); }} />
        </Dialog>
      )}
      {dialog && typeof dialog === 'object' && 'barcode' in dialog && (
        <Dialog title="This item is new. Add it?" onClose={() => setDialog(null)}>
          <ItemForm {...(/^\d{6,}$/.test(dialog.barcode) ? { barcode: dialog.barcode } : { name: dialog.barcode })}
            onClose={() => setDialog(null)} onSaved={(item) => { add(item); setDialog(null); items.reload(); }} />
        </Dialog>
      )}
    </Page>
  );
}
