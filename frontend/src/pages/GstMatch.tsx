import { useState } from 'react';
import { post, request } from '../api';
import { forGstin, GstinPick, type Gstins } from '../gstins';
import { day, rupees, whatsapp, when } from '../format';
import { Dialog, Field, Form, lastMonth, Loading, Page, Pick, Problem, Table, Tag, Text, Tile, useAction, useLoad, useMe, type Column } from '../ui';

type Kind = 'bill' | 'credit' | 'debit';
type Choice = 'open' | 'accept' | 'wait' | 'reject';
type Place = 'claim' | 'check' | 'wait' | 'cannot';
interface Sums { taxable: number; cgst: number; sgst: number; igst: number; total: number }
/** One of the shop's own purchases, returns or corrections. */
interface Ours extends Sums { id: string; kind: string; number: string; party_name: string; party_gstin: string; phone: string | null; supplier_ref: string | null; day: string }
interface Row extends Sums {
  key: string; kind: Kind; gstin: string; supplier: string; number: string; day: string; cess: number; claimable: boolean; reason: string; reverse: boolean;
  ours: Ours | null; matched_by: 'person' | 'number' | 'amount' | 'pan' | null; choice: { choice: Choice; note: string; by?: string; at?: string };
  state: 'matched' | 'likely' | 'differs' | 'other_gstin' | 'not_entered'; place: Place;
}
interface Match extends Gstins {
  months: string[]; month: string | null; rows: Row[]; sums: Record<Place, number>; missing: Ours[]; missing_tax: number; last_chance: { bills: number; tax: number; until: string } | null;
  files: { made_on: string; at: string; by: string }[]; unmatched: Ours[];
}

const KINDS: Record<Kind, string> = { bill: 'Bill', credit: 'Credit note', debit: 'Debit note' };
const FITS: Record<Kind, string[]> = { bill: ['purchase'], credit: ['purchase_return', 'purchase_credit'], debit: ['purchase_debit'] };
const STATES: Record<Row['state'], [string, 'good' | 'warn']> = {
  matched: ['Matches', 'good'], likely: ['Same amount, other number', 'warn'], differs: ['Amounts differ', 'warn'], other_gstin: ['Under their GSTIN of another state', 'warn'], not_entered: ['Not entered here', 'warn'],
};
const CHOICES: [Choice, string][] = [['open', 'Not decided'], ['accept', 'Accept'], ['wait', 'Wait, ask the supplier'], ['reject', 'Reject']];
const PLACES: [Place | 'missing', string][] = [
  ['check', 'To check'], ['claim', 'Can be claimed'], ['wait', 'Waiting or rejected'], ['cannot', 'Cannot be claimed'], ['missing', 'Not on the portal'],
];
const taxOf = (row: Sums) => row.cgst + row.sgst + row.igst;
const signed = (row: Row, amount: number) => (row.kind === 'credit' ? -amount : amount);
const monthName = (month: string) => new Date(`${month}T00:00:00Z`).toLocaleDateString('en-IN', { month: 'long', year: 'numeric', timeZone: 'UTC' });

