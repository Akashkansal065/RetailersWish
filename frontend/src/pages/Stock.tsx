import { useState } from 'react';
import { post } from '../api';
import { packs } from '../format';
import type { BatchRow } from './Batches';
import {
  Amount, Dialog, Field, Finder, Form, Loading, matches, Page, Pick, QtyInput, storeColumn, Table, Tag, Text, useLoad, useMe,
} from '../ui';

interface Level { id: string; name: string; barcode: string | null; unit: string; low_stock: number; stock: number; on_the_way: number; held: number; tracks_batches: boolean; pack: number; rack: string; own_level: boolean; low_stores: string[]; value?: number | null }
interface Move { id: string; at: string; item: string; unit: string; pack: number; qty: number; kind: string; note: string; number: string | null; by: string; store: string; batch: string }

const isLow = (row: Level) => row.stock < 0 || row.low_stores.length > 0 || (row.low_stock > 0 && row.stock <= row.low_stock);

export function StockPage() {
  const { me, can, several } = useMe();
  const { data, error, reload } = useLoad<Level[]>('stock');
  const [search, setSearch] = useState('');
  const [low, setLow] = useState(location.hash.includes('low'));
  const [correct, setCorrect] = useState(false);
  const [level, setLevel] = useState<Level>();
  const levels = me.stores.length > 1 && !several && can('items.list.edit');
  let rows = data ?? [];
  if (search) rows = matches(rows, search);
  if (low) rows = rows.filter(isLow);
  return (
    <Page title="Stock on hand" actions={can('stock.adjustments.edit') && !several
      && <button className="primary" onClick={() => setCorrect(true)}>Count or correct stock</button>}>
      <div className="filters">
        <input type="search" autoFocus aria-label="Search" placeholder="Scan or type a name" value={search} onChange={(e) => setSearch(e.target.value)} />
        <label className="check"><input type="checkbox" checked={low} onChange={(e) => setLow(e.target.checked)} /> Only low stock</label>
      </div>
      {several && <p className="quiet">All stores together. Choose one store at the top of the menu to count or correct its stock.</p>}
      {!data ? <Loading error={error} /> : (
        <Table rows={rows} rowKey={(row) => row.id} name="Stock" total={can('items.cost.view')} empty={low ? 'Nothing is running low.' : 'No items found.'} columns={[
          { title: 'Item', get: (row) => row.name, show: (row) => <>{row.name} {row.stock < 0 ? <Tag tone="warn">Below zero</Tag> : isLow(row) && <Tag tone="warn">Low{several && row.low_stores.length > 0 && ` in ${row.low_stores.join(', ')}`}</Tag>}</> },
          { title: 'Barcode', get: (row) => row.barcode },
          { title: 'Stock', get: (row) => row.stock, kind: 'qty', show: (row) => packs(row.stock, row.pack) },
          { title: 'Unit', get: (row) => row.unit },
          ...(rows.some((row) => row.held) ? [{ title: 'Held for customers', get: (row: Level) => row.held || null, kind: 'qty' as const }] : []),
          ...(rows.some((row) => row.rack) ? [{ title: 'Rack', get: (row: Level) => row.rack }] : []),
          ...(me.stores.length > 1 ? [{ title: 'On the way', get: (row: Level) => row.on_the_way || null, kind: 'qty' as const }] : []),
          { title: 'Warn at', get: (row) => row.low_stock || null, kind: 'qty', ...(levels ? { show: (row: Level) => (
            <button className="plain link" aria-label={`Change when ${row.name} counts as low`} onClick={() => setLevel(row)}>{row.low_stock ? packs(row.low_stock, row.pack) : 'Set'}{row.own_level && <small>This store</small>}</button>) } : {}) },
          ...(can('items.cost.view') ? [{ title: 'Value at cost', get: (row: Level) => row.value, kind: 'money' as const }] : []),
        ]} />
      )}
      {level && <LevelDialog item={level} onClose={() => setLevel(undefined)} onSaved={() => { setLevel(undefined); reload(); }} />}
      {correct && <Correct levels={data ?? []} onClose={() => { setCorrect(false); reload(); }} />}
    </Page>
  );
}

/** A busy store runs out sooner than a small one, so each can have its own level. */
function LevelDialog({ item, onClose, onSaved }: { item: Level; onClose: () => void; onSaved: () => void }) {
  const { store } = useMe();
  const [low, setLow] = useState<number | null>(item.own_level ? item.low_stock : null);
  return (
    <Dialog title={item.name} onClose={onClose}>
      <Form onCancel={onClose} save={async () => { await post('stock/levels', { item_id: item.id, low_stock: low }); onSaved(); }}>
        <Amount label={`Warn ${store!.name} when no more than this is left (${item.unit})`} places={3} value={low} onChange={setLow} autoFocus
          hint="Empty uses the level of the item, which is the same for every store. 0 never warns." />
      </Form>
    </Dialog>
  );
}

const REASONS = ['Stock count', 'Damaged', 'Expired', 'Lost or stolen', 'Used in the shop', 'Other'];

