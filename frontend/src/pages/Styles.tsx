import { useMemo, useState } from 'react';
import { patch, post, type Item } from '../api';
import { quantity, rupees } from '../format';
import { Amount, Dialog, Form, Loading, NumberInput, Page, Problem, Table, Tag, Text, useAction, useLoad, useMe } from '../ui';
import { Field2 } from './Items';
import { toLabels } from './Labels';

interface Style { name: string; items: Item[] }
const ORDER = ['XXS', 'XS', 'S', 'M', 'L', 'XL', 'XXL', '2XL', 'XXXL', '3XL', '4XL', '5XL'];
/** Small to large, and numbers by value: 6, 7, 10 and not 10, 6, 7. */
function bySize(a: string, b: string) {
  const [x, y] = [ORDER.indexOf(a.toUpperCase()), ORDER.indexOf(b.toUpperCase())];
  if (x >= 0 && y >= 0) return x - y;
  return a.localeCompare(b, 'en', { numeric: true });
}
const each = (items: Item[], field: 'size' | 'colour') => [...new Set(items.map((item) => item[field]))]
  .sort(field === 'size' ? bySize : (a, b) => a.localeCompare(b));
const range = (values: number[]) => {
  const low = Math.min(...values), high = Math.max(...values);
  return low === high ? rupees(low) : `${rupees(low)} to ${rupees(high)}`;
};

export function StylesPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Item[]>('items');
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState<string>();
  const [adding, setAdding] = useState(false);
  const styles = useMemo(() => {
    const found = new Map<string, Style>();
    for (const item of data ?? []) {
      if (!item.style) continue;
      const key = item.style.toLowerCase();
      if (!found.has(key)) found.set(key, { name: item.style, items: [] });
      found.get(key)!.items.push(item);
    }
    return [...found.values()].sort((a, b) => a.name.localeCompare(b.name));
  }, [data]);
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = styles.filter((style) => words.every((word) => style.items.some((item) => `${item.name} ${item.barcode ?? ''} ${item.brand} ${item.category}`.toLowerCase().includes(word))));
  const seeStock = can('stock.levels.view');
  const chosen = styles.find((style) => style.name.toLowerCase() === open);
  return (
    <Page title="Sizes and colours" actions={can('items.list.edit') && <button className="primary" onClick={() => setAdding(true)}>Add style</button>}>
      <p className="quiet">For clothes, shoes and anything else sold in sizes or colours. Each one gets its own barcode and stock.</p>
      <div className="filters"><input type="search" autoFocus aria-label="Search styles" placeholder="Scan or type a name" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
      {!data ? <Loading error={error} /> : (
        <Table rows={rows} rowKey={(row) => row.name} onRow={(row) => setOpen(row.name.toLowerCase())} name="Styles" empty="No styles yet." columns={[
          { title: 'Style', get: (row) => row.name },
          { title: 'Sizes', get: (row) => each(row.items, 'size').filter(Boolean).join(', ') },
          { title: 'Colours', get: (row) => each(row.items, 'colour').filter(Boolean).join(', ') },
          { title: 'Selling price', get: (row) => range(row.items.map((item) => item.price)) },
          ...(seeStock ? [{ title: 'Stock', get: (row: Style) => row.items.reduce((all, item) => all + (item.stock ?? 0), 0), kind: 'qty' as const }] : []),
        ]} />
      )}
      {chosen && !adding && <StyleDialog style={chosen} onAdd={() => setAdding(true)} onClose={() => setOpen(undefined)} onChanged={reload} />}
      {adding && <StyleForm base={chosen} onClose={() => setAdding(false)} onSaved={(name) => { setAdding(false); setOpen(name.toLowerCase()); reload(); }} />}
    </Page>
  );
}

