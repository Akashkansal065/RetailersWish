import { useState } from 'react';
import { post, put, type Item } from '../api';
import { quantity, rupees } from '../format';
import { Amount, Confirm, Dialog, Field, Finder, Form, Loading, NumberInput, Page, Pick, storeColumn, Table, Tag, Text, useLoad, useMe } from '../ui';

interface Part { item_id: string; qty: number }
interface Recipe { id: string; item_id: string; name: string; unit: string; kind: 'kit' | 'made'; makes: number; lines: Part[]; other_cost: number; active: boolean }
interface Production { id: string; at: string; name: string; unit: string; qty: number; lines: (Part & { name: string; unit: string })[]; by: string; store: string; undone: boolean; other_cost: number; by_products: (Part & { name: string; unit: string; value: number })[] }
const KINDS = { kit: 'Kit', made: 'Recipe' };

export function RecipesPage() {
  const { can, several } = useMe();
  const items = useLoad<Item[]>('items');
  const recipes = useLoad<Recipe[]>('recipes');
  const made = useLoad<Production[]>(can('stock.adjustments.view') ? 'productions' : null);
  const [open, setOpen] = useState<Recipe | 'new'>();
  const [making, setMaking] = useState<Recipe>();
  const [undoing, setUndoing] = useState<Production>();
  const edit = can('items.list.edit');
  if (!items.data || !recipes.data) return <Page title="Kits and recipes"><Loading error={items.error ?? recipes.error} /></Page>;
  const names = new Map(items.data.map((item) => [item.id, item]));
  const parts = (lines: Part[]) => lines.map((one) => `${quantity(one.qty)} ${names.get(one.item_id)?.unit ?? ''} ${names.get(one.item_id)?.name ?? ''}`).join(', ');
  const done = () => { setOpen(undefined); setMaking(undefined); recipes.reload(); items.reload(); made.reload(); };
  return (
    <Page title="Kits and recipes" actions={edit && <button className="primary" onClick={() => setOpen('new')}>Add kit or recipe</button>}>
      <p className="quiet">A kit, such as a gift hamper, takes its parts from stock when it is sold. A recipe is for what you make beforehand, such as sweets. What you make costs what went into it.</p>
      <Table rows={recipes.data} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} name="Kits and recipes" empty="No kits or recipes yet." columns={[
        { title: 'Item', get: (row) => row.name, show: (row) => <>{row.name} {!row.active && <Tag>Not used</Tag>}</> },
        { title: 'Kind', get: (row) => KINDS[row.kind], show: (row) => <Tag>{KINDS[row.kind]}</Tag> },
        { title: 'Makes', get: (row) => `${quantity(row.makes)} ${row.unit}` },
        { title: 'From', get: (row) => parts(row.lines) },
        { title: ' ', get: () => '', show: (row) => row.kind === 'made' && row.active && can('stock.adjustments.edit') && !several
          && <button onClick={(event) => { event.stopPropagation(); setMaking(row); }}>Make it</button> },
      ]} />
      {several && recipes.data.some((row) => row.kind === 'made') && <p className="quiet">Choose one store at the top of the menu to make something.</p>}
      {Boolean(made.data?.length) && <><h2>Made so far</h2>
        <Table rows={made.data!} rowKey={(row) => row.id} name="Made" columns={[
          { title: 'Date', get: (row) => row.at, kind: 'time' }, { title: 'Made', get: (row) => `${quantity(row.qty)} ${row.unit} ${row.name}` },
          { title: 'Used', get: (row) => row.lines.map((one) => `${quantity(one.qty)} ${one.unit} ${one.name}`).join(', ') + (row.other_cost ? `, other costs ${rupees(row.other_cost)}` : ''),
            show: (row) => <>{row.lines.map((one) => `${quantity(one.qty)} ${one.unit} ${one.name}`).join(', ')}{row.other_cost > 0 && <small>Other costs {rupees(row.other_cost)}</small>}{row.by_products.length > 0 && <small>Came out as well: {row.by_products.map((one) => `${quantity(one.qty)} ${one.unit} ${one.name}`).join(', ')}</small>}</> },
          { title: 'By', get: (row) => row.by }, ...(several ? [storeColumn] : []),
          { title: ' ', get: () => '', show: (row) => (row.undone ? <Tag>Undone</Tag> : can('stock.adjustments.edit') && <button className="plain link" onClick={() => setUndoing(row)}>Undo</button>) }]} /></>}
      {undoing && <Confirm title="Undo this?" text="What was used comes back into stock, and what was made leaves it." label="Undo" onClose={() => setUndoing(undefined)}
        action={async () => { await post(`productions/${undoing.id}/undo`); setUndoing(undefined); done(); }} />}
      {open && <Dialog title={open === 'new' ? 'Add kit or recipe' : open.name} onClose={() => setOpen(undefined)} wide>
        <RecipeForm recipe={open === 'new' ? undefined : open} items={items.data} known={new Set(recipes.data.map((one) => one.item_id))} onClose={() => setOpen(undefined)} onSaved={done} /></Dialog>}
      {making && <Dialog title={`Make ${making.name}`} onClose={() => setMaking(undefined)} wide><MakeForm recipe={making} names={names} onClose={() => setMaking(undefined)} onSaved={done} /></Dialog>}
    </Page>
  );
}

