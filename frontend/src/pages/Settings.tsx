import { useState } from 'react';
import { get, patch, post, remove, type Business } from '../api';
import type { Ways } from '../codes';
import { canUse, choose, openDrawer, SPEEDS, useScale } from '../devices';
import { day, quantity, STATES, when } from '../format';
import { gstinProblem } from '../gst';
import { testPrint, usePrinters, type Printers } from '../printing';
import { openSecondScreen } from '../second';
import { Amount,
  Confirm, Dialog, Field, Form, Loading, NumberInput, Page, Pick, Problem, Table, Tag, Text, useAction, useLoad, useMe,
} from '../ui';

// ---- Business and store ----

const SCHEMES: [string, string][] = [['regular', 'Regular (charges GST)'], ['composition', 'Composition'], ['unregistered', 'Not registered for GST']];

export function BusinessPage({ onStores }: { onStores: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Business & { code: string }>('business?whole=true');
  return (
    <Page title="Business details">
      {!data ? <Loading error={error} /> : (
        <div className="card narrow"><BusinessForm business={data} edit={can('business.details.edit')} onSaved={() => { reload(); onStores(); }} /></div>
      )}
      {data && <CleanStart code={data.code} />}
    </Page>
  );
}

interface Clean { allowed: boolean; why: string; until: string; last: { asked_at: string; done_at: string | null; problem: string } | null; bills: number; purchases: number; money: number }

/** Takes away what was entered for practice, before the shop bills in earnest. */
function CleanStart({ code }: { code: string }) {
  const { can } = useMe();
  const { data, reload } = useLoad<Clean>('clean-start');
  const [asking, setAsking] = useState(false);
  const [typed, setTyped] = useState('');
  const { error, run } = useAction();
  if (!data || !data.allowed || !can('business.details.edit') || (data.why && !data.last?.problem)) return null;
  const waiting = data.last && !data.last.done_at && !data.last.problem;
  return (
    <div className="card narrow"><h2>Start clean after practising</h2>
      {data.last?.done_at && <p className="good" role="status">The practice bills were taken away on {when(data.last.done_at)}.</p>}
      {data.last?.problem && <p className="warning">Nothing was taken away. {data.last.problem}</p>}
      {waiting ? <><p className="warning">Everything entered until then goes tonight, after the backup at 2 o'clock. Start real billing tomorrow.</p>
        <button onClick={() => void run(async () => { await remove('clean-start'); reload(); })}>Do not start clean</button></>
        : !data.why && <><p>If you only tried things out so far, you can take away all bills, purchases, payments, stock and dues. Your items, customers, suppliers, staff and settings stay. This is possible until {day(data.until)}.</p>
          <button onClick={() => setAsking(true)}>Start clean…</button></>}
      <Problem text={error} />
      {asking && <Dialog title="Start clean?" onClose={() => setAsking(false)}>
        <Form label="Start clean tonight" onCancel={() => setAsking(false)} save={async () => { await post('clean-start', { code: typed }); setAsking(false); setTyped(''); reload(); }}>
          <div className="warning">This takes away {data.bills} bills, {data.purchases} purchases and {data.money} payments and expenses, with all stock, dues, salaries and orders. It cannot be undone. The law asks you to keep real bills for years, so do this only if all of them were for practice.</div>
          <p>It happens tonight, after the backup at 2 o'clock, and you can stop it until then. Afterwards enter your opening stock and what customers owe again, for example from Excel. Bill numbers start from 1.</p>
          <Text label="Type your shop code to confirm" value={typed} onChange={setTyped} required maxLength={60} autoComplete="off" hint={code} />
        </Form></Dialog>}
    </div>
  );
}

function BusinessForm({ business, edit, onSaved }: { business: Business & { code: string }; edit: boolean; onSaved: () => void }) {
  const [form, setForm] = useState({ ...business, gstin: business.gstin ?? '' });
  const [saved, setSaved] = useState(false);
  const set = (part: Partial<typeof form>) => { setForm({ ...form, ...part }); setSaved(false); };
  const fields = (
    <fieldset disabled={!edit}>
      <p>Shop code for signing in: <b>{business.code}</b></p>
      <Text label="Business name" value={form.name} onChange={(name) => set({ name })} required maxLength={120} />
      <div className="kinds" role="group" aria-label="Kind of shop"><span>What the shop also is</span>
        <label className="check"><input type="checkbox" checked={form.medical} onChange={(e) => set({ medical: e.target.checked })} /> Medical store: prescriptions, loose tablets, medicine register, refill reminders</label>
        <label className="check"><input type="checkbox" checked={form.distributor} onChange={(e) => set({ distributor: e.target.checked })} /> Distributor: beats, field orders, free goods, price lists, loading sheets</label></div>
      {form.distributor && <label className="check"><input type="checkbox" checked={form.visit_places} onChange={(e) => set({ visit_places: e.target.checked })} /> Note where the phone is when a salesperson visits a customer. Tell your salespeople first. Places are erased after a year.</label>}
      {form.medical && <Pick label="Ask for the doctor and patient on" value={form.rx_ask} onChange={(value) => set({ rx_ask: value as Business['rx_ask'] })}
        options={[['all', 'Every Schedule H, H1 and X medicine (what the law asks)'], ['H1', 'Only Schedule H1 and X']]} />}
      <Pick label="GST scheme" value={form.gst_scheme} onChange={(value) => set({ gst_scheme: value as Business['gst_scheme'] })} options={SCHEMES} />
      {form.gst_scheme !== 'unregistered' && <Text label="GSTIN" value={form.gstin} onChange={(gstin) => set({ gstin: gstin.toUpperCase() })} required maxLength={15} hint={gstinProblem(form.gstin ?? '')} />}
      {form.gst_scheme === 'unregistered' && <Pick label="State" value={form.state_code} onChange={(state_code) => set({ state_code })}
        options={[['', 'Choose'], ...Object.entries(STATES)]} />}
      <Text label="UPI ID" value={form.upi_id} onChange={(upi_id) => set({ upi_id: upi_id.trim() })} maxLength={160} placeholder="shopname@okbank" pattern="[A-Za-z0-9._\-]+@[A-Za-z][A-Za-z0-9]+"
        hint="The counter shows a QR code with the amount, and bills with dues print one" />
      <Text label="Phone on bills" value={form.phone} onChange={(phone) => set({ phone })} type="tel" pattern="[0-9+ \-]{0,20}" />
      <Text label="Message at the end of a bill" value={form.bill_footer} onChange={(bill_footer) => set({ bill_footer })} maxLength={300} placeholder="Thank you. Please visit again." />
      <Pick label="Weighing scale labels" value={form.scale_prefix} onChange={(scale_prefix) => set({ scale_prefix })}
        options={[['', 'The shop has no label scale'], ...[21, 22, 23, 24, 25, 26, 27, 28, 29].map((one): [string, string] => [String(one), `Labels start with ${one}`])]} />
      {form.scale_prefix && <Pick label="The label holds" value={form.scale_holds} onChange={(value) => set({ scale_holds: value as Business['scale_holds'] })}
        options={[['weight', 'The weight in grams'], ['price', 'The price, up to ₹999.99']]} />}
      {form.scale_prefix && <p className="quiet">Set the scale to print EAN-13: {form.scale_prefix}, five digits for the item, and five for the {form.scale_holds}. Then give each item its scale code under Items.</p>}
      <Field label="Largest discount without special permission (%)">
        <NumberInput places={0} value={form.discount_limit} onChange={(value) => set({ discount_limit: value ?? 0 })} required />
      </Field>
      <Amount label="Credit for customers without a limit of their own" value={form.usual_credit} onChange={(usual_credit) => set({ usual_credit })} hint="Empty means no limit" />
      <Amount label="Overdue amounts up to this do not stop credit" value={form.overdue_ignore} onChange={(value) => set({ overdue_ignore: value ?? 0 })} />
      <Amount label="Dues that anyone who takes payments may let go" value={form.let_go_limit} onChange={(value) => set({ let_go_limit: value ?? 0 })} hint="Such as the last ₹10. Above it a person needs the permission for credit limits." />
      <Pick label="When a bill has more than is in stock" value={form.stock_check} onChange={(value) => set({ stock_check: value as Business['stock_check'] })}
        options={[['off', 'Say nothing'], ['warn', 'Show a warning'], ['stop', 'Stop, unless the person may correct stock']]} />
      <div className="kinds" role="group" aria-label="Approvals"><span>Ask a second person to approve (leave empty for never)</span>
        <Amount label="Returns and credit notes above ₹" value={form.return_limit} onChange={(return_limit) => set({ return_limit })} />
        <Amount label="Stock taken off, at the selling price, above ₹" value={form.correction_limit} onChange={(correction_limit) => set({ correction_limit })} />
        <Field label="Selling prices lowered by more than (%)" hint="People whose role has “Approvals” can approve, and need nobody for their own work">
          <NumberInput places={0} value={form.price_cut_limit} onChange={(price_cut_limit) => set({ price_cut_limit })} />
        </Field></div>
      {form.gst_scheme === 'regular' && <Pick label="HSN codes need" value={String(form.hsn_digits)} onChange={(value) => set({ hsn_digits: Number(value) as 4 | 6 })} options={[['4', 'At least 4 digits: sales up to ₹5 crore a year'], ['6', 'At least 6 digits: sales above ₹5 crore a year']]} />}
      <div className="two"><Amount label="Interest a year on bills paid late (%)" value={form.late_bp} onChange={(value) => set({ late_bp: value ?? 0 })} hint="0 for none. You decide each time, under Instalments." />
        {form.late_bp > 0 && <Amount label="Days free after the due day" value={form.late_free} onChange={(value) => set({ late_free: value ?? 0 })} places={0} />}</div>
      <Amount label="Late marks that cost half a day of salary" value={form.late_marks} onChange={(late_marks) => set({ late_marks })} places={0} hint="Such as 3 in a month. Empty takes nothing off." />
      <Field label="Terms on quotations"><textarea value={form.quote_terms} onChange={(event) => set({ quote_terms: event.target.value })} maxLength={1000} rows={2} /></Field>
      <Field label="Terms on purchase orders"><textarea value={form.order_terms} onChange={(event) => set({ order_terms: event.target.value })} maxLength={1000} rows={2} /></Field>
      <Field label="Store credit and gift vouchers last (days)" hint="0 means they never expire">
        <NumberInput places={0} value={form.credit_days} onChange={(value) => set({ credit_days: value ?? 0 })} required />
      </Field>
      <label className="check"><input type="checkbox" checked={form.point_spend > 0} onChange={(e) => set({ point_spend: e.target.checked ? 10000 : 0 })} /> Give customers loyalty points</label>
      {form.point_spend > 0 && <>
        <Field label="One point for every ₹ spent">
          <NumberInput places={2} value={form.point_spend} onChange={(value) => set({ point_spend: value ?? 0 })} required />
        </Field>
        <Amount label="Points expire after (days)" places={0} value={form.point_days} onChange={(point_days) => set({ point_days })} hint="At least 30. Empty means never." />
        <Field label="A point is worth ₹" hint="When the customer uses it to pay">
          <NumberInput places={2} value={form.point_value} onChange={(value) => set({ point_value: value ?? 0 })} required />
        </Field>
      </>}
    </fieldset>
  );
  if (!edit) return fields;
  return (
    <Form save={async () => {
      const { name, gst_scheme, gstin, state_code, phone, bill_footer, discount_limit, credit_days, point_spend, point_value, upi_id, medical, distributor, rx_ask, scale_prefix, scale_holds, visit_places, usual_credit, overdue_ignore, let_go_limit, stock_check, return_limit, correction_limit, price_cut_limit, late_marks, quote_terms, order_terms, point_days, late_bp, late_free, hsn_digits } = form;
      const none = gst_scheme === 'unregistered';
      await patch('business', { name, gst_scheme, gstin: none ? null : gstin.trim(), ...(none ? { state_code } : {}), phone, bill_footer, discount_limit, credit_days, point_spend, point_value, upi_id, medical, distributor, rx_ask, scale_prefix, scale_holds, visit_places, usual_credit, overdue_ignore, let_go_limit, stock_check, return_limit, correction_limit, price_cut_limit, hsn_digits, point_days: point_days || null, late_bp, late_free, late_marks: late_marks || null, quote_terms, order_terms });
      setSaved(true);
      onSaved();
    }}>
      {fields}
      {saved && <p className="good" role="status">Saved. Counters pick this up within 5 minutes.</p>}
    </Form>
  );
}

interface Store { id: string; name: string; address: string; city: string; pincode: string; drug_licence: string; pharmacist: string; fssai: string; drug_licence_until: string | null; fssai_until: string | null; gstin: string | null }

export function StorePage({ onStores }: { onStores: () => void }) {
  const [adding, setAdding] = useState(false);
  const { can } = useMe();
  const { data, error, reload } = useLoad<Store[]>('stores');
  return (
    <Page title="Stores" actions={can('stores.list.edit') && <button className="primary" onClick={() => setAdding(true)}>Add store</button>}>
      <p className="quiet">Every store shares the items, prices, customers and suppliers. Stock, bills and cash are separate.
        A store in another state needs a GSTIN of its own.</p>
      {!data ? <Loading error={error} /> : data.map((store) => (
        <div className="card narrow" key={store.id}><StoreForm store={store} edit={can('stores.list.edit')} onSaved={() => { reload(); onStores(); }} /></div>
      ))}
      {adding && <Dialog title="Add store" onClose={() => setAdding(false)}>
        <StoreForm edit onSaved={() => { setAdding(false); reload(); onStores(); }} /></Dialog>}
    </Page>
  );
}

function StoreForm({ store, edit, onSaved }: { store?: Store; edit: boolean; onSaved: () => void }) {
  const { me } = useMe();
  const [licences, setLicences] = useState({ drug_licence: store?.drug_licence ?? '', pharmacist: store?.pharmacist ?? '', fssai: store?.fssai ?? '' });
  const licence = (label: string, field: keyof typeof licences, hint?: string) => (
    <Text label={label} value={licences[field]} onChange={(value) => setLicences({ ...licences, [field]: value })} maxLength={120} hint={hint} />
  );
  const [ends, setEnds] = useState({ drug_licence_until: store?.drug_licence_until ?? '', fssai_until: store?.fssai_until ?? '' });
  const until = (label: string, field: keyof typeof ends) => <Field label={label} hint="The page “Today” warns 60 days before"><input type="date" value={ends[field]} onChange={(event) => setEnds({ ...ends, [field]: event.target.value })} /></Field>;
  const [name, setName] = useState(store?.name ?? '');
  const [address, setAddress] = useState(store?.address ?? '');
  const [city, setCity] = useState(store?.city ?? '');
  const [pincode, setPincode] = useState(store?.pincode ?? '');
  const [gstin, setGstin] = useState(store?.gstin ?? '');
  const [saved, setSaved] = useState(false);
  const fields = (
    <fieldset disabled={!edit}>
      <Text label="Store name" value={name} onChange={setName} required maxLength={120} />
      <Field label="Address on bills"><textarea value={address} maxLength={500} rows={4} onChange={(e) => setAddress(e.target.value)} /></Field>
      <div className="two"><Text label="Town" value={city} onChange={setCity} maxLength={50} hint="For e-way bills" />
        <Text label="PIN code" value={pincode} onChange={setPincode} pattern="[1-9][0-9]{5}" inputMode="numeric" /></div>
      <Text label="GSTIN of this store" value={gstin} onChange={(value) => setGstin(value.toUpperCase())} maxLength={15}
        hint={gstinProblem(gstin) ?? 'Only if it is another one than the business has. It then files its own returns, and goods sent there get an invoice with GST.'} />
      {(me.medical || licences.drug_licence) && <>{licence('Drug licence numbers', 'drug_licence', 'Printed on every bill, such as 20B-12345, 21B-12346')}{until('Drug licences valid until', 'drug_licence_until')}{licence('Registered pharmacist', 'pharmacist', 'Name and registration number')}</>}
      {licence('FSSAI licence number', 'fssai', 'For shops that sell food. Printed on bills.')}
      {licences.fssai && until('FSSAI licence valid until', 'fssai_until')}
    </fieldset>
  );
  if (!edit) return fields;
  return <Form save={async () => {
    const body = { name, address, city, pincode, ...licences, drug_licence_until: ends.drug_licence_until || null, fssai_until: ends.fssai_until || null, gstin: gstin.trim() || null };
    await (store ? patch(`stores/${store.id}`, body) : post('stores', body));
    setSaved(true);
    onSaved();
  }}>{fields}{saved && <p className="good" role="status">Saved.</p>}</Form>;
}

// ---- Printing on this device ----

export function PrintingPage() {
  const [printers, set] = usePrinters();
  return (
    <Page title="Printing on this device">
      <div className="card narrow form">
        <Pick label="Bill paper" value={printers.paper} onChange={(paper) => set({ paper: paper as typeof printers.paper })}
          options={[['80', 'Till roll, 80 mm'], ['58', 'Till roll, 58 mm'], ['A4', 'A4 sheet']]} />
        <label className="check"><input type="checkbox" checked={printers.auto} onChange={(e) => set({ auto: e.target.checked })} /> Print every bill as soon as it is saved</label>
        <p className="quiet">These settings are only for this device. In the print window choose no margins and 100% scale.</p>
      </div>
      <DirectDevices printers={printers} set={set} />
    </Page>
  );
}

/** Needs Chrome or Edge on a computer or an Android phone. Elsewhere the print window does the work. */
function DirectDevices({ printers, set }: { printers: Printers; set: (change: Partial<Printers>) => void }) {
  const { busy, error, run } = useAction();
  const scale = useScale();
  const [tried, setTried] = useState(false);
  const speeds = SPEEDS.map((one): [string, string] => [String(one), String(one)]);
  if (!canUse.usb() && !canUse.serial()) return <p className="quiet">To print receipts without the print window, or to read a weighing scale, open this page in Chrome or Edge.</p>;
  return <>
    <div className="card narrow form"><h2>Receipt printer</h2>
      <Pick label="Print receipts" value={printers.direct} onChange={(direct) => { setTried(false); set({ direct: direct as Printers['direct'], printer: undefined }); }} options={[
        ['no', 'Through the print window'], ...(canUse.usb() ? [['usb', 'Straight to a USB printer'] as [string, string]] : []),
        ...(canUse.serial() ? [['serial', 'Straight to a Bluetooth or serial printer'] as [string, string]] : [])]} />
      {printers.direct !== 'no' && <>
        <p className="quiet">Faster, and it cuts the paper. For receipt printers that understand ESC/POS, which nearly all do. On Windows a USB printer often works only as a serial one. If the printer does not answer, the print window opens instead.</p>
        {printers.direct === 'serial' && <Pick label="Speed (baud)" value={String(printers.printer_speed)} onChange={(speed) => set({ printer_speed: Number(speed) })} options={speeds} />}
        <div className="actions"><button className={printers.printer ? '' : 'primary'} disabled={busy} onClick={() => void run(async () => set({ printer: await choose(printers.direct as 'usb' | 'serial') }))}>{printers.printer ? 'Choose another printer' : 'Choose the printer'}</button>
          {printers.printer && <button disabled={busy} onClick={() => void run(async () => { await testPrint(printers.paper); setTried(true); })}>Print a test</button>}
          {printers.printer && <button disabled={busy} onClick={() => void run(openDrawer)}>Open the cash drawer</button>}</div>
        {tried && <p className="good" role="status">Sent to the printer.</p>}
        <label className="check"><input type="checkbox" checked={printers.drawer} onChange={(e) => set({ drawer: e.target.checked })} /> Open the cash drawer when cash is taken</label></>}
      <Problem text={error} />
    </div>
    {canUse.serial() && <div className="card narrow form"><h2>Weighing scale</h2>
      <p className="quiet">For a scale with a cable that sends the weight all the time. Items sold by the kilo or gram then get their weight by themselves on “Make bills”.</p>
      {printers.scale && <Pick label="Speed (baud)" value={String(printers.scale_speed)} onChange={(speed) => set({ scale_speed: Number(speed) })} options={speeds} />}
      <div className="actions"><button disabled={busy} onClick={() => void run(async () => set({ scale: await choose('serial') }))}>{printers.scale ? 'Choose another scale' : 'Choose the scale'}</button>
        {printers.scale && <button onClick={() => set({ scale: undefined })}>Do not use the scale</button>}</div>
      {printers.scale && <p role="status">{scale.weight ? <>On the scale: <b>{quantity(scale.weight.grams)} kg</b></> : 'Nothing comes from the scale yet. Check the cable and the speed.'}</p>}
    </div>}
    <div className="card narrow form"><h2>Second screen for the customer</h2>
      <p>Shows the bill, the total and the code for UPI. Move the window to the other screen and press “Full screen”.</p>
      <div className="actions"><button onClick={openSecondScreen}>Open the second screen</button></div>
    </div>
  </>;
}

// ---- Staff ----

interface Person { id: string; username: string; name: string; role_id: string; role: string; active: boolean; store_id: string | null; store: string | null; blocked_reason: string | null; last_seen: string | null; email: string | null; phone: string | null; google_email: string | null; has_password: boolean }
interface Role { id: string; name: string; is_owner: boolean; permissions: string[]; people: number; discount_limit: number | null }

export function StaffPage() {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Person[]>('users');
  const roles = useLoad<Role[]>(can('staff.roles.view') ? 'roles' : null);
  const [open, setOpen] = useState<Person | 'new'>();
  const [removing, setRemoving] = useState<Person>();
  const edit = can('staff.people.edit');
  const close = () => setOpen(undefined);
  // Only roles that this person is allowed to give.
  const choices = (roles.data ?? []).filter((role) => role.permissions.every((one) => me.may_give.includes(one)));
  return (
    <Page title="Staff" actions={edit && choices.length > 0 && <button className="primary" onClick={() => setOpen('new')}>Add person</button>}>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} columns={[
          { title: 'Name', get: (row) => row.name },
          { title: 'Username', get: (row) => row.username },
          { title: 'Email or phone', get: (row) => [row.email, row.phone].filter(Boolean).join(', ') },
          { title: 'Role', get: (row) => row.role },
          ...(me.stores.length > 1 ? [{ title: 'Store', get: (row: Person) => row.store ?? 'All stores' }] : []),
          { title: 'Can sign in', get: (row) => (row.active ? 'Yes' : 'No'), 
            show: (row) => (row.blocked_reason != null ? <Tag tone="warn">Blocked by support</Tag> : row.active ? 'Yes' : <Tag tone="warn">No</Tag>) },
          { title: 'Last here', get: (row) => row.last_seen, kind: 'time' },
        ]} />
      )}
      {open && <PersonDialog person={open === 'new' ? undefined : open} roles={choices} onClose={close} onSaved={() => { close(); reload(); }}
        onRemove={() => { setRemoving(open as Person); close(); }} />}
      {removing && <Confirm title={`Remove ${removing.name}?`} label="Remove" onClose={() => setRemoving(undefined)}
        text="They are signed out and leave this list. Their name stays on old bills and in the change history. This cannot be undone. To stop someone for a while, untick “Can sign in” instead."
        action={async () => { await remove(`users/${removing.id}`); setRemoving(undefined); reload(); }} />}
    </Page>
  );
}

