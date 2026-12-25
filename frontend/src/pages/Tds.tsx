// Income tax that the shop takes off rent, contractors and fees.
import { useEffect, useState } from 'react';
import { patch, post } from '../api';
import { percent, rupees } from '../format';
import { Amount, Dialog, Form, lastMonth, Loading, PeriodPick, Pick, Problem, query, Table, Tag, Text, useLoad } from '../ui';

export interface TdsKind { id: string; name: string; code: string; rate_bp: number; no_pan_bp: number; one_limit: number; year_limit: number; active: boolean }
interface Taken { id: string; at: string; kind: string; code: string; payee: string; pan: string; paid: number; tds: number }

// A start for the talk with the accountant: rates and limits for April 2026 to March 2027.
const USUAL: [string, string, number, number, number][] = [
  ['Rent of a shop or building', '1009', 1000, 5000000, 60000000], ['Contractor, one person or HUF', '1023', 100, 3000000, 10000000],
  ['Contractor, company or firm', '1024', 200, 3000000, 10000000], ['Commission', '1006', 200, 0, 2000000], ['Professional fees', '1027', 1000, 0, 5000000],
];

export function TdsDialog({ edit, onClose }: { edit: boolean; onClose: () => void }) {
  const [period, setPeriod] = useState(lastMonth);
  const kinds = useLoad<TdsKind[]>('tds-kinds');
  const taken = useLoad<Taken[]>(`tds?${query(period)}`);
  const [open, setOpen] = useState<TdsKind | 'new'>();
  return <Dialog title="Income tax taken off (TDS)" wide onClose={onClose}>
    <div className="warning">Not every shop has to do this. Ask your accountant whether yours does, and check the rates and limits with them each April.</div>
    <h3>Taken off</h3>
    <PeriodPick value={period} onChange={setPeriod} />
    {!taken.data ? <Loading error={taken.error} /> : <Table rows={taken.data} rowKey={(row) => row.id} name="TDS on payments" total empty="Nothing in this period." columns={[
      { title: 'Date', get: (row) => row.at, kind: 'day' }, { title: 'Paid to', get: (row) => row.payee }, { title: 'PAN', get: (row) => row.pan, show: (row) => row.pan || <Tag tone="warn">No PAN</Tag> },
      { title: 'For', get: (row) => row.kind, show: (row) => <>{row.kind}<small>{row.code}</small></> }, { title: 'Before tax', get: (row) => row.paid, kind: 'money' }, { title: 'Tax taken off', get: (row) => row.tds, kind: 'money' },
    ]} />}
    <h3>Rates and limits</h3>
    {!kinds.data ? <Loading error={kinds.error} /> : <Table rows={kinds.data} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} empty="None yet. Add what you pay, such as rent." columns={[
      { title: 'For', get: (row) => row.name, show: (row) => <>{row.name} {!row.active && <Tag>Not used</Tag>}<small>{row.code}</small></> }, { title: 'Rate', get: (row) => percent(row.rate_bp) }, { title: 'Without PAN', get: (row) => percent(row.no_pan_bp) },
      { title: 'One payment above', get: (row) => row.one_limit || null, kind: 'money' }, { title: 'A year above', get: (row) => row.year_limit || null, kind: 'money' },
    ]} />}
    {edit && <button onClick={() => setOpen('new')}>Add</button>}
    {open && <Dialog title={open === 'new' ? 'Add' : open.name} onClose={() => setOpen(undefined)}><KindForm kind={open === 'new' ? undefined : open} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); kinds.reload(); }} /></Dialog>}
  </Dialog>;
}

