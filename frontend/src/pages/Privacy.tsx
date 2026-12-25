// What the Digital Personal Data Protection Act asks of the shop.
import { useState } from 'react';
import { get, patch, post, remove, type Customer } from '../api';
import { day, downloadCsv, rupees, when } from '../format';
import { contactLine, KINDS, type Contact, type Kind, type ShopNotice } from '../notices';
import { printOn } from '../printing';
import { Qr } from '../qr';
import { Confirm, Dialog, Field, Form, Loading, NumberInput, Page, Pick, Problem, Table, Tag, Text, Tile, useAction, useLoad, useMe } from '../ui';
import { BreachesPage } from './Breaches';

export const noticeLink = (code: string) => `${location.origin}/#/privacy/${code}`;

interface Overview extends ShopNotice {
  own: Contact; accepted: { person: string; at: string } | null; open_requests: { n: number; first: string | null };
  open_breaches: number; leaving: number; erased: number;
}

export function PrivacyPage({ onStores }: { onStores: () => void }) {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Overview>('privacy-overview');
  if (!data) return <Page title="Privacy"><Loading error={error} /></Page>;
  const link = noticeLink(data.code);
  const accept = me.privacy?.terms && !data.accepted;
  return <Page title="Privacy" actions={<button onClick={() => printOn(<Poster shop={data} link={link} />, 210, 297)}>Print notice for the counter</button>}>
    <p className="quiet">India’s Digital Personal Data Protection Act protects your customers and staff. Its main duties start on 13 May 2027. This page helps you to be ready.</p>
    <div className="tiles">
      <Tile label="Open requests" href={can('privacy.requests.view') ? '#/data-requests' : undefined}>{data.open_requests.n}{data.open_requests.first && <small>Answer by {day(data.open_requests.first)}</small>}</Tile>
      <Tile label="Open breaches" href={can('privacy.breaches.view') ? '#/breaches' : undefined}>{data.open_breaches}</Tile>
      <Tile label="Customers waiting to be erased">{data.leaving}<small>{data.erased} erased</small></Tile>
    </div>
    <div className="halves">
      <div>
        <div className="card">
          <h2>Your notice</h2>
          <p><a href={link} target="_blank" rel="noopener">{link}</a></p>
          <p>It fills itself from your settings, in English and Hindi. It is on your online page and, once you add a contact here, on every bill. People can also send you a request there.</p>
          {!contactLine(data.own) && <div className="warning">Add who answers questions about personal data. The law asks you to publish this.</div>}
        </div>
        <div className="card">
          <h2>Terms with RetailersWish</h2>
          <p>They say how we handle your customers’ and staff’s data for you. <a href="#/terms" target="_blank" rel="noopener">Read the terms</a></p>
          {data.accepted ? <p className="good">Accepted by {data.accepted.person} on {day(data.accepted.at)}.</p>
            : accept ? <AcceptTerms onDone={() => { reload(); onStores(); }} /> : <p>The owner has not accepted them yet.</p>}
        </div>
        <div className="card">
          <h2>What you do yourself</h2>
          <ul>
            <li>Read your notice, and check that it is true for your shop.</li>
            <li>Ask customers before you send offers or refill reminders, and enter their answer.</li>
            <li>Do not write Aadhaar or card numbers into notes.</li>
            <li>Tell your staff what you keep about them: attendance, pay and sign-ins.</li>
            <li>Give each person only the tabs that they need, and look at “Who opened data” from time to time.</li>
          </ul>
        </div>
      </div>
      <div className="card"><h2>Contact, and how long data is kept</h2><SettingsForm key={data.keep_bills} data={data} edit={can('privacy.notice.edit')} onSaved={reload} /></div>
    </div>
  </Page>;
}

function AcceptTerms({ onDone }: { onDone: () => void }) {
  const [agreed, setAgreed] = useState(false);
  return <Form label="Accept" save={async () => { await post('privacy-terms'); onDone(); }}>
    <label className="check"><input type="checkbox" required checked={agreed} onChange={(event) => setAgreed(event.target.checked)} /> I am 18 or older and accept the terms for the shop</label>
  </Form>;
}