function PersonDialog({ person, roles, onClose, onSaved, onRemove }: { person?: Person; roles: Role[]; onClose: () => void; onSaved: () => void; onRemove: () => void }) {
  const { me } = useMe();
  const [name, setName] = useState(person?.name ?? '');
  const [store, setStore] = useState(person ? person.store_id ?? '' : me.store_id ?? '');
  const [username, setUsername] = useState('');
  const [role, setRole] = useState(person?.role_id ?? '');
  const [password, setPassword] = useState('');
  const [active, setActive] = useState(person?.active ?? true);
  const [email, setEmail] = useState(person?.email ?? '');
  const [phone, setPhone] = useState(person?.phone ?? '');
  const ways = useLoad<{ ways: Ways }>('sign-up').data?.ways;
  const own = person?.id === me.id;
  // With an address that a code or Google can reach, a person needs no password.
  const reachable = Boolean(ways && ((email && (ways.email || ways.google)) || (phone && ways.phone)));
  const options: [string, string][] = roles.map((one) => [one.id, one.name]);
  if (person && !roles.some((one) => one.id === person.role_id)) options.unshift([person.role_id, person.role]);
  return (
    <Dialog title={person ? person.name : 'Add person'} onClose={onClose}>
      <Form onCancel={onClose} save={async () => {
        if (person) {
          if (email !== (person.email ?? '') || phone !== (person.phone ?? '')) await patch(`users/${person.id}`, { email: email || null, phone: phone || null });
          if (name !== person.name || role !== person.role_id || active !== person.active || store !== (person.store_id ?? '')) {
            await patch(`users/${person.id}`, { name, role_id: role, active, store_id: store || null });
          }
          if (password) await post(`users/${person.id}/password`, { password });
        } else {
          await post('users', { name, username, role_id: role, password: password || null, email: email || null, phone: phone || null, store_id: store || null });
        }
        onSaved();
      }}>
        <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus />
        {!person && <Text label="Username" value={username} onChange={setUsername} required autoComplete="off" pattern="\s*[A-Za-z0-9._\-]{2,40}\s*" title="Letters, digits, dots, dashes" />}
        <Pick label="Role" value={role} onChange={setRole} required options={[...(person ? [] : [['', 'Choose'] as [string, string]]), ...options]} />
        {me.stores.length > 1 && !me.store_id && <Pick label="Works in" value={store} onChange={setStore}
          options={[['', 'All stores'], ...me.stores.map((one) => [one.id, one.name] as [string, string])]} />}
        <Text label="Email" type="email" value={email} onChange={setEmail} disabled={own} maxLength={200} autoComplete="off"
          hint={own ? 'Change your own under “My account”' : person?.google_email ? `Google is connected as ${person.google_email}` : ways?.google ? 'They can sign in with a code or Google' : 'They can sign in with it'} />
        <Text label="Mobile number" type="tel" value={phone} onChange={setPhone} disabled={own} maxLength={20} autoComplete="off"
          hint={own ? undefined : 'They can sign in with it. Please check it twice.'} />
        <Text label={person ? 'New password' : 'Password'} type="password" value={password} onChange={setPassword} required={!person && !reachable} minLength={8} autoComplete="new-password"
          hint={person ? 'Leave empty to keep the old one. A new one signs them out everywhere.' : reachable ? 'At least 8 characters. Leave it empty if they only use codes or Google.' : 'At least 8 characters'} />
        {person && <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Can sign in</label>}
        {person && person.blocked_reason != null && <p className="warning">Blocked by RetailersWish support: {person.blocked_reason}</p>}
        {person && person.id !== me.id && <button type="button" className="plain link" onClick={onRemove}>Remove this person</button>}
      </Form>
    </Dialog>
  );
}