export function GstMatchPage() {
  const { me, can } = useMe();
  const [month, setMonth] = useState<string>();
  const [gstin, setGstin] = useState('');
  const [place, setPlace] = useState<Place | 'missing'>('check');
  const [open, setOpen] = useState<Row | 'file' | 'portal'>();
  const { data, error, reload } = useLoad<Match>(`gst-match?${month ? `month=${month}` : ''}${forGstin(gstin)}`);
  const edit = can('purchases.gst.edit');
  const own = data?.gstin ?? data?.gstins[0]?.gstin;
  const direct = useLoad<Portal>(edit && own ? `gst-portal?gstin=${own}` : null);
  const add = edit && <>{direct.data?.ready && <button onClick={() => setOpen('portal')}>Fetch from the GST portal</button>}
    <button className="primary" onClick={() => setOpen('file')}>Add the portal's file</button></>;
  const file = open === 'file' && <AddFile onClose={() => setOpen(undefined)} onSaved={(added) => { setOpen(undefined); setMonth(added.month); if (data!.gstins.length > 1) setGstin(added.gstin); reload(); }} />;
  const fetching = open === 'portal' && direct.data && <FetchList gstin={own!} now={direct.data} onClose={() => setOpen(undefined)} onSignedIn={direct.reload}
    onSaved={(added) => { setOpen(undefined); setMonth(added.month); reload(); }} />;
  if (!data) return <Page title="Match with GST portal"><Loading error={error} /></Page>;
  if (!data.month) {
    return (
      <Page title="Match with GST portal" actions={add}>
        <div className="filters"><GstinPick data={data} onChange={setGstin} /></div>
        <div className="card narrow">
          <p>GST on a supplier's bill can be claimed only when the supplier has reported that bill. Here you compare your purchases with GSTR-2B, the portal's list of reported bills.</p>
          <HowTo />
        </div>
        {file}{fetching}
      </Page>
    );
  }
  const rows = data.rows.filter((row) => row.place === place);
  const count = (one: Place | 'missing') => (one === 'missing' ? data.missing.length : data.rows.filter((row) => row.place === one).length);
  return (
    <Page title="Match with GST portal" actions={add}>
      <div className="filters">
        <Pick label="Month" value={data.month} onChange={setMonth} options={data.months.map((one) => [one, monthName(one)])} />
        <GstinPick data={data} onChange={(one) => { setGstin(one); setMonth(undefined); }} />
      </div>
      <div className="tiles">
        <Tile label="GST that can be claimed">{rupees(data.sums.claim)}</Tile>
        <Tile label="GST to check">{rupees(data.sums.check)}</Tile>
        <Tile label="GST not on the portal yet">{rupees(data.missing_tax)}</Tile>
      </div>
      {data.last_chance && <div className="warning">{data.last_chance.bills} bills of last year are not on the portal. Their GST of {rupees(data.last_chance.tax)} is lost unless the suppliers report them, and you claim it, by {day(data.last_chance.until)}.</div>}
      <p className="quiet">From the file of {data.files.map((one) => `${one.made_on}, added by ${one.by} on ${when(one.at)}`).join('; and of ')}. Your choices here are your own list.
        Accept, reject or keep each bill pending on the GST portal too, and let your accountant check the claim.</p>
      <div className="segments" role="group" aria-label="Show">{PLACES.map(([one, label]) => (
        <button key={one} aria-pressed={one === place} onClick={() => setPlace(one)}>{label} ({count(one)})</button>
      ))}</div>
      {place === 'missing' ? <>
        <p className="quiet">You entered these bills, but no supplier has reported them up to {monthName(data.month)}. Ask the supplier to report them. Until then this GST cannot be claimed.</p>
        {bySupplier(data.missing).map(([gstin, bills]) => bills[0].phone && <button key={gstin} onClick={() => whatsapp(bills[0].phone!, [`Dear ${bills[0].party_name}, these bills to ${me.business} are not in our GSTR-2B:`,
          ...bills.map((one) => `${one.supplier_ref}, ${day(one.day)}, GST ${rupees(taxOf(one))}`), 'Please report them in your GSTR-1. Thank you.'].join('\n'))}>Ask {bills[0].party_name} on WhatsApp ({bills.length})</button>)}
        <Table rows={data.missing} rowKey={(row) => row.id} name={`Not on the portal ${data.month}`} total empty="Every purchase with GST is on the portal." columns={OURS} />
      </> : (
        <Table rows={rows} rowKey={(row) => row.key} onRow={setOpen} name={`GST match ${data.month}`} total empty="Nothing here for this month." columns={[
          { title: 'Supplier', get: (row) => row.supplier || row.gstin },
          { title: 'GSTIN', get: (row) => row.gstin },
          { title: 'Number', get: (row) => row.number, show: (row) => <>{row.number}{row.kind !== 'bill' && <small>{KINDS[row.kind]}</small>}</> },
          { title: 'Date', get: (row) => row.day, kind: 'day' },
          { title: 'Before GST', get: (row) => signed(row, row.taxable), kind: 'money' },
          { title: 'GST', get: (row) => signed(row, taxOf(row)), kind: 'money' },
          { title: 'With your books', get: (row) => STATES[row.state][0], show: (row) => <><Tag tone={STATES[row.state][1]}>{STATES[row.state][0]}</Tag>
            {row.state === 'differs' && <small>You entered {rupees(taxOf(row.ours!))} GST</small>}
            {place === 'cannot' && <small>{row.reverse ? 'The shop pays this GST itself (reverse charge)' : row.reason || 'The portal says it cannot be claimed'}</small>}</> },
          { title: 'Decision', get: (row) => (row.choice.choice === 'open' ? '' : CHOICES.find(([one]) => one === row.choice.choice)![1]) },
        ]} />
      )}
      {file}{fetching}
      {open && open !== 'file' && open !== 'portal' && <Compare gstin={data.gstin} row={open} edit={edit} unmatched={data.unmatched} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

const bySupplier = (rows: Ours[]) => Object.entries(rows.reduce<Record<string, Ours[]>>((all, row) => { (all[row.party_gstin] ??= []).push(row); return all; }, {}));

const OURS: Column<Ours>[] = [
  { title: 'Supplier', get: (row) => row.party_name }, { title: 'GSTIN', get: (row) => row.party_gstin },
  { title: "Supplier's bill", get: (row) => row.supplier_ref }, { title: 'Date', get: (row) => row.day, kind: 'day' },
  { title: 'Entered as', get: (row) => row.number },
  { title: 'Before GST', get: (row) => row.taxable, kind: 'money' }, { title: 'GST', get: taxOf, kind: 'money' },
];

const HowTo = () => (
  <ol>
    <li>Sign in at gst.gov.in. Open Services, Returns, Returns Dashboard.</li>
    <li>Choose the month and press Search. A month's list is ready on the 14th of the next month.</li>
    <li>Under GSTR-2B press Download, and then “Generate JSON file to download”.</li>
    <li>Choose that file here.</li>
  </ol>
);

function AddFile({ onSaved, onClose }: { onSaved: (added: { month: string; gstin: string }) => void; onClose: () => void }) {
  const [file, setFile] = useState<File>();
  const [more, setMore] = useState(false);
  const { busy, error, run } = useAction();
  return (
    <Dialog title="Add the portal's file" onClose={onClose}>
      <HowTo />
      <input type="file" accept=".json" aria-label="File" onChange={(event) => setFile(event.target.files?.[0])} />
      <label className="check"><input type="checkbox" checked={more} onChange={(event) => setMore(event.target.checked)} /> The portal gave several files, and this is one more of them</label>
      <p className="quiet">Otherwise this file replaces an earlier one of the same month. Your decisions stay.</p>
      <Problem text={error} />
      <div className="actions end">
        <button onClick={onClose}>Cancel</button>
        <button className="primary" disabled={busy || !file} onClick={() => void run(async () => {
          onSaved(await request<{ month: string; gstin: string }>('POST', `gst-match/files?add=${more}`, file));
        })}>{busy ? 'Comparing…' : 'Compare'}</button>
      </div>
    </Dialog>
  );
}

interface Portal { ready: boolean; username: string; open_until: string | null }

/** Takes the list from the portal. It wants a code from the registered phone every few hours. */
function FetchList({ gstin, now, onSignedIn, onSaved, onClose }: { gstin: string; now: Portal; onSignedIn: () => void; onSaved: (added: { month: string }) => void; onClose: () => void }) {
  const [step, setStep] = useState<'ask' | 'code' | 'fetch'>(now.open_until ? 'fetch' : 'ask');
  const [username, setUsername] = useState(now.username);
  const [code, setCode] = useState('');
  const [month, setMonth] = useState(lastMonth().start.slice(0, 7));
  return (
    <Dialog title="Fetch from the GST portal" onClose={onClose}>
      {step === 'ask' && <Form label="Send me a code" onCancel={onClose} save={async () => { await post('gst-portal/code', { gstin, username }); setStep('code'); }}>
        <p>The portal sends a code to the phone and email that are registered for {gstin}. This only reads the list of your purchases. Nothing is filed.</p>
        <p className="quiet">The first time, allow it on the portal: My Profile, Manage API Access, Enable.</p>
        <Text label="Your username on the GST portal" value={username} onChange={setUsername} required maxLength={80} autoComplete="off" />
      </Form>}
      {step === 'code' && <Form label="Connect" onCancel={onClose} save={async () => { await post('gst-portal/sign-in', { gstin, code }); setCode(''); onSignedIn(); setStep('fetch'); }}>
        <Text label="Code from the portal" value={code} onChange={setCode} required pattern="[0-9]{4,8}" inputMode="numeric" autoComplete="one-time-code" autoFocus />
        <button type="button" className="plain link" onClick={() => setStep('ask')}>Send another code</button>
      </Form>}
      {step === 'fetch' && <Form label="Fetch the list" onCancel={onClose} save={async () => onSaved(await post<{ month: string }>('gst-portal/fetch', { gstin, month }))}>
        <Text label="Month" type="month" value={month} onChange={setMonth} max={lastMonth().start.slice(0, 7)} required hint="A month's list is ready on the 14th of the next month" />
        <p className="quiet">It replaces an earlier list of the same month. Your decisions stay.</p>
        <button type="button" className="plain link" onClick={() => setStep('ask')}>Ask for a new code</button>
      </Form>}
    </Dialog>
  );
}

/** One bill of the portal next to the shop's own, and what to do with it. */
function Compare({ gstin, row, edit, unmatched, onSaved, onClose }: { gstin: string | null; row: Row; edit: boolean; unmatched: Ours[]; onSaved: () => void; onClose: () => void }) {
  const [choice, setChoice] = useState<Choice>(row.choice.choice);
  const [note, setNote] = useState(row.choice.note);
  const fits = [...(row.ours ? [row.ours] : []), ...unmatched.filter((one) => one.party_gstin === row.gstin && FITS[row.kind].includes(one.kind))];
  const [chosen, setChosen] = useState(row.ours?.id ?? '');
  const ours = fits.find((one) => one.id === chosen);
  const line = (label: string, portal: string, own?: string) => (
    <tr key={label}><td>{label}</td><td className="number">{portal}</td><td className="number">{ours ? own : ''}</td><td>{ours && portal !== own && <Tag tone="warn">Differs</Tag>}</td></tr>
  );
  const money = (label: string, part: keyof Sums) => line(label, rupees(row[part]), rupees(ours?.[part]));
  const table = (
    <div className="table-box"><table>
      <thead><tr><th /><th className="number">On the portal</th><th className="number">In your books</th><th /></tr></thead>
      <tbody>
        {line('Number', row.number, (row.kind === 'bill' && ours?.supplier_ref) || ours?.number)}
        {line('Date', day(row.day), ours && day(ours.day))}
        {money('Before GST', 'taxable')}{money('CGST', 'cgst')}{money('SGST', 'sgst')}{money('IGST', 'igst')}{money('Total', 'total')}
      </tbody>
    </table></div>
  );
  const title = `${KINDS[row.kind]} ${row.number}, ${row.supplier || row.gstin}`;
  if (!edit) return <Dialog title={title} onClose={onClose} wide>{table}</Dialog>;
  return (
    <Dialog title={title} onClose={onClose} wide>
      <Form onCancel={onClose} save={async () => {
        // A match the computer found stays its own finding until someone accepts it.
        const own = chosen && (choice === 'accept' || row.matched_by === 'person' || chosen !== row.ours?.id) ? chosen : null;
        await post(`gst-match/choices?${forGstin(gstin)}`, [{ key: row.key, choice, document_id: own, note }]);
        onSaved();
      }}>
        {table}
        {!fits.length && <p>There is no {KINDS[row.kind].toLowerCase()} left from this supplier in your books. {row.kind === 'bill' && <>If the goods came, <a href="#/new-purchase">add the supplier's bill</a>. If not, reject it.</>}</p>}
        {fits.length > 0 && <Pick label="Which entry in your books is it?" value={chosen} onChange={setChosen}
          options={[...(row.ours ? [] : [['', 'None of these'] as [string, string]]), ...fits.map((one): [string, string] => [one.id, `${one.supplier_ref || one.number}, ${day(one.day)}, ${rupees(one.total)}`])]} />}
        <Field label="Decision"><div className="segments wide" role="group" aria-label="Decision">{CHOICES.map(([one, label]) => (
          <button key={one} type="button" aria-pressed={one === choice} onClick={() => setChoice(one)}>{label}</button>
        ))}</div></Field>
        <Text label="Note" value={note} onChange={setNote} maxLength={300} placeholder="Called the supplier on Monday" />
        {row.choice.by && <small>Last changed by {row.choice.by} on {when(row.choice.at!)}</small>}
      </Form>
    </Dialog>
  );
}
