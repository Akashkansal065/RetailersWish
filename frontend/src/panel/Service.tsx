import { useState } from 'react';
import { post, put, remove } from '../api';
import { when } from '../format';
import { Amount, Confirm, Dialog, Field, Form, Loading, NumberInput, Page, Pick, Problem, Tag, Text, useAction, useLoad, useMe } from '../ui';

// ---- Keys ----

interface Key { name: string; label: string; hint: string | null; changed_at: string | null; changed_by: string | null; public: boolean }
interface Group { id: string; label: string; about: string; keys: Key[] }

export function KeysPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<{ ready: boolean; webhook: string; google_back: string; groups: Group[] }>('keys');
  const [open, setOpen] = useState<Key>();
  const [removing, setRemoving] = useState<Key>();
  const [result, setResult] = useState('');
  const checking = useAction();
  const edit = can('service.keys.edit');
  return <Page title="Keys of outside services">
    <p className="quiet">Keys are encrypted before they are saved. Nobody can read them here again, only replace them.</p>
    {data && !data.ready && <div className="warning"><b>Keys cannot be saved yet.</b> The server has no valid SECRETS_KEY. The steps are in deploy/README.md.</div>}
    {!data ? <Loading error={error} /> : data.groups.map((group) => <div key={group.id} className="card">
      <h2>{group.label} {group.id === 'razorpay' && group.keys[0].hint?.startsWith('rzp_test_') && <Tag tone="warn">Test mode</Tag>}</h2>
      <p>{group.about}</p>
      {group.keys.map((key) => <div key={key.name} className="key-row"><b>{key.label}</b>
        <span>{key.hint ? <>{key.hint}<small>Changed {when(key.changed_at!)} by {key.changed_by}</small></> : <span className="quiet">Not set</span>}</span>
        {edit && data.ready && <span className="actions">{key.hint && <button aria-label={`Delete ${group.label} ${key.label}`} onClick={() => setRemoving(key)}>Delete</button>}
          <button aria-label={`${key.hint ? 'Replace' : 'Add'} ${group.label} ${key.label}`} onClick={() => setOpen(key)}>{key.hint ? 'Replace' : 'Add'}</button></span>}</div>)}
      {group.id === 'razorpay' && <>
        <p className="quiet">On Razorpay's site, under Account and Settings, Webhooks, add the address <b>{data.webhook}</b> with the event payment_link.paid and the same webhook secret as here.</p>
        {edit && <button disabled={checking.busy || !group.keys[0].hint || !group.keys[1].hint} onClick={() => void checking.run(async () => {
          setResult('');
          const { mode } = await post<{ mode: string }>('keys-check/razorpay');
          setResult(mode === 'test' ? 'The keys work. They are test keys, so no real money moves.' : 'The keys work, and real money moves.');
        })}>{checking.busy ? 'Asking Razorpay…' : 'Check the keys'}</button>}
        {result && <p className="good" role="status">{result}</p>}<Problem text={checking.error} />
      </>}
      {group.id === 'google' && <p className="quiet">In Google Cloud, under Google Auth Platform, Clients, make a client of the type “Web application” and add the redirect address <b>{data.google_back}</b>.</p>}
      {edit && (group.id === 'email' || group.id === 'sms' || group.id === 'google') && <Try kind={group.id} ready={group.keys.every((key) => key.hint)} />}
    </div>)}
    {open && <SetKey item={open} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); setResult(''); reload(); }} />}
    {removing && <Confirm title={`Delete the ${removing.label.toLowerCase()}?`} label="Delete key" text="What uses this key stops working at once." onClose={() => setRemoving(undefined)}
      action={async () => { await remove(`keys/${removing.name}`); setRemoving(undefined); reload(); }} />}
  </Page>;
}

const TRY = {
  email: { label: 'Send a test email to', type: 'email', button: 'Send test email', done: 'Sent. Please look whether it arrived, also in the spam folder.' },
  sms: { label: 'Send a test SMS to', type: 'tel', button: 'Send test SMS', done: 'MSG91 took the message. Please look whether it arrived.' },
  google: { label: '', type: '', button: 'Check the Google keys', done: 'Google knows these keys. Please try the button on the shops’ sign-in page once.' },
};

function Try({ kind, ready }: { kind: keyof typeof TRY; ready: boolean }) {
  const [to, setTo] = useState('');
  const [done, setDone] = useState(false);
  const { label, type, button, done: text } = TRY[kind];
  return <Form label={button} disabled={!ready} save={async () => { setDone(false); await post(`keys-check/${kind}`, type ? { to } : undefined); setDone(true); }}>
    {label && <Text label={label} type={type} value={to} onChange={setTo} required disabled={!ready} autoComplete="off" />}
    {done && <p className="good" role="status">{text}</p>}
  </Form>;
}