function SettingsForm({ data, edit, onSaved }: { data: Overview; edit: boolean; onSaved: () => void }) {
  const [form, setForm] = useState({ ...data.own, keep_bills: data.keep_bills as number | null, keep_rx: data.keep_rx as number | null, keep_customers: data.keep_customers });
  const [saved, setSaved] = useState(false);
  const set = (part: Partial<typeof form>) => { setForm((old) => ({ ...old, ...part })); setSaved(false); };
  const fields = <fieldset disabled={!edit}>
    <Text label="Who answers questions about personal data" value={form.privacy_name} onChange={(privacy_name) => set({ privacy_name })} maxLength={120} placeholder="Anita Sharma, owner" />
    <Text label="Phone" value={form.privacy_phone} onChange={(privacy_phone) => set({ privacy_phone })} type="tel" pattern="[0-9+ \-]{0,20}" />
    <Text label="Email" value={form.privacy_email} onChange={(privacy_email) => set({ privacy_email })} type="email" maxLength={200} />
    <Field label="Names on bills (years)" hint="GST law asks for almost 8 years. After that the names go, and the amounts stay."><NumberInput places={0} required value={form.keep_bills} onChange={(keep_bills) => set({ keep_bills })} /></Field>
    {data.medical && <Field label="Prescriptions (years)" hint="At least 3, for the Schedule H1 register"><NumberInput places={0} required value={form.keep_rx} onChange={(keep_rx) => set({ keep_rx })} /></Field>}
    <Field label="Customers who stay away (years)" hint="They are erased by themselves if they owe nothing. Empty means never."><NumberInput places={0} value={form.keep_customers} onChange={(keep_customers) => set({ keep_customers })} /></Field>
  </fieldset>;
  return edit ? <Form save={async () => { await patch('privacy-settings', form); setSaved(true); onSaved(); }}>{fields}{saved && <p className="good" role="status">Saved.</p>}</Form> : fields;
}

function Poster({ shop, link }: { shop: Overview; link: string }) {
  const people = contactLine(shop);
  return <div className="sheet poster">
    <h1>{shop.name}</h1>
    <h2>Your personal data</h2>
    <p>We keep your name, phone and bills to serve you and because the law asks for it. We do not sell them.</p>
    <p>You can see, correct or erase your data, stop offers, or complain. Scan the code or ask us.</p>
    <p lang="hi">हम आपका नाम, फ़ोन और बिल आपकी सेवा के लिए और क़ानून के अनुसार रखते हैं। हम इन्हें बेचते नहीं हैं।</p>
    <p lang="hi">आप अपनी जानकारी देख, सुधरवा या मिटवा सकते हैं, ऑफ़र बंद करवा सकते हैं, या शिकायत कर सकते हैं। कोड स्कैन कीजिए या हमसे पूछिए।</p>
    <Qr text={link} size="80mm" label="Privacy notice" />
    <p>{link}</p>
    {people && <p><b>{people}</b></p>}
  </div>;
}

// ---- Requests ----

interface Request {
  id: string; number: number; kind: Kind; name: string; phone: string; email: string; text: string; at: string; by: string | null; answer_by: string;
  state: 'open' | 'done' | 'refused';
}
const STATES = { open: 'Open', done: 'Done', refused: 'Refused' };
const EVENTS: Record<string, string> = { note: 'Note', done: 'Done', refused: 'Refused', reopened: 'Opened again' };

