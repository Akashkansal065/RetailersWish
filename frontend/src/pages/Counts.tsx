import { useCallback, useEffect, useRef, useState } from 'react';
import { get, Offline, post, type Item } from '../api';
import { read, write } from '../device';
import { day, packs, rupees, tablets, when } from '../format';
import { byCode, Confirm, Dialog, Finder, Form, Loading, Page, Pick, Problem, QtyInput, storeColumn, Table, Tag, Text, useLoad, useMe } from '../ui';

interface Count { id: string; name: string; at: string; store: string; store_id: string; by: string; ended_at: string | null; state: 'open' | 'finished' | 'cancelled'; items: number }
interface Line { item_id: string; batch_id: string | null; batch: string | null; expires: string | null; name: string; unit: string; pack: number; barcode: string | null; counted: number; expected: number; last: string; value?: number | null }
interface Whole extends Count { lines: Line[]; batches: { id: string; item_id: string; number: string; expires: string | null }[]; missed?: { item_id: string; batch_id: string | null; batch: string | null; name: string; unit: string; pack: number; expected: number }[] }
/** Parts of a strip are rounded, so medicines differ only when the tablets do. */
const differs = ({ counted, expected, pack }: Line) => (pack > 1 ? tablets(counted, pack) !== tablets(expected, pack) : counted !== expected);
interface Entry { id: string; item_id: string; batch_id: string | null; qty: number; moved?: boolean }
const STATES = { open: 'Counting', finished: 'Finished', cancelled: 'Cancelled' };

export function CountsPage() {
  const { can, several } = useMe();
  const { data, error, reload } = useLoad<Count[]>('counts');
  const [open, setOpen] = useState<string>();
  const [adding, setAdding] = useState(false);
  if (open) return <Counting id={open} onClose={() => { setOpen(undefined); reload(); }} />;
  return (
    <Page title="Stock counts" actions={can('stock.counts.edit') && !several && <button className="primary" onClick={() => setAdding(true)}>Start a count</button>}>
      <p className="quiet">Scan everything on a shelf or in the whole store, even while the shop is open. Several people can scan into one count.
        {several && ' Choose one store at the top of the menu to start.'}</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Stock counts" empty="No counts yet." columns={[
          { title: 'Count', get: (row) => row.name },
          { title: 'Started', get: (row) => row.at, kind: 'time' },
          { title: 'By', get: (row) => row.by },
          ...(several ? [storeColumn] : []),
          { title: 'Items', get: (row) => row.items },
          { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'open' ? 'warn' : row.state === 'finished' ? 'good' : ''}>{STATES[row.state]}</Tag> },
        ]} />
      )}
      {adding && <Start onClose={() => setAdding(false)} onSaved={(id) => { setAdding(false); setOpen(id); }} />}
    </Page>
  );
}