function StyleDialog({ style, onAdd, onClose, onChanged }: { style: Style; onAdd: () => void; onClose: () => void; onChanged: () => void }) {
  const { can } = useMe();
  const [pricing, setPricing] = useState(false);
  const { busy, error, run } = useAction();
  const { items } = style;
  const sizes = each(items, 'size'), colours = each(items, 'colour');
  const edit = can('items.list.edit');
  const missing = items.filter((item) => !item.barcode).map((item) => item.id);
  return (
    <Dialog title={style.name} onClose={onClose} wide>
      <div className="table-box"><table className="matrix">
        <thead><tr><th>{can('stock.levels.view') ? 'In stock' : 'Price'}</th>{sizes.map((size) => <th key={size} className="number">{size || 'One size'}</th>)}</tr></thead>
        <tbody>{colours.map((colour) => (
          <tr key={colour}><th>{colour || 'One colour'}</th>{sizes.map((size) => {
            const item = items.find((one) => one.size === size && one.colour === colour);
            if (!item) return <td key={size} className="number">–</td>;
            const low = item.stock != null && (item.stock < 0 || (item.low_stock > 0 && item.stock <= item.low_stock));
            return <td key={size} className="number">{item.stock != null ? quantity(item.stock) : rupees(item.price)}{low && <Tag tone="warn">Low</Tag>}{!item.active && <Tag>Not on sale</Tag>}</td>;
          })}</tr>
        ))}</tbody>
      </table></div>
      <p>Selling price {range(items.map((item) => item.price))}. To change a single size, open it on the Items screen.</p>
      <Problem text={error} />
      <div className="actions end">
        {edit && <button onClick={onAdd}>Add sizes or colours</button>}
        {edit && <button onClick={() => setPricing(true)}>Change all prices</button>}
        {edit && missing.length > 0 && <button disabled={busy} onClick={() => void run(async () => { await post('items/barcodes', { item_ids: missing }); onChanged(); })}>Create missing barcodes</button>}
        <button className="primary" onClick={() => toLabels(items.filter((item) => item.active).map((item) => ({ id: item.id, count: Math.max(1, Math.ceil((item.stock ?? 0) / 1000)) })))}>Print labels for the stock</button>
      </div>
      {pricing && <PriceForm style={style} onClose={() => setPricing(false)} onSaved={() => { setPricing(false); onChanged(); }} />}
    </Dialog>
  );
}

function PriceForm({ style, onClose, onSaved }: { style: Style; onClose: () => void; onSaved: () => void }) {
  const [price, setPrice] = useState<number | null>(style.items[0].price);
  const [mrp, setMrp] = useState<number | null>(style.items[0].mrp);
  return (
    <Dialog title={`Prices of ${style.name}`} onClose={onClose}>
      <Form onCancel={onClose} save={async () => { await patch('styles', { style: style.name, price, mrp }); onSaved(); }}>
        <p>All {style.items.length} sizes and colours get these prices.</p>
        <Amount label="Selling price (GST included)" value={price} onChange={setPrice} required autoFocus />
        <Amount label="MRP" value={mrp} onChange={setMrp} />
      </Form>
    </Dialog>
  );
}

const words = (text: string) => [...new Map(text.split(',').map((one) => one.trim()).filter(Boolean).map((one) => [one.toLowerCase(), one])).values()];