function KindForm({ kind, onClose, onSaved }: { kind?: TdsKind; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState<{ name: string; code: string; rate_bp: number | null; no_pan_bp: number | null; one_limit: number | null; year_limit: number | null; active: boolean }>(
    kind ?? { name: '', code: '', rate_bp: null, no_pan_bp: 2000, one_limit: null, year_limit: null, active: true });
  const [id] = useState(() => kind?.id ?? crypto.randomUUID());
  const set = (part: Partial<typeof form>) => setForm({ ...form, ...part });
  return <Form onCancel={onClose} save={async () => {
    const { active, name, code, rate_bp, no_pan_bp } = form;
    const body = { name, code, rate_bp, no_pan_bp, one_limit: form.one_limit ?? 0, year_limit: form.year_limit ?? 0 };
    await (kind ? patch(`tds-kinds/${id}`, { ...body, active }) : post('tds-kinds', { ...body, id }));
    onSaved();
  }}>
    {!kind && <Pick label="Start from" value="" onChange={(place) => { const [name, code, rate_bp, one_limit, year_limit] = USUAL[Number(place)]; set({ name, code, rate_bp, one_limit, year_limit }); }}
      options={[['', 'Choose, or type your own below'], ...USUAL.map(([name], place): [string, string] => [String(place), name])]} />}
    <div className="two"><Text label="For" value={form.name} onChange={(name) => set({ name })} required maxLength={120} /><Text label="Code for the return" value={form.code} onChange={(code) => set({ code })} maxLength={20} /></div>
    <div className="two"><Amount label="Rate %" value={form.rate_bp} onChange={(rate_bp) => set({ rate_bp })} required /><Amount label="Rate without PAN %" value={form.no_pan_bp} onChange={(no_pan_bp) => set({ no_pan_bp })} required /></div>
    <div className="two"><Amount label="When one payment is above" value={form.one_limit} onChange={(one_limit) => set({ one_limit })} hint="Empty means no such limit" /><Amount label="Or the whole year is above" value={form.year_limit} onChange={(year_limit) => set({ year_limit })} hint="Then earlier payments of the year count too" /></div>
    <p className="quiet">These are the rates and limits that we know for April 2026 to March 2027. Your accountant decides.</p>
    {kind && <label className="check"><input type="checkbox" checked={form.active} onChange={(event) => set({ active: event.target.checked })} /> In use</label>}
  </Form>;
}

export interface TdsTaken { kind_id: string; payee: string; pan: string; tds: number }

/** In the form for an expense. amount is without GST. */
export function TdsFields({ kinds, amount, payee: usual, day, onChange }: { kinds: TdsKind[]; amount: number; payee: string; day: string | null; onChange: (value: TdsTaken | null) => void }) {
  const [kind, setKind] = useState('');
  const [payee, setPayee] = useState(usual);
  const [pan, setPan] = useState('');
  const [tds, setTds] = useState<number | null>(null);
  const [found, setFound] = useState<{ tds: number; rate_bp: number; year: number }>();
  const [error, setError] = useState('');
  const name = payee || usual;
  const goodPan = /^([A-Z]{5}[0-9]{4}[A-Z])?$/.test(pan);
  useEffect(() => {
    if (!kind || !name || !amount || !goodPan) { setFound(undefined); return; }
    let current = true;
    const wait = setTimeout(() => {
      post<{ tds: number; rate_bp: number; year: number }>('tds-kinds/work-out', { kind_id: kind, payee: name, pan, amount, day }).then(
        (one) => { if (current) { setFound(one); setTds(one.tds); setError(''); } }, (problem) => { if (current) setError(problem.message); });
    }, 300);
    return () => { current = false; clearTimeout(wait); };
  }, [kind, name, pan, amount, day, goodPan]);
  useEffect(() => { onChange(kind && name && goodPan ? { kind_id: kind, payee: name, pan, tds: tds ?? 0 } : null); }, [kind, name, pan, tds, goodPan]); // eslint-disable-line react-hooks/exhaustive-deps
  return <>
    <Pick label="Income tax to take off (TDS)" value={kind} onChange={setKind} options={[['', 'None'], ...kinds.filter((one) => one.active).map((one): [string, string] => [one.id, one.name])]} />
    {kind && <>
      <div className="two"><Text label="Paid to" value={payee} onChange={setPayee} required maxLength={120} /><Text label="Their PAN" value={pan} onChange={(value) => setPan(value.toUpperCase())} maxLength={10} hint={goodPan ? 'Without it more tax is taken off' : 'A PAN is like ABCDE1234F'} /></div>
      <Amount label="Tax to take off" value={tds} onChange={setTds} />
      <Problem text={error} />
      {found && <p className="quiet">{found.tds ? `${percent(found.rate_bp)}, with ${rupees(found.year)} paid to them this year.` : `Below the limits: ${rupees(found.year)} paid to them this year.`} You pay the tax to the government by the 7th of the next month.</p>}
    </>}
  </>;
}
