import { useState } from 'react';
import { patch, post, remove } from '../api';
import { day, isoDay, when } from '../format';
import { SignInTable, type SignIn } from '../pages/Admin';
import { details, whatChanged, type Change } from '../pages/Settings';
import { Amount, Confirm, Dialog, Field, Form, Loading, Page, Pick, Problem, Table, Tag, Text, useAction, useLoad, useMe } from '../ui';
import { PaymentTable, usePlans, type Payment } from './Money';
import { PeopleTable, StandingTag, TeamLog, useOlder, type Person, type Shop } from './Shops';
import { QuestionTable } from './Support';

interface WholeShop extends Shop { owners: { name: string; username: string }[] }
type Action = 'edit' | 'subscription' | 'payment' | 'block' | 'unblock' | 'close' | 'reopen' | 'erase' | 'keep';

export function ShopPage() {
  const id = location.hash.split('?')[1] ?? '';
  const { can } = useMe();
  const { data: shop, error, reload } = useLoad<WholeShop>(`shops/${id}`);
  const [action, setAction] = useState<Action>();
  const views = [
    ['people', 'People', 'users.list.view'], ['payments', 'Payments', 'money.payments.view'], ['questions', 'Questions', 'support.questions.view'],
    ['notes', 'Our notes', 'shops.notes.view'], ['sign-ins', 'Sign-ins', 'logs.signins.view'], ['changes', 'Changes in the shop', 'logs.changes.view'], ['log', 'What our team did', 'logs.team.view'],
  ].filter(([, , permission]) => can(permission));
  const [view, setView] = useState(views[0]?.[0]);
  if (!shop) return <Page title="Shop"><Loading error={error} /></Page>;
  const done = () => { setAction(undefined); reload(); };
  const button = (name: Action, label: string, permission: string, when = true) => when && can(permission) && <button onClick={() => setAction(name)}>{label}</button>;
  return (
    <Page title={shop.name} actions={<>
      {button('unblock', 'Approve', 'shops.block.edit', shop.state === 'waiting')}
      {button('subscription', 'Change subscription', 'money.subscriptions.edit')}
      {button('payment', 'Record payment', 'money.payments.edit')}
      {button('edit', 'Edit', 'shops.list.edit')}
      {button('block', 'Block', 'shops.block.edit', ['active', 'waiting'].includes(shop.state))}
      {button('unblock', 'Unblock', 'shops.block.edit', shop.state === 'blocked')}
      {button('close', 'Close', 'shops.close.edit', shop.state !== 'closed')}
      {button('erase', 'Erase its data', 'shops.close.edit', shop.state === 'closed' && !shop.erase_on)}
      {button('keep', 'Do not erase', 'shops.close.edit', Boolean(shop.erase_on))}
      {button('reopen', 'Open again', 'shops.close.edit', shop.state === 'closed')}
    </>}>
      <p><a href="#/shops">← All shops</a></p>
      {['blocked', 'closed'].includes(shop.state) && <div className="warning">{shop.state === 'blocked' ? 'Blocked' : 'Closed'}: {shop.reason}</div>}
      {shop.erase_on && <div className="warning">All its data is erased on {day(shop.erase_on)}.</div>}
      <div className="card"><div className="grid">
        <dl className="facts"><dt>State</dt><dd><StandingTag of={shop.standing} /></dd><dt>Plan</dt><dd>{shop.plan}</dd>
          <dt>Last day</dt><dd>{shop.ends_on ? day(shop.ends_on) : 'No end'}</dd><dt>Joined</dt><dd>{day(shop.created_at)}</dd></dl>
        <dl className="facts"><dt>Shop code</dt><dd>{shop.code}</dd><dt>Owner</dt><dd>{shop.owners.map((one) => `${one.name} (${one.username})`).join(', ')}</dd>
          <dt>Phone</dt><dd>{shop.contact_phone && <a href={`tel:${shop.contact_phone.replaceAll(' ', '')}`}>{shop.contact_phone}</a>}</dd><dt>Email</dt><dd>{shop.contact_email && <a href={`mailto:${shop.contact_email}`}>{shop.contact_email}</a>}</dd>
          <dt>GSTIN</dt><dd>{shop.gstin}</dd></dl>
        <dl className="facts"><dt>People</dt><dd>{shop.users}</dd><dt>Stores</dt><dd>{shop.stores}</dd><dt>Items</dt><dd>{shop.items.toLocaleString('en-IN')}</dd>
          <dt>Bills</dt><dd>{shop.bills.toLocaleString('en-IN')}, {shop.recent_bills.toLocaleString('en-IN')} in 30 days</dd><dt>Last bill</dt><dd>{shop.last_bill ? when(shop.last_bill) : 'None'}</dd></dl>
      </div></div>
      <div className="tabs" role="tablist">{views.map(([key, label]) => <button key={key} role="tab" aria-selected={view === key} onClick={() => setView(key)}>{label}</button>)}</div>
      {view === 'people' && <People shop={shop.id} onChange={reload} />}
      {view === 'payments' && <Payments key={shop.ends_on} shop={shop.id} onChange={reload} />}
      {view === 'questions' && <QuestionTable path={`questions?state=all&shop=${shop.id}`} />}
      {view === 'notes' && <Notes shop={shop.id} />}
      {view === 'sign-ins' && <SignIns shop={shop.id} />}
      {view === 'changes' && <Changes shop={shop.id} />}
      {view === 'log' && <TeamLog key={`${shop.state} ${shop.ends_on}`} shop={shop.id} />}
      {action === 'edit' && <EditShop shop={shop} onClose={() => setAction(undefined)} onSaved={done} />}
      {action === 'subscription' && <EditSubscription shop={shop} onClose={() => setAction(undefined)} onSaved={done} />}
      {action === 'payment' && <RecordPayment shop={shop} onClose={() => setAction(undefined)} onSaved={done} />}
      {action === 'block' && <Because title={`Block ${shop.name}?`} label="Block shop" text="Everyone in the shop is stopped at once. Counters without internet can still make bills, and send them once the shop is unblocked." path={`shops/${id}/block`} onClose={() => setAction(undefined)} onDone={done} />}
      {action === 'close' && <Because title={`Close ${shop.name}?`} label="Close shop" text="Nobody can sign in any more. All its data stays, and you can open it again." path={`shops/${id}/close`} onClose={() => setAction(undefined)} onDone={done} />}
      {action === 'erase' && <EraseShop shop={shop} onClose={() => setAction(undefined)} onSaved={done} />}
      {action === 'keep' && <Confirm title="Do not erase this shop?" label="Keep its data" text="Nothing is erased. The shop stays closed." onClose={() => setAction(undefined)} action={async () => { await remove(`shops/${id}/erase`); done(); }} />}
      {(action === 'unblock' || action === 'reopen') && (
        <Dialog title={shop.state === 'waiting' ? `Approve ${shop.name}?` : `Let ${shop.name} in again?`} onClose={() => setAction(undefined)}>
          <Form label={shop.state === 'waiting' ? 'Approve' : 'Let them in'} onCancel={() => setAction(undefined)} save={async () => { await post(`shops/${id}/${action}`); done(); }}>
            <p>{shop.state === 'waiting' ? 'The free trial starts today.' : 'People can sign in again. The last day of the subscription stays as it is.'}</p></Form>
        </Dialog>
      )}
    </Page>
  );
}

