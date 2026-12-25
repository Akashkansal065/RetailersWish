import { useRef, useState } from 'react';
import { get, post, type Business, type Document, type Item } from '../api';
import { quantity, rupees, when } from '../format';
import { printTransfer, type Transfer, type TransferLine } from '../printing';
import {
  byCode, Confirm, Dialog, Finder, Form, Loading, NumberInput, Page, PeriodPick, Pick, Problem, query, Table, Tag, Text, thisMonth,
  useAction, useLoad, useMe,
} from '../ui';
import { TransferEway } from './Government';

const STATES = { on_the_way: 'On the way', received: 'Received', cancelled: 'Cancelled' };
type Whole = Transfer & { lines: TransferLine[]; codes: Document['codes'] };
interface StoreAt { id: string; address: string; city: string; pincode: string; gstin: string | null }

export function TransfersPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [open, setOpen] = useState<string>();
  const [sending, setSending] = useState(false);
  const { data, error, reload } = useLoad<Transfer[]>(`transfers?${query(period)}`);
  const edit = can('stock.transfers.edit') && can('items.list.view');
  return (
    <Page title="Transfers between stores" actions={edit && !several && <button className="primary" onClick={() => setSending(true)}>Send stock</button>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {several && <p className="quiet">Choose one store at the top of the menu to send stock from it.</p>}
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Transfers" empty="No transfers in this period." columns={[
          { title: 'Number', get: (row) => row.number },
          { title: 'Sent', get: (row) => row.at, kind: 'time' },
          { title: 'From', get: (row) => row.from_name },
          { title: 'To', get: (row) => row.to_name },
          { title: 'State', get: (row) => STATES[row.state], show: (row) => <>
            <Tag tone={row.state === 'on_the_way' ? 'warn' : row.state === 'received' ? 'good' : ''}>{STATES[row.state]}</Tag>
            {row.missing > 0 && <Tag tone="warn">{quantity(row.missing)} did not arrive</Tag>}</> },
          { title: 'Sent by', get: (row) => row.sent_by },
          { title: 'Received by', get: (row) => (row.state === 'received' ? row.ended_by : '') },
        ]} />
      )}
      {sending && <Send onClose={() => setSending(false)} onSaved={(id) => { setSending(false); reload(); setOpen(id); }} />}
      {open && <TransferDialog id={open} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

interface Draft { item: Item; qty: number | null }

function Send({ onClose, onSaved }: { onClose: () => void; onSaved: (id: string) => void }) {
  const { me, store, can } = useMe();
  const places = useLoad<StoreAt[]>(can('stores.list.view') ? 'stores' : null).data;
  const items = useLoad<Item[]>('items?active_only=true');
  const [id] = useState(() => crypto.randomUUID());
  const [to, setTo] = useState('');
  const [lines, setLines] = useState<Draft[]>([]);
  const [note, setNote] = useState('');
  const [problem, setProblem] = useState('');
  const finder = useRef<HTMLInputElement>(null);
  const gstinOf = (one: string) => places?.find((place) => place.id === one)?.gstin;
  const add = (item: Item, count = 1000) => {
    setProblem('');
    setLines((old) => (old.some((line) => line.item.id === item.id)
      ? old.map((line) => (line.item.id === item.id ? { ...line, qty: (line.qty ?? 0) + count } : line)) : [...old, { item, qty: count }]));
  };
  function boxEnter(code?: string) {
    finder.current?.focus();
    if (!code) return;
    const found = byCode(items.data ?? [], code);
    if (found) add(...found); else setProblem(`Nothing found for “${code}”`);
  }
  return (
    <Dialog title={`Send stock from ${store!.name}`} onClose={onClose} wide>
      {!items.data ? <Loading error={items.error} /> : (
        <Form label="Send" onCancel={onClose} save={async () => {
          if (!lines.length) throw new Error('Scan at least one item');
          if (lines.some((line) => !line.qty)) throw new Error('Enter every quantity');
          await post('transfers', { id, to_store: to, note, lines: lines.map((line) => ({ item_id: line.item.id, qty: line.qty })) });
          onSaved(id);
        }}>
          <Pick label="Send to" value={to} onChange={setTo} required
            options={[['', 'Choose'], ...me.stores.filter((one) => one.id !== store!.id).map((one) => [one.id, one.name] as [string, string])]} />
          {places && to && gstinOf(to) !== gstinOf(store!.id) && <p className="quiet">That store has another GSTIN, so this makes an invoice with GST on what the goods cost you. The other store can claim it.</p>}
          <Finder list={items.data} inputRef={finder} autoFocus label="Items to send" placeholder="Scan or type an item" onPick={add} />
          <Problem text={problem} />
          {lines.length > 0 && (
            <table><thead><tr><th>Item</th><th className="number">In stock</th><th>Sending</th><th /></tr></thead>
              <tbody>{lines.map(({ item, qty }) => (
                <tr key={item.id}>
                  <td>{item.name}{item.stock != null && (qty ?? 0) > item.stock && <Tag tone="warn">More than in stock</Tag>}</td>
                  <td className="number">{item.stock == null ? '' : quantity(item.stock)}</td>
                  <td><NumberInput places={3} value={qty} aria-label={`Quantity of ${item.name}`} onEnter={boxEnter}
                    onChange={(value) => setLines((old) => old.map((line) => (line.item.id === item.id ? { ...line, qty: value } : line)))} /> {item.unit}</td>
                  <td><button type="button" className="plain" aria-label={`Remove ${item.name}`}
                    onClick={() => setLines((old) => old.filter((line) => line.item.id !== item.id))}>✕</button></td>
                </tr>
              ))}</tbody></table>
          )}
          <Text label="Note" value={note} onChange={setNote} maxLength={300} />
        </Form>
      )}
    </Dialog>
  );
}

function TransferDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { store, can } = useMe();
  const { data, error, reload } = useLoad<Whole>(`transfers/${id}`);
  const [eway, setEway] = useState<{ address: string; city: string; pincode: string }>();
  const [doing, setDoing] = useState<'receive' | 'cancel'>();
  const { error: problem, run } = useAction();
  if (!data) return <Dialog title="Loading" onClose={onClose}><Loading error={error} /></Dialog>;
  const open = data.state === 'on_the_way' && can('stock.transfers.edit');
  const at = (one: string) => !store || store.id === one;
  return (
    <Dialog title={`Transfer ${data.number}`} onClose={onClose} wide>
      <dl className="facts">
        <dt>From</dt><dd>{data.from_name}, sent {when(data.at)} by {data.sent_by}</dd>
        <dt>To</dt><dd>{data.to_name}{data.ended_at && `, ${STATES[data.state].toLowerCase()} ${when(data.ended_at)} by ${data.ended_by}`}</dd>
        {data.gstin && <><dt>Invoice</dt><dd>From GSTIN {data.gstin} to {data.to_gstin}{data.lines[0]?.taxable != null && `, ${rupees(sum(data.lines, 'taxable'))} and GST of ${rupees(sum(data.lines, 'cgst') + sum(data.lines, 'sgst') + sum(data.lines, 'igst'))}`}</dd></>}
        {data.note && <><dt>Note</dt><dd>{data.note}</dd></>}
        {data.ended_note && <><dt>On arrival</dt><dd>{data.ended_note}</dd></>}
      </dl>
      <Table rows={data.lines} rowKey={(line) => String(line.line)} columns={[
        { title: 'Item', get: (line) => line.name },
        { title: 'Sent', get: (line) => line.qty, kind: 'qty' },
        ...(data.state === 'received' ? [{ title: 'Received', get: (line: TransferLine) => line.received, kind: 'qty' as const }] : []),
        { title: 'Unit', get: (line) => line.unit },
      ]} />
      <Problem text={problem} />
      <div className="actions end">
        {open && at(data.from_store) && <button onClick={() => setDoing('cancel')}>Cancel transfer</button>}
        {can('business.details.view') && can('stores.list.view') && (!data.gstin || data.lines[0]?.taxable != null) && <button onClick={() => void run(async () => {
          const [business, stores] = await Promise.all([get<Business>('business'), get<StoreAt[]>('stores')]);
          printTransfer(data, business, Object.fromEntries(stores.map((one) => [one.id, one.address])));
        })}>{data.gstin ? 'Print invoice' : 'Print delivery challan'}</button>}
        {can('stock.transfers.edit') && can('stores.list.view') && <button onClick={() => void run(async () => {
            const stores = await get<StoreAt[]>('stores');
            setEway(stores.find((one) => one.id === data.to_store));
          })}>E-way bill</button>}
        {open && at(data.to_store) && <button className="primary" onClick={() => setDoing('receive')}>Receive</button>}
      </div>
      {eway && <TransferEway id={data.id} number={data.number} {...eway} onClose={() => setEway(undefined)} />}
      {doing === 'cancel' && <Confirm title="Cancel this transfer?" text={`Everything goes back into the stock of ${data.from_name}.`} label="Cancel transfer"
        onClose={() => setDoing(undefined)} action={async () => { await post(`transfers/${id}/cancel`); setDoing(undefined); reload(); }} />}
      {doing === 'receive' && <Receive transfer={data} onClose={() => setDoing(undefined)} onSaved={() => { setDoing(undefined); reload(); }} />}
    </Dialog>
  );
}

