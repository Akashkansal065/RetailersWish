import { useMemo, useRef, useState } from 'react';
import { patch, post, request, type Item } from '../api';
import { downloadCsv, packs, percent, plain } from '../format';
import {
  Amount, Dialog, Form, Loading, matches, Page, Pick, Problem, Table, Tag, Text, useAction, useLoad, useMe,
} from '../ui';
import { toLabels } from './Labels';

const UNITS = ['PCS', 'KGS', 'GMS', 'LTR', 'MLT', 'MTR', 'PAC', 'BOX', 'DOZ', 'SET', 'PRS', 'BTL'];
const RATES = ['0', '3', '5', '18', '40'];

export function ItemForm({ item, barcode = '', name: givenName = '', onSaved, onClose }: {
  item?: Item; barcode?: string; name?: string; onSaved: (item: Item) => void; onClose: () => void;
}) {
  const { me, can } = useMe();
  const [id] = useState(() => item?.id ?? crypto.randomUUID());
  const [name, setName] = useState(item?.name ?? givenName);
  const [code, setCode] = useState(item?.barcode ?? barcode);
  const [unit, setUnit] = useState(item?.unit ?? 'PCS');
  const [hsn, setHsn] = useState(item?.hsn ?? '');
  const [rate, setRate] = useState<number | null>(item?.gst_bp ?? 0);
  const [price, setPrice] = useState<number | null>(item?.price ?? null);
  const [mrp, setMrp] = useState<number | null>(item?.mrp ?? null);
  const [cost, setCost] = useState<number | null>(item?.cost ?? null);
  const [low, setLow] = useState<number | null>(item?.low_stock ?? 0);
  const [opening, setOpening] = useState<number | null>(null);
  const [active, setActive] = useState(item?.active ?? true);
  const [more, setMore] = useState({ category: item?.category ?? '', brand: item?.brand ?? '', style: item?.style ?? '', size: item?.size ?? '', colour: item?.colour ?? '' });
  const extra = (label: string, field: keyof typeof more) => (
    <Text label={label} value={more[field]} onChange={(value) => setMore({ ...more, [field]: value })} maxLength={field === 'style' ? 120 : 60} />
  );
  const [wholesale, setWholesale] = useState<number | null>(item?.wholesale_price ?? null);
  const [bulk, setBulk] = useState<number | null>(item?.wholesale_qty ?? null);
  const [batches, setBatches] = useState(item?.tracks_batches ?? me.medical);
  const [serials, setSerials] = useState(item?.tracks_serials ?? false);
  const [warranty, setWarranty] = useState<number | null>(item?.warranty_months ?? 0);
  const [salt, setSalt] = useState(item?.salt ?? '');
  const [schedule, setSchedule] = useState<Item['schedule']>(item?.schedule ?? '');
  const [pack, setPack] = useState<number | null>(item?.pack ?? 1);
  const [rack, setRack] = useState(item?.rack ?? '');
  const [size, setSize] = useState<number | null>(item?.case_size ?? 1);
  const [buy, setBuy] = useState<number | null>(item?.scheme_buy || null);
  const [free, setFree] = useState<number | null>(item?.scheme_free || null);
  const [create, setCreate] = useState(false);
  const nameBox = useRef<HTMLInputElement>(null);
  const showCost = can('items.cost.view');

  const [online, setOnline] = useState(item?.online ?? false);
  const [service, setService] = useState(item?.is_service ?? false);

  async function save() {
    if (Boolean(buy) !== Boolean(free)) throw new Error('Enter both parts of the scheme, such as 10 and 1');
    const body = {
      name, barcode: code.trim() || null, unit, hsn, gst_bp: rate ?? 0, price, mrp, low_stock: low ?? 0, ...more, wholesale_price: wholesale,
      wholesale_qty: bulk || null, is_service: service, online, tracks_batches: batches, tracks_serials: serials, warranty_months: warranty ?? 0,
      salt, schedule, pack: pack || 1, rack, case_size: size || 1, scheme_buy: (free && buy) || 0, scheme_free: (buy && free) || 0,
      ...(showCost ? { cost } : {}),
    };
    if (item) await patch(`items/${id}`, { ...body, active });
    else await post('items', { ...body, id, opening: opening ?? 0 });
    let saved = body.barcode;
    if (create && !saved) {
      [{ barcode: saved }] = await post<{ barcode: string }[]>('items/barcodes', { item_ids: [id] });
    }
    onSaved({ ...body, id, name: name.trim(), barcode: saved, unit: unit.toUpperCase(), price: price!, active });
  }

  return (
    <Form save={save} onCancel={onClose}>
      <Text label="Barcode" value={code} onChange={setCode} maxLength={60} autoFocus={!item && !barcode} disabled={create}
        placeholder="Scan the barcode on the pack"
        onKeyDown={(event) => { // The scanner's Enter moves on instead of saving a half-filled form.
          if (event.key === 'Enter') { event.preventDefault(); nameBox.current?.focus(); }
        }} />
      {!code && <label className="check"><input type="checkbox" checked={create} onChange={(e) => setCreate(e.target.checked)} /> No barcode on the pack: create one</label>}
      <Field2>
        <label className="field"><span>Name</span>
          <input ref={nameBox} value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} autoFocus={Boolean(barcode)} /></label>
        <Text label="Unit" value={unit} onChange={setUnit} list="units" required maxLength={10} />
      </Field2>
      <datalist id="units">{UNITS.map((one) => <option key={one} value={one} />)}</datalist>
      <Field2>
        <Amount label="Selling price (GST included)" value={price} onChange={setPrice} required />
        <Amount label="MRP" value={mrp} onChange={setMrp} />
      </Field2>
      {(me.medical || salt || schedule || (pack ?? 1) > 1) && <>
        <Text label="Salt and strength" value={salt} onChange={setSalt} maxLength={200} placeholder="Paracetamol 650 mg" hint="Finds the medicine by its salt, and other brands of it" />
        <Field2>
          <Text label="Company" value={more.brand} onChange={(brand) => setMore({ ...more, brand })} maxLength={60} />
          <Pick label="Schedule" value={schedule} onChange={(value) => setSchedule(value as Item['schedule'])} options={[['', 'None'], ['H', 'Schedule H'], ['H1', 'Schedule H1'], ['X', 'Schedule X']]} />
        </Field2>
        <Amount label="Tablets in a strip" places={0} value={pack} onChange={setPack} min={1} max={100} hint={(pack ?? 1) > 1 ? 'Prices and stock are for a whole strip. The counter also sells loose tablets.' : '1 means it is never sold loose, such as a syrup'} />
      </>}
      {price !== null && mrp !== null && price > mrp && <Problem text="The selling price is above the MRP." />}
      <Field2>
        <Amount label="GST %" value={rate} onChange={setRate} list="rates" required max={100} />
        <Text label="HSN code" value={hsn} onChange={setHsn} pattern="[0-9]{4,8}" title="4 to 8 digits" />
      </Field2>
      <datalist id="rates">{RATES.map((one) => <option key={one} value={one} />)}</datalist>
      <Field2>
        {showCost && <Amount label="Cost price" value={cost} onChange={setCost} hint="Before tax. Each purchase updates it." />}
        <Amount label="Warn when stock falls to" places={3} value={low} onChange={setLow} />
      </Field2>
      <label className="check"><input type="checkbox" checked={service} onChange={(e) => setService(e.target.checked)} /> A service without stock, such as a delivery charge or a repair</label>
      <label className="check"><input type="checkbox" checked={online} onChange={(e) => setOnline(e.target.checked)} /> Show on the online page</label>
      <details open={batches || serials || Boolean(warranty)}><summary>Expiry dates, serial numbers and warranty</summary>
        <label className="check"><input type="checkbox" checked={batches} onChange={(e) => setBatches(e.target.checked)} /> Comes in batches with an expiry date, or at more than one printed price</label>
        <label className="check"><input type="checkbox" checked={serials} onChange={(e) => setSerials(e.target.checked)} /> Each piece has a serial number or IMEI</label>
        <Amount label="Warranty (months)" places={0} value={warranty} onChange={setWarranty} />
      </details>
      {(me.distributor || Boolean(buy)) && !serials && <details open={Boolean(buy) || (size ?? 1) > 1}><summary>Free goods and cases</summary>
        <Field2>
          <Amount label="Buy" places={0} value={buy} onChange={setBuy} max={1000} />
          <Amount label="Get free" places={0} value={free} onChange={setFree} max={1000} hint={buy && free ? `${buy} + ${free} on every bill and order` : 'Such as 10 and 1'} />
        </Field2>
        <Amount label="Pieces in a case" places={0} value={size} onChange={setSize} />
      </details>}
      <details open={wholesale !== null}><summary>Wholesale price</summary>
        <Field2>
          <Amount label="Wholesale price (GST included)" value={wholesale} onChange={setWholesale} hint="Wholesale customers always get it" />
          <Amount label="Everyone gets it from this quantity" places={3} value={bulk} onChange={setBulk} hint="Empty means only wholesale customers" />
        </Field2>
      </details>
      <details open={Boolean(more.style)}><summary>Category, brand, size, colour and rack</summary>
        <Field2>{extra('Category', 'category')}{!me.medical && extra('Brand', 'brand')}<Text label="Rack or shelf" value={rack} onChange={setRack} maxLength={30} /></Field2>
        {extra('Style (the name shared by all its sizes)', 'style')}
        <Field2>{extra('Size', 'size')}{extra('Colour', 'colour')}</Field2>
      </details>
      {item ? <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> On sale</label>
        : <Amount label="Stock now" places={3} value={opening} onChange={setOpening} hint="What is on the shelf today" />}
    </Form>
  );
}
export const Field2 = ({ children }: { children: React.ReactNode }) => <div className="two">{children}</div>;

