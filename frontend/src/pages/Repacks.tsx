import { useState } from 'react';
import { post, type Item } from '../api';
import { quantity } from '../format';
import { Amount, Confirm, Dialog, Field, Finder, Form, Loading, Page, storeColumn, Table, Tag, Text, useLoad, useMe } from '../ui';

interface Repack { id: string; at: string; from_item: string; from_qty: number; from_name: string; from_unit: string; to_item: string; to_qty: number; to_name: string; to_unit: string; by: string; store: string; undone: boolean }

export function RepacksPage() {
  const { can, several } = useMe();
  const { data, error, reload } = useLoad<Repack[]>('repacks');
  const [adding, setAdding] = useState(false);
  const [undoing, setUndoing] = useState<Repack>();
  return (
    <Page title="Repacking" actions={can('stock.adjustments.edit') && !several && <button className="primary" onClick={() => setAdding(true)}>Pack goods</button>}>
      <p className="quiet">Turn bulk goods into packets that you sell, such as a sack of sugar into bags of 1 kg. The packets cost what went into them.</p>
      {several && <p className="quiet">Choose one store at the top of the menu to pack goods.</p>}
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} name="Repacking" empty="Nothing was repacked yet." columns={[
        { title: 'Date', get: (row) => row.at, kind: 'time' },
        { title: 'Used', get: (row) => `${quantity(row.from_qty)} ${row.from_unit} ${row.from_name}` },
        { title: 'Made', get: (row) => `${quantity(row.to_qty)} ${row.to_unit} ${row.to_name}` },
        { title: 'By', get: (row) => row.by }, ...(several ? [storeColumn] : []),
        { title: ' ', get: () => '', show: (row) => (row.undone ? <Tag>Undone</Tag> : can('stock.adjustments.edit') && <button className="plain link" onClick={() => setUndoing(row)}>Undo</button>) },
      ]} />}
      {undoing && <Confirm title="Undo this?" text="What was used comes back into stock, and what was made leaves it." label="Undo" onClose={() => setUndoing(undefined)}
        action={async () => { await post(`repacks/${undoing.id}/undo`); setUndoing(undefined); reload(); }} />}
      {adding && <Dialog title="Pack goods" onClose={() => setAdding(false)}><RepackForm earlier={data ?? []} onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} /></Dialog>}
    </Page>
  );
}

function RepackForm({ earlier, onClose, onSaved }: { earlier: Repack[]; onClose: () => void; onSaved: () => void }) {
  const { data, error } = useLoad<Item[]>('items?active_only=true');
  const [id] = useState(() => crypto.randomUUID());
  const [from, setFrom] = useState<Item>();
  const [to, setTo] = useState<Item>();
  const [used, setUsed] = useState<number | null>(null);
  const [made, setMade] = useState<number | null>(null);
  const [batch, setBatch] = useState('');
  const [expires, setExpires] = useState('');
  if (!data) return <Loading error={error} />;
  const goods = data.filter((item) => !item.is_service && !item.tracks_serials);
  const last = to && earlier.find((one) => one.to_item === to.id);
  const chooseTo = (item: Item) => {
    setTo(item);
    const before = earlier.find((one) => one.to_item === item.id);
    if (before && !from) setFrom(goods.find((one) => one.id === before.from_item));
  };
  const count = (value: number | null) => {
    setMade(value);
    // As much for each packet as last time, unless it is changed below.
    if (value && last && last.from_item === from?.id) setUsed(Math.round(value * last.from_qty / last.to_qty));
  };
  const chosen = (item: Item, clear: () => void) => <span className="chosen">{item.name} <button type="button" className="plain" onClick={clear}>Change</button></span>;
  return (
    <Form label="Pack" disabled={!from || !to} onCancel={onClose} save={async () => {
      await post('repacks', { id, from_item: from!.id, from_qty: used, to_item: to!.id, to_qty: made, batch: to!.tracks_batches && batch.trim() ? { number: batch, expires: expires || null } : null });
      onSaved();
    }}>
      <Field label="Packets made">{to ? chosen(to, () => setTo(undefined)) : <Finder list={goods} autoFocus label="Packets made" placeholder="Scan or type the packet" onPick={chooseTo} />}</Field>
      <Field label="From">{from ? chosen(from, () => setFrom(undefined)) : <Finder list={goods} label="Bulk item" placeholder="Scan or type the bulk item" onPick={setFrom} />}</Field>
      <div className="two">
        <Amount label={`How many packets${to ? ` (${to.unit})` : ''}`} places={3} value={made} onChange={count} required />
        <Amount label={`Bulk used${from ? ` (${from.unit})` : ''}`} places={3} value={used} onChange={setUsed} required hint={from?.stock != null ? `${quantity(from.stock)} in stock. Count what was spilled as well.` : 'Count what was spilled as well'} />
      </div>
      {to?.tracks_batches && <div className="two"><Text label="Batch number of the packets" value={batch} onChange={setBatch} maxLength={60} />
        <Field label="Expires"><input type="date" value={expires} onChange={(event) => setExpires(event.target.value)} /></Field></div>}
    </Form>
  );
}