export function RequestsPage() {
  const { can } = useMe();
  const edit = can('privacy.requests.edit');
  const [all, setAll] = useState(false);
  const { data, error, reload } = useLoad<Request[]>(`privacy-requests?state=${all ? 'all' : 'open'}`);
  const [open, setOpen] = useState<string>();
  const [finding, setFinding] = useState(false);
  const [adding, setAdding] = useState(false);
  return <Page title="People’s requests" actions={edit && <>
    <button onClick={() => setFinding(true)}>What we hold about someone</button><button className="primary" onClick={() => setAdding(true)}>Write down a request</button></>}>
    <p className="quiet">Customers and staff may ask what you hold about them, and have it corrected or erased. The law gives you 90 days. First check that it is really them, for example by calling the number you know.</p>
    <label className="check all"><input type="checkbox" checked={all} onChange={(event) => setAll(event.target.checked)} /> Also finished ones</label>
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} empty="Nobody is waiting for an answer." columns={[
      { title: 'Who', get: (row) => row.name, show: (row) => <>{row.name}<small>{row.phone}</small></> }, { title: 'No.', get: (row) => row.number },
      { title: 'Asks', get: (row) => KINDS.en[row.kind] }, { title: 'Since', get: (row) => row.at, kind: 'day' }, { title: 'Answer by', get: (row) => row.answer_by, kind: 'day' },
      { title: 'State', get: (row) => STATES[row.state], show: (row) => <Tag tone={row.state === 'open' ? 'warn' : row.state === 'done' ? 'good' : ''}>{STATES[row.state]}</Tag> },
    ]} />}
    {open && <RequestDialog id={open} edit={edit} onClose={() => { setOpen(undefined); reload(); }} />}
    {finding && <FindPerson onClose={() => setFinding(false)} />}
    {adding && <AddRequest onClose={() => { setAdding(false); reload(); }} />}
  </Page>;
}