// ---- Roles ----

type Catalogue = Record<string, { label: string; tabs: Record<string, { label: string; actions: string[] }> }>;

/** The service's own panel uses this page too, for the roles of its team. */
export function RolesPage({ permission = 'staff.roles.edit' }: { permission?: string }) {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Role[]>('roles');
  const catalogue = useLoad<Catalogue>('permissions');
  const [open, setOpen] = useState<Role | 'new'>();
  const [removing, setRemoving] = useState<Role>();
  const close = () => setOpen(undefined);
  const mayEdit = (role: Role) => can(permission) && !role.is_owner && role.permissions.every((one) => me.may_give.includes(one));
  return (
    <Page title="Roles and permissions" actions={can(permission) && <button className="primary" onClick={() => setOpen('new')}>Add role</button>}>
      <p className="quiet">A role decides which tabs a person sees and what they may change.</p>
      {!data || !catalogue.data ? <Loading error={error ?? catalogue.error} /> : <>
        <Table rows={data} rowKey={(row) => row.id} onRow={setOpen} columns={[
          { title: 'Role', get: (row) => row.name },
          { title: 'People', get: (row) => row.people, kind: 'count' },
          { title: 'Access', get: (row) => (row.is_owner ? 'Everything' : `${row.permissions.length} permissions`) },
        ]} />
        {open && (
          <RoleDialog key={open === 'new' ? 'new' : open.id} role={open === 'new' ? undefined : open} catalogue={catalogue.data}
            edit={open === 'new' || mayEdit(open)} onClose={close} onSaved={() => { close(); reload(); }}
            onRemove={() => { setRemoving(open as Role); close(); }} />
        )}
        {removing && <Confirm title={`Delete ${removing.name}?`} text="Nobody may be using the role." label="Delete role" onClose={() => setRemoving(undefined)}
          action={async () => { await remove(`roles/${removing.id}`); setRemoving(undefined); reload(); }} />}
      </>}
    </Page>
  );
}

