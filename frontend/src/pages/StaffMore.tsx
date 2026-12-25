// Asking for leave, coming and going, papers and things of staff, and the final payment.
import { useState } from 'react';
import { patch, post, remove } from '../api';
import { day, isoDay, rupees, when } from '../format';
import { Amount, Form, Loading, Pick, Problem, Table, Tag, Text, useAction, useLoad, Dialog } from '../ui';

interface Asked { id: string; first: string; last: string; half: boolean; reason: string; approved: boolean | null }
interface Request extends Asked { name: string; store: string; leave_left: number; answered_by: string | null }
const dates = (one: Asked) => (one.first === one.last ? `${day(one.first)}${one.half ? ', half a day' : ''}` : `${day(one.first)} to ${day(one.last)}`);
const Answer = ({ one }: { one: Asked }) => (one.approved === null ? <Tag>Waiting</Tag> : one.approved ? <Tag tone="good">Yes</Tag> : <Tag tone="warn">No</Tag>);

export function LeaveRequests({ edit }: { edit: boolean }) {
  const { data, error, reload } = useLoad<Request[]>('leave-requests');
  const { busy, error: problem, run } = useAction();
  const answer = (one: Request, approved: boolean) => run(async () => { await post(`leave-requests/${one.id}/answer`, { approved }); reload(); });
  if (!data) return <Loading error={error} />;
  return <>
    <p>Staff ask on their phone, under “My pay”. A yes marks the days as leave.</p>
    <Problem text={problem} />
    <Table rows={data} rowKey={(row) => row.id} empty="Nobody asked for leave." columns={[
      { title: 'Name', get: (row) => row.name }, { title: 'Days', get: dates }, { title: 'Reason', get: (row) => row.reason },
      { title: 'Leave left', get: (row) => row.leave_left / 2, kind: 'count' },
      { title: 'Answer', get: (row) => String(row.approved), show: (row) => (row.approved === null && edit
        ? <span className="actions"><button disabled={busy} onClick={() => void answer(row, false)}>No</button><button className="primary" disabled={busy} onClick={() => void answer(row, true)}>Yes</button></span>
        : <Answer one={row} />) },
    ]} />
  </>;
}

export interface MyTime { leave_left: number; leave: Asked[]; clock: { id: string; at: string; going: boolean }[] }

export function MyLeave({ data, onChanged }: { data: MyTime; onChanged: () => void }) {
  const [asking, setAsking] = useState(false);
  const [id, setId] = useState(() => crypto.randomUUID());
  const [press, setPress] = useState(() => crypto.randomUUID());
  const [first, setFirst] = useState(isoDay);
  const [last, setLast] = useState(isoDay);
  const [half, setHalf] = useState(false);
  const [reason, setReason] = useState('');
  const { busy, error, run } = useAction();
  const here = data.clock.length > 0 && !data.clock.at(-1)!.going;
  return <>
    <h2>Today</h2>
    <p>{data.clock.map((one) => `${one.going ? 'Went' : 'Came'}: ${when(one.at)}`).join(', ') || 'Tell the shop when you come and when you go.'}</p>
    <div className="actions">
      <button className="primary" disabled={busy} onClick={() => void run(async () => { await post('me/clock', { id: press, going: here }); setPress(crypto.randomUUID()); onChanged(); })}>{here ? 'I am going' : 'I am here'}</button>
      <button onClick={() => setAsking(true)}>Ask for leave</button>
    </div>
    <Problem text={error} />
    {data.leave.length > 0 && <Table rows={data.leave} rowKey={(row) => row.id} columns={[
      { title: 'Leave', get: dates }, { title: 'Reason', get: (row) => row.reason }, { title: 'Answer', get: (row) => String(row.approved), show: (row) => <Answer one={row} /> },
      { title: ' ', get: () => '', show: (row) => row.approved === null && <button className="plain link" disabled={busy} onClick={() => void run(async () => { await remove(`me/leave/${row.id}`); onChanged(); })}>Take back</button> },
    ]} />}
    {asking && <Dialog title="Ask for leave" onClose={() => setAsking(false)}>
      <Form label="Ask" onCancel={() => setAsking(false)} save={async () => {
        await post('me/leave', { id, first, last: half ? first : last, half, reason });
        setId(crypto.randomUUID()); setAsking(false); onChanged();
      }}>
        <div className="two"><Text label="First day" type="date" value={first} onChange={(value) => { setFirst(value); if (last < value) setLast(value); }} required />
          {!half && <Text label="Last day" type="date" value={last} onChange={setLast} min={first} required />}</div>
        <label className="check"><input type="checkbox" checked={half} onChange={(event) => setHalf(event.target.checked)} /> Only half a day</label>
        <Text label="Reason" value={reason} onChange={setReason} maxLength={300} hint="No need to write about your health" />
      </Form></Dialog>}
  </>;
}

interface Thing { id: string; kind: 'paper' | 'thing'; name: string; number: string; until: string | null; back_on: string | null }

