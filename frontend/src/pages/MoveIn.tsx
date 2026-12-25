// Bringing items, customers, suppliers and balances from another shop software.
import { useState } from 'react';
import { post, request } from '../api';
import { isoDay, rupees } from '../format';
import { Loading, Page, Pick, Problem, Tag, Text, useAction, useLoad, useMe } from '../ui';

type What = 'items' | 'customers' | 'suppliers';
interface Shown { title: string; field: string; examples: string[] }
interface Found { new: number; changed: number; errors: { row: number; problem: string }[]; wrong: number; saved: boolean; asks: number; columns: Shown[] | null; opening?: number }
interface Other { name: string; group: string; amount: number; account: string }

const FROM: [string, string][] = [['tally', 'Tally'], ['vyapar', 'Vyapar'], ['marg', 'Marg'], ['other', 'Busy or another one']];
const HOW: Record<string, string> = {
  tally: 'In Tally press Export, then Masters. Choose XML as the file format, and “All masters”. Set “Export closing balances as opening balance” to Yes, so that the stock and the dues are those of today. This one file has everything.',
  vyapar: 'In Vyapar open Items, or Parties, and export the list to Excel. Bring one file after the other.',
  marg: 'In Marg open the stock statement with batches, or the list of ledgers with their balances, and save it as Excel (.xlsx). Bring one file after the other.',
  other: 'Save the list of items, customers or suppliers as Excel (.xlsx) or CSV. One row for each, with the titles above them. Bring one file after the other.',
};
const FIELDS: Record<What, [string, string][]> = {
  items: [['name', 'Name'], ['barcode', 'Barcode'], ['unit', 'Unit'], ['hsn', 'HSN code'], ['gst_bp', 'GST %'], ['price', 'Selling price'], ['mrp', 'MRP'], ['cost', 'Cost price'], ['opening', 'Stock now'], ['low_stock', 'Warn when stock falls to'],
    ['category', 'Category'], ['brand', 'Brand or company'], ['salt', 'Salt and strength'], ['pack', 'Tablets in a strip'], ['schedule', 'Schedule'], ['rack', 'Rack or shelf'], ['batch', 'Batch number'], ['expires', 'Expiry date'],
    ['wholesale_price', 'Wholesale price'], ['style', 'Style'], ['size', 'Size'], ['colour', 'Colour'], ['inclusive', 'Whether the price has GST in it']],
  customers: [['name', 'Name'], ['phone', 'Phone'], ['gstin', 'GSTIN'], ['address', 'Address'], ['city', 'Town'], ['pincode', 'PIN code'], ['opening', 'Balance'], ['side', 'Dr or Cr'], ['advance', 'What you owe them'],
    ['credit_limit', 'Credit limit'], ['credit_days', 'Pays within (days)'], ['drug_licence', 'Drug licence']],
  suppliers: [['name', 'Name'], ['phone', 'Phone'], ['gstin', 'GSTIN'], ['address', 'Address'], ['city', 'Town'], ['pincode', 'PIN code'], ['opening', 'Balance'], ['side', 'Dr or Cr'], ['advance', 'What you owe them'],
    ['credit_days', 'Pay within (days)'], ['drug_licence', 'Drug licence']],
};
const LABELS: Record<What, string> = { items: 'Items', customers: 'Customers', suppliers: 'Suppliers' };

export function MoveInPage() {
  const { can, several } = useMe();
  const parts = (['items', 'customers', 'suppliers'] as What[]).filter((one) => can(`${one}.list.edit`));
  const [from, setFrom] = useState('tally');
  const [file, setFile] = useState<File>();
  const [what, setWhat] = useState<What>(parts[0]);
  if (several) return <Page title="Move from other software"><p>The stock goes into one store. Choose that store at the top of the menu.</p></Page>;
  return (
    <Page title="Move from other software">
      <p className="quiet">Nothing is saved until you have seen what was read. People and items that are here already are updated, and their stock and dues stay as they are.</p>
      <div className="card narrow form">
        <Pick label="You used until now" value={from} onChange={(value) => { setFrom(value); setFile(undefined); }} options={FROM} />
        <p>{HOW[from]}</p>
        {from !== 'tally' && <Pick label="What is in the file" value={what} onChange={(value) => { setWhat(value as What); setFile(undefined); }} options={parts.map((one) => [one, LABELS[one]])} />}
        <input key={`${from}${what}`} type="file" accept={from === 'tally' ? '.xml' : '.xlsx,.csv'} aria-label="File" onChange={(event) => setFile(event.target.files?.[0])} />
      </div>
      {file && (from === 'tally' ? parts : [what]).map((one) => <Part key={`${file.name}${file.lastModified}${one}`} file={file} what={one} tally={from === 'tally'} />)}
      {file && from === 'tally' && can('money.accounts.edit') && <Balances key={`${file.name}${file.lastModified}`} file={file} />}
    </Page>
  );
}

