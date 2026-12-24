// Data breaches: what to write down, who has to be told and by when. The shops and the
// service's own panel use the same page.
import { useEffect, useState, type ReactNode } from 'react';
import { post, put } from '../api';
import { when } from '../format';
import { boardText, peopleText, type Breach, type Contact } from '../notices';
import { Dialog, Field, Form, Loading, Page, Table, Tag, Text, useLoad } from '../ui';

export interface SavedBreach extends Breach { id: string; from_service: boolean; report_by: string }
/** India time, as an input of the type datetime-local wants it. */
const local = (iso: string) => new Date(Date.parse(iso) + 330 * 60_000).toISOString().slice(0, 16);
const india = (text: string) => (text ? `${text}:00+05:30` : null);
const now = () => new Date().toISOString();
const EMPTY: Breach = {
  title: '', found_at: '', happened: '', what: '', extent: '', consequences: '', measures: '', advice: '', cause: '', remedy: '',
  board_told_at: null, board_report_at: null, people_told_at: null, people_told_how: '', closed_at: null,
};

/** What is left of the 72 hours. */
export function hoursLeft(reportBy: string, at = Date.now()): string {
  const minutes = Math.floor((Date.parse(reportBy) - at) / 60_000);
  if (minutes < 0) return 'Late';
  return minutes < 60 ? `${minutes} min left` : `${Math.floor(minutes / 60)} hours left`;
}

export function StepTag({ row }: { row: SavedBreach }) {
  if (row.closed_at) return <Tag tone="good">Closed</Tag>;
  if (row.board_report_at) return <Tag tone={row.people_told_at ? '' : 'warn'}>{row.people_told_at ? 'Reported' : 'Tell the people'}</Tag>;
  return <Tag tone="warn">{hoursLeft(row.report_by)}</Tag>;
}

export function BreachesPage({ name, contact, edit, extra, columns = [] }: {
  name: string; contact: Contact; edit: boolean; extra?: (row: SavedBreach, reload: () => void) => ReactNode;
  columns?: { title: string; get: (row: SavedBreach) => string | number | null }[];
}) {
  const { data, error, reload } = useLoad<SavedBreach[]>('breaches');
  const [open, setOpen] = useState<string | 'new'>();
  const [, tick] = useState(0);
  useEffect(() => { const timer = setInterval(() => tick((n) => n + 1), 60_000); return () => clearInterval(timer); }, []);
  const row = data?.find((one) => one.id === open);
  return <Page title="Data breaches" actions={edit && <button className="primary" onClick={() => setOpen('new')}>Write down a breach</button>}>
    <p className="quiet">A lost phone, a stolen password, a list sent to the wrong person: if personal data was lost, changed or seen by someone who should not see it, it belongs here. The law asks you to tell the Data Protection Board and the people affected without delay, however small it is, and to send the Board a full report within 72 hours.</p>
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(one) => one.id} onRow={(one) => setOpen(one.id)} empty="No breaches. Good." columns={[
      { title: 'What', get: (one) => one.title, show: (one) => <>{one.title}{one.from_service && <small>From RetailersWish</small>}</> },
      { title: 'Found out', get: (one) => one.found_at, kind: 'time' }, { title: 'Full report by', get: (one) => one.report_by, kind: 'time' },
      ...columns,
      { title: 'State', get: (one) => (one.closed_at ? 'Closed' : 'Open'), show: (one) => <StepTag row={one} /> },
    ]} />}
    {(open === 'new' || row) && <BreachDialog key={open} row={row} name={name} contact={contact} edit={edit} extra={row && extra?.(row, reload)}
      onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} />}
  </Page>;
}

const PARTS: [keyof Breach, string, string][] = [
  ['what', 'What happened, and which data', 'A phone that was signed in to the customer list was stolen: names, phones and dues'],
  ['happened', 'When and where', 'On 12 December around 8 pm, near the bus stand'],
  ['extent', 'How many people and records', 'About 400 customers'],
  ['consequences', 'What it can mean for them', 'Someone may call and pretend to be the shop'],
  ['measures', 'What you did to limit the harm', 'Signed the phone out and changed the password'],
  ['advice', 'What people can do themselves', 'Do not pay anyone who calls in our name. Ask in the shop.'],
  ['cause', 'What led to it', 'The phone had no screen lock'],
  ['remedy', 'Who caused it, if known, and how you prevent it from now on', 'Every phone has a lock, and only two people see the list'],
];

