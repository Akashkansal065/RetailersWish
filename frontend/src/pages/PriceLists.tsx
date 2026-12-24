import { useState } from 'react';
import { patch, post, type Item, type PriceList } from '../api';
import { percent, rupees } from '../format';
import { priceFor } from '../offers';
import { Amount, Dialog, Finder, Form, Loading, NumberInput, Page, Pick, Problem, Table, Tag, Text, useAction, useLoad, useMe } from '../ui';

const FROM = { price: 'the selling price', wholesale: 'the wholesale price' };

export function PriceListsPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<PriceList[]>('price-lists');
  const [open, setOpen] = useState<string>();
  const edit = can('customers.prices.edit');
  const chosen = data?.find((one) => one.id === open);
  return (
    <Page title="Price lists" actions={edit && <button className="primary" onClick={() => setOpen('new')}>Add price list</button>}>
      <p className="quiet">Give a list to each customer on the Customers screen. The counter and field orders then use its prices. Offers of the day do not lower them further.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} empty="No price lists yet." columns={[
          { title: 'Name', get: (row) => row.name, show: (row) => <>{row.name} {!row.active && <Tag>Not in use</Tag>}</> },
          { title: 'Ordinary items', get: (row) => (row.less_bp ? `${percent(row.less_bp)} below ${FROM[row.base]}` : `At ${FROM[row.base]}`) },
          { title: 'Own prices', get: (row) => Object.keys(row.items).length, kind: 'count' },
        ]} />
      )}
      {open === 'new' && <Dialog title="Add price list" onClose={() => setOpen(undefined)}>
        <ListForm onClose={() => setOpen(undefined)} onSaved={(id) => { setOpen(id); reload(); }} /></Dialog>}
      {chosen && <ListDialog list={chosen} edit={edit} onClose={() => setOpen(undefined)} onChange={reload} />}
    </Page>
  );
}

function ListForm({ list, onClose, onSaved }: { list?: PriceList; onClose?: () => void; onSaved: (id: string) => void }) {
  const [id] = useState(() => list?.id ?? crypto.randomUUID());
  const [name, setName] = useState(list?.name ?? '');
  const [base, setBase] = useState<string>(list?.base ?? 'price');
  const [less, setLess] = useState<number | null>(list?.less_bp ?? 0);
  const [active, setActive] = useState(list?.active ?? true);
  return (
    <Form onCancel={onClose} save={async () => {
      const body = { name, base, less_bp: less ?? 0 };
      await (list ? patch(`price-lists/${id}`, { ...body, active }) : post('price-lists', { ...body, id }));
      onSaved(id);
    }}>
      <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus={!list} placeholder="Gold dealers" />
      <div className="two">
        <Pick label="Start from" value={base} onChange={setBase} options={[['price', 'Selling price'], ['wholesale', 'Wholesale price']]} />
        <Amount label="Take off %" value={less} onChange={setLess} max={100} />
      </div>
      {list && <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> In use</label>}
    </Form>
  );
}

function ListDialog({ list, edit, onClose, onChange }: { list: PriceList; edit: boolean; onClose: () => void; onChange: () => void }) {
  const { data: items, error } = useLoad<Item[]>('items?active_only=true');
  const { error: problem, run } = useAction();
  const [adding, setAdding] = useState<Item[]>([]);
  if (!items) return <Dialog title={list.name} onClose={onClose}><Loading error={error} /></Dialog>;
  const own = items.filter((item) => list.items[item.id] !== undefined || adding.includes(item));
  const plainList = { ...list, items: {} };
  return (
    <Dialog title={list.name} onClose={onClose} wide>
      {edit && <ListForm key={list.id} list={list} onSaved={onChange} />}
      <h3>Items with their own price</h3>
      {edit && <Finder list={items} label="Item with its own price" placeholder="Scan or type an item" onPick={(item) => setAdding((old) => (own.includes(item) ? old : [...old, item]))} />}
      <Problem text={problem} />
      <Table rows={own} rowKey={(item) => item.id} empty="Every item follows the rule above." columns={[
        { title: 'Item', get: (item) => item.name },
        { title: 'Selling price', get: (item) => item.price, kind: 'money' },
        { title: 'By the rule', get: (item) => priceFor(item, 1000, item.price, false, plainList)[0], kind: 'money' },
        { title: 'Own price', get: (item) => list.items[item.id], show: (item) => (edit
          ? <OwnPrice label={`Own price of ${item.name}`} price={list.items[item.id] ?? null} onSave={(price) => void run(async () => {
            await post(`price-lists/${list.id}/items/${item.id}`, { price });
            setAdding((old) => old.filter((one) => one !== item));
            onChange();
          })} /> : rupees(list.items[item.id])) },
      ]} />
      {edit && own.length > 0 && <p className="quiet">Prices include GST. Empty a box to follow the rule again. A price is saved when you leave its box.</p>}
    </Dialog>
  );
}

function OwnPrice({ label, price, onSave }: { label: string; price: number | null; onSave: (price: number | null) => void }) {
  const [value, setValue] = useState(price);
  return <NumberInput places={2} aria-label={label} value={value} onChange={setValue} onBlur={(event) => { if (value !== price && event.target.checkValidity()) onSave(value); }} />;
}