function StyleForm({ base, onClose, onSaved }: { base?: Style; onClose: () => void; onSaved: (name: string) => void }) {
  const { can, several } = useMe();
  const like = base?.items[0];
  const [name, setName] = useState(base?.name ?? '');
  const [sizes, setSizes] = useState('');
  const [colours, setColours] = useState('');
  const [price, setPrice] = useState<number | null>(like?.price ?? null);
  const [mrp, setMrp] = useState<number | null>(like?.mrp ?? null);
  const [cost, setCost] = useState<number | null>(like?.cost ?? null);
  const [rate, setRate] = useState<number | null>(like?.gst_bp ?? 500);
  const [hsn, setHsn] = useState(like?.hsn ?? '');
  const [category, setCategory] = useState(like?.category ?? '');
  const [brand, setBrand] = useState(like?.brand ?? '');
  const [low, setLow] = useState<number | null>(like?.low_stock ?? 0);
  const [codes, setCodes] = useState(true);
  const [stock, setStock] = useState<Record<string, number | null>>({});
  const [ids] = useState(() => new Map<string, string>()); // The same IDs when a save is tried again.
  const across = words(sizes).length ? words(sizes) : [''], down = words(colours).length ? words(colours) : [''];
  const known = new Set((base?.items ?? []).map((item) => `${item.size}/${item.colour}`.toLowerCase()));
  const cells = down.flatMap((colour) => across.map((size) => ({ size, colour, key: `${size}/${colour}`.toLowerCase() })))
    .filter((cell) => (cell.size || cell.colour) && !known.has(cell.key));
  return (
    <Dialog title={base ? `Add to ${base.name}` : 'Add style'} onClose={onClose} wide>
      <Form label={`Save ${cells.length} items`} onCancel={onClose} save={async () => {
        if (!cells.length) throw new Error(known.size ? 'These sizes and colours exist already' : 'Enter at least one size or colour');
        const items = cells.map(({ size, colour, key }) => {
          if (!ids.has(key)) ids.set(key, crypto.randomUUID());
          return {
            id: ids.get(key), name: [name.trim(), colour, size].filter(Boolean).join(' '), style: name.trim(), size, colour, price, mrp,
            gst_bp: rate ?? 0, hsn, category, brand, low_stock: low ?? 0, opening: stock[key] ?? 0, unit: like?.unit ?? 'PCS',
            ...(can('items.cost.view') ? { cost } : {}),
          };
        });
        await post('items/many', { items });
        if (codes) await post('items/barcodes', { item_ids: items.map((item) => item.id) });
        onSaved(name.trim());
      }}>
        <Text label="Style name" value={name} onChange={setName} required maxLength={80} disabled={Boolean(base)} autoFocus={!base} placeholder="Cotton polo shirt" />
        <Field2>
          <Text label="Sizes" value={sizes} onChange={setSizes} placeholder="S, M, L, XL" hint="Separate them with commas" autoFocus={Boolean(base)} />
          <Text label="Colours" value={colours} onChange={setColours} placeholder="Red, Blue" />
        </Field2>
        <Field2>
          <Amount label="Selling price (GST included)" value={price} onChange={setPrice} required />
          <Amount label="MRP" value={mrp} onChange={setMrp} />
        </Field2>
        <Field2>
          <Amount label="GST %" value={rate} onChange={setRate} required max={100} />
          <Text label="HSN code" value={hsn} onChange={setHsn} pattern="[0-9]{4,8}" title="4 to 8 digits" />
        </Field2>
        <Field2>
          <Text label="Category" value={category} onChange={setCategory} maxLength={60} />
          <Text label="Brand" value={brand} onChange={setBrand} maxLength={60} />
        </Field2>
        <Field2>
          {can('items.cost.view') && <Amount label="Cost price" value={cost} onChange={setCost} />}
          <Amount label="Warn when stock of a size falls to" places={3} value={low} onChange={setLow} />
        </Field2>
        {cells.length > 0 && !several && (
          <div className="table-box"><table className="matrix">
            <thead><tr><th>Stock now</th>{across.map((size) => <th key={size}>{size || 'One size'}</th>)}</tr></thead>
            <tbody>{down.map((colour) => (
              <tr key={colour}><th>{colour || 'One colour'}</th>{across.map((size) => {
                const key = `${size}/${colour}`.toLowerCase();
                return <td key={size}>{known.has(key) ? 'Exists' : (
                  <NumberInput places={3} aria-label={`Stock of ${[colour, size].filter(Boolean).join(' ')}`} value={stock[key] ?? null}
                    onChange={(value) => setStock((old) => ({ ...old, [key]: value }))} />)}</td>;
              })}</tr>
            ))}</tbody>
          </table></div>
        )}
        <label className="check"><input type="checkbox" checked={codes} onChange={(e) => setCodes(e.target.checked)} /> Create a barcode for each one</label>
      </Form>
    </Dialog>
  );
}