function Start({ onClose, onSaved }: { onClose: () => void; onSaved: (id: string) => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [name, setName] = useState('');
  return (
    <Dialog title="Start a count" onClose={onClose}>
      <Form label="Start" onCancel={onClose} save={async () => { await post('counts', { id, name }); onSaved(id); }}>
        <Text label="What are you counting?" value={name} onChange={setName} required maxLength={120} autoFocus placeholder="Whole store, or shelf 3" />
      </Form>
    </Dialog>
  );
}

function Counting({ id, onClose }: { id: string; onClose: () => void }) {
  const { can } = useMe();
  const first = useLoad<Whole>(`counts/${id}`);
  const [fresh, setFresh] = useState<Whole>();
  const data = fresh ?? first.data;
  const reload = useCallback(async () => setFresh(await get<Whole>(`counts/${id}`)), [id]);
  const items = useLoad<Item[]>(can('items.list.view') ? 'items' : null);
  const [waiting, setWaiting] = useState<Entry[]>([]);
  const [last, setLast] = useState<{ item: Item; qty: number; batch?: string; scanned: number }>();
  const [problem, setProblem] = useState('');
  const [ending, setEnding] = useState<'finish' | 'cancel'>();
  const finder = useRef<HTMLInputElement>(null);
  const sending = useRef(false);
  const key = `count:${id}`;

  // Scans are kept on this device until the server has them, so a bad connection loses none.
  useEffect(() => { void read<Entry[]>(key).then((saved) => saved?.length && setWaiting((now) => [...saved, ...now])); }, [key]);
  useEffect(() => { void write(key, waiting); }, [key, waiting]);
  const send = useCallback(async () => {
    if (sending.current || !waiting.length) return;
    sending.current = true;
    const batch = waiting.slice(0, 500);
    try {
      await post(`counts/${id}/entries`, batch);
      const now = await get<Whole>(`counts/${id}`);
      // Both change together, so what was counted never seems to drop.
      setFresh(now);
      setWaiting((old) => old.filter((one) => !batch.includes(one)));
      setProblem('');
    } catch (reason) {
      setProblem(reason instanceof Offline ? 'No internet. Keep scanning: everything is sent later.' : (reason as Error).message);
    } finally {
      sending.current = false;
    }
  }, [id, waiting]);
  useEffect(() => {
    const timer = setTimeout(() => void send(), problem ? 5000 : 400);
    return () => clearTimeout(timer);
  }, [send, problem]);

  if (!data) return <Page title="Stock counts"><Loading error={first.error} /></Page>;
  const edit = data.state === 'open' && can('stock.counts.edit') && items.data;
  const put = (item: Item, qty: number, batch = '', moved = false) => {
    setWaiting((now) => [...now, { id: crypto.randomUUID(), item_id: item.id, batch_id: batch || null, qty, ...(moved ? { moved } : {}) }]);
    return qty;
  };
  const pending = new Map<string, number>();
  const keyFor = (itemId: string, batch?: string | null) => `${itemId}/${batch ?? ''}`;
  for (const one of waiting) { const at = keyFor(one.item_id, one.batch_id); pending.set(at, (pending.get(at) ?? 0) + one.qty); }
  const counted = (itemId: string, batch = '') => (data.lines.find((line) => line.item_id === itemId && (line.batch_id ?? '') === batch)?.counted ?? 0) + (pending.get(keyFor(itemId, batch)) ?? 0);
  const batchesOf = (itemId: string) => (data.batches ?? []).filter((one) => one.item_id === itemId);
  const off = data.lines.filter(differs);
  const value = off.reduce((all, line) => all + (line.value ?? 0), 0);
  return (
    <Page title="Stock counts" actions={<>
      <button onClick={onClose}>Back to counts</button>
      {edit && <button onClick={() => setEnding('cancel')}>Cancel this count</button>}
      {edit && <button className="primary" disabled={waiting.length > 0 || !data.lines.length} onClick={() => setEnding('finish')}>Finish and correct stock</button>}
    </>}>
      <h2>{data.name} <Tag tone={data.state === 'open' ? 'warn' : ''}>{STATES[data.state]}</Tag> {waiting.length > 0 && <Tag tone="warn">{waiting.length} to send</Tag>}</h2>
      <p className="quiet">Started {when(data.at)} by {data.by} at {data.store}</p>
      {edit && (
        <div className="counting">
          <Finder list={items.data!} inputRef={finder} autoFocus label="Scan items to count" placeholder="Scan every piece, or type a name"
            onPick={(item, qty) => { put(item, qty); setLast({ item, qty: counted(item.id) + qty, scanned: qty }); }} />
          {last && (
            <div className="done" role="status"><div><b>{last.item.name}</b></div>
              {last.item.tracks_batches && batchesOf(last.item.id).length > 0 && <Pick label="Batch" value={last.batch ?? ''} onChange={(batch) => {
                // What was just scanned moves to the batch that the pack shows.
                if (last.scanned) { put(last.item, -last.scanned, last.batch, true); put(last.item, last.scanned, batch); }
                setLast({ ...last, batch, qty: counted(last.item.id, batch) + last.scanned });
              }} options={[['', 'Not looked at'], ...batchesOf(last.item.id).map((one): [string, string] => [one.id, `${one.number}${one.expires ? `, expires ${day(one.expires)}` : ''}`])]} />}
              <label>Counted so far <CountBox key={`${last.item.id}/${last.batch ?? ''}/${last.qty}`} name={last.item.name} pack={last.item.pack} qty={last.qty} onDone={(qty) => {
                if (qty > 1_000_000_000) { setProblem('That quantity is too large'); return; }
                put(last.item, qty - counted(last.item.id, last.batch), last.batch);
                setLast({ ...last, qty, scanned: 0 });
              }} onEnter={(code) => {
                finder.current?.focus();
                const next = code && byCode(items.data!, code);
                if (next) { put(...next); setLast({ item: next[0], qty: counted(next[0].id) + next[1], scanned: next[1] }); }
              }} /> {last.item.unit}</label></div>
          )}
        </div>
      )}
      <Problem text={problem} />
      <p>{data.lines.length} items counted, {off.length} differ{can('items.cost.view') && off.length > 0 && `, worth ${rupees(value)} at cost`}.</p>
      <Table rows={data.lines} rowKey={(row) => row.item_id + (row.batch_id ?? '')} name={`Count ${data.name}`} total={can('items.cost.view')} empty="Nothing scanned yet." columns={[
        { title: 'Item', get: (row) => row.name },
        ...(data.lines.some((row) => row.batch_id) ? [{ title: 'Batch', get: (row: Line) => row.batch ?? 'The rest' }] : []),
        { title: 'Counted', get: (row) => row.counted, kind: 'qty', show: (row) => packs(row.counted, row.pack) },
        { title: 'Expected', get: (row) => row.expected, kind: 'qty', show: (row) => packs(row.expected, row.pack) },
        { title: 'Difference', get: (row) => row.counted - row.expected, kind: 'qty', show: (row) => (!differs(row) ? '' : <Tag tone="warn">{row.counted > row.expected ? '+' : ''}{packs(row.counted - row.expected, row.pack, row.unit)}</Tag>) },
        ...(can('items.cost.view') ? [{ title: 'Worth', get: (row: Line) => row.value || null, kind: 'money' as const }] : []),
      ]} />
      {Boolean(data.missed?.length) && <details><summary>{data.missed!.length} items in stock were not counted</summary>
        <Table rows={data.missed!} rowKey={(row) => row.item_id + (row.batch_id ?? '')} name="Not counted" columns={[
          { title: 'Item', get: (row) => (row.batch ? `${row.name}, batch ${row.batch}` : row.name) }, { title: 'Expected', get: (row) => row.expected, kind: 'qty', show: (row) => packs(row.expected, row.pack) }, { title: 'Unit', get: (row) => row.unit }]} /></details>}
      {ending === 'cancel' && <Confirm title="Cancel this count?" text="Nothing in stock changes. The count can't be opened again." label="Cancel count" onClose={() => setEnding(undefined)}
        action={async () => { await post(`counts/${id}/cancel`); setEnding(undefined); await reload(); }} />}
      {ending === 'finish' && <Finish id={id} off={off.length} onClose={() => setEnding(undefined)} onSaved={() => { setEnding(undefined); void reload(); }} />}
    </Page>
  );
}

/** A typed quantity counts once the cursor leaves the box, and not at every key. */
function CountBox({ name, pack, qty, onDone, onEnter }: { name: string; pack: number; qty: number; onDone: (qty: number) => void; onEnter: (code?: string) => void }) {
  const [typed, setTyped] = useState<number | null>(qty);
  const latest = useRef<number | null>(qty);
  return <span onBlur={(event) => {
    if (event.currentTarget.contains(event.relatedTarget)) return; // From the strips to the loose tablets.
    const now = latest.current ?? (pack > 1 ? 0 : null);
    if (now !== null && now !== qty) onDone(now);
  }}><QtyInput pack={pack} label={`Counted ${name}`} value={typed} onEnter={onEnter} onChange={(value) => { latest.current = value; setTyped(value); }} /></span>;
}

function Finish({ id, off, onClose, onSaved }: { id: string; off: number; onClose: () => void; onSaved: () => void }) {
  const [gone, setGone] = useState(false);
  const fresh = useLoad<Whole>(`counts/${id}`);
  return (
    <Dialog title="Finish and correct stock" onClose={onClose}>
      <Form label="Correct stock" onCancel={onClose} save={async () => { await post(`counts/${id}/finish`, { missed_are_gone: gone }); onSaved(); }}>
        <p>The stock of {off} items changes to what was counted.</p>
        {Boolean(fresh.data?.missed?.length) && <label className="check"><input type="checkbox" checked={gone} onChange={(e) => setGone(e.target.checked)} />
          {' '}The whole store was counted, so set the {fresh.data!.missed!.length} items that nobody found to zero</label>}
      </Form>
    </Dialog>
  );
}
