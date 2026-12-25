// Asking several suppliers what the same goods cost.
import { useState } from 'react';
import { post, type Item } from '../api';
import { quantity, rupees, when, whatsapp } from '../format';
import { sum, times } from '../taxes';
import { Dialog, Finder, Form, Loading, NumberInput, Table, Tag, Text, useAction, useLoad, useMe, Problem } from '../ui';

interface AskLine { item_id: string; name: string; unit: string; qty: number }
interface Answer { supplier_id: string; name: string; prices: Record<string, number> }
export interface Ask { id: string; at: string; lines: AskLine[]; answers: Answer[]; note: string; closed: boolean; by: string }
interface Supplier { id: string; name: string; phone: string; active: boolean; gstin: string | null }

const totalOf = (ask: Ask, one: Answer) => sum(ask.lines.map((line) => times(one.prices[line.item_id] ?? 0, line.qty)));
const whole = (ask: Ask, one: Answer) => ask.lines.every((line) => one.prices[line.item_id] !== undefined);

export function PriceAsks({ onOrder, onClose }: { onOrder?: (supplier: string, lines: { item_id: string; name: string; unit: string; qty: number; price: number | null }[]) => void; onClose: () => void }) {
  const { data, error, reload } = useLoad<Ask[]>('price-asks');
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<string>();
  const shown = data?.find((one) => one.id === open);
  return <Dialog title="Ask suppliers for a price" wide onClose={onClose}>
    <p>Send the same list to several suppliers on WhatsApp. Type in what they answer, and order where it is cheapest.</p>
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} empty="Nothing asked yet." columns={[
      { title: 'Date', get: (row) => row.at, kind: 'time' }, { title: 'Goods', get: (row) => row.lines.map((line) => line.name).join(', ') },
      { title: 'Answers', get: (row) => row.answers.length, kind: 'count' }, { title: 'State', get: (row) => String(row.closed), show: (row) => <Tag tone={row.closed ? '' : 'warn'}>{row.closed ? 'Closed' : 'Open'}</Tag> },
    ]} />}
    {!adding && <button className="primary" onClick={() => setAdding(true)}>New list</button>}
    {adding && <AskForm onClose={() => setAdding(false)} onSaved={(id) => { setAdding(false); reload(); setOpen(id); }} />}
    {shown && <AskDialog ask={shown} onOrder={onOrder} onChanged={reload} onClose={() => setOpen(undefined)} />}
  </Dialog>;
}

function AskForm({ onClose, onSaved }: { onClose: () => void; onSaved: (id: string) => void }) {
  const items = useLoad<Item[]>('items?active_only=true');
  const [id] = useState(() => crypto.randomUUID());
  const [lines, setLines] = useState<{ item: Item; qty: number | null }[]>([]);
  const [note, setNote] = useState('');
  if (!items.data) return <Loading error={items.error} />;
  return <Form onCancel={onClose} disabled={!lines.length} save={async () => { await post('price-asks', { id, note, lines: lines.map((one) => ({ item_id: one.item.id, qty: one.qty })) }); onSaved(id); }}>
    <Finder list={items.data.filter((one) => !one.is_service)} autoFocus label="Add an item" placeholder="Scan or type an item" onPick={(item, qty) => setLines((old) => (old.some((one) => one.item.id === item.id) ? old : [...old, { item, qty }]))} />
    <ul className="plain-list">{lines.map((one) => <li key={one.item.id}><span>{one.item.name}</span>
      <NumberInput places={3} required aria-label={`How much ${one.item.name}`} value={one.qty} onChange={(qty) => setLines(lines.map((other) => (other === one ? { ...one, qty } : other)))} /> {one.item.unit}
      <button type="button" className="plain" aria-label={`Remove ${one.item.name}`} onClick={() => setLines(lines.filter((other) => other !== one))}>✕</button></li>)}</ul>
    <Text label="Note for the suppliers" value={note} onChange={setNote} maxLength={300} />
  </Form>;
}