interface Row { item: Item; qty: number | null }
function Parts({ rows, onChange }: { rows: Row[]; onChange: (rows: Row[]) => void }) {
  return (
    <ul className="plain-list">{rows.map((one) => (
      <li key={one.item.id}><span>{one.item.name}</span>
        <NumberInput places={3} required aria-label={`How much ${one.item.name}`} value={one.qty} onChange={(qty) => onChange(rows.map((other) => (other === one ? { ...other, qty } : other)))} /> {one.item.unit}
        <button type="button" className="plain" aria-label={`Remove ${one.item.name}`} onClick={() => onChange(rows.filter((other) => other !== one))}>✕</button></li>
    ))}</ul>
  );
}
const sent = (rows: Row[]) => rows.map((one) => ({ item_id: one.item.id, qty: one.qty }));

function RecipeForm({ recipe, items, known, onClose, onSaved }: { recipe?: Recipe; items: Item[]; known: Set<string>; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => recipe?.id ?? crypto.randomUUID());
  const [item, setItem] = useState(recipe && items.find((one) => one.id === recipe.item_id));
  const [kind, setKind] = useState<Recipe['kind']>(recipe?.kind ?? 'kit');
  const [makes, setMakes] = useState<number | null>(recipe?.makes ?? 1000);
  const [active, setActive] = useState(recipe?.active ?? true);
  const [rows, setRows] = useState<Row[]>(() => recipe?.lines.flatMap((line) => {
    const found = items.find((one) => one.id === line.item_id);
    return found ? [{ item: found, qty: line.qty }] : [];
  }) ?? []);
  const [other, setOther] = useState<number | null>(recipe?.other_cost || null);
  const goods = items.filter((one) => one.active && !one.is_service && !one.tracks_serials && one.id !== item?.id);
  return (
    <Form onCancel={onClose} save={async () => {
      if (!item) throw new Error('Choose what is sold or made');
      if (!rows.length) throw new Error('Add at least one part');
      await put(`items/${item.id}/recipe`, { id, kind, makes: kind === 'kit' ? 1000 : makes, lines: sent(rows), other_cost: other ?? 0, active });
      onSaved();
    }}>
      <Field label="What is sold or made" hint="Add it under Items first, with its price">{item
        ? <span className="chosen">{item.name} {!recipe && <button type="button" className="plain" onClick={() => setItem(undefined)}>Change</button>}</span>
        : <Finder list={items.filter((one) => one.active && !known.has(one.id))} autoFocus label="What is sold or made" placeholder="Scan or type an item" onPick={(one) => setItem(one)} />}</Field>
      <Pick label="Kind" value={kind} onChange={(value) => setKind(value as Recipe['kind'])} options={[['kit', 'Kit: selling it takes the parts'], ['made', 'Recipe: made beforehand, and has its own stock']]} />
      {kind === 'made' && <Amount label={`The parts below make this many${item ? ` (${item.unit})` : ''}`} places={3} value={makes} onChange={setMakes} required />}
      <Finder list={goods} label="Add a part" placeholder="Scan or type a part" onPick={(one) => setRows((old) => (old.some((row) => row.item.id === one.id) ? old : [...old, { item: one, qty: 1000 }]))} />
      <Parts rows={rows} onChange={setRows} />
      {kind === 'made' && <Amount label="Other costs each time, such as gas and labour" value={other} onChange={setOther} hint="They are part of what it costs. Enter the gas bill and the wages as usual as well." />}
      {recipe && <label className="check"><input type="checkbox" checked={active} onChange={(event) => setActive(event.target.checked)} /> In use</label>}
    </Form>
  );
}

