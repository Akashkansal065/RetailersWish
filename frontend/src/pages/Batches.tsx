import { useState } from 'react';
import { patch, post, type Batch } from '../api';
import { day, isoDay, packs, quantity, rupees } from '../format';
import { DocumentDialog } from './Bills';
import { Amount, Confirm, Dialog, Field, Form, Loading, matches, Page, Pick, Table, Tag, Text, useLoad, useMe } from '../ui';

export interface BatchRow extends Batch { item: string; unit: string; barcode: string | null; value?: number | null; pack: number; supplier?: string; purchase_id?: string | null; purchase?: string | null }

export function BatchesPage() {
  const { can, several } = useMe();
  const { data, error, reload } = useLoad<BatchRow[]>('batches');
  const [search, setSearch] = useState('');
  const [show, setShow] = useState('');
  const [open, setOpen] = useState<BatchRow>();
  const [purchase, setPurchase] = useState<string>();
  const [gone, setGone] = useState<BatchRow & { correction: string }>();
  const [buyers, setBuyers] = useState<BatchRow>();
  let rows = data ?? [];
  if (search) {
    const found = new Set(matches(rows.map(({ id, item, number, barcode, supplier }) => ({ id, name: `${item} ${number} ${supplier ?? ''}`, barcode })), search).map((row) => row.id));
    rows = rows.filter((row) => found.has(row.id));
  }
  if (show) rows = rows.filter((row) => row.expires && row.expires < isoDay(Number(show)));
  const expired = (row: BatchRow) => Boolean(row.expires && row.expires < isoDay());
  return (
    <Page title="Batches and expiry">
      <div className="filters">
        <input type="search" autoFocus aria-label="Search batches" placeholder="Scan or type a name or batch" value={search} onChange={(e) => setSearch(e.target.value)} />
        <Pick label="Show" value={show} onChange={setShow} options={[['', 'All batches in stock'], ['0', 'Expired'], ['30', 'Expired or within 30 days'], ['90', 'Expired or within 90 days']]} />
      </div>
      <p className="quiet">Counters sell what expires first, and refuse goods when only expired batches are left. To give old goods back, open the supplier's bill and press “Send goods back”.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={rows} rowKey={(row) => row.id} name="Batches" total={can('items.cost.view')}
          empty={data.length ? 'No batches match.' : 'No batches yet. Turn on expiry dates for an item, then enter the batch on the supplier bill.'} columns={[
            { title: 'Item', get: (row) => row.item, show: (row) => (can('stock.batches.edit') ? <button className="plain link" onClick={() => setOpen(row)}>{row.item}</button> : row.item) },
            { title: 'Batch', get: (row) => row.number, show: (row) => <>{row.number} {row.stopped && <Tag tone="warn">Not for sale</Tag>}</> },
            { title: 'Expires', get: (row) => row.expires, show: (row) => (row.expires ? <>{day(row.expires)} {expired(row) ? <Tag tone="warn">Expired</Tag> : row.expires < isoDay(30) && <Tag tone="warn">Soon</Tag>}</> : '') },
            { title: 'Stock', get: (row) => row.qty, kind: 'qty', show: (row) => packs(row.qty, row.pack) },
            { title: 'MRP', get: (row) => row.mrp, show: (row) => rupees(row.mrp) },
            { title: 'Sells for', get: (row) => row.price, show: (row) => rupees(row.price) },
            ...(rows.some((row) => row.supplier) ? [{ title: 'Bought from', get: (row: BatchRow) => row.supplier, show: (row: BatchRow) => (row.purchase_id ? <>{row.supplier}
              <button className="plain link block" onClick={() => setPurchase(row.purchase_id!)}>{row.purchase}</button></> : '') }] : []),
            ...(can('items.cost.view') ? [{ title: 'Value at cost', get: (row: BatchRow) => row.value, kind: 'money' as const }] : []),
            { title: 'Sold to', get: () => '', show: (row) => <button className="plain link" onClick={() => setBuyers(row)}>Who bought it</button> },
            ...(can('stock.adjustments.edit') && !several ? [{ title: ' ', get: () => '', show: (row: BatchRow) => expired(row) && row.qty > 0
              && <button className="plain link" onClick={() => setGone({ ...row, correction: crypto.randomUUID() })}>Take off stock</button> }] : []),
          ]} />
      )}
      {buyers && <Buyers batch={buyers} onClose={() => setBuyers(undefined)} />}
      {purchase && <DocumentDialog path={`purchases/${purchase}`} onClose={() => { setPurchase(undefined); reload(); }} />}
      {open && <Dialog title={`${open.item}, batch ${open.number}`} onClose={() => setOpen(undefined)}>
        <BatchForm batch={open} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} /></Dialog>}
      {gone && <Confirm title="Take expired goods off stock?" label="Take off stock" onClose={() => setGone(undefined)}
        text={`${packs(gone.qty, gone.pack, gone.unit)} of ${gone.item}, batch ${gone.number}, will be removed as expired. To give them back to the supplier instead, open the purchase.`}
        action={async () => { await post('stock/corrections', { id: gone.correction, item_id: gone.item_id, batch_id: gone.id, counted: 0, reason: 'Expired' }); setGone(undefined); reload(); }} />}
    </Page>
  );
}

interface Buyer { id: string; number: string; at: string; customer: string; phone: string; qty: number; store: string; made_into: string | null }

/** For calling back goods, such as a medicine that the maker recalls. */
function Buyers({ batch, onClose }: { batch: BatchRow; onClose: () => void }) {
  const { data, error } = useLoad<Buyer[]>(`batches/${batch.id}/sales`);
  return (
    <Dialog title={`Who bought ${batch.item}, batch ${batch.number}`} onClose={onClose} wide>
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} name={`Batch ${batch.number}`} empty="Nobody yet." columns={[
        { title: 'Bill', get: (row) => row.number }, { title: 'Date', get: (row) => row.at, kind: 'time' },
        { title: 'Customer', get: (row) => row.customer || 'Not named' }, { title: 'Phone', get: (row) => row.phone },
        { title: 'Quantity', get: (row) => row.qty, kind: 'qty', show: (row) => (row.made_into ? quantity(row.qty) : packs(row.qty, batch.pack, batch.unit)) },
        ...(data.some((row) => row.made_into) ? [{ title: 'Inside', get: (row: Buyer) => row.made_into ?? '' }] : []),
      ]} />}
    </Dialog>
  );
}

function BatchForm({ batch, onClose, onSaved }: { batch: BatchRow; onClose: () => void; onSaved: () => void }) {
  const [number, setNumber] = useState(batch.number);
  const [expires, setExpires] = useState(batch.expires ?? '');
  const [price, setPrice] = useState(batch.price);
  const [mrp, setMrp] = useState(batch.mrp);
  const [stopped, setStopped] = useState(batch.stopped ?? false);
  return (
    <Form onCancel={onClose} save={async () => { await patch(`batches/${batch.id}`, { number, expires: expires || null, price, mrp, stopped }); onSaved(); }}>
      <Text label="Batch number" value={number} onChange={setNumber} required maxLength={60} />
      <Field label="Expires"><input type="date" value={expires} onChange={(e) => setExpires(e.target.value)} /></Field>
      <Amount label="MRP" value={mrp} onChange={setMrp} />
      <Amount label="Selling price (GST included)" value={price} onChange={setPrice} hint="Empty means the item's price" />
      <label className="check"><input type="checkbox" checked={stopped} onChange={(e) => setStopped(e.target.checked)} /> Do not sell this batch, such as when the maker calls it back</label>
    </Form>
  );
}
