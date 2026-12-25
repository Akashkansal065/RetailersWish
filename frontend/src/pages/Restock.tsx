import { useState } from 'react';
import { post } from '../api';
import { quantity, rupees } from '../format';
import { sum, times } from '../taxes';
import { Dialog, Form, Loading, NumberInput, Page, Pick, useLoad, useMe } from '../ui';
import type { Party } from './Parties';

interface Move {
  item_id: string; name: string; unit: string; qty: number; from_store: string; from_name: string; from_stock: number; from_sold: number;
  to_store: string; to_name: string; to_stock: number; to_coming: number; to_sold: number;
}
interface Buy {
  item_id: string; name: string; unit: string; cost?: number | null; store_id: string; store: string; stock: number; coming: number; sold: number;
  qty: number; wait: number; supplier_id: string | null; supplier: string | null;
}
const SHOWN = 200; // More boxes than this make a small computer slow. The rest comes after these are done.
const moveKey = (row: Move) => `${row.item_id}${row.from_store}${row.to_store}`;
const buyKey = (row: Buy) => `${row.item_id}${row.store_id}`;
type Chosen = Record<string, { off?: boolean; qty?: number | null; supplier?: string }>;

export function RestockPage() {
  const { me, can } = useMe();
  const [days, setDays] = useState<number | null>(30);
  const [store, setStore] = useState('');
  const { data, error, reload } = useLoad<{ moves: Move[]; buys: Buy[] }>(days && days <= 365 ? `restock?days=${days}` : null);
  const suppliers = useLoad<Party[]>(can('suppliers.list.view') ? 'suppliers' : null).data?.filter((one) => one.active) ?? [];
  const [chosen, setChosen] = useState<Chosen>({});
  const [into, setInto] = useState('');
  const [id, setId] = useState(() => crypto.randomUUID());
  const [made, setMade] = useState<{ requests: number; orders: string[] }>();
  const change = (key: string, part: Chosen[string]) => setChosen((old) => ({ ...old, [key]: { ...old[key], ...part } }));
  const mayMove = can('stock.restock.edit') && can('stock.transfers.edit'), mayBuy = can('stock.restock.edit') && can('purchases.orders.edit');

  const allMoves = (data?.moves ?? []).filter((row) => !store || row.to_store === store || row.from_store === store);
  const allBuys = (data?.buys ?? []).filter((row) => !store || row.store_id === store);
  const moves = allMoves.slice(0, SHOWN), buys = allBuys.slice(0, SHOWN);
  const qtyOf = (key: string, qty: number) => (chosen[key]?.qty === undefined ? qty : chosen[key].qty);
  const supplierOf = (row: Buy) => chosen[buyKey(row)]?.supplier ?? row.supplier_id ?? '';
  const moving = mayMove ? moves.filter((row) => !chosen[moveKey(row)]?.off && qtyOf(moveKey(row), row.qty)) : [];
  const wanted = mayBuy ? buys.filter((row) => !chosen[buyKey(row)]?.off && qtyOf(buyKey(row), row.qty)) : [];
  const buying = wanted.filter(supplierOf);
  const box = (key: string, name: string, may: boolean) => (
    <input type="checkbox" aria-label={name} checked={may && !chosen[key]?.off} disabled={!may} onChange={(e) => change(key, { off: !e.target.checked })} />
  );
  const more = (all: number) => all > SHOWN && <p className="quiet">These are the first {SHOWN} of {all}. The others appear after these are made, or choose one store.</p>;
  return (
    <Page title="Restock all stores">
      <div className="filters">
        <label className="check">Enough for <NumberInput className="short" places={0} value={days} onChange={(value) => { setDays(value); setChosen({}); }} aria-label="Days to cover" /> days</label>
        <Pick label="Store" value={store} onChange={setStore} options={[['', 'All stores'], ...me.stores.map((one): [string, string] => [one.id, one.name])]} />
      </div>
      <p className="quiet">A store is listed when an item is at its warning level, or would run out before a new delivery comes, at the speed of the last 30 days. What another store has too much of is used first.</p>
      {!data ? <Loading error={error} /> : !allMoves.length && !allBuys.length ? <p className="good">Every store has enough.</p> : (
        <Form label="Make these" save={async () => {
          if (!moving.length && !buying.length) throw new Error('Choose at least one line');
          setMade(await post<{ requests: number; orders: string[] }>('restock', {
            id,
            moves: moving.map((row) => ({ item_id: row.item_id, from_store: row.from_store, to_store: row.to_store, qty: qtyOf(moveKey(row), row.qty) })),
            buys: buying.map((row) => ({ item_id: row.item_id, store_id: into || row.store_id, supplier_id: supplierOf(row), qty: qtyOf(buyKey(row), row.qty), price: row.cost ?? null })),
          }));
          setId(crypto.randomUUID());
          setChosen({});
          reload();
        }}>
          {moves.length > 0 && <>
            <h2>Move between stores</h2>
            <div className="table-box"><table className="cart">
              <thead><tr><th /><th>Item</th><th>From</th><th>To</th><th>Quantity</th></tr></thead>
              <tbody>{moves.map((row) => (
                <tr key={moveKey(row)}>
                  <td className="tick">{box(moveKey(row), `Move ${row.name} to ${row.to_name}`, mayMove)}</td>
                  <td>{row.name}<small>{row.unit}</small></td>
                  <td>{row.from_name}<small className="block">{quantity(row.from_stock)} there, {quantity(row.from_sold)} sold in 30 days</small></td>
                  <td>{row.to_name}<small className="block">{quantity(row.to_stock)} there{row.to_coming > 0 && `, ${quantity(row.to_coming)} coming`}, {quantity(row.to_sold)} sold in 30 days</small></td>
                  <td><NumberInput places={3} disabled={!mayMove} aria-label={`Move how many ${row.name} to ${row.to_name}`} value={qtyOf(moveKey(row), row.qty)} onChange={(qty) => change(moveKey(row), { qty })} /></td>
                </tr>
              ))}</tbody>
            </table></div>{more(allMoves.length)}
          </>}
          {buys.length > 0 && <>
            <h2>Order from suppliers</h2>
            {mayBuy && <div className="filters"><Pick label="Deliver to" value={into} onChange={setInto}
              options={[['', 'The store that needs it'], ...me.stores.map((one): [string, string] => [one.id, `${one.name}, for all stores`])]} /></div>}
            <div className="table-box"><table className="cart">
              <thead><tr><th /><th>Item</th><th>For</th><th>Quantity</th><th>Supplier</th><th className="number">Before GST</th></tr></thead>
              <tbody>{buys.map((row) => {
                const key = buyKey(row), qty = qtyOf(key, row.qty);
                return (
                  <tr key={key}>
                    <td className="tick">{box(key, `Order ${row.name} for ${row.store}`, mayBuy)}</td>
                    <td>{row.name}<small>{row.unit}</small></td>
                    <td>{row.store}<small className="block">{quantity(row.stock)} there{row.coming > 0 && `, ${quantity(row.coming)} coming`}, {quantity(row.sold)} sold in 30 days
                      {row.wait > 0 && `. ${quantity(row.wait)} more can come from what other stores wait for.`}</small></td>
                    <td><NumberInput places={3} disabled={!mayBuy} aria-label={`Order how many ${row.name} for ${row.store}`} value={qty} onChange={(value) => change(key, { qty: value })} /></td>
                    <td>{mayBuy && suppliers.length > 0 ? (
                      <select aria-label={`Supplier of ${row.name} for ${row.store}`} value={supplierOf(row)} onChange={(e) => change(key, { supplier: e.target.value })}>
                        <option value="">Choose</option>
                        {suppliers.map((one) => <option key={one.id} value={one.id}>{one.name}</option>)}
                      </select>) : row.supplier}</td>
                    <td className="number">{row.cost != null && rupees(times(row.cost, qty ?? 0))}</td>
                  </tr>
                );
              })}</tbody>
            </table></div>{more(allBuys.length)}
            {wanted.length > buying.length && <p className="warning">{wanted.length - buying.length} {wanted.length - buying.length === 1 ? 'item has' : 'items have'} no supplier yet and will not be ordered.</p>}
          </>}
          {(mayMove || mayBuy) && <p>{moving.length} to move, {buying.length} to order
            {buying.some((row) => row.cost != null) && ` for about ${rupees(sum(buying.map((row) => times(row.cost ?? 0, qtyOf(buyKey(row), row.qty) ?? 0))))} before GST`}.</p>}
        </Form>
      )}
      {made && <Dialog title="Made" onClose={() => setMade(undefined)}>
        {made.requests > 0 && <p>{made.requests} {made.requests === 1 ? 'request' : 'requests'} to send goods. Each store finds them under <a href="#/requests">Requests between stores</a>, and stock moves when it sends the goods.</p>}
        {made.orders.length > 0 && <p>Purchase {made.orders.length === 1 ? 'order' : 'orders'} {made.orders.join(', ')}. Send them to the suppliers from <a href="#/orders">Purchase orders</a>.</p>}
        <div className="actions end"><button className="primary" onClick={() => setMade(undefined)}>Done</button></div>
      </Dialog>}
    </Page>
  );
}