/** One kind of thing from the file: what each column is, what would be saved, and the mistakes. */
function Part({ file, what, tally }: { file: File; what: What; tally: boolean }) {
  const [found, setFound] = useState<Found>();
  const [fields, setFields] = useState<string[]>();
  const [above, setAbove] = useState(false);
  const { busy, error, run } = useAction();
  const ask = (next: { fields?: string[]; above?: boolean; save?: boolean } = {}) => run(async () => {
    const columns = next.fields ?? fields, tax = next.above ?? above;
    const answer = await request<Found>('POST', `move-in?what=${what}&above_tax=${tax}&save=${Boolean(next.save)}&leave_out=${Boolean(next.save)}${columns ? `&columns=${encodeURIComponent(columns.join(','))}` : ''}`, file);
    setFound(answer);
    setFields(answer.columns?.map((one) => one.field));
  });
  const choose = (place: number, field: string) => {
    if (!fields) return;
    // The same choice at another column moves here.
    const next = fields.map((one, at) => (at === place ? field : one === field ? '' : one));
    setFields(next);
    void ask({ fields: next });
  };
  const count = found ? found.new + found.changed : 0;
  return (
    <section className="card" aria-label={LABELS[what]}>
      <h2>{LABELS[what]} {found?.saved && <Tag tone="good">Saved</Tag>}</h2>
      <Problem text={error} />
      {!found && <button className="primary" disabled={busy} onClick={() => void ask()}>{busy ? 'Reading…' : 'Read the file'}</button>}
      {found && !found.saved && <>
        {found.columns && <div className="table-box"><table>
          <thead><tr><th>Column in the file</th><th>Such as</th><th>What it is</th></tr></thead>
          <tbody>{found.columns.map((one, place) => (one.title || one.examples.length > 0) && <tr key={place}><td>{one.title}</td><td>{one.examples.join(', ')}</td>
            <td><select className="words" aria-label={`What ${one.title || 'this column'} is`} value={fields?.[place] ?? ''} disabled={busy} onChange={(event) => choose(place, event.target.value)}>
              <option value="">Not needed</option>{FIELDS[what].map(([field, label]) => <option key={field} value={field}>{label}</option>)}</select></td></tr>)}</tbody>
        </table></div>}
        {what === 'items' && <label className="check"><input type="checkbox" checked={above} disabled={busy} onChange={(event) => { setAbove(event.target.checked); void ask({ above: event.target.checked }); }} /> The selling prices have no GST in them yet</label>}
        <p role="status">{found.new} new, and {found.changed} that are here already.{found.opening ? ` Dues of ${rupees(found.opening)} in all.` : ''}</p>
        {found.asks > 0 && <p className="quiet">{found.asks} have no selling price. The cashier is asked for it at the counter, until you enter one.</p>}
        {found.wrong > 0 && <><p><b>{found.wrong} rows have a mistake, and are left out:</b></p><ul className="errors">{found.errors.slice(0, 20).map((one, place) => <li key={place}>{tally ? '' : `Row ${one.row}: `}{one.problem}</li>)}</ul></>}
        <div className="actions"><button className="primary" disabled={busy || !count} onClick={() => void ask({ save: true })}>Save {count}</button></div>
      </>}
      {found?.saved && <p>{count} are saved. <a href={`#/${what}`}>Look at them</a></p>}
    </section>
  );
}

/** Tally's other ledgers, such as the bank and loans, as one entry in the books. */
function Balances({ file }: { file: File }) {
  const [rows, setRows] = useState<Other[]>();
  const [day, setDay] = useState(isoDay());
  const [id] = useState(() => crypto.randomUUID());
  const [saved, setSaved] = useState(false);
  const { data, error: missing } = useLoad<{ accounts: { code: string; name: string; manual: boolean; active: boolean }[] }>('accounts');
  const { busy, error, run } = useAction();
  const chosen = (rows ?? []).filter((one) => one.account);
  const left = chosen.reduce((all, one) => all + one.amount, 0);
  const save = () => run(async () => {
    // One line for each account, because two banks of the old software may be one here.
    const sums = new Map<string, number>();
    for (const one of chosen) sums.set(one.account, (sums.get(one.account) ?? 0) + one.amount);
    if (left) sums.set('opening', (sums.get('opening') ?? 0) - left);
    await post('journals', { id, day, note: 'Balances from Tally', lines: [...sums].filter(([, amount]) => amount).map(([account, amount]) => ({ account, amount })) });
    setSaved(true);
  });
  return (
    <section className="card" aria-label="Other balances"><h2>Other balances {saved && <Tag tone="good">Saved</Tag>}</h2>
      <Problem text={error || missing || ''} />
      {!rows && <button className="primary" disabled={busy} onClick={() => void run(async () => setRows(await request<Other[]>('POST', 'move-in/accounts', file)))}>{busy ? 'Reading…' : 'Read the file'}</button>}
      {rows && !rows.length && <p>There are none in this file.</p>}
      {rows && rows.length > 0 && !saved && (!data ? <Loading /> : <>
        <p>Say which account each one is here. What you do not choose is left out. The difference goes to “Balances from before this software”. Ask your accountant if you are not sure.</p>
        <div className="table-box"><table><thead><tr><th>In Tally</th><th>Group</th><th className="number">Amount</th><th>Here</th></tr></thead>
          <tbody>{rows.map((one, place) => <tr key={place}><td>{one.name}</td><td>{one.group}</td><td className="number">{rupees(Math.abs(one.amount))} {one.amount > 0 ? 'Dr' : 'Cr'}</td>
            <td><select aria-label={`Account for ${one.name}`} value={one.account} onChange={(event) => setRows(rows.map((other, at) => (at === place ? { ...other, account: event.target.value } : other)))}>
              <option value="">Leave out</option>{data.accounts.filter((each) => each.manual && each.active).map((each) => <option key={each.code} value={each.code}>{each.name}</option>)}</select></td></tr>)}</tbody></table></div>
        <Text label="Balances of this day" type="date" value={day} max={isoDay()} onChange={setDay} />
        <div className="actions"><button className="primary" disabled={busy || !chosen.length} onClick={() => void save()}>Save {chosen.length}</button></div></>)}
      {saved && <p>They are one entry under <a href="#/journals">Journal entries</a>.</p>}
    </section>
  );
}
