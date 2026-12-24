import { useState } from 'react';
import { post, remove } from '../api';
import { day, isoDay } from '../format';
import { Messages, QUESTION_STATES, type Message } from '../pages/Admin';
import { Confirm, Dialog, Field, Form, Loading, Page, Problem, Table, Tag, useAction, useLoad, useMe } from '../ui';

interface Question { id: string; number: number; subject: string; state: 'open' | 'answered' | 'closed'; created_at: string; changed_at: string; by: string; shop: string; shop_id: string; privacy: boolean; answer_by: string }

export function QuestionTable({ path }: { path: string }) {
  const { data, error, reload } = useLoad<Question[]>(path);
  const [open, setOpen] = useState<string>();
  return <>{!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} empty="No questions." columns={[
    { title: 'Question', get: (row) => row.subject, show: (row) => <>{row.subject} {row.privacy && <Tag tone="warn">Personal data</Tag>}</> }, { title: 'No.', get: (row) => row.number }, { title: 'Shop', get: (row) => row.shop }, { title: 'By', get: (row) => row.by },
    { title: 'State', get: (row) => QUESTION_STATES[row.state], show: (row) => <Tag tone={row.state === 'open' ? 'warn' : row.state === 'answered' ? 'good' : ''}>{QUESTION_STATES[row.state]}</Tag> },
    { title: 'Last message', get: (row) => row.changed_at, kind: 'time' },
  ]} />}{open && <Reply id={open} onClose={() => { setOpen(undefined); reload(); }} />}</>;
}

export function QuestionsPage() {
  const [all, setAll] = useState(false);
  return <Page title="Questions">
    <label className="check all"><input type="checkbox" checked={all} onChange={(event) => setAll(event.target.checked)} /> Also answered and closed ones</label>
    <QuestionTable path={`questions?state=${all ? 'all' : 'open'}`} />
  </Page>;
}

function Reply({ id, onClose }: { id: string; onClose: () => void }) {
  const { can } = useMe();
  const { data, error } = useLoad<Question & { contact_phone: string; messages: Message[] }>(`questions/${id}`);
  const [text, setText] = useState('');
  const closing = useAction();
  return <Dialog title={data?.subject ?? 'Question'} onClose={onClose}>
    {!data ? <Loading error={error} /> : <>
      <p>{data.by} at <a href={`#/shop?${data.shop_id}`} onClick={onClose}>{data.shop}</a>{data.contact_phone && `, ${data.contact_phone}`}</p>
      {data.privacy && <div className="warning">This is about the person’s own data. The law asks for an answer by {day(data.answer_by)}.</div>}
      <Messages messages={data.messages} team />
      {can('support.questions.edit') && <>
        <Form label="Send answer" save={async () => { await post(`questions/${id}`, { text }); onClose(); }}>
          <Field label="Answer" hint="The shop sees it as from “RetailersWish support”"><textarea rows={4} maxLength={4000} required value={text} onChange={(event) => setText(event.target.value)} /></Field></Form>
        <Problem text={closing.error} />
        {data.state !== 'closed' && <button className="plain link" disabled={closing.busy} onClick={() => void closing.run(async () => { await post(`questions/${id}/close`); onClose(); })}>Close without an answer</button>}
      </>}
    </>}
  </Dialog>;
}

// ---- Errors ----

interface Fault { kind: string; source: 'server' | 'screen' | 'panel'; place: string; message: string; last: string; first: string; times: number; shops: number; solved: boolean }
const SOURCES = { server: 'Server', screen: 'Screen', panel: 'This panel' };

export function ProblemsPage() {
  const { can } = useMe();
  const [solved, setSolved] = useState(false);
  const [reference, setReference] = useState('');
  const { data, error, reload } = useLoad<Fault[]>(`problems?solved=${solved}&reference=${encodeURIComponent(reference)}`);
  const [open, setOpen] = useState<Fault>();
  return <Page title="Errors">
    <p className="quiet">These came in by themselves when something broke. They are kept for a year. A solved one comes back when it happens again.</p>
    <div className="filters"><input type="search" aria-label="Reference" placeholder="Reference that the person saw, such as 3F9A1C" value={reference} onChange={(event) => setReference(event.target.value.trim())} />
      <label className="check"><input type="checkbox" checked={solved} onChange={(event) => setSolved(event.target.checked)} /> Solved ones</label></div>
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.kind} onRow={setOpen} empty="Nothing went wrong." columns={[
      { title: 'What', get: (row) => row.message.slice(0, 160) }, { title: 'Where', get: (row) => `${SOURCES[row.source]}: ${row.place}` },
      { title: 'Times', get: (row) => row.times, kind: 'count' }, { title: 'Shops', get: (row) => row.shops, kind: 'count' },
      { title: 'First', get: (row) => row.first, kind: 'time' }, { title: 'Latest', get: (row) => row.last, kind: 'time' },
    ]} />}
    {open && <FaultDialog fault={open} edit={can('support.problems.edit')} onClose={() => { setOpen(undefined); reload(); }} />}
  </Page>;
}