function Because({ title, label, text, path, onClose, onDone }: { title: string; label: string; text: string; path: string; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState('');
  return <Dialog title={title} onClose={onClose}><Form label={label} danger onCancel={onClose} save={async () => { await post(path, { reason }); onDone(); }}>
    <p>{text}</p><Text label="Reason" value={reason} onChange={setReason} required maxLength={300} autoFocus hint="They see this when they try to sign in" /></Form></Dialog>;
}

interface Dialogs { shop: Shop; onClose: () => void; onSaved: () => void }

function EraseShop({ shop, onClose, onSaved }: Dialogs) {
  const [code, setCode] = useState('');
  return <Dialog title={`Erase ${shop.name}?`} onClose={onClose}><Form label="Erase in a year" danger onCancel={onClose} save={async () => { await post(`shops/${shop.id}/erase`, { code }); onSaved(); }}>
    <p>Do this when the owner asks for it. After one year the bills, customers, staff and everything else of this shop are gone for good. Only our own invoices stay. Until then you can change it, and opening the shop again stops it.</p>
    <Text label={`Type the shop code ${shop.code}`} value={code} onChange={setCode} required autoFocus autoComplete="off" autoCapitalize="none" /></Form></Dialog>;
}

function EditShop({ shop, onClose, onSaved }: Dialogs) {
  const [name, setName] = useState(shop.name);
  const [phone, setPhone] = useState(shop.contact_phone);
  const [email, setEmail] = useState(shop.contact_email);
  return <Dialog title="Edit shop" onClose={onClose}><Form onCancel={onClose} save={async () => { await patch(`shops/${shop.id}`, { name, contact_phone: phone, contact_email: email }); onSaved(); }}>
    <Text label="Shop name" value={name} onChange={setName} required maxLength={120} hint="This also changes the name on its bills" />
    <Text label="Phone" value={phone} onChange={setPhone} type="tel" pattern="[0-9+ \-]{0,20}" /><Text label="Email" value={email} onChange={setEmail} type="email" />
  </Form></Dialog>;
}

function EditSubscription({ shop, onClose, onSaved }: Dialogs) {
  const plans = usePlans(shop);
  const [plan, setPlan] = useState(shop.plan_id);
  const [forever, setForever] = useState(!shop.ends_on);
  const [ends, setEnds] = useState(shop.ends_on ?? isoDay(30));
  const [trial, setTrial] = useState(shop.trial);
  const [why, setWhy] = useState('');
  const add = (days: number) => {
    const from = ends > isoDay() ? ends : isoDay(-1);
    setEnds(new Date(Date.parse(from) + days * 86_400_000).toISOString().slice(0, 10));
  };
  return <Dialog title="Change subscription" onClose={onClose}><Form onCancel={onClose} save={async () => {
    await patch(`shops/${shop.id}/subscription`, { plan_id: plan, trial, ends_on: forever ? null : ends, why });
    onSaved();
  }}>
    <p className="quiet">Use “Record payment” when money came in. This changes the subscription without a payment or an invoice.</p>
    <Pick label="Plan" value={plan} onChange={setPlan} options={plans} />
    <label className="check"><input type="checkbox" checked={forever} onChange={(event) => setForever(event.target.checked)} /> Never ends</label>
    {!forever && <><Field label="Last day"><input type="date" required value={ends} onChange={(event) => setEnds(event.target.value)} /></Field>
      <div className="actions">{[7, 14, 30, 365].map((days) => <button key={days} type="button" onClick={() => add(days)}>+{days} days</button>)}</div></>}
    <label className="check"><input type="checkbox" checked={trial} onChange={(event) => setTrial(event.target.checked)} /> This is a free trial</label>
    <Text label="Why" value={why} onChange={setWhy} maxLength={300} hint="For our own log" />
  </Form></Dialog>;
}

function RecordPayment({ shop, onClose, onSaved }: Dialogs) {
  const plans = usePlans(shop);
  const [id] = useState(() => crypto.randomUUID());
  const [plan, setPlan] = useState(shop.plan_id);
  const [months, setMonths] = useState('12');
  const [amount, setAmount] = useState<number | null>(null);
  const [method, setMethod] = useState('upi');
  const [reference, setReference] = useState('');
  return <Dialog title={`Payment from ${shop.name}`} onClose={onClose}><Form onCancel={onClose} save={async () => {
    await post(`shops/${shop.id}/payments`, { id, plan_id: plan, months: Number(months), amount, method, reference });
    onSaved();
  }}>
    <p className="quiet">This makes the subscription longer and gives the shop an invoice. A saved payment cannot be changed.</p>
    <Pick label="Plan" value={plan} onChange={setPlan} options={plans} />
    <Pick label="For" value={months} onChange={setMonths} options={[['1', '1 month'], ['3', '3 months'], ['6', '6 months'], ['12', '1 year'], ['24', '2 years'], ['36', '3 years']]} />
    <Amount label="Amount with GST, ₹" value={amount} onChange={setAmount} required />
    <Pick label="Paid by" value={method} onChange={setMethod} options={[['upi', 'UPI'], ['bank', 'Bank'], ['cash', 'Cash'], ['card', 'Card'], ['other', 'Other']]} />
    <Text label="Reference" value={reference} onChange={setReference} maxLength={300} placeholder="UTR or cheque number" />
  </Form></Dialog>;
}

// ---- Inside a shop ----

function People({ shop, onChange }: { shop: string; onChange: () => void }) {
  const { data, error, reload } = useLoad<Person[]>(`users?shop=${shop}`);
  const [open, setOpen] = useState<Person>();
  return <>{!data ? <Loading error={error} /> : <PeopleTable rows={data} onRow={setOpen} />}
    {open && <PersonActions person={open} onClose={() => { setOpen(undefined); reload(); onChange(); }} />}</>;
}

export function PersonActions({ person, onClose }: { person: Person; onClose: () => void }) {
  const { can } = useMe();
  const [step, setStep] = useState<'password' | 'block' | 'remove'>();
  const [given, setGiven] = useState('');
  const { busy, error, run } = useAction();
  const blocked = person.blocked_reason != null;
  if (step === 'block') return <Because title={`Block ${person.name}?`} label="Block" text="They are signed out at once. The shop cannot undo this." path={`users/${person.id}/block`} onClose={onClose} onDone={onClose} />;
  if (step === 'remove') return <Confirm title={`Remove ${person.name}?`} label="Remove" onClose={onClose}
    text="They are signed out and leave the shop's staff list. Their name stays on old bills. This cannot be undone." action={async () => { await remove(`users/${person.id}`); onClose(); }} />;
  if (given) return <Dialog title="New password" onClose={onClose}><p>Give this to {person.name}. It is shown only once, and they have to choose their own when they sign in.</p>
    <p className="secret">{given}</p><p className="quiet">Shop code {person.shop_code}, username {person.username}</p><div className="actions end"><button className="primary" onClick={onClose}>Done</button></div></Dialog>;
  if (step === 'password') return <Dialog title={`New password for ${person.name}?`} onClose={onClose}>
    <Form label="Make a new password" onCancel={onClose} save={async () => setGiven((await post<{ password: string }>(`users/${person.id}/password`, {})).password)}>
      <p>The old password stops working and they are signed out everywhere. The shop sees in its history that support did this.</p>
      <p><b>Make sure that you are talking to the right person.</b> Call back on the phone number that you know.</p></Form></Dialog>;
  return (
    <Dialog title={person.name} onClose={onClose}>
      <dl className="facts"><dt>Shop</dt><dd><a href={`#/shop?${person.shop_id}`} onClick={onClose}>{person.shop}</a> ({person.shop_code})</dd><dt>Username</dt><dd>{person.removed_at ? 'Removed' : person.username}</dd>
        <dt>Role</dt><dd>{person.role}</dd><dt>Added</dt><dd>{day(person.created_at)}</dd><dt>Last sign-in</dt><dd>{person.last_sign_in ? when(person.last_sign_in) : 'Never'}</dd>
        <dt>Devices signed in</dt><dd>{person.devices}</dd>{blocked && <><dt>Blocked</dt><dd>{person.blocked_reason}</dd></>}</dl>
      <details><summary>What this role may do</summary>{person.is_owner ? <p>Everything in the shop's plan.</p>
        : <p>{person.permissions!.length ? person.permissions!.map((one) => <Tag key={one}>{one}</Tag>) : 'Nothing'}</p>}</details>
      <Problem text={error} />
      {!person.removed_at && <div className="actions end">
        {can('users.remove.edit') && <button onClick={() => setStep('remove')}>Remove</button>}
        {can('users.block.edit') && person.devices > 0 && <button disabled={busy} onClick={() => void run(async () => { await post(`users/${person.id}/sign-out`); onClose(); })}>Sign out everywhere</button>}
        {can('users.block.edit') && (blocked ? <button disabled={busy} onClick={() => void run(async () => { await post(`users/${person.id}/unblock`); onClose(); })}>Unblock</button> : <button onClick={() => setStep('block')}>Block</button>)}
        {can('users.password.edit') && <button className="primary" onClick={() => setStep('password')}>New password</button>}
      </div>}
    </Dialog>
  );
}

function Payments({ shop, onChange }: { shop: string; onChange: () => void }) {
  const { data, error, reload } = useLoad<Payment[]>(`shops/${shop}/payments`);
  return !data ? <Loading error={error} /> : <PaymentTable rows={data} onChange={() => { reload(); onChange(); }} />;
}

function Notes({ shop }: { shop: string }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<{ id: number; at: string; by: string; text: string }[]>(`shops/${shop}/notes`);
  const [text, setText] = useState('');
  return <>
    <p className="quiet">The shop never sees these. They cannot be edited or deleted.</p>
    {can('shops.notes.edit') && <div className="card narrow"><Form label="Add note" save={async () => { await post(`shops/${shop}/notes`, { text }); setText(''); reload(); }}>
      <Field label="New note"><textarea rows={3} maxLength={2000} required value={text} onChange={(event) => setText(event.target.value)} /></Field></Form></div>}
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => String(row.id)} empty="No notes yet." columns={[
      { title: 'Time', get: (row) => row.at, kind: 'time' }, { title: 'By', get: (row) => row.by }, { title: 'Note', get: (row) => row.text }]} />}
  </>;
}

function SignIns({ shop }: { shop: string }) {
  const { rows, error, older } = useOlder<SignIn>(`sign-ins?shop=${shop}`, 200);
  return <>{!rows ? <Loading error={error} /> : <SignInTable rows={rows} />}{older}</>;
}

function Changes({ shop }: { shop: string }) {
  const { rows, error, older } = useOlder<Change>(`shops/${shop}/changes`, 100);
  return <>{!rows ? <Loading error={error} /> : <Table rows={rows} rowKey={(row) => String(row.id)} name="Changes" columns={[
    { title: 'Time', get: (row) => row.at, kind: 'time' }, { title: 'By', get: (row) => row.by }, { title: 'What', get: whatChanged }, { title: 'Details', get: details },
  ]} />}{older}</>;
}