function SetKey({ item, onClose, onSaved }: { item: Key; onClose: () => void; onSaved: () => void }) {
  const [value, setValue] = useState('');
  return <Dialog title={item.label} onClose={onClose}><Form label="Encrypt and save" onCancel={onClose} save={async () => { await put(`keys/${item.name}`, { value }); onSaved(); }}>
    <Text label={item.hint ? 'New value' : 'Value'} type={item.public ? 'text' : 'password'} value={value} onChange={setValue} required maxLength={2000} autoComplete="off" autoFocus /></Form></Dialog>;
}

// ---- Settings ----

interface Settings {
  sign_up: string; trial_days: number; trial_plan_id: string; grace_days: number; support_phone: string; support_email: string;
  privacy_name: string; privacy_phone: string; privacy_email: string;
  seller_name: string; seller_address: string; seller_gstin: string | null; gst_bp: number; invoice_prefix: string;
}

export function SettingsPage() {
  const { data, error, reload } = useLoad<{ settings: Settings; plans: { id: string; name: string }[] }>('settings');
  return <Page title="Settings">{!data ? <Loading error={error} /> : <SettingsForm {...data} onSaved={reload} />}</Page>;
}

function SettingsForm({ settings, plans, onSaved }: { settings: Settings; plans: { id: string; name: string }[]; onSaved: () => void }) {
  const { can } = useMe();
  const [form, setForm] = useState(settings);
  const [saved, setSaved] = useState(false);
  const set = (part: Partial<Settings>) => { setForm((old) => ({ ...old, ...part })); setSaved(false); };
  const edit = can('service.settings.edit');
  const fields = <fieldset disabled={!edit}>
    <h2>New shops</h2>
    <Pick label="Sign-up page" value={form.sign_up} onChange={(sign_up) => set({ sign_up })} options={[['open', 'Open: a shop can start at once'], ['approval', 'We approve every shop first'], ['closed', 'Closed: only we add shops']]} />
    <Field label="Free trial (days)"><NumberInput places={0} value={form.trial_days} onChange={(value) => set({ trial_days: value ?? 0 })} required /></Field>
    <Pick label="Plan during the trial" value={form.trial_plan_id} onChange={(trial_plan_id) => set({ trial_plan_id })} options={plans.map((one) => [one.id, one.name])} />
    <Field label="Days of grace" hint="After the last day everything works this long. Then a shop can look, but not change anything."><NumberInput places={0} value={form.grace_days} onChange={(value) => set({ grace_days: value ?? 0 })} required /></Field>
    <h2>How shops reach us</h2>
    <Text label="Support phone" value={form.support_phone} onChange={(support_phone) => set({ support_phone })} type="tel" pattern="[0-9+ \-]{0,20}" />
    <Text label="Support email" value={form.support_email} onChange={(support_email) => set({ support_email })} type="email" />
    <h2>Questions about personal data</h2>
    <Text label="Who answers them" value={form.privacy_name} onChange={(privacy_name) => set({ privacy_name })} maxLength={120} hint="On our privacy notice. The law asks us to publish it. Without a phone or email here, the support ones are shown." />
    <Text label="Phone for data questions" value={form.privacy_phone} onChange={(privacy_phone) => set({ privacy_phone })} type="tel" pattern="[0-9+ \-]{0,20}" />
    <Text label="Email for data questions" value={form.privacy_email} onChange={(privacy_email) => set({ privacy_email })} type="email" />
    <h2>Our invoices to shops</h2>
    <Text label="Name" value={form.seller_name} onChange={(seller_name) => set({ seller_name })} required maxLength={120} />
    <Field label="Address"><textarea rows={3} maxLength={500} value={form.seller_address} onChange={(event) => set({ seller_address: event.target.value })} /></Field>
    <Text label="GSTIN" value={form.seller_gstin ?? ''} onChange={(value) => set({ seller_gstin: value.toUpperCase() || null })} maxLength={15} hint="Without one, shops get a receipt with no GST on it" />
    <Amount label="GST on subscriptions (%)" value={form.gst_bp} onChange={(value) => set({ gst_bp: value ?? 0 })} required hint="Prices already include it. Please check the rate with an accountant." />
    <Text label="Invoice numbers start with" value={form.invoice_prefix} onChange={(value) => set({ invoice_prefix: value.toUpperCase() })} required pattern="[A-Za-z0-9]{1,4}" title="1 to 4 letters or digits" />
  </fieldset>;
  return <div className="card narrow">{!edit ? fields : <Form save={async () => { await put('settings', form); setSaved(true); onSaved(); }}>{fields}{saved && <p className="good" role="status">Saved.</p>}</Form>}</div>;
}