export function ThingsDialog({ person, edit, onClose }: { person: { id: string; name: string }; edit: boolean; onClose: () => void }) {
  const { data, error, reload } = useLoad<Thing[]>(`employees/${person.id}/things`);
  const fresh = () => ({ id: crypto.randomUUID() as string, kind: 'thing', name: '', number: '', until: '' });
  const [form, setForm] = useState(fresh);
  const { error: problem, run } = useAction();
  const change = (work: () => Promise<unknown>) => void run(async () => { await work(); reload(); });
  return <Dialog title={`Papers and things, ${person.name}`} onClose={onClose}>
    <p>Things of the shop that they have, such as keys. And papers that end, such as a driving licence: the page of the day warns 60 days before.</p>
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} empty="Nothing yet." columns={[
      { title: 'Name', get: (row) => row.name, show: (row) => <>{row.name}<small>{row.number}</small></> },
      { title: 'Valid until', get: (row) => row.until, kind: 'day' },
      { title: ' ', get: () => '', show: (row) => row.kind === 'thing' && (row.back_on ? <Tag tone="good">Came back on {day(row.back_on)}</Tag>
        : edit && <button className="plain link" onClick={() => change(() => patch(`staff-things/${row.id}`, { back_on: isoDay() }))}>Came back</button>) },
      { title: '  ', get: () => '', show: (row) => edit && <button className="plain" aria-label={`Remove ${row.name}`} onClick={() => change(() => remove(`staff-things/${row.id}`))}>✕</button> },
    ]} />}
    <Problem text={problem} />
    {edit && <Form label="Add" save={async () => { await post(`employees/${person.id}/things`, { ...form, until: form.kind === 'paper' ? form.until || null : null }); setForm(fresh()); reload(); }}>
      <div className="two"><Pick label="What" value={form.kind} onChange={(kind) => setForm({ ...form, kind })} options={[['thing', 'A thing of the shop'], ['paper', 'A paper that ends']]} />
        <Text label="Name" value={form.name} onChange={(name) => setForm({ ...form, name })} required maxLength={120} placeholder={form.kind === 'thing' ? 'Key of the shop' : 'Driving licence'} /></div>
      <div className="two"><Text label="Number" value={form.number} onChange={(number) => setForm({ ...form, number })} maxLength={60} />
        {form.kind === 'paper' && <Text label="Valid until" type="date" value={form.until} onChange={(until) => setForm({ ...form, until })} required />}</div>
    </Form>}
  </Dialog>;
}

interface Leaving { left_on: string; leave_left: number; leave_pay: number; years: number; gratuity: number; advance: number; noted: { note: string; amount: number }[]; things: string[] }

export function LeavingDialog({ person, edit, onClose }: { person: { id: string; name: string }; edit: boolean; onClose: () => void }) {
  const { data, error, reload } = useLoad<Leaving>(`employees/${person.id}/leaving`);
  return <Dialog title={`Final payment of ${person.name}`} onClose={onClose}>{!data ? <Loading error={error} /> : <>
    <dl className="facts"><dt>Last day of work</dt><dd>{day(data.left_on)}</dd><dt>Paid leave left</dt><dd>{data.leave_left / 2}</dd>
      <dt>Years for gratuity</dt><dd>{data.years || 'Under 5 years, so none'}</dd>
      <dt>Advance still open</dt><dd>{rupees(data.advance)}<small>The last payslip takes all of it back</small></dd></dl>
    {data.things.length > 0 && <div className="warning">Still has: {data.things.join(', ')}. Take the things back, or take off what they cost under “Bonus or deduction”.</div>}
    {data.noted.length > 0 ? <><p>Added to the last payslip:</p><ul className="plain-list">{data.noted.map((one) => <li key={one.note}><span>{one.note}</span><b>{rupees(one.amount)}</b></li>)}</ul></>
      : edit && <LeavingForm id={person.id} data={data} onSaved={reload} />}
    <p className="quiet">Unused leave counts at a 26th of the monthly salary for each day. Gratuity is 15 days of basic pay for each year, from 5 years on. Your contract and your state may ask for something else: ask your accountant. Then make the last payslip under “Salaries”.</p>
  </>}</Dialog>;
}

function LeavingForm({ id, data, onSaved }: { id: string; data: Leaving; onSaved: () => void }) {
  const [ids] = useState(() => [crypto.randomUUID(), crypto.randomUUID()]);
  const [leave, setLeave] = useState<number | null>(data.leave_pay || null);
  const [gratuity, setGratuity] = useState<number | null>(data.gratuity || null);
  return <Form label="Add to the last payslip" disabled={!leave && !gratuity} save={async () => {
    for (const [place, amount, note] of [[0, leave, 'Unused leave'], [1, gratuity, 'Gratuity']] as const)
      if (amount) await post('staff-extras', { id: ids[place], employee_ids: [id], day: data.left_on, amount, note, kind: 'leaving' });
    onSaved();
  }}>
    <div className="two"><Amount label="For unused leave" value={leave} onChange={setLeave} /><Amount label="Gratuity" value={gratuity} onChange={setGratuity} /></div>
  </Form>;
}