function BreachDialog({ row, name, contact, edit, extra, onClose, onSaved }: {
  row?: SavedBreach; name: string; contact: Contact; edit: boolean; extra?: ReactNode; onClose: () => void; onSaved: () => void;
}) {
  const [form, setForm] = useState<Breach>(() => {
    if (!row) return { ...EMPTY, found_at: now() };
    return Object.fromEntries(Object.keys(EMPTY).map((key) => [key, row[key as keyof Breach]])) as unknown as Breach;
  });
  const [text, setText] = useState<string>();
  const set = (part: Partial<Breach>) => setForm((old) => ({ ...old, ...part }));
  const time = (key: 'board_told_at' | 'board_report_at' | 'people_told_at', label: string) => (
    <Field label={label}><input type="datetime-local" value={form[key] ? local(form[key]) : ''} onChange={(event) => set({ [key]: india(event.target.value) })} /></Field>);
  const texts: [string, () => string][] = [
    ['First message to the Board', () => boardText(form, name, contact, when, false)],
    ['Full report to the Board', () => boardText(form, name, contact, when, true)],
    ['Message to the people', () => peopleText(form, name, contact)],
  ];
  const fields = <fieldset disabled={!edit}>
    <Text label="Short name" value={form.title} onChange={(title) => set({ title })} required maxLength={120} autoFocus={!row} placeholder="Stolen phone" />
    <Field label="When you found out (India time)" hint="The 72 hours start here"><input type="datetime-local" required value={form.found_at ? local(form.found_at) : ''} onChange={(event) => event.target.value && set({ found_at: india(event.target.value)! })} /></Field>
    {PARTS.map(([key, label, example]) => <Field key={key} label={label}><textarea rows={2} maxLength={4000} placeholder={example} value={form[key] ?? ''} onChange={(event) => set({ [key]: event.target.value })} /></Field>)}
    <h3>Telling them</h3>
    <div className="actions">{texts.map(([label, make]) => <button key={label} type="button" onClick={() => setText(make())}>{label}</button>)}</div>
    {time('board_told_at', 'Told the Board first on')}
    {time('board_report_at', 'Sent the full report on')}
    {time('people_told_at', 'Told the people on')}
    <Text label="How you told them" value={form.people_told_how} onChange={(people_told_how) => set({ people_told_how })} maxLength={300} placeholder="WhatsApp to all 400" />
    <label className="check"><input type="checkbox" checked={Boolean(form.closed_at)} disabled={!form.board_report_at || !form.people_told_at} onChange={(event) => set({ closed_at: event.target.checked ? now() : null })} /> Finished: the Board has the report and the people know</label>
  </fieldset>;
  return <Dialog title={row?.title ?? 'Write down a breach'} onClose={onClose} wide>
    {row && !row.closed_at && !row.board_report_at && <div className="warning">Send the Board the full report by {when(row.report_by)}. {hoursLeft(row.report_by)}.</div>}
    {extra}
    {edit ? <Form onCancel={onClose} save={async () => { if (row) await put(`breaches/${row.id}`, form); else await post('breaches', form); onSaved(); }}>{fields}</Form> : fields}
    {text !== undefined && <TextDialog text={text} onClose={() => setText(undefined)} />}
  </Dialog>;
}

function TextDialog({ text: made, onClose }: { text: string; onClose: () => void }) {
  const [text, setText] = useState(made);
  const [copied, setCopied] = useState(false);
  return <Dialog title="Copy this text" onClose={onClose} wide>
    <p className="quiet">Check it and send it yourself. Nothing is sent from here.</p>
    <Field label="Text"><textarea rows={16} value={text} onChange={(event) => { setText(event.target.value); setCopied(false); }} /></Field>
    <div className="actions end"><button className="primary" onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true))}>{copied ? 'Copied' : 'Copy'}</button></div>
  </Dialog>;
}