function AskDialog({ ask, onOrder, onChanged, onClose }: { ask: Ask; onOrder?: Parameters<typeof PriceAsks>[0]['onOrder']; onChanged: () => void; onClose: () => void }) {
  const { me } = useMe();
  const suppliers = useLoad<Supplier[]>('suppliers');
  const [who, setWho] = useState<Supplier>();
  const { busy, error, run } = useAction();
  const best = (item: string) => Math.min(...ask.answers.map((one) => one.prices[item] ?? Infinity));
  const text = [`${me.business} asks for your price of:`, ...ask.lines.map((line, place) => `${place + 1}. ${line.name}: ${quantity(line.qty)} ${line.unit}`), ...(ask.note ? ['', ask.note] : []), '', 'Please send the rate before GST for each.'].join('\n');
  return <Dialog title="Prices of suppliers" wide onClose={onClose}>
    <div className="table-box"><table><thead><tr><th>Item</th><th className="number">Quantity</th>{ask.answers.map((one) => <th key={one.supplier_id} className="number">{one.name}</th>)}</tr></thead>
      <tbody>{ask.lines.map((line) => <tr key={line.item_id}><td>{line.name}</td><td className="number">{quantity(line.qty)} {line.unit}</td>
        {ask.answers.map((one) => <td key={one.supplier_id} className="number">{one.prices[line.item_id] === undefined ? 'Not given' : one.prices[line.item_id] === best(line.item_id) && ask.answers.length > 1 ? <b>{rupees(one.prices[line.item_id])}</b> : rupees(one.prices[line.item_id])}</td>)}</tr>)}
        {ask.answers.length > 0 && <tr><td>Total before GST</td><td />{ask.answers.map((one) => <td key={one.supplier_id} className="number">{rupees(totalOf(ask, one))}{!whole(ask, one) && <small>Without some items</small>}
          {onOrder && !ask.closed && <button className="plain link" onClick={() => onOrder(one.supplier_id, ask.lines.filter((line) => one.prices[line.item_id] !== undefined).map((line) => ({ ...line, price: one.prices[line.item_id] })))}>Order here</button>}</td>)}</tr>}
      </tbody></table></div>
    <Problem text={error} />
    {!ask.closed && <>
      {who ? <AnswerForm key={who.id} ask={ask} supplier={who} text={text} onClose={() => setWho(undefined)} onSaved={() => { setWho(undefined); onChanged(); }} />
        : suppliers.data ? <Finder list={suppliers.data.filter((one) => one.active)} label="Ask a supplier, or enter their answer" placeholder="Supplier name or phone" onPick={setWho} /> : <Loading error={suppliers.error} />}
      <div className="actions end"><button disabled={busy} onClick={() => void run(async () => { await post(`price-asks/${ask.id}/close`); onChanged(); onClose(); })}>Close this list</button></div></>}
    <p className="quiet">Asked on {when(ask.at)} by {ask.by}</p>
  </Dialog>;
}

function AnswerForm({ ask, supplier, text, onClose, onSaved }: { ask: Ask; supplier: Supplier; text: string; onClose: () => void; onSaved: () => void }) {
  const [prices, setPrices] = useState<Record<string, number | null>>(() => ({ ...ask.answers.find((one) => one.supplier_id === supplier.id)?.prices }));
  return <Form label="Save their prices" onCancel={onClose} save={async () => {
    await post(`price-asks/${ask.id}/answers`, { supplier_id: supplier.id, prices: Object.fromEntries(Object.entries(prices).filter(([, price]) => price !== null)) });
    onSaved();
  }}>
    <p><b>{supplier.name}</b> <button type="button" onClick={() => whatsapp(supplier.phone, text)}>Ask on WhatsApp</button></p>
    <ul className="plain-list">{ask.lines.map((line) => <li key={line.item_id}><span>{line.name}, for one {line.unit}</span>
      <NumberInput places={2} aria-label={`Price of ${line.name}`} value={prices[line.item_id] ?? null} onChange={(price) => setPrices({ ...prices, [line.item_id]: price })} /></li>)}</ul>
  </Form>;
}