function RoleDialog({ role, catalogue, edit, onClose, onSaved, onRemove }: {
  role?: Role; catalogue: Catalogue; edit: boolean; onClose: () => void; onSaved: () => void; onRemove: () => void;
}) {
  const { me } = useMe();
  const [name, setName] = useState(role?.name ?? '');
  const [chosen, setChosen] = useState(new Set(role?.permissions));
  const [most, setMost] = useState<number | null>(role?.discount_limit ?? null);
  const toggle = (feature: string, tab: string, action: string, on: boolean) => {
    const next = new Set(chosen);
    const code = `${feature}.${tab}.${action}`, { actions } = catalogue[feature].tabs[tab];
    if (on) {
      next.add(code);
      if (actions.includes('view')) next.add(`${feature}.${tab}.view`); // Changing needs seeing.
    } else {
      next.delete(code);
      if (action === 'view') next.delete(`${feature}.${tab}.edit`);
    }
    setChosen(next);
  };
  const box = (feature: string, tab: string, action: string, label: string) => {
    const code = `${feature}.${tab}.${action}`;
    if (!catalogue[feature].tabs[tab].actions.includes(action)) return null;
    // People cannot give access that they do not have.
    return <input type="checkbox" aria-label={`${label}: ${action === 'view' ? 'see' : 'change'}`} checked={chosen.has(code)}
      disabled={!edit || !me.may_give.includes(code)} onChange={(event) => toggle(feature, tab, action, event.target.checked)} />;
  };
  const grid = (
    <table className="grid-table">
      <thead><tr><th>Tab</th><th>See</th><th>Use or change</th></tr></thead>
      {Object.entries(catalogue).map(([feature, { label, tabs }]) => (
        <tbody key={feature}>
          <tr><th colSpan={3}>{label}</th></tr>
          {Object.entries(tabs).map(([tab, details]) => (
            <tr key={tab}><td>{details.label}</td><td>{box(feature, tab, 'view', details.label)}</td><td>{box(feature, tab, 'edit', details.label)}</td></tr>
          ))}
        </tbody>
      ))}
    </table>
  );
  return (
    <Dialog title={role?.name ?? 'Add role'} onClose={onClose} wide>
      {edit ? (
        <Form onCancel={onClose} save={async () => {
          const body = { name, permissions: [...chosen], discount_limit: most };
          if (role) await patch(`roles/${role.id}`, body); else await post('roles', body);
          onSaved();
        }}>
          <Text label="Role name" value={name} onChange={setName} required maxLength={120} autoFocus />
          <Amount label="Largest discount on a bill (%)" places={0} value={most} onChange={setMost} max={100} hint="Empty means the limit under Business details" />
          {grid}
          {role && <button type="button" className="plain link" onClick={onRemove}>Delete this role</button>}
        </Form>
      ) : <>{role?.is_owner && <p>The owner always has full access.</p>}{grid}</>}
    </Dialog>
  );
}