export function ItemsPage() {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Item[]>('items');
  const [search, setSearch] = useState('');
  const [old, setOld] = useState(false);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<Item | { barcode?: string } | 'import'>();
  const { busy, error: problem, run } = useAction();
  const edit = can('items.list.edit');
  const rows = useMemo(() => {
    const all = (data ?? []).filter((item) => old || item.active);
    return search ? matches(all, search) : all;
  }, [data, old, search]);
  const picked = (data ?? []).filter((item) => chosen.has(item.id));
  const toggle = (ids: string[], on: boolean) => setChosen((before) => {
    const next = new Set(before);
    for (const id of ids) on ? next.add(id) : next.delete(id);
    return next;
  });
  const close = () => setOpen(undefined);

  function found(text: string) {
    if (!data) return; // Not loaded yet, so the item may well exist.
    const exact = data.find((item) => item.barcode === text);
    if (exact) {
      setSearch('');
      setOpen(exact);
    } else if (edit && /^\d{8,}$/.test(text)) {
      setSearch('');
      setOpen({ barcode: text });
    }
  }

  return (
    <Page title="Items" actions={<>
      {edit && <button onClick={() => setOpen('import')}>Import from Excel</button>}
      {edit && <button className="primary" onClick={() => setOpen({})}>Add item</button>}
    </>}>
      <div className="filters">
        <input type="search" autoFocus aria-label="Search items" placeholder={edit ? 'Scan to open an item, or to add a new one. Or type a name.' : 'Scan or type a name'}
          value={search} onChange={(event) => setSearch(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== 'Enter') return;
            event.preventDefault(); // Or the same key press would also push a button in the dialog it opens.
            found(event.currentTarget.value.trim());
          }} />
        <label className="check"><input type="checkbox" checked={old} onChange={(e) => setOld(e.target.checked)} /> Show items not on sale</label>
      </div>
      {chosen.size > 0 && (
        <div className="bar">
          <b>{chosen.size} chosen</b>
          <button className="primary" onClick={() => toLabels(picked.map((item) => ({ id: item.id, count: 1 })))}>Print barcode labels</button>
          {edit && picked.some((item) => !item.barcode) && (
            <button disabled={busy} onClick={() => void run(async () => {
              const ids = picked.filter((item) => !item.barcode).map((item) => item.id);
              for (let at = 0; at < ids.length; at += 1000) await post('items/barcodes', { item_ids: ids.slice(at, at + 1000) });
              reload();
            })}>Create missing barcodes</button>
          )}
          <button className="plain" onClick={() => setChosen(new Set())}>Clear</button>
        </div>
      )}
      <Problem text={problem} />
      {!data ? <Loading error={error} /> : <>
        <label className="check all"><input type="checkbox" checked={rows.length > 0 && rows.every((row) => chosen.has(row.id))}
          onChange={(e) => toggle(rows.map((row) => row.id), e.target.checked)} /> Choose all {rows.length.toLocaleString('en-IN')}</label>
        <Table rows={rows} rowKey={(row) => row.id} name="Items" empty={data.length ? 'No items match.' : 'Add your first item, or import a list from Excel.'} columns={[
          { title: 'Name', get: (row) => row.name, show: (row) => (
            <span className="item-name">
              <input type="checkbox" aria-label={`Choose ${row.name}`} checked={chosen.has(row.id)} onChange={(e) => toggle([row.id], e.target.checked)} />
              {edit ? <button className="plain link" onClick={() => setOpen(row)}>{row.name}</button> : row.name}
              {row.schedule && <Tag tone="warn">{row.schedule}</Tag>}
              {!row.active && <Tag>Not on sale</Tag>}
            </span>) },
          { title: 'Barcode', get: (row) => row.barcode, show: (row) => row.barcode ?? <small>None</small> },
          { title: 'Selling price', get: (row) => row.price, kind: 'money' },
          { title: 'MRP', get: (row) => row.mrp, kind: 'money' },
          ...(can('items.cost.view') ? [{ title: 'Cost price', get: (row: Item) => row.cost, kind: 'money' as const }] : []),
          { title: 'GST %', get: (row) => row.gst_bp, kind: 'rate', show: (row) => percent(row.gst_bp) },
          { title: 'HSN', get: (row) => row.hsn },
          { title: 'Unit', get: (row) => row.unit },
          ...(rows.some((row) => row.salt) ? [{ title: 'Salt', get: (row: Item) => row.salt }, { title: 'In a strip', get: (row: Item) => (row.pack > 1 ? row.pack : null), kind: 'count' as const }] : []),
          ...(rows.some((row) => row.rack) ? [{ title: 'Rack', get: (row: Item) => row.rack }] : []),
          ...(rows.some((row) => row.scheme_buy) ? [{ title: 'Scheme', get: (row: Item) => (row.scheme_buy ? `${row.scheme_buy} + ${row.scheme_free}` : '') }] : []),
          ...(rows.some((row) => row.category) ? [{ title: 'Category', get: (row: Item) => row.category }] : []),
          ...(rows.some((row) => row.brand) ? [{ title: me.medical ? 'Company' : 'Brand', get: (row: Item) => row.brand }] : []),
          ...(can('stock.levels.view') ? [{ title: 'Stock', get: (row: Item) => row.stock, kind: 'qty' as const, show: (row: Item) => packs(row.stock, row.pack) }] : []),
        ]} />
      </>}
      {open === 'import' && <ImportItems onClose={close} onSaved={() => { close(); reload(); }} />}
      {open && open !== 'import' && (
        <Dialog title={'id' in open ? 'Edit item' : 'Add item'} onClose={close}>
          {'id' in open
            ? edit ? <ItemForm item={open as Item} onClose={close} onSaved={() => { close(); reload(); }} /> : <ItemCard item={open as Item} />
            : <ItemForm barcode={open.barcode} onClose={close} onSaved={() => { close(); reload(); }} />}
        </Dialog>
      )}
    </Page>
  );
}