const sum = (lines: TransferLine[], part: 'taxable' | 'cgst' | 'sgst' | 'igst') => lines.reduce((all, line) => all + (line[part] ?? 0), 0);

function Receive({ transfer, onClose, onSaved }: { transfer: Whole; onClose: () => void; onSaved: () => void }) {
  const [qty, setQty] = useState<Record<number, number | null>>(() => Object.fromEntries(transfer.lines.map((line) => [line.line, line.qty])));
  const [note, setNote] = useState('');
  const short = transfer.lines.some((line) => (qty[line.line] ?? 0) < line.qty);
  return (
    <Dialog title={`Receive at ${transfer.to_name}`} onClose={onClose}>
      <Form label="Receive" onCancel={onClose} save={async () => {
        if (transfer.lines.some((line) => qty[line.line] == null)) throw new Error('Enter every quantity. Use 0 if none arrived.');
        await post(`transfers/${transfer.id}/receive`, { lines: transfer.lines.map((line) => ({ line: line.line, qty: qty[line.line] })), note });
        onSaved();
      }}>
        <table><thead><tr><th>Item</th><th className="number">Sent</th><th>Arrived</th></tr></thead>
          <tbody>{transfer.lines.map((line) => (
            <tr key={line.line}><td>{line.name}</td><td className="number">{quantity(line.qty)}</td>
              <td><NumberInput places={3} value={qty[line.line]} aria-label={`Arrived ${line.name}`}
                onChange={(value) => setQty((old) => ({ ...old, [line.line]: value }))} /> {line.unit}</td></tr>
          ))}</tbody></table>
        <Text label={short ? 'What happened to the rest' : 'Note'} value={note} onChange={setNote} required={short} maxLength={300} />
        {short && <p className="quiet">What did not arrive is out of both stores' stock.{transfer.gstin && ' Its GST cannot be claimed.'}</p>}
      </Form>
    </Dialog>
  );
}