// ---- Change history ----

export interface Change { id: number; at: string; by: string; action: string; table_name: string; before: Record<string, unknown> | null; after: Record<string, unknown> | null }
const TABLES: Record<string, string> = { holidays: 'Holiday', staff_extras: 'Bonus or deduction', recipes: 'Kit or recipe', item_barcodes: 'Another barcode', bank_rules: 'Rule for the bank statement', assets: 'Equipment', businesses: 'Business', stores: 'Store', users: 'Staff', roles: 'Role', items: 'Item', parties: 'Customer or supplier', employees: 'Employee', subscriptions: 'Subscription', plan_payments: 'Subscription payment', subscription_addons: 'Subscription add-on', repeating_expenses: 'Monthly expense', cash_plans: 'Planned money', member_levels: 'Member level', instalment_plans: 'Instalment plan', work_orders: 'Repair or alteration', standing_orders: 'Daily delivery', sales_targets: 'Sales target', crate_kinds: 'Kind of crate', shop_keys: 'Key of an outside service', clean_starts: 'Clean start', repeating_journals: 'Monthly journal entry' };
const ACTIONS: Record<string, string> = { insert: 'Added', update: 'Changed', delete: 'Deleted' };
const HIDDEN = new Set(['google_sub', 'email_verified_at', 'phone_verified_at', 'invoice', 'link', 'id', 'business_id', 'created_at', 'password_hash', 'name', 'addons']);
const PAISE = new Set(['price', 'mrp', 'cost', 'amount', 'advance_cut', 'deposit', 'interest']);