function AddRequest({ onClose }: { onClose: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [kind, setKind] = useState('see');
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [text, setText] = useState('');
  return <Dialog title="Write down a request" onClose={onClose}><Form onCancel={onClose} save={async () => { await post('privacy-requests', { id, kind, name, phone, text }); onClose(); }}>
    <Pick label="They ask" value={kind} onChange={setKind} options={Object.entries(KINDS.en)} />
    <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus />
    <Text label="Phone" value={phone} onChange={setPhone} required type="tel" pattern="[0-9+ \-]{10,20}" />
    <Field label="What they said"><textarea rows={3} maxLength={2000} value={text} onChange={(event) => setText(event.target.value)} /></Field>
  </Form></Dialog>;
}

const HOW: Record<Kind, string> = {
  see: 'Show or print what you hold about them.', correct: 'Correct it under Customers or Employees.',
  erase: 'Look at what you hold, and press “Erase” there. Bills stay as long as GST law asks.',
  withdraw: 'Press “Stop offers and reminders” in what you hold about them.',
  nominate: 'Write down here who it is, and how you can reach them.', complaint: 'Find out what happened and answer them.',
};

function RequestDialog({ id, edit, onClose }: { id: string; edit: boolean; onClose: () => void }) {
  const { data, error, reload } = useLoad<Request & { events: { seq: number; at: string; kind: string; text: string; by: string }[] }>(`privacy-requests/${id}`);
  const [kind, setKind] = useState('done');
  const [text, setText] = useState('');
  const [person, setPerson] = useState<Held>();
  const looking = useAction();
  if (!data) return <Dialog title="Request" onClose={onClose}><Loading error={error} /></Dialog>;
  const open = data.state === 'open';
  const options: [string, string][] = open ? [['done', 'Done'], ['refused', 'Refused, with the reason'], ['note', 'Only a note']] : [['reopened', 'Open it again'], ['note', 'Only a note']];
  return <Dialog title={`Request ${data.number}: ${data.name}`} onClose={onClose} wide>
    <dl className="facts"><dt>Asks</dt><dd>{KINDS.en[data.kind]}</dd><dt>Phone</dt><dd><a href={`tel:${data.phone.replaceAll(' ', '')}`}>{data.phone}</a></dd>
      {data.email && <><dt>Email</dt><dd><a href={`mailto:${data.email}`}>{data.email}</a></dd></>}
      {data.text && <><dt>In their words</dt><dd>{data.text}</dd></>}
      <dt>Came in</dt><dd>{when(data.at)}, {data.by ? `written down by ${data.by}` : 'from your privacy page'}</dd><dt>Answer by</dt><dd>{day(data.answer_by)}</dd></dl>
    {open && <p>{HOW[data.kind]}</p>}
    {edit && <><button disabled={looking.busy} onClick={() => void looking.run(async () => setPerson(await post<Held>('privacy-person', { phone: data.phone })))}>What we hold for this phone</button><Problem text={looking.error} /></>}
    {data.events.length > 0 && <ul className="messages">{data.events.map((one) => <li key={one.seq}><small>{EVENTS[one.kind]}, {one.by}, {when(one.at)}</small>{one.text}</li>)}</ul>}
    {edit && <Form label="Save" save={async () => {
      await post(`privacy-requests/${id}`, { kind: options.some(([key]) => key === kind) ? kind : options[0][0], text });
      setText('');
      if (kind === 'note') reload(); else onClose();
    }}>
      <Pick label="Result" value={kind} onChange={setKind} options={options} />
      <Field label="What you did or answered"><textarea rows={3} required maxLength={2000} value={text} onChange={(event) => setText(event.target.value)} /></Field>
    </Form>}
    {person && <PersonDialog title={data.phone} person={person} onClose={() => setPerson(undefined)} />}
  </Dialog>;
}

// ---- Everything about one person ----

type Cell = string | number | null;
interface Held {
  sections: { title: string; why: string; columns: string[]; rows: Cell[][] }[]; hidden: string[];
  records: { id: string; name: string; phone: string; kind: 'customer' | 'supplier'; erase_on: string | null; balance: number }[];
}

function FindPerson({ onClose }: { onClose: () => void }) {
  const [phone, setPhone] = useState('');
  const [name, setName] = useState('');
  const [person, setPerson] = useState<Held>();
  return <Dialog title="What we hold about someone" onClose={onClose}>
    <Form label="Look" onCancel={onClose} save={async () => setPerson(await post<Held>('privacy-person', phone ? { phone } : { name }))}>
      <p className="quiet">Looks at customers, bills, orders, prescriptions, staff and requests. This is written down under “Who opened data”.</p>
      <Text label="Phone" value={phone} onChange={setPhone} type="tel" pattern="[0-9+ \-]{10,20}" autoFocus required={!name} />
      <Text label="Or the exact name" value={name} onChange={setName} maxLength={120} disabled={Boolean(phone)} />
    </Form>
    {person && <PersonDialog title={phone || name} person={person} onClose={() => setPerson(undefined)} />}
  </Dialog>;
}

const cell = (value: Cell) => (typeof value === 'string' && /^\d{4}-\d\d-\d\d$/.test(value) ? day(value) : value);

function PersonDialog({ title, person, onClose }: { title: string; person: Held; onClose: () => void }) {
  const { me, can } = useMe();
  const [erasing, setErasing] = useState<Held['records'][number]>();
  const [done, setDone] = useState('');
  const { busy, error, run } = useAction();
  const customers = person.records.filter((one) => one.kind === 'customer');
  const report = <div className="sheet">
    <h1>{me.business}</h1><h2>What we hold about you</h2>
    <p>{title}, on {day(new Date().toISOString())}</p>
    {person.sections.map((section) => <div key={section.title}><h3>{section.title}</h3><p>{section.why}</p>
      <table className="lines register"><thead><tr>{section.columns.map((one) => <th key={one}>{one}</th>)}</tr></thead>
        <tbody>{section.rows.map((row, place) => <tr key={place}>{row.map((one, column) => <td key={column}>{cell(one)}</td>)}</tr>)}</tbody></table></div>)}
    <p>Your data is shared with {`RetailersWish, which runs our billing software`}, and with government offices when the law asks for it. Notice: {noticeLink(me.shop_code)}</p>
  </div>;
  return <Dialog title={`What we hold: ${title}`} onClose={onClose} wide>
    {!person.sections.length && <p className="quiet empty">Nothing found.</p>}
    {person.hidden.length > 0 && <div className="warning">Your role does not show these: {person.hidden.join(', ')}. Ask the owner to look as well.</div>}
    <Problem text={error} />
    {done && <p className="done" role="status">{done}</p>}
    {person.sections.length > 0 && <div className="actions">
      <button className="primary" onClick={() => printOn(report, 210, 297)}>Print for them</button>
      <button onClick={() => downloadCsv('What we hold.csv', person.sections.flatMap((one) => [[one.title], one.columns, ...one.rows, []]))}>Save as CSV</button>
      <button disabled={busy} onClick={() => void run(async () => {
        for (const one of customers) if (can('customers.list.edit')) await post(`customers/${one.id}/consent`, { given: false, how: 'phone' });
        for (const phone of new Set(person.records.map((one) => one.phone).concat(title).filter((one) => one.replace(/\D/g, '').length >= 10))) await post('medical/refill-stops', { phone });
        setDone('Offers and refill reminders are stopped.');
      })}>Stop offers and reminders</button>
      {person.records.map((one) => (one.erase_on
        ? <button key={one.id} disabled={busy} onClick={() => void run(async () => { await remove(`privacy-erase/${one.id}`); one.erase_on = null; setDone(`${one.name} stays.`); })}>Keep {one.name} after all</button>
        : <button key={one.id} onClick={() => setErasing(one)}>Erase {one.kind} {one.name}</button>))}
    </div>}
    {person.records.map((one) => one.erase_on && <p key={one.id}>{one.name} is erased on {day(one.erase_on)}.</p>)}
    {person.sections.map((section) => <section key={section.title}><h3>{section.title}</h3><p className="quiet">{section.why}</p>
      <Table rows={section.rows} rowKey={(_, place) => String(place)} columns={section.columns.map((one, place) => ({ title: one, get: (row: Cell[]) => row[place], show: (row: Cell[]) => cell(row[place]) }))} /></section>)}
    {erasing && <EraseDialog party={erasing} onClose={() => setErasing(undefined)} onDone={(on) => { erasing.erase_on = on; setErasing(undefined); setDone(`${erasing.name} is out of use now, and is erased on ${day(on)}.`); }} />}
  </Dialog>;
}

export function EraseDialog({ party, onClose, onDone }: { party: { id: string; name: string; balance: number }; onClose: () => void; onDone: (on: string) => void }) {
  if (party.balance) return <Dialog title={`Erase ${party.name}?`} onClose={onClose}><p>There is still {rupees(Math.abs(party.balance))} to settle. Settle it first.</p></Dialog>;
  return <Confirm title={`Erase ${party.name}?`} label="Erase" onClose={onClose}
    text="The record is out of use at once, and offers and reminders stop. Name, phone and address are wiped one year after the last bill or payment, because the law asks to keep data that long. Bills keep the name as long as GST law asks. Until that day you can still change your mind."
    action={async () => onDone((await post<{ erase_on: string }>(`privacy-erase/${party.id}`)).erase_on)} />;
}

// ---- Consent ----

const HOWS: Record<string, string> = { in_person: 'In the shop', phone: 'On the phone', message: 'By message', written: 'In writing', erased: 'Asked to be erased' };

export function ConsentDialog({ customer, onClose }: { customer: Customer; onClose: () => void }) {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<{ seq: number; given: boolean; how: string; at: string; by: string }[]>(`customers/${customer.id}/consent`);
  const [how, setHow] = useState('in_person');
  const [adult, setAdult] = useState(false);
  const given = data?.[0]?.given ?? false;
  return <Dialog title={`Offers to ${customer.name}`} onClose={onClose}>
    {!data ? <Loading error={error} /> : <>
      <p>{given ? <Tag tone="good">Agreed to offers</Tag> : <Tag>{data.length ? 'No offers' : 'Not asked yet'}</Tag>}</p>
      {can('customers.list.edit') && <Form key={String(given)} label={given ? 'Stop offers' : 'They agree'} save={async () => { await post(`customers/${customer.id}/consent`, { given: !given, how, adult }); setAdult(false); reload(); }}>
        {!given && <blockquote>“May {me.business} send you offers on {customer.phone || 'your phone'}? You can stop it at any time by calling us or on our privacy page. It makes no difference to your shopping.”</blockquote>}
        <Pick label="They said it" value={how} onChange={setHow} options={Object.entries(HOWS).filter(([key]) => key !== 'erased')} />
        {!given && <label className="check"><input type="checkbox" required checked={adult} onChange={(event) => setAdult(event.target.checked)} /> They are 18 or older</label>}
      </Form>}
      <p className="quiet">Bills, dues and deliveries need no consent.</p>
      {data.length > 0 && <Table rows={data} rowKey={(row) => String(row.seq)} columns={[{ title: 'Date', get: (row) => row.at, kind: 'time' }, { title: 'Answer', get: (row) => (row.given ? 'Agreed' : 'No') },
        { title: 'How', get: (row) => HOWS[row.how] }, { title: 'Entered by', get: (row) => row.by }]} />}
    </>}
  </Dialog>;
}

// ---- Breaches ----

export function ShopBreachesPage() {
  const { me, can } = useMe();
  const { data } = useLoad<ShopNotice>(`privacy/${encodeURIComponent(me.shop_code)}`);
  return <BreachesPage name={me.business} contact={data ?? { privacy_name: '', privacy_phone: '', privacy_email: '' }} edit={can('privacy.breaches.edit')} />;
}

// ---- Who opened personal data ----

interface Opened { id: number; at: string; what: string; ip: string; by: string; about: string }

export function OpenedPage() {
  const { data, error } = useLoad<Opened[]>('access-log');
  const [more, setMore] = useState<Opened[]>([]);
  const [end, setEnd] = useState(false);
  const older = useAction();
  const rows = data && [...data, ...more];
  return <Page title="Who opened data">
    <p className="quiet">Each time someone opens a page with personal data, at most once an hour for the same page. Kept for one year. Changes are under “Change history”.</p>
    {!rows ? <Loading error={error} /> : <Table rows={rows} rowKey={(row) => String(row.id)} name="Who opened data" columns={[
      { title: 'Time', get: (row) => row.at, kind: 'time' }, { title: 'Who', get: (row) => row.by }, { title: 'Opened', get: (row) => row.what }, { title: 'About', get: (row) => row.about }, { title: 'Internet address', get: (row) => row.ip },
    ]} />}
    <Problem text={older.error} />
    {rows && !end && rows.length >= 200 && <button disabled={older.busy} onClick={() => void older.run(async () => {
      const next = await get<Opened[]>(`access-log?before_id=${rows.at(-1)!.id}`);
      setMore([...more, ...next]);
      setEnd(next.length < 200);
    })}>Show older</button>}
  </Page>;
}

// ---- My own data ----

interface Mine {
  login: { name: string; username: string; email: string | null; phone: string | null; google_email: string | null; role: string; store: string | null; created_at: string };
  employee: { name: string; phone: string; title: string; joined: string } | null;
  sign_ins: { id: number; at: string; ok: boolean; ip: string; device: string }[];
  alerts: { at: string; device: string }[];
}

export function MyDataDialog({ onClose }: { onClose: () => void }) {
  const { me } = useMe();
  const { data, error } = useLoad<Mine>('me/data');
  return <Dialog title="What we hold about you" onClose={onClose} wide>{!data ? <Loading error={error} /> : <>
    <dl className="facts"><dt>Name</dt><dd>{data.login.name}</dd><dt>Username</dt><dd>{data.login.username}</dd>{data.login.email && <><dt>Email</dt><dd>{data.login.email}</dd></>}{data.login.phone && <><dt>Mobile number</dt><dd>{data.login.phone}</dd></>}{data.login.google_email && <><dt>Google</dt><dd>{data.login.google_email}</dd></>}
      <dt>Role</dt><dd>{data.login.role}{data.login.store && `, ${data.login.store}`}</dd><dt>Since</dt><dd>{day(data.login.created_at)}</dd>
      {data.employee && <><dt>Employee record</dt><dd>{[data.employee.name, data.employee.title, data.employee.phone].filter(Boolean).join(', ')}, joined {day(data.employee.joined)}</dd></>}</dl>
    <p>{me.on_payroll && <>Your attendance, pay and advances are under <a href="#/my-pay" onClick={onClose}>My pay</a>. </>}Bills and changes that you made carry your name. To correct or erase something, ask {me.business}, or write to us under <a href="#/help" onClick={onClose}>Help</a>. <a href="#/privacy" target="_blank" rel="noopener">Privacy notice</a></p>
    {data.alerts.length > 0 && <p>Alerts go to {data.alerts.map((one) => `${one.device}, since ${day(one.at)}`).join('; ')}. Turn them off on that device, or sign it out.</p>}
    <h3>Your sign-ins</h3>
    <Table rows={data.sign_ins} rowKey={(row) => String(row.id)} name="My sign-ins" columns={[{ title: 'Time', get: (row) => row.at, kind: 'time' }, { title: 'Result', get: (row) => (row.ok ? 'Signed in' : 'Refused') },
      { title: 'Internet address', get: (row) => row.ip }, { title: 'Device', get: (row) => row.device }]} />
  </>}</Dialog>;
}
