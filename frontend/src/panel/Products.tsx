// The list of packed goods that fills in a new item after a scan, in every shop.
import { useState } from 'react';
import { remove, request } from '../api';
import { Dialog, Loading, Page, Problem, Table, useAction, useLoad, useMe } from '../ui';

interface Product { barcode: string; name: string; brand: string; unit: string; hsn: string; gst_bp: number | null; mrp: number | null; source: 'team' | 'shops'; changed_at: string }

export function ProductsPage() {
  const { can } = useMe();
  const [search, setSearch] = useState('');
  const { data, error, reload } = useLoad<{ count: number; rows: Product[] }>(`products?search=${encodeURIComponent(search)}`);
  const [adding, setAdding] = useState(false);
  const dropping = useAction();
  const edit = can('service.products.edit');
  return <Page title="Product list" actions={edit && <button className="primary" onClick={() => setAdding(true)}>Upload a list</button>}>
    <p className="quiet">When a shop scans a new item, its name, HSN code, GST rate and MRP come from here. Every night the list also learns what is printed on goods that three shops have. A list from outside may have a licence that asks you to name its source.</p>
    <div className="filters"><input type="search" aria-label="Search products" placeholder="Name or barcode" value={search} onChange={(event) => setSearch(event.target.value)} /></div>
    <Problem text={dropping.error} />
    {!data ? <Loading error={error} /> : <><p>{data.count.toLocaleString('en-IN')} products</p><Table rows={data.rows} rowKey={(row) => row.barcode} empty="No products yet." columns={[
      { title: 'Barcode', get: (row) => row.barcode }, { title: 'Name', get: (row) => row.name }, { title: 'Brand', get: (row) => row.brand }, { title: 'HSN', get: (row) => row.hsn },
      { title: 'GST', get: (row) => row.gst_bp, kind: 'rate' }, { title: 'MRP', get: (row) => row.mrp, kind: 'money' }, { title: 'From', get: (row) => (row.source === 'team' ? 'Our team' : 'The shops') },
      ...(edit ? [{ title: '', get: () => '', show: (row: Product) => <button disabled={dropping.busy} onClick={() => void dropping.run(async () => { await remove(`products/${row.barcode}`); reload(); })}>Remove</button> }] : []),
    ]} /></>}
    {adding && <Upload onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} />}
  </Page>;
}

function Upload({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [file, setFile] = useState<File>();
  const [found, setFound] = useState<{ good: number; left_out: number }>();
  const { busy, error, run } = useAction();
  const send = (save: boolean) => run(async () => {
    const answer = await request<{ good: number; left_out: number; saved: boolean }>('POST', `products/import?save=${save}`, file);
    if (answer.saved) onSaved(); else setFound(answer);
  });
  return <Dialog title="Upload a list" onClose={onClose}>
    <p>An Excel (.xlsx) or CSV file with the columns Barcode and Name, and if you have them Brand, Unit, HSN code, GST % and MRP.</p>
    <input type="file" accept=".xlsx,.csv" aria-label="File" onChange={(event) => { setFile(event.target.files?.[0]); setFound(undefined); }} />
    <Problem text={error} />
    {found && <p role="status">{found.good} products can be used. {found.left_out} have no printed barcode, or a wrong one, and are left out.</p>}
    <div className="actions end"><button onClick={onClose}>Cancel</button>
      {found ? <button className="primary" disabled={busy || !found.good} onClick={() => void send(true)}>Add {found.good}</button>
        : <button className="primary" disabled={busy || !file} onClick={() => void send(false)}>Check the file</button>}</div>
  </Dialog>;
}