export function details({ before, after }: Change): string {
  const show = (key: string, value: unknown) => {
    if (value == null || value === '') return 'empty';
    if (PAISE.has(key)) return `₹${Number(value) / 100}`;
    if (key === 'gst_bp') return `${Number(value) / 100}%`;
    if (key === 'low_stock') return String(Number(value) / 1000);
    if (Array.isArray(value)) return `${value.length} permissions`;
    return typeof value === 'boolean' ? (value ? 'yes' : 'no') : String(value);
  };
  const label = (key: string) => (key === 'gst_bp' ? 'GST' : key.replaceAll('_', ' '));
  if (before && after) {
    return Object.keys(after).filter((key) => key !== 'invoice' && key !== 'google_sub' && JSON.stringify(before[key]) !== JSON.stringify(after[key])).map((key) => {
      const old = before[key], next = after[key];
      if (Array.isArray(old) && Array.isArray(next)) {
        const added = next.filter((one) => !old.includes(one)), gone = old.filter((one) => !next.includes(one));
        return [added.length && `gave ${added.join(', ')}`, gone.length && `took away ${gone.join(', ')}`].filter(Boolean).join('; ');
      }
      return `${label(key)}: ${show(key, old)} → ${show(key, next)}`;
    }).join(', ');
  }
  return Object.entries(after ?? before ?? {}).filter(([key, value]) => !HIDDEN.has(key) && !key.endsWith('_id') && value != null && value !== '')
    .map(([key, value]) => `${label(key)}: ${show(key, value)}`).join(', ');
}

