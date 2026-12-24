import { useEffect, useState } from 'react';
import { post, type Item } from '../api';
import { barWidth, Label, LabelPages, LABELS, printOn, usePrinters } from '../printing';
import { Field, Finder, Loading, Page, Pick, Problem, useAction, useLoad, useMe } from '../ui';

interface Wanted { id: string; count: number }
let waiting: Wanted[] = [];

/** Opens the label screen with these items already on it. */
export function toLabels(wanted: Wanted[]) {
  waiting = wanted;
  location.hash = '#/labels';
}

const MOST = 2000;

export function LabelsPage() {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Item[]>('items?active_only=true');
  const [wanted, setWanted] = useState<Wanted[]>(() => waiting);
  useEffect(() => { waiting = []; }, []);
  const [printers, setPrinters] = usePrinters();
  const [skip, setSkip] = useState(0);
  const [showShop, setShowShop] = useState(true);
  const [showMrp, setShowMrp] = useState(true);
  const [showPrice, setShowPrice] = useState(true);
  const { busy, error: problem, run } = useAction();
  if (!data) return <Page title="Barcode labels"><Loading error={error} /></Page>;

  const paper = LABELS[printers.label] ?? LABELS['roll-50x25'];
  const options = { shop: showShop ? me.business : '', showMrp, showPrice };
  const rows = wanted.flatMap((one) => {
    const item = data.find((candidate) => candidate.id === one.id);
    return item ? [{ item, count: one.count }] : [];
  });
  const missing = rows.filter((row) => !row.item.barcode);
  const tooLong = rows.filter((row) => row.item.barcode && !barWidth(row.item.barcode, paper));
  const count = rows.reduce((all, row) => all + row.count, 0);
  const add = (item: Item) => setWanted((old) => (old.some((one) => one.id === item.id)
    ? old.map((one) => (one.id === item.id ? { ...one, count: one.count + 1 } : one)) : [...old, { id: item.id, count: 1 }]));
  const sample = rows.find((row) => row.item.barcode)?.item;

  return (
    <Page title="Barcode labels">
      <div className="columns">
        <section>
          <Finder list={data} onPick={add} label="Add an item" placeholder="Scan or type an item to add its label" autoFocus />
          {!rows.length ? <p className="quiet empty">Add items here, or choose several on the Items screen.</p> : (
            <div className="table-box"><table>
              <thead><tr><th>Item</th><th>Barcode</th><th>Labels</th><th /></tr></thead>
              <tbody>{rows.map(({ item, count: labels }) => (
                <tr key={item.id}>
                  <td>{item.name}</td><td>{item.barcode ?? <small>None yet</small>}</td>
                  <td><input type="number" min={1} max={MOST} aria-label={`Labels for ${item.name}`} value={labels || ''}
                    onChange={(event) => {
                      const next = Math.min(MOST, Math.max(0, Math.floor(Number(event.target.value))));
                      setWanted((old) => old.map((one) => (one.id === item.id ? { ...one, count: next } : one)));
                    }} /></td>
                  <td><button className="plain" aria-label={`Remove ${item.name}`}
                    onClick={() => setWanted((old) => old.filter((one) => one.id !== item.id))}>✕</button></td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
          {missing.length > 0 && (
            <div className="bar">
              <span>{missing.length} without a barcode.</span>
              {can('items.list.edit') ? (
                <button disabled={busy} onClick={() => void run(async () => {
                  await post('items/barcodes', { item_ids: missing.map((row) => row.item.id) });
                  reload();
                })}>Create {missing.length === 1 ? 'a barcode' : 'barcodes'}</button>
              ) : <span>Ask someone who can edit items to create one.</span>}
            </div>
          )}
          {tooLong.length > 0 && <Problem text={`The barcode is too long for this label size: ${tooLong.map((row) => row.item.name).join(', ')}. Pick a larger label.`} />}
          <Problem text={problem} />
        </section>
        <aside className="card">
          <Pick label="Label size" value={printers.label} onChange={(label) => { setPrinters({ label }); setSkip(0); }}
            options={Object.entries(LABELS).map(([key, one]) => [key, one.name])} />
          {paper.down > 1 && (
            <Field label="Labels already used on the first sheet">
              <input type="number" min={0} max={paper.across * paper.down - 1} value={skip}
                onChange={(event) => setSkip(Math.min(paper.across * paper.down - 1, Math.max(0, Math.floor(Number(event.target.value)))))} />
            </Field>
          )}
          <label className="check"><input type="checkbox" checked={showShop} onChange={(e) => setShowShop(e.target.checked)} /> Shop name</label>
          <label className="check"><input type="checkbox" checked={showPrice} onChange={(e) => setShowPrice(e.target.checked)} /> Selling price</label>
          <label className="check"><input type="checkbox" checked={showMrp} onChange={(e) => setShowMrp(e.target.checked)} /> MRP</label>
          {sample && <div className="label-preview"><Label item={sample} paper={paper} options={options} /></div>}
          <button className="primary big" disabled={!count || count > MOST || missing.length > 0 || tooLong.length > 0}
            onClick={() => printOn(
              <LabelPages paper={paper} options={options} skip={skip} items={rows.flatMap((row) => Array(row.count).fill(row.item))} />, ...paper.page)}>
            Print {count} {count === 1 ? 'label' : 'labels'}</button>
          {count > MOST && <Problem text={`Print up to ${MOST.toLocaleString('en-IN')} labels at a time.`} />}
          <p className="quiet">In the print window, choose the label printer, no margins, and 100% scale.</p>
        </aside>
      </div>
    </Page>
  );
}