function FaultDialog({ fault, edit, onClose }: { fault: Fault; edit: boolean; onClose: () => void }) {
  const { data, error } = useLoad<{ id: number; at: string; reference: string; place: string; details: string; shop: string | null; person: string | null }[]>(`problems/${fault.kind}`);
  const solving = useAction();
  return <Dialog title="Error" onClose={onClose} wide>
    <p><b>{fault.message}</b></p>
    {!data ? <Loading error={error} /> : <>
      <pre className="trace">{data[0]?.details}</pre>
      <Table rows={data} rowKey={(row) => String(row.id)} columns={[{ title: 'Time', get: (row) => row.at, kind: 'time' }, { title: 'Reference', get: (row) => row.reference },
        { title: 'Where', get: (row) => row.place }, { title: 'Shop', get: (row) => row.shop }, { title: 'Person', get: (row) => row.person }]} />
      <Problem text={solving.error} />
      {edit && !fault.solved && <div className="actions end"><button className="primary" disabled={solving.busy} onClick={() => void solving.run(async () => { await post(`problems/${fault.kind}/solve`); onClose(); })}>Mark as solved</button></div>}
    </>}
  </Dialog>;
}

// ---- Announcements ----

interface Announcement { id: string; text: string; starts_at: string; ends_at: string }

export function AnnouncementsPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Announcement[]>('announcements');
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Announcement>();
  const edit = can('support.announcements.edit');
  const now = new Date().toISOString();
  const state = (row: Announcement) => (Date.parse(row.ends_at) < Date.parse(now) ? 'Over' : Date.parse(row.starts_at) > Date.parse(now) ? 'Later' : 'Showing');
  return <Page title="Announcements" actions={edit && <button className="primary" onClick={() => setAdding(true)}>Add announcement</button>}>
    <p className="quiet">Everyone in every shop sees these at the top of the page. An open counter shows a new one within half an hour.</p>
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} empty="No announcements yet." columns={[
      { title: 'Text', get: (row) => row.text }, { title: 'State', get: state, show: (row) => <Tag tone={state(row) === 'Showing' ? 'good' : ''}>{state(row)}</Tag> },
      { title: 'From', get: (row) => row.starts_at, kind: 'time' }, { title: 'Until', get: (row) => row.ends_at, kind: 'time' },
      ...(edit ? [{ title: '', get: () => '', show: (row: Announcement) => <button onClick={() => setRemoving(row)}>Remove</button> }] : []),
    ]} />}
    {adding && <Add onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} />}
    {removing && <Confirm title="Remove this announcement?" label="Remove" text={removing.text} onClose={() => setRemoving(undefined)} action={async () => { await remove(`announcements/${removing.id}`); setRemoving(undefined); reload(); }} />}
  </Page>;
}

function Add({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [text, setText] = useState('');
  const [start, setStart] = useState(() => new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 16));
  const [end, setEnd] = useState(`${isoDay(1)}T09:00`);
  const india = (local: string) => `${local}:00+05:30`;
  return <Dialog title="Add announcement" onClose={onClose}><Form label="Show to every shop" onCancel={onClose} save={async () => {
    await post('announcements', { text, starts_at: india(start), ends_at: india(end) });
    onSaved();
  }}>
    <Field label="Text"><textarea rows={3} maxLength={300} required autoFocus value={text} placeholder="RetailersWish is down for maintenance on Sunday from 2:00 to 3:00. Counters keep billing." onChange={(event) => setText(event.target.value)} /></Field>
    <div className="two"><Field label="From (India time)"><input type="datetime-local" required value={start} onChange={(event) => setStart(event.target.value)} /></Field>
      <Field label="Until (India time)"><input type="datetime-local" required value={end} onChange={(event) => setEnd(event.target.value)} /></Field></div>
  </Form></Dialog>;
}