export const whatChanged = (row: Change) => {
  const table = TABLES[row.table_name] ?? row.table_name.replaceAll('_', ' ');
  return `${ACTIONS[row.action.toLowerCase()] ?? row.action} ${table.toLowerCase()} ${(row.after?.name ?? row.before?.name ?? '') as string}`;
};

export function HistoryPage() {
  const { data, error } = useLoad<Change[]>('changes?limit=100');
  const [more, setMore] = useState<Change[]>([]);
  const [end, setEnd] = useState(false);
  const [problem, setProblem] = useState('');
  if (!data) return <Page title="Change history"><Loading error={error} /></Page>;
  const rows = [...data, ...more];
  return (
    <Page title="Change history">
      <p className="quiet">Who changed settings, staff, items, customers and suppliers. Nobody can edit this list.</p>
      <Table rows={rows} rowKey={(row) => String(row.id)} name="Change history" columns={[
        { title: 'Time', get: (row) => row.at, kind: 'time' },
        { title: 'By', get: (row) => row.by },
        { title: 'What', get: whatChanged },
        { title: 'Details', get: details },
      ]} />
      <Problem text={problem} />
      {!end && rows.length >= 100 && (
        <button onClick={() => void get<Change[]>(`changes?limit=100&before_id=${rows.at(-1)!.id}`).then((older) => {
          setMore([...more, ...older]);
          setEnd(older.length < 100);
        }, (reason) => setProblem(reason.message))}>Show older</button>
      )}
    </Page>
  );
}

