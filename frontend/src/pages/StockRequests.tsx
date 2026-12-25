import { useState } from 'react';
import { post, type Item } from '../api';
import { day, isoDay, quantity, when } from '../format';
import { Confirm, Dialog, Finder, Form, Loading, NumberInput, Page, PeriodPick, Pick, query, Table, Tag, Text, thisMonth, useLoad, useMe } from '../ui';

interface Request {
  id: string; number: string; at: string; needed: string | null; note: string; from_store: string; to_store: string; from_name: string; to_name: string; made_by: string;
  state: 'open' | 'partly' | 'sent' | 'closed';
}
interface Whole extends Request { lines: { line: number; item_id: string; name: string; unit: string; qty: number; sent: number }[] }
const STATES = { open: 'Waiting', partly: 'Partly sent', sent: 'Sent', closed: 'Closed' };

export function StockRequestsPage() {
  const { can, several, store } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [open, setOpen] = useState<string>();
  const [asking, setAsking] = useState(false);
  const { data, error, reload } = useLoad<Request[]>(`stock-requests?${query(period)}`);
  const edit = can('stock.transfers.edit') && can('items.list.view');
  return (
    <Page title="Requests between stores" actions={edit && !several && <button className="primary" onClick={() => setAsking(true)}>Ask another store</button>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {several && <p className="quiet">Choose one store at the top of the menu to ask for goods, or to send them.</p>}
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Requests between stores" empty="Nothing in this period." columns={[
        { title: 'Number', get: (row) => row.number },
        { title: 'Date', get: (row) => row.at, kind: 'time' },
        { title: 'Asked by', get: (row) => row.to_name },
        { title: 'Should send', get: (row) => row.from_name },
        { title: 'Needed by', get: (row) => row.needed, show: (row) => <>{row.needed && day(row.needed)} {row.needed && row.needed < isoDay() && ['open', 'partly'].includes(row.state) && <Tag tone="warn">Late</Tag>}</> },
        { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'sent' ? 'good' : row.state === 'closed' ? '' : 'warn'}>{STATES[row.state]}{row.from_store === store?.id && row.state !== 'sent' && row.state !== 'closed' && ', for you to send'}</Tag> },
      ]} />}
      {asking && <Ask onClose={() => setAsking(false)} onSaved={() => { setAsking(false); reload(); }} />}
      {open && <RequestDialog id={open} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

function Ask({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { me, store } = useMe();
  const items = useLoad<Item[]>('items?active_only=true');
  const others = me.stores.filter((one) => one.id !== store!.id);
  const [id] = useState(() => crypto.randomUUID());
  const [from, setFrom] = useState(others.length === 1 ? others[0].id : '');
  const [needed, setNeeded] = useState('');
  const [note, setNote] = useState('');
  const [rows, setRows] = useState<{ item: Item; qty: number | null }[]>([]);
  return (
    <Dialog title={`Goods for ${store!.name}`} onClose={onClose} wide>
      {!items.data ? <Loading error={items.error} /> : (
        <Form label="Ask" onCancel={onClose} save={async () => {
          if (!rows.length) throw new Error('Add at least one item');
          await post('stock-requests', { id, from_store: from, needed: needed || null, note, lines: rows.map((one) => ({ item_id: one.item.id, qty: one.qty })) });
          onSaved();
        }}>
          <Pick label="Which store should send them" value={from} onChange={setFrom} required options={[['', 'Choose'], ...others.map((one): [string, string] => [one.id, one.name])]} />
          <Text label="Needed by" type="date" value={needed} onChange={setNeeded} min={isoDay()} />
          <Finder list={items.data.filter((one) => !one.is_service)} autoFocus label="Items to ask for" placeholder="Scan or type an item"
            onPick={(item) => setRows((old) => (old.some((one) => one.item.id === item.id) ? old : [...old, { item, qty: 1000 }]))} />
          <ul className="plain-list">{rows.map((one) => (
            <li key={one.item.id}><span>{one.item.name}{one.item.stock != null && <small>{quantity(one.item.stock)} here</small>}</span>
              <NumberInput places={3} required aria-label={`Quantity of ${one.item.name}`} value={one.qty} onChange={(qty) => setRows((old) => old.map((other) => (other === one ? { ...other, qty } : other)))} /> {one.item.unit}
              <button type="button" className="plain" aria-label={`Remove ${one.item.name}`} onClick={() => setRows((old) => old.filter((other) => other !== one))}>✕</button></li>
          ))}</ul>
          <Text label="Note" value={note} onChange={setNote} maxLength={300} />
        </Form>
      )}
    </Dialog>
  );
}

function RequestDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { store, can } = useMe();
  const { data, error, reload } = useLoad<Whole>(`stock-requests/${id}`);
  const [doing, setDoing] = useState<'send' | 'close'>();
  if (!data) return <Dialog title="Loading" onClose={onClose}><Loading error={error} /></Dialog>;
  const waiting = (data.state === 'open' || data.state === 'partly') && can('stock.transfers.edit');
  return (
    <Dialog title={`Request ${data.number}`} onClose={onClose} wide>
      <dl className="facts">
        <dt>Asked by</dt><dd>{data.to_name}, {when(data.at)} by {data.made_by}</dd>
        <dt>Should send</dt><dd>{data.from_name}{data.needed && `, needed by ${day(data.needed)}`}</dd>
        <dt>State</dt><dd>{STATES[data.state]}</dd>
        {data.note && <><dt>Note</dt><dd>{data.note}</dd></>}
      </dl>
      <Table rows={data.lines} rowKey={(line) => String(line.line)} columns={[
        { title: 'Item', get: (line) => line.name }, { title: 'Asked for', get: (line) => line.qty, kind: 'qty' },
        { title: 'Sent', get: (line) => line.sent, kind: 'qty' }, { title: 'Unit', get: (line) => line.unit },
      ]} />
      <div className="actions end">
        {waiting && <button onClick={() => setDoing('close')}>Close request</button>}
        {waiting && store?.id === data.from_store && <button className="primary" onClick={() => setDoing('send')}>Send goods</button>}
      </div>
      {doing === 'send' && <SendAsked request={data} onClose={() => setDoing(undefined)} onSaved={() => { setDoing(undefined); reload(); }} />}
      {doing === 'close' && <Confirm title="Close this request?" text="Nothing more will be sent for it." label="Close request" onClose={() => setDoing(undefined)}
        action={async () => { await post(`stock-requests/${id}/close`, {}); setDoing(undefined); reload(); }} />}
    </Dialog>
  );
}

function SendAsked({ request, onClose, onSaved }: { request: Whole; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [qty, setQty] = useState<Record<string, number | null>>(() => Object.fromEntries(request.lines.map((line) => [line.item_id, Math.max(line.qty - line.sent, 0) || null])));
  const [note, setNote] = useState('');
  return (
    <Dialog title={`Send to ${request.to_name}`} onClose={onClose}>
      <Form label="Send" onCancel={onClose} save={async () => {
        const lines = request.lines.filter((line) => qty[line.item_id]).map((line) => ({ item_id: line.item_id, qty: qty[line.item_id] }));
        if (!lines.length) throw new Error('Enter how much you send');
        await post('transfers', { id, to_store: request.to_store, note, lines, request_id: request.id });
        onSaved();
      }}>
        <ul className="plain-list">{request.lines.map((line) => (
          <li key={line.line}><span>{line.name}</span><NumberInput places={3} aria-label={`Quantity of ${line.name}`} value={qty[line.item_id]} onChange={(value) => setQty((old) => ({ ...old, [line.item_id]: value }))} /> {line.unit}</li>
        ))}</ul>
        <Text label="Note" value={note} onChange={setNote} maxLength={300} />
      </Form>
    </Dialog>
  );
}