function MakeForm({ recipe, names, onClose, onSaved }: { recipe: Recipe; names: Map<string, Item>; onClose: () => void; onSaved: () => void }) {
  const item = names.get(recipe.item_id)!;
  const [id] = useState(() => crypto.randomUUID());
  const [qty, setQty] = useState<number | null>(recipe.makes);
  const scaled = (count: number) => recipe.lines.flatMap((line) => (names.get(line.item_id) ? [{ item: names.get(line.item_id)!, qty: Math.round((line.qty * count) / recipe.makes) }] : []));
  const [rows, setRows] = useState<Row[]>(() => scaled(recipe.makes));
  const [other, setOther] = useState<number | null>(recipe.other_cost || null);
  const [more, setMore] = useState<(Row & { value: number | null })[]>([]);
  const [batch, setBatch] = useState('');
  const [expires, setExpires] = useState('');
  return (
    <Form label="Make" onCancel={onClose} save={async () => {
      await post('productions', { id, item_id: item.id, qty, lines: sent(rows), other_cost: other ?? 0, by_products: more.map((one) => ({ item_id: one.item.id, qty: one.qty, value: one.value ?? 0 })), batch: item.tracks_batches && batch.trim() ? { number: batch, expires: expires || null } : null });
      onSaved();
    }}>
      <Amount label={`How much was made (${item.unit})`} places={3} value={qty} required autoFocus onChange={(value) => { setQty(value); if (value) { setRows(scaled(value)); setOther(Math.round((recipe.other_cost * value) / recipe.makes) || null); } }} />
      <p>Change these to what was really used, with what was spilled.</p>
      <Parts rows={rows} onChange={setRows} />
      <Amount label="Other costs, such as gas and labour" value={other} onChange={setOther} />
      <details open={more.length > 0}><summary>Something else came out as well</summary>
        <Finder list={[...names.values()].filter((one) => one.active && !one.is_service && !one.tracks_serials && one.id !== item.id && !rows.some((row) => row.item.id === one.id))} label="What came out as well" placeholder="Such as whey, or bran"
          onPick={(one) => setMore((old) => (old.some((row) => row.item.id === one.id) ? old : [...old, { item: one, qty: 1000, value: null }]))} />
        {more.map((one) => <div className="two" key={one.item.id}><Amount label={`How much ${one.item.name} (${one.item.unit})`} places={3} value={one.qty} required onChange={(value) => setMore(more.map((other) => (other === one ? { ...one, qty: value } : other)))} />
          <Amount label="Worth of all of it" value={one.value} onChange={(value) => setMore(more.map((other) => (other === one ? { ...one, value } : other)))} hint={<button type="button" className="plain link" onClick={() => setMore(more.filter((other) => other !== one))}>Remove</button>} /></div>)}
      </details>
      {item.tracks_batches && <div className="two"><Text label="Batch number" value={batch} onChange={setBatch} maxLength={60} />
        <Field label="Expires"><input type="date" value={expires} onChange={(event) => setExpires(event.target.value)} /></Field></div>}
    </Form>
  );
}
