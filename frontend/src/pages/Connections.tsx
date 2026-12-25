// The shop's own accounts with Razorpay, WhatsApp and the e-invoice portal.
import { useState } from 'react';
import { patch, post, put, remove } from '../api';
import { Amount, Confirm, Form, Loading, Page, Problem, Table, Tag, Text, useAction, useLoad, useMe } from '../ui';

interface Key { name: string; label: string; hint: string | null }
interface Settings { wa_language: string; wa_bill: string; wa_due: string; wa_due_days: number; wa_refill: string; wa_statement: string }
interface Data {
  services: { id: 'razorpay' | 'whatsapp' | 'einvoice'; gstin?: string; label: string; about: string; keys: Key[] }[]; messages: Settings;
  texts: Record<'bill' | 'due' | 'refill' | 'statement', string>; einvoice_ready: boolean; sent: { kind: string; sent: number; failed: number; problem: string | null }[];
}
const KINDS: Record<string, string> = { bill: 'Bills', due: 'Overdue dues', refill: 'Refill reminders', summary: 'Evening emails', statement: 'Monthly accounts' };

export function ConnectionsPage() {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Data>('connections');
  const [gone, setGone] = useState<Key>();
  const edit = can('business.connections.edit');
  return (
    <Page title="Connections">
      <p className="quiet">Everything here is optional, and works with accounts of your own. Keys are kept encrypted, and nobody can read them here again.</p>
      {!data ? <Loading error={error} /> : <>
        {data.services.map((service) => {
          const whole = service.keys.every((key) => key.hint);
          return <div className="card narrow" key={service.id + (service.gstin ?? '')}><h2>{service.label} {whole && <Tag tone="good">Set up</Tag>}</h2><p>{service.about}</p>
            {service.id === 'einvoice' && !data.einvoice_ready && <p className="quiet">This service has no link to the government yet, so for now save the file under “E-invoices” and upload it. You can enter the login already.</p>}
            {service.keys.map((key) => <KeyRow key={key.name} one={key} edit={edit} onSaved={reload} onDelete={() => setGone(key)} />)}
            {edit && whole && (service.id !== 'einvoice' || data.einvoice_ready) && <Check id={`${service.id}${service.gstin ? `?gstin=${service.gstin}` : ''}`} />}
            {service.id === 'whatsapp' && whole && <Messages key={JSON.stringify(data.messages)} now={data.messages} texts={data.texts} medical={me.medical} edit={edit} onSaved={reload} />}
          </div>;
        })}
        {data.sent.length > 0 && <><h2>Sent by itself in the last 30 days</h2><Table rows={data.sent} rowKey={(row) => row.kind} columns={[
          { title: 'What', get: (row) => KINDS[row.kind] }, { title: 'Sent', get: (row) => row.sent, kind: 'count' }, { title: 'Failed', get: (row) => row.failed || null, kind: 'count' }, { title: 'Last problem', get: (row) => row.problem }]} /></>}
      </>}
      {gone && <Confirm title={`Delete ${gone.label}?`} label="Delete" text="What uses this key stops working at once." onClose={() => setGone(undefined)}
        action={async () => { await remove(`connections/keys/${gone.name}`); setGone(undefined); reload(); }} />}
    </Page>
  );
}

function KeyRow({ one, edit, onSaved, onDelete }: { one: Key; edit: boolean; onSaved: () => void; onDelete: () => void }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState('');
  if (open) return <Form onCancel={() => setOpen(false)} save={async () => { await put(`connections/keys/${one.name}`, { value }); setValue(''); setOpen(false); onSaved(); }}>
    <Text label={one.label} value={value} onChange={setValue} required maxLength={2000} autoFocus autoComplete="off" spellCheck={false} /></Form>;
  return <div className="key-row"><b>{one.label}</b><span>{one.hint ?? <span className="quiet">Not set</span>}</span>
    {edit && <span className="actions">{one.hint && <button onClick={onDelete}>Delete</button>}<button onClick={() => setOpen(true)}>{one.hint ? 'Change' : 'Add'}</button></span>}</div>;
}

function Check({ id }: { id: string }) {
  const { busy, error, run } = useAction();
  const [found, setFound] = useState('');
  return <><button disabled={busy} onClick={() => void run(async () => { setFound(''); setFound((await post<{ found: string }>(`connections/check/${id}`)).found); })}>{busy ? 'Asking…' : 'Check it'}</button>
    {found && <p className="good" role="status">{found}</p>}<Problem text={error} /></>;
}

function Messages({ now, texts, medical, edit, onSaved }: { now: Settings; texts: Data['texts']; medical: boolean; edit: boolean; onSaved: () => void }) {
  const [form, setForm] = useState(now);
  const set = (part: Partial<Settings>) => setForm({ ...form, ...part });
  const template = (label: string, field: 'wa_bill' | 'wa_due' | 'wa_refill' | 'wa_statement', text: string, why: string) => <>
    <Text label={label} value={form[field]} onChange={(value) => set({ [field]: value.trim() })} pattern="[a-z0-9_]*" maxLength={512} placeholder="Name of the template" hint={why} disabled={!edit} />
    <p className="template">{text}</p></>;
  const body = <>
    <h3>Messages that go out by themselves</h3>
    <p className="quiet">On Meta's site, make a template of the kind “Utility” with exactly the text below, and wait until it is approved. Then enter its name here. An empty box sends nothing.</p>
    {template('New bills', 'wa_bill', texts.bill, 'To every customer whose phone is on the bill, with a link to it')}
    {template('Overdue dues', 'wa_due', texts.due, 'Between 9 in the morning and 8 in the evening')}
    {form.wa_due && <Amount label="Remind again after (days)" places={0} value={form.wa_due_days} onChange={(value) => set({ wa_due_days: value ?? 7 })} min={2} max={60} />}
    {template('Monthly accounts', 'wa_statement', texts.statement, 'In the first week of a month, to customers with a balance, with a link to their account')}
    {medical && template('Refill reminders', 'wa_refill', texts.refill, 'Only to patients who agreed, 3 days before')}
    <Text label="Language of the templates" value={form.wa_language} onChange={(value) => set({ wa_language: value.trim() })} pattern="[a-z]{2,3}(_[A-Z]{2})?" hint="As Meta writes it, such as en, en_US or hi" disabled={!edit} />
  </>;
  if (!edit) return body;
  return <Form save={async () => { await patch('connections/messages', medical ? form : { ...form, wa_refill: '' }); onSaved(); }}>{body}</Form>;
}