/** Stays open, so a whole shelf can be counted by scanning one item after another. */
function Correct({ levels, onClose }: { levels: Level[]; onClose: () => void }) {
  const { can } = useMe();
  const [item, setItem] = useState<Level>();
  const batches = useLoad<BatchRow[]>(item?.tracks_batches && can('stock.batches.view') ? 'batches' : null);
  const mine = batches.data?.filter((one) => one.item_id === item?.id) ?? [];
  const [batch, setBatch] = useState('');
  const [id, setId] = useState(() => crypto.randomUUID());
  const [mode, setMode] = useState('counted');
  const [qty, setQty] = useState<number | null>(null);
  const [reason, setReason] = useState(REASONS[0]);
  const [note, setNote] = useState('');
  const [saved, setSaved] = useState<string[]>([]);
  return (
    <Dialog title="Count or correct stock" onClose={onClose}>
      {saved.length > 0 && <ul className="plain-list saved">{saved.slice(0, 5).map((one, place) => <li key={place}>{one}</li>)}</ul>}
      {!item ? <Finder list={levels} autoFocus label="Item" placeholder="Scan or type an item" onPick={(one) => { setItem(one); setQty(null); setBatch(''); }} /> : (
        <Form label="Save" onCancel={() => setItem(undefined)} save={async () => {
          const text = note.trim() ? `${reason}: ${note.trim()}` : reason;
          await post('stock/corrections', {
            id, item_id: item.id, batch_id: batch || null, reason: text, ...(mode === 'counted' ? { counted: qty ?? 0 } : { change: mode === 'add' ? qty ?? 0 : -(qty ?? 0) }),
          });
          setSaved((old) => [`${item.name}: ${mode === 'counted' ? 'counted' : mode === 'add' ? 'added' : 'removed'} ${packs(qty, item.pack, item.unit)}`, ...old]);
          setId(crypto.randomUUID());
          setItem(undefined);
        }}>
          <p><b>{item.name}</b><br /><small>Stock was {packs(item.stock, item.pack, item.unit)} when this screen opened</small></p>
          {mine.length > 0 && <Pick label="Batch" value={batch} onChange={setBatch} options={[['', 'All batches together'],
            ...mine.map((one): [string, string] => [one.id, `${one.number}, ${packs(one.qty, one.pack)} in stock`])]} />}
          <Pick label="What to do" value={mode} onChange={setMode} options={[['counted', 'Set to the quantity I counted'], ['add', 'Add'], ['remove', 'Remove']]} />
          {item.pack > 1 ? <Field label="Strips and loose tablets"><QtyInput pack={item.pack} label="Quantity" value={qty} onChange={setQty} autoFocus /></Field>
            : <Amount label={`Quantity (${item.unit})`} places={3} value={qty} onChange={setQty} required autoFocus />}
          <Pick label="Reason" value={reason} onChange={setReason} options={REASONS.map((one) => [one, one])} />
          <Text label="Note" value={note} onChange={setNote} maxLength={250} required={reason === 'Other'} />
        </Form>
      )}
    </Dialog>
  );
}

const KINDS: Record<string, string> = {
  opening: 'Opening stock', adjustment: 'Correction', sale: 'Sold', sale_return: 'Returned by customer',
  purchase: 'Purchased', purchase_return: 'Sent back to supplier',
  repack: 'Repacked', made: 'Made from other items', receipt: 'Came without a bill', receipt_end: 'The bill came, or it went back', cost: 'Cost changed', transfer_out: 'Sent to another store', transfer_in: 'Came by transfer',
};

export function MovesPage() {
  const { can, several } = useMe();
  const levels = useLoad<Level[]>(can('stock.levels.view') ? 'stock' : null);
  const [item, setItem] = useState<Level>();
  const { data, error } = useLoad<Move[]>(`stock/moves?limit=500${item ? `&item_id=${item.id}` : ''}`);
  return (
    <Page title="Stock movements">
      {can('stock.levels.view') && (
        <div className="filters">
          {item ? <span className="chosen">{item.name} <button className="plain" onClick={() => setItem(undefined)}>Show all</button></span>
            : <Field label="One item"><Finder list={levels.data ?? []} label="One item" placeholder="Scan or type an item" onPick={setItem} /></Field>}
        </div>
      )}
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} name="Stock movements" columns={[
          { title: 'Date', get: (row) => row.at, kind: 'time' },
          { title: 'Item', get: (row) => row.item },
          ...(data.some((row) => row.batch) ? [{ title: 'Batch', get: (row: Move) => row.batch }] : []),
          { title: 'Change', get: (row) => row.qty, kind: 'qty', show: (row) => `${row.qty > 0 ? '+' : ''}${packs(row.qty, row.pack, row.unit)}` },
          { title: 'Why', get: (row) => `${KINDS[row.kind]}${row.number ? ` ${row.number}` : ''}${row.note ? ` (${row.note})` : ''}` },
          { title: 'By', get: (row) => row.by },
          ...(several ? [storeColumn] : []),
        ]} />
      )}
    </Page>
  );
}