/** What someone without edit rights sees after a scan. */
const ItemCard = ({ item }: { item: Item }) => (
  <dl className="facts">
    <dt>Name</dt><dd>{item.name}</dd><dt>Price</dt><dd>₹{plain(item.price, 2)}</dd>
    {item.mrp != null && <><dt>MRP</dt><dd>₹{plain(item.mrp, 2)}</dd></>}
    {item.stock != null && <><dt>Stock</dt><dd>{plain(item.stock, 3)} {item.unit}</dd></>}
  </dl>
);

interface Checked { new: number; changed: number; errors: { row: number; problem: string }[]; saved: boolean }

function ImportItems({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { me, can } = useMe();
  const [file, setFile] = useState<File>();
  const [result, setResult] = useState<Checked>();
  const { busy, error, run } = useAction();
  const upload = (save: boolean) => run(async () => {
    const answer = await request<Checked>('POST', `items/import?save=${save}`, file);
    if (answer.saved) onSaved();
    else setResult(answer);
  });
  const columns = ['Name', 'Barcode', 'Unit', 'HSN', 'GST %', 'Selling price', 'MRP', 'Low stock', 'Opening stock', 'Category', 'Brand', 'Style', 'Size', 'Colour', 'Wholesale price', 'Wholesale from', 'Rack',
    ...(me.medical ? ['Salt', 'Schedule', 'Tablets in a strip'] : []), ...(me.distributor ? ['Units in a case', 'Scheme buy', 'Scheme free'] : []),
    ...(can('items.cost.view') ? ['Cost price'] : [])];
  return (
    <Dialog title="Import items" onClose={onClose}>
      <p>Use an Excel (.xlsx) or CSV file whose first row has these columns. Only Name and Selling price are required.</p>
      <p className="quiet">{columns.join(', ')}</p>
      <button className="plain link" onClick={() => downloadCsv('Items to import.csv', [columns])}>Save an empty file to fill in</button>
      <input type="file" accept=".xlsx,.csv" aria-label="File" onChange={(event) => { setFile(event.target.files?.[0]); setResult(undefined); }} />
      <Problem text={error} />
      {result && (result.errors.length ? (
        <>
          <Problem text="Nothing was saved. Fix these rows and choose the file again." />
          <ul className="errors">{result.errors.map((one, place) => <li key={place}>Row {one.row}: {one.problem}</li>)}</ul>
        </>
      ) : <p>{result.new} new items, and {result.changed} existing items to update. Opening stock is used only for new items.</p>)}
      <div className="actions end">
        <button onClick={onClose}>Cancel</button>
        {result && !result.errors.length
          ? <button className="primary" disabled={busy} onClick={() => void upload(true)}>Import {result.new + result.changed} items</button>
          : <button className="primary" disabled={busy || !file} onClick={() => void upload(false)}>Check the file</button>}
      </div>
    </Dialog>
  );
}
