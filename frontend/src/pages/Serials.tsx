import { useState } from 'react';
import { get, post, type Item } from '../api';
import { day, isoDay } from '../format';
import { Dialog, Field, Finder, Form, Page, Pick, Problem, Table, Tag, Text, useAction, useLoad, useMe } from '../ui';
import { serialsIn } from './Purchases';

interface Story {
  seq: number; item_id: string; item: string; number: string; came_in: boolean; at: string; note: string; kind: string | null;
  document: string | null; party_name: string | null; phone: string | null; store: string | null; by: string; warranty: string | null;
}
const WHAT: Record<string, string> = { purchase: 'Bought', purchase_return: 'Sent back to supplier', sale: 'Sold', sale_return: 'Returned by customer' };

export function SerialsPage() {
  const { can } = useMe();
  const [number, setNumber] = useState('');
  const [found, setFound] = useState<{ asked: string; rows: Story[] }>();
  const [adding, setAdding] = useState(false);
  const { busy, error, run } = useAction();
  const newest = found?.rows.filter((row, place) => found.rows.findIndex((one) => one.item_id === row.item_id) === place) ?? [];
  return (
    <Page title="Serials and warranty" actions={can('stock.serials.edit') && can('items.list.view') && <button onClick={() => setAdding(true)}>Add or remove numbers</button>}>
      <form className="filters" onSubmit={(event) => {
        event.preventDefault();
        void run(async () => { setFound({ asked: number.trim(), rows: await get<Story[]>(`serials?number=${encodeURIComponent(number.trim())}`) }); });
      }}>
        <input type="search" autoFocus required aria-label="Serial number" placeholder="Scan or type a serial number" value={number} onChange={(e) => setNumber(e.target.value)} />
        <button className="primary" disabled={busy}>Find</button>
      </form>
      <Problem text={error} />
      {!found && <p className="quiet">See where a piece came from, who bought it, and if its warranty still runs.</p>}
      {found && !found.rows.length && <p>No piece has the number {found.asked}.</p>}
      {newest.map((row) => (
        <div className="card" key={row.item_id}>
          <h2>{row.item} <small>{row.number}</small></h2>
          <p>{row.came_in ? <Tag tone="good">In stock</Tag> : <Tag>{row.kind ? WHAT[row.kind] : 'Removed'}</Tag>}{' '}
            {row.warranty && (row.warranty >= isoDay() ? <Tag tone="good">Warranty until {day(row.warranty)}</Tag> : <Tag tone="warn">Warranty ended {day(row.warranty)}</Tag>)}
            {row.kind === 'sale' && ` ${[row.party_name, row.phone].filter(Boolean).join(', ')}`}</p>
          <Table rows={found!.rows.filter((one) => one.item_id === row.item_id)} rowKey={(one) => String(one.seq)} columns={[
            { title: 'Date', get: (one) => one.at, kind: 'time' },
            { title: 'What', get: (one) => (one.kind ? WHAT[one.kind] : one.came_in ? 'Added by hand' : 'Removed by hand'), show: (one) => <>
              {one.kind ? WHAT[one.kind] : one.came_in ? 'Added by hand' : 'Removed by hand'}{one.note && <small>{one.note}</small>}</> },
            { title: 'Bill', get: (one) => one.document },
            { title: 'With', get: (one) => one.party_name },
            { title: 'Store', get: (one) => one.store },
            { title: 'By', get: (one) => one.by },
          ]} />
        </div>
      ))}
      {adding && <Change onClose={() => setAdding(false)} />}
    </Page>
  );
}

function Change({ onClose }: { onClose: () => void }) {
  const items = useLoad<Item[]>('items?active_only=true');
  const [item, setItem] = useState<Item>();
  const [text, setText] = useState('');
  const [way, setWay] = useState('in');
  const [note, setNote] = useState('Stock from before');
  const list = serialsIn(text);
  return (
    <Dialog title="Add or remove serial numbers" onClose={onClose}>
      <Form label={`Save ${list.length} numbers`} onCancel={onClose} save={async () => {
        if (!item) throw new Error('Choose the item');
        await post('serials', { item_id: item.id, numbers: list, came_in: way === 'in', note });
        onClose();
      }}>
        <p className="quiet">For pieces that were here before you started, or that were lost. Numbers on supplier bills are added there. This does not change the stock quantity.</p>
        {item ? <p><b>{item.name}</b> <button type="button" className="plain link" onClick={() => setItem(undefined)}>Change</button></p>
          : <Finder list={(items.data ?? []).filter((one) => one.tracks_serials)} onPick={setItem} label="Item" placeholder="Scan or type an item with serial numbers" autoFocus />}
        <Pick label="What to do" value={way} onChange={setWay} options={[['in', 'Add to stock'], ['out', 'Remove from stock']]} />
        <Field label="Serial numbers" hint="One on each line. A scanner does this by itself."><textarea rows={6} required value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <Text label="Reason" value={note} onChange={setNote} required maxLength={300} />
      </Form>
    </Dialog>
  );
}
