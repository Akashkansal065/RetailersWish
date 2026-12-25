import { useEffect, useState } from 'react';
import { get, patch, post, remove, request } from '../api';
import { day, download, downloadCsv, isoDay, METHODS, quantity, rupees, whatsapp } from '../format';
import { printPayslip, type Payslip } from '../printing';
import {
  Amount, BankPick, Confirm, Dialog, Form, Loading, MethodPick, Page, Pick, Problem, storeColumn, Table, Tag, Text, Tile, useAction, useLoad, useMe,
} from '../ui';
import { LeaveRequests, LeavingDialog, MyLeave, ThingsDialog, type MyTime } from './StaffMore';

// ---- Months ----

const monthName = (month: string) => new Date(`${month}-01T00:00:00Z`).toLocaleDateString('en-IN', { month: 'long', year: 'numeric', timeZone: 'UTC' });
/** The month this many months away from another one. */
function moved(month: string, by: number): string {
  const date = new Date(`${month}-01T00:00:00Z`);
  date.setUTCMonth(date.getUTCMonth() + by);
  return date.toISOString().slice(0, 7);
}
const thisMonth = () => isoDay().slice(0, 7);
const daysIn = (month: string) => new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5)), 0)).getUTCDate();
/** A date moved by some days. */
const movedDay = (date: string, by: number) => new Date(Date.parse(`${date}T00:00:00Z`) + by * 86_400_000).toISOString().slice(0, 10);

const MonthPick = ({ value, onChange }: { value: string; onChange: (month: string) => void }) => (
  <Pick label="Month" value={value} onChange={onChange}
    options={Array.from({ length: 13 }, (_, back) => moved(thisMonth(), -back)).map((one) => [one, monthName(one)])} />
);

// ---- Employees ----

interface Employee {
  id: string; name: string; phone: string; title: string; joined: string; left_on: string | null;
  device_number: string; weekly_off: number | null; leave_days: number; leave_carry: number; leave_brought: number; off_work: string; store_id: string; store: string;
}
const WEEK = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const gone = (one: { left_on: string | null }) => one.left_on != null && one.left_on < isoDay();

export function EmployeesPage() {
  const { can, several } = useMe();
  const { data, error, reload } = useLoad<Employee[]>('employees');
  const [open, setOpen] = useState<Employee | 'new'>();
  const [pay, setPay] = useState<Employee>();
  const [things, setThings] = useState<Employee>();
  const [leaving, setLeaving] = useState<Employee>();
  const edit = can('staff.employees.edit');
  return (
    <Page title="Employees" actions={edit && <button className="primary" onClick={() => setOpen('new')}>Add employee</button>}>
      <p className="quiet">Everyone the shop pays. Logins are separate: they are under “Staff” in the settings.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} name="Employees" empty="Nobody yet. Add the people you pay." columns={[
          { title: 'Name', get: (row) => row.name, show: (row) => <>{row.name} {gone(row) && <Tag>Left</Tag>}</> },
          { title: 'Work', get: (row) => row.title },
          { title: 'Phone', get: (row) => row.phone },
          ...(several ? [storeColumn] : []),
          { title: 'Joined', get: (row) => row.joined, kind: 'day' },
          { title: 'Weekly day off', get: (row) => (row.weekly_off == null ? '' : WEEK[row.weekly_off]) },
          { title: ' ', get: () => '', show: (row: Employee) => <span className="actions">
            {can('staff.salaries.view') && <button className="plain link" onClick={(event) => { event.stopPropagation(); setPay(row); }}>Salary</button>}
            <button className="plain link" onClick={(event) => { event.stopPropagation(); setThings(row); }}>Papers and things</button>
            {can('staff.salaries.view') && row.left_on && <button className="plain link" onClick={(event) => { event.stopPropagation(); setLeaving(row); }}>Final payment</button>}</span> },
        ]} />
      )}
      {open && <Dialog title={open === 'new' ? 'Add employee' : open.name} onClose={() => setOpen(undefined)}>
        <EmployeeForm person={open === 'new' ? undefined : open} onClose={() => setOpen(undefined)} onSaved={(added) => {
          setOpen(undefined);
          reload();
          if (added && can('staff.salaries.edit')) setPay(added); // The next thing anyone needs.
        }} /></Dialog>}
      {pay && <PayDialog person={pay} onClose={() => setPay(undefined)} />}
      {things && <ThingsDialog person={things} edit={edit} onClose={() => setThings(undefined)} />}
      {leaving && <LeavingDialog person={leaving} edit={can('staff.salaries.edit')} onClose={() => setLeaving(undefined)} />}
    </Page>
  );
}

function EmployeeForm({ person, onClose, onSaved }: { person?: Employee; onClose: () => void; onSaved: (added?: Employee) => void }) {
  const { me, store } = useMe();
  const [id] = useState(() => person?.id ?? crypto.randomUUID());
  const [name, setName] = useState(person?.name ?? '');
  const [title, setTitle] = useState(person?.title ?? '');
  const [phone, setPhone] = useState(person?.phone ?? '');
  const [storeId, setStoreId] = useState(person?.store_id ?? store?.id ?? me.stores[0].id);
  const [joined, setJoined] = useState(person?.joined ?? isoDay());
  const [left, setLeft] = useState(person?.left_on ?? '');
  const [off, setOff] = useState(person?.weekly_off == null ? '' : String(person.weekly_off));
  const [device, setDevice] = useState(person?.device_number ?? '');
  const [leave, setLeave] = useState<number | null>(person?.leave_days ?? 0);
  const [carry, setCarry] = useState<number | null>(person?.leave_carry ?? 0);
  const [brought, setBrought] = useState<number | null>(person?.leave_brought ?? 0);
  const [offWork, setOffWork] = useState(person?.off_work ?? 'nothing');
  return (
    <Form onCancel={onClose} save={async () => {
      const body = { name, title, phone, store_id: storeId, joined, weekly_off: off === '' ? null : Number(off), device_number: device, leave_days: leave ?? 0,
        leave_carry: carry ?? 0, leave_brought: brought ?? 0, off_work: offWork };
      if (person) {
        await patch(`employees/${id}`, { ...body, left_on: left || null });
        onSaved();
      } else {
        await post('employees', { ...body, id });
        onSaved({ ...body, id, left_on: null, store: '' });
      }
    }}>
      <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus />
      <div className="two">
        <Text label="Work" value={title} onChange={setTitle} maxLength={60} placeholder="Cashier, helper, driver" />
        <Text label="Phone" value={phone} onChange={setPhone} type="tel" pattern="[0-9+ \-]{0,20}" />
      </div>
      {me.stores.length > 1 && !me.store_id && <Pick label="Store" value={storeId} onChange={setStoreId} options={me.stores.map((one) => [one.id, one.name])} />}
      <div className="two">
        <Text label="First day of work" type="date" value={joined} onChange={setJoined} required />
        {person && <Text label="Last day of work" type="date" value={left} onChange={setLeft} min={joined} hint="Only when they leave" />}
      </div>
      <div className="two">
        <Pick label="Weekly day off" value={off} onChange={setOff} options={[['', 'None'], ...WEEK.map((one, place): [string, string] => [String(place), one])]} />
        <Text label="Number on the fingerprint device" value={device} onChange={setDevice} pattern="[A-Za-z0-9]{0,20}" maxLength={20} hint="Only if the shop has such a device for attendance" />
        <Amount label="Paid leave days in a year" value={leave} onChange={setLeave} places={0} />
      </div>
      <Pick label="For work on a day off or a holiday" value={offWork} onChange={setOffWork}
        options={[['nothing', 'Nothing more'], ['pay', "Another day's pay"], ['leave', 'A day of leave']]} />
      <div className="two">
        <Amount label="Unused leave days that go into the next year" value={carry} onChange={setCarry} places={0} hint="At most this many" />
        <Amount label="Leave days left from before this software" value={brought} onChange={setBrought} places={0} />
      </div>
    </Form>
  );
}

// ---- What they earn ----

interface PayTerms {
  id: string; starts: string; pay_type: 'monthly' | 'daily'; amount: number; basic: number | null; overtime_rate: number;
  pf: boolean; esi: boolean; ptax: number; ptax_feb: number | null; tds: number; pay_to: string; by: string;
}
interface PayDetails {
  user_id: string | null; salesperson_id: string | null; terms: PayTerms[]; uan: string; esi_number: string; pan: string;
  users: { id: string; name: string; username: string }[]; salespeople: { id: string; name: string }[];
}
interface Paid { id: string; name: string; joined: string }
const PER = { monthly: 'a month', daily: 'a day' };

function PayDialog({ person, onClose }: { person: Paid; onClose: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<PayDetails>(`employees/${person.id}/pay`);
  const [changing, setChanging] = useState(false);
  const now = data?.terms.find((one) => one.starts <= isoDay()) ?? data?.terms.at(-1);
  const edit = can('staff.salaries.edit');
  return (
    <Dialog title={`Salary of ${person.name}`} onClose={onClose}>
      {!data ? <Loading error={error} /> : edit && (changing || !now) ? (
        <TermsForm person={person} data={data} now={now} onClose={now ? () => setChanging(false) : onClose}
          onSaved={() => { if (now) { setChanging(false); reload(); } else onClose(); }} />
      ) : !now ? <p>No salary is set yet.</p> : <>
        <dl className="facts">
          <dt>Salary</dt><dd><b>{rupees(now.amount)} {PER[now.pay_type]}</b></dd>
          {now.basic != null && <><dt>Basic pay in it</dt><dd>{rupees(now.basic)}</dd></>}
          {now.overtime_rate > 0 && <><dt>Overtime</dt><dd>{rupees(now.overtime_rate)} an hour</dd></>}
          <dt>PF and ESI</dt><dd>{[now.pf && 'PF', now.esi && 'ESI'].filter(Boolean).join(' and ') || 'None'}</dd>
          {now.ptax > 0 && <><dt>Professional tax</dt><dd>{rupees(now.ptax)} a month</dd></>}
          {now.tds > 0 && <><dt>Income tax (TDS)</dt><dd>{rupees(now.tds)} a month</dd></>}
          {now.pay_to && <><dt>Pay to</dt><dd>{now.pay_to}</dd></>}
        </dl>
        <Table rows={data.terms} rowKey={(row) => row.id} columns={[
          { title: 'From', get: (row) => row.starts, kind: 'day' },
          { title: 'Salary', get: (row) => row.amount, show: (row) => `${rupees(row.amount)} ${PER[row.pay_type]}` },
          { title: 'Set by', get: (row) => row.by },
        ]} />
        {edit && <div className="actions end"><button className="primary" onClick={() => setChanging(true)}>Change salary</button></div>}
        <NumbersForm person={person} data={data} edit={edit} onSaved={reload} />
      </>}
    </Dialog>
  );
}

function TermsForm({ person, data, now, onClose, onSaved }: {
  person: Paid; data: PayDetails; now?: PayTerms; onClose: () => void; onSaved: () => void;
}) {
  const [id] = useState(() => crypto.randomUUID());
  const [starts, setStarts] = useState(now ? `${thisMonth()}-01` < person.joined ? person.joined : `${thisMonth()}-01` : person.joined);
  const [type, setType] = useState<string>(now?.pay_type ?? 'monthly');
  const [amount, setAmount] = useState<number | null>(now?.amount ?? null);
  const [basic, setBasic] = useState<number | null>(now?.basic ?? null);
  const [overtime, setOvertime] = useState<number | null>(now?.overtime_rate || null);
  const [pf, setPf] = useState(now?.pf ?? false);
  const [esi, setEsi] = useState(now?.esi ?? false);
  const [ptax, setPtax] = useState<number | null>(now?.ptax || null);
  const [ptaxFeb, setPtaxFeb] = useState<number | null>(now?.ptax_feb ?? null);
  const [tds, setTds] = useState<number | null>(now?.tds || null);
  const [arrears, setArrears] = useState<number>();
  if (arrears) return <ArrearsForm person={person} amount={arrears} onDone={onSaved} />;
  const [payTo, setPayTo] = useState(now?.pay_to ?? '');
  const [user, setUser] = useState(data.user_id ?? '');
  const [seller, setSeller] = useState(data.salesperson_id ?? '');
  return (
    <Form onCancel={onClose} save={async () => {
      await post(`employees/${person.id}/pay`, {
        id, starts, pay_type: type, amount, basic, overtime_rate: overtime ?? 0, pf, esi, ptax: ptax ?? 0, ptax_feb: ptaxFeb, tds: tds ?? 0, pay_to: payTo,
        user_id: user || null, salesperson_id: seller || null,
      });
      const back = now && starts < `${thisMonth()}-01` ? (await get<{ arrears: number }>(`employees/${person.id}/arrears?since=${starts}`)).arrears : 0;
      if (back) setArrears(back);
      else onSaved();
    }}>
      <div className="two">
        <Pick label="Paid" value={type} onChange={setType} options={[['monthly', 'By the month'], ['daily', 'By the day']]} />
        <Amount label={type === 'monthly' ? 'Salary for a month' : 'Wage for a day'} value={amount} onChange={setAmount} required autoFocus />
      </div>
      <div className="two">
        <Text label="From this day" type="date" value={starts} onChange={setStarts} min={person.joined} required />
        <Amount label="Overtime for an hour" value={overtime} onChange={setOvertime} hint={amount ? <button type="button" className="plain link"
          onClick={() => setOvertime(Math.round((2 * amount) / (type === 'monthly' ? 26 : 1) / 8 / 100) * 100)}>Twice the usual hour, for 8 hours a day</button> : undefined} />
      </div>
      <Text label="Pay to" value={payTo} onChange={setPayTo} maxLength={300} hint="Their UPI ID or bank account, for your own reference" />
      {data.salespeople.length > 0 && <Pick label="Add the commission of salesperson" value={seller} onChange={setSeller}
        options={[['', 'No commission'], ...data.salespeople.map((one): [string, string] => [one.id, one.name])]} />}
      <Pick label="Login that may see these payslips" value={user} onChange={setUser}
        options={[['', 'None'], ...data.users.map((one): [string, string] => [one.id, `${one.name} (${one.username})`])]} />
      <h3>PF, ESI and professional tax</h3>
      <label className="check"><input type="checkbox" checked={pf} onChange={(e) => setPf(e.target.checked)} /> Take off PF (12%, and the shop pays the same)</label>
      <label className="check"><input type="checkbox" checked={esi} onChange={(e) => setEsi(e.target.checked)} /> Take off ESI (0.75%, and the shop pays 3.25%)</label>
      {(pf || esi) && <Amount label="Basic pay in the salary" value={basic} onChange={setBasic} hint="Leave empty when all of it is basic pay. At least half of what they earn counts as wages." />}
      <div className="two"><Amount label="Professional tax for a month" value={ptax} onChange={setPtax} hint="Set by your state. Leave empty if there is none." />
        <Amount label="Professional tax in February" value={ptaxFeb} onChange={setPtaxFeb} hint="Only if your state asks for another amount" /></div>
      <Amount label="Income tax (TDS) for a month" value={tds} onChange={setTds} hint="Leave empty when there is none. Under the new tax rules that is usual up to ₹12.75 lakh a year." />
      {now && <TaxHelp id={person.id} onUse={setTds} />}
      <p className="quiet">Ask your accountant who needs PF, ESI, professional tax and TDS.</p>
    </Form>
  );
}

/** A raise for months that have their payslips already. */
function ArrearsForm({ person, amount: given, onDone }: { person: Paid; amount: number; onDone: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [amount, setAmount] = useState<number | null>(given);
  return <Form label="Add to the next payslip" onCancel={onDone} save={async () => {
    if (amount) await post('staff-extras', { id, employee_ids: [person.id], day: isoDay(), amount, note: 'Raise for earlier months', kind: 'arrears' });
    onDone();
  }}>
    <p>The new salary is saved. Payslips of earlier months were made with the old one. The difference is {rupees(given)}.</p>
    <Amount label="Pay with this month's salary" value={amount} onChange={setAmount} />
  </Form>;
}

interface Estimate { year: string; income: number; tax: number; taken: number; months_left: number; months_assumed: number; monthly: number; known: boolean }

/** Only a start for the talk with the accountant. */
function TaxHelp({ id, onUse }: { id: string; onUse: (amount: number) => void }) {
  const [found, setFound] = useState<Estimate>();
  const { busy, error, run } = useAction();
  if (!found) return <><button type="button" disabled={busy} onClick={() => void run(async () => setFound(await get(`employees/${id}/tax`)))}>Estimate the income tax</button><Problem text={error} /></>;
  return <div className="bar"><div>{!found.known && <p><b>These are last year's tax rules.</b> Ask your accountant for this year's.</p>}
    <p>At the salary set now, about {rupees(found.income)} in {found.year}. Tax on it under the new rules: {rupees(found.tax)}. {found.taken > 0 && `${rupees(found.taken)} was taken off already. `}
      {found.months_left > 0 && <>Over the {found.months_left} months left that is <b>{rupees(found.monthly)} a month</b>.</>}{found.months_assumed > 0 && <> {found.months_assumed} earlier months have no payslip here. They count at today's salary, and tax that was taken off then is not known here.</>}</p>
    <p className="quiet">Without other income, the old tax rules, or the surcharge on very high pay. Your accountant decides.</p></div>
    {found.monthly > 0 && <button type="button" onClick={() => onUse(found.monthly)}>Use it</button>}</div>;
}

function NumbersForm({ person, data, edit, onSaved }: { person: Paid; data: PayDetails; edit: boolean; onSaved: () => void }) {
  const [form, setForm] = useState({ uan: data.uan, esi_number: data.esi_number, pan: data.pan });
  if (!edit) return null;
  return <details><summary>Numbers for PF, ESI and tax</summary>
    <Form label="Save numbers" save={async () => { await patch(`employees/${person.id}/numbers`, form); onSaved(); }}>
      <Text label="UAN (PF number, 12 digits)" value={form.uan} onChange={(uan) => setForm({ ...form, uan })} pattern="[0-9]{12}" inputMode="numeric" />
      <Text label="ESI number (10 digits)" value={form.esi_number} onChange={(esi_number) => setForm({ ...form, esi_number })} pattern="[0-9]{10}" inputMode="numeric" />
      <Text label="PAN" value={form.pan} onChange={(pan) => setForm({ ...form, pan: pan.toUpperCase() })} pattern="[A-Z]{5}[0-9]{4}[A-Z]" maxLength={10} />
    </Form></details>;
}

// ---- Returns ----

interface Returns {
  payslips: number; ecr: string; gaps: string[]; sums: Record<'pf' | 'employer_pf' | 'esi' | 'employer_esi' | 'ptax' | 'tds', number>;
  esi: { number: string; name: string; days: number; wages: number; esi: number; employer_esi: number; left_on: string | null }[];
  tax: { pan: string; name: string; gross: number; tds: number }[];
}

export function PayReturnsPage() {
  const [month, setMonth] = useState(() => isoDay(-28).slice(0, 7));
  const { data, error } = useLoad<Returns>(`pay-returns?month=${month}`);
  return (
    <Page title="PF, ESI and tax returns">
      <div className="filters"><MonthPick value={month} onChange={setMonth} /></div>
      <div className="warning">These lists come from the payslips of the month. Have your accountant check the first month, above all the wages for the pension fund. Make all payslips first.</div>
      {!data ? <Loading error={error} /> : <>
        {data.gaps.length > 0 && <div className="warning"><ul>{data.gaps.map((one) => <li key={one}>{one}</li>)}</ul></div>}
        <div className="tiles">
          <Tile label="PF to deposit">{rupees(data.sums.pf + data.sums.employer_pf)}<small>The EPFO adds its own charges</small></Tile>
          <Tile label="ESI to deposit">{rupees(data.sums.esi + data.sums.employer_esi)}</Tile>
          <Tile label="Professional tax">{rupees(data.sums.ptax)}</Tile><Tile label="Income tax (TDS)">{rupees(data.sums.tds)}</Tile>
        </div>
        <h2>PF</h2><p className="quiet">Upload this file on the EPFO's employer site, under “ECR upload”. It counts nobody who joined the pension fund late or left it: change those lines there.</p>
        {data.ecr ? <button className="primary" onClick={() => download(`ECR-${month}.txt`, data.ecr, 'text/plain')}>Save the PF file (ECR)</button> : <p className="quiet empty">No PF in this month.</p>}
        <h2>ESI</h2><p className="quiet">For the monthly contribution on the ESIC site.</p>
        <Table rows={data.esi} rowKey={(row) => row.name + row.number} name={`ESI ${month}`} total empty="No ESI in this month." columns={[
          { title: 'IP number', get: (row) => row.number }, { title: 'IP name', get: (row) => row.name }, { title: 'Days with wages', get: (row) => row.days, kind: 'count' },
          { title: 'Wages', get: (row) => row.wages, kind: 'money' }, { title: 'From the employee', get: (row) => row.esi, kind: 'money' }, { title: 'From the shop', get: (row) => row.employer_esi, kind: 'money' }, { title: 'Last day', get: (row) => row.left_on, kind: 'day' }]} />
        <h2>Income tax</h2><p className="quiet">Your accountant needs this list for the TDS return of the quarter.</p>
        <Table rows={data.tax} rowKey={(row) => row.name + row.pan} name={`TDS ${month}`} total empty="No income tax in this month." columns={[
          { title: 'PAN', get: (row) => row.pan }, { title: 'Name', get: (row) => row.name }, { title: 'Salary', get: (row) => row.gross, kind: 'money' }, { title: 'Tax taken off', get: (row) => row.tds, kind: 'money' }]} />
      </>}
    </Page>
  );
}

// ---- Attendance ----

type Status = 'present' | 'half' | 'half_leave' | 'absent' | 'leave' | 'off';
interface Mark { employee_id: string; day: string; status: Status; overtime: number; late: number; by: string }
interface MonthMarks {
  employees: { id: string; name: string; title: string; joined: string; left_on: string | null; weekly_off: number | null; leave_days: number; leave_used: number; leave_left: number; store: string; closed: boolean }[];
  marks: Mark[]; clock: { employee_id: string; day: string; came: string | null; went: string | null }[];
}
const STATUS: Record<Status, string> = { present: 'Present', half: 'Half day', half_leave: 'Half leave', absent: 'Absent', leave: 'Paid leave', off: 'Day off' };
const LETTER: Record<Status, string> = { present: 'P', half: '½', half_leave: '½L', absent: 'A', leave: 'L', off: 'O' };
const weekDay = (date: string) => (new Date(`${date}T00:00:00Z`).getUTCDay() + 6) % 7;

interface Holiday { id: string; day: string; name: string; store_id: string | null; store: string }
function Holidays({ list, edit, onChanged }: { list: Holiday[]; edit: boolean; onChanged: () => void }) {
  const { me } = useMe();
  const [id, setId] = useState(() => crypto.randomUUID());
  const [on, setOn] = useState(isoDay);
  const [name, setName] = useState('');
  const [store, setStore] = useState(me.store_id ?? '');
  const { error, run } = useAction();
  return <>
    <p>Staff who are not marked on these days are paid, and it takes none of their leave. Mark those who work as present.</p>
    <ul className="plain-list">{list.map((one) => <li key={one.id}><span>{day(one.day)}, {one.name} {one.store && <small>{one.store}</small>}</span>
      {edit && <button className="plain" aria-label={`Remove ${one.name}`} onClick={() => void run(async () => { await remove(`holidays/${one.id}`); onChanged(); })}>✕</button>}</li>)}</ul>
    <Problem text={error} />
    {edit && <Form label="Add" save={async () => { await post('holidays', { id, day: on, name, store_id: store || null }); setId(crypto.randomUUID()); setName(''); onChanged(); }}>
      <div className="two"><Text label="Date" type="date" value={on} onChange={setOn} required /><Text label="Name" value={name} onChange={setName} required maxLength={120} placeholder="Diwali" /></div>
      {me.stores.length > 1 && !me.store_id && <Pick label="For" value={store} onChange={setStore} options={[['', 'All stores'], ...me.stores.map((one): [string, string] => [one.id, one.name])]} />}
    </Form>}
  </>;
}

interface Punched { days: number; marked: number; unknown: string[]; first: string | null; last: string | null }

/** The log that a fingerprint or face device saves on a USB stick. */
function DeviceFile({ onDone }: { onDone: () => void }) {
  const [file, setFile] = useState<File>();
  const [done, setDone] = useState<Punched>();
  const { busy, error, run } = useAction();
  return <>
    <p>Save the attendance log on the device to a USB stick (attlog.dat), or as Excel or CSV from its software, and choose it here. Give each person their number on the device under “Employees” first.</p>
    <p className="quiet">The first time of a day is when they came, the last one when they went. Days without a mark become present. Days off and holidays stay as they are, so mark work on those yourself. The same file twice changes nothing.</p>
    <input type="file" accept=".dat,.txt,.csv,.xlsx" aria-label="File" onChange={(event) => { setFile(event.target.files?.[0]); setDone(undefined); }} />
    <Problem text={error} />
    {done && <div className={done.unknown.length ? 'warning' : 'done'} role="status"><div>{done.days ? `Times for ${done.days} days of work, from ${day(done.first!)} to ${day(done.last!)}. ${done.marked} days were marked present.` : 'Nobody in this file is known here.'}
      {done.unknown.length > 0 && <p>These numbers belong to nobody here: {done.unknown.join(', ')}</p>}</div></div>}
    <div className="actions end"><button className="primary" disabled={busy || !file} onClick={() => void run(async () => { setDone(await request<Punched>('POST', 'attendance/device-file', file)); onDone(); })}>{busy ? 'Reading…' : 'Add the times'}</button></div>
  </>;
}

export function AttendancePage() {
  const { can } = useMe();
  const [date, setDate] = useState(isoDay());
  const month = date.slice(0, 7);
  const { data, error, reload } = useLoad<MonthMarks>(`attendance?month=${month}`);
  const { busy, error: problem, run } = useAction();
  const [extra, setExtra] = useState<{ id: string; name: string; mark: Mark }>();
  const holidays = useLoad<Holiday[]>('holidays');
  const [showing, setShowing] = useState(false);
  const [reading, setReading] = useState(false);
  const requests = useLoad<{ approved: boolean | null }[]>('leave-requests');
  const [asked, setAsked] = useState(false);
  const waiting = (requests.data ?? []).filter((one) => one.approved === null).length;
  const edit = can('staff.attendance.edit');
  const ahead = date > isoDay();
  const marks = new Map((data?.marks ?? []).map((one) => [`${one.employee_id} ${one.day}`, one]));
  const here = (data?.employees ?? []).filter((one) => one.joined <= date && (!one.left_on || one.left_on >= date));
  const open = here.filter((one) => !one.closed);
  const save = (list: { employee_id: string; status: Status | null; overtime?: number; late?: number }[]) => run(async () => {
    await post('attendance', { day: date, marks: list });
    reload();
  });
  const unmarked = open.filter((one) => !marks.has(`${one.id} ${date}`) && one.weekly_off !== weekDay(date));
  return (
    <Page title="Attendance" actions={<>
      <button onClick={() => setAsked(true)}>Requests for leave{waiting > 0 && ` (${waiting})`}</button>
      <button onClick={() => setShowing(true)}>Holidays</button>
      {edit && <button onClick={() => setReading(true)}>Fingerprint device</button>}</>}>
      {reading && <Dialog title="Times from the fingerprint device" onClose={() => setReading(false)}><DeviceFile onDone={reload} /></Dialog>}
      {asked && <Dialog title="Requests for leave" wide onClose={() => { setAsked(false); requests.reload(); reload(); }}><LeaveRequests edit={edit} /></Dialog>}
      {showing && <Dialog title="Holidays" onClose={() => setShowing(false)}><Holidays list={holidays.data ?? []} edit={edit} onChanged={holidays.reload} /></Dialog>}
      <div className="filters">
        <div className="period">
          <button type="button" aria-label="Day before" onClick={() => setDate(movedDay(date, -1))}>‹</button>
          <input type="date" aria-label="Day" value={date} onChange={(e) => e.target.value && setDate(e.target.value)} />
          <button type="button" aria-label="Day after" onClick={() => setDate(movedDay(date, 1))}>›</button>
          <b>{WEEK[weekDay(date)]}</b>
        </div>
        {edit && !ahead && unmarked.length > 0 && <button className="primary" disabled={busy}
          onClick={() => save(unmarked.map((one) => ({ employee_id: one.id, status: 'present' })))}>Mark the other {unmarked.length} present</button>}
      </div>
      <Problem text={problem} />
      {!data ? <Loading error={error} /> : <>
        <Table rows={here} rowKey={(row) => row.id} empty="Nobody worked here on this day. Add people under “Employees”." columns={[
          { title: 'Name', get: (row) => row.name, show: (row) => <>{row.name}<small>{row.title}</small></> },
          { title: 'On this day', get: (row) => marks.get(`${row.id} ${date}`)?.status, show: (row) => {
            const mark = marks.get(`${row.id} ${date}`);
            const usual = !mark && row.weekly_off === weekDay(date) ? 'off' : undefined;
            const closed = !mark && !usual && here.length > 0 && (holidays.data ?? []).find((one) => one.day === date && (!one.store_id || one.store === row.store));
            if (row.closed || !edit) return <>{mark ? STATUS[mark.status] : usual ? STATUS.off : closed ? `Holiday: ${closed.name}` : 'Not marked'}{row.closed && <small>The salary for this month is made</small>}</>;
            return (
              <div className="segments" role="group" aria-label={row.name}>
                {(Object.keys(STATUS) as Status[]).filter((one) => !ahead || one === 'leave' || one === 'half_leave' || one === 'off').map((one) => (
                  <button key={one} type="button" disabled={busy} aria-pressed={(mark?.status ?? usual) === one}
                    onClick={() => save([{ employee_id: row.id, status: mark?.status === one ? null : one, overtime: mark?.overtime ?? 0, late: mark?.late ?? 0 }])}>{STATUS[one]}</button>
                ))}{closed && <small>Holiday: {closed.name}</small>}
              </div>
            );
          } },
          { title: 'Overtime, late', get: (row) => marks.get(`${row.id} ${date}`)?.overtime, show: (row) => {
            const mark = marks.get(`${row.id} ${date}`);
            const text = [mark?.overtime && hours(mark.overtime), mark?.late && `${mark.late} min late`].filter(Boolean).join(', ');
            if (!mark || row.closed || !edit || !['present', 'half', 'half_leave', 'off'].includes(mark.status)) return text;
            return <button className="plain link" onClick={() => setExtra({ id: row.id, name: row.name, mark })}>{text || 'Add'}</button>;
          } },
          ...(data.clock.some((one) => one.day === date) ? [{ title: 'Came and went', get: (row: MonthMarks['employees'][number]) => {
            const at = data.clock.find((one) => one.employee_id === row.id && one.day === date);
            return at ? [at.came, at.went].map((one) => (one ? clockTime(one) : '…')).join(' to ') : '';
          } }] : []),
          { title: 'Paid leave left this year', get: (row) => row.leave_left / 2, show: (row) => (row.leave_used || row.leave_left
            ? <>{row.leave_left / 2} <small>{row.leave_used} used</small> {row.leave_left < 0 && <Tag tone="warn">Over</Tag>}</> : '') },
        ]} />
        <h2>{monthName(month)}</h2>
        <MonthGrid data={data} month={month} marks={marks} chosen={date} onDay={setDate} />
        <button type="button" onClick={() => downloadCsv(`Attendance ${month}.csv`, [['Name', 'Present', 'Half days', 'Half leave', 'Absent', 'Paid leave', 'Days off', 'Overtime hours', 'Late'],
          ...data.employees.map((one) => {
            const mine = data.marks.filter((mark) => mark.employee_id === one.id);
            return [one.name, ...(Object.keys(STATUS) as Status[]).map((status) => mine.filter((mark) => mark.status === status).length),
              mine.reduce((all, mark) => all + mark.overtime, 0) / 60, mine.filter((mark) => mark.late).length];
          })])}>Save the totals of the month</button>
        <p className="quiet">P present, ½ half day, ½L half day on leave, A absent, L paid leave, O day off. People with a monthly salary are paid for days
          without a mark. People paid by the day are not.</p>
      </>}
      {extra && <Dialog title={`Overtime and late, ${extra.name}`} onClose={() => setExtra(undefined)}>
        <OvertimeForm minutes={extra.mark.overtime} late={extra.mark.late} onClose={() => setExtra(undefined)} onSave={async (overtime, late) => {
          await post('attendance', { day: date, marks: [{ employee_id: extra.id, status: extra.mark.status, overtime, late }] });
          setExtra(undefined);
          reload();
        }} /></Dialog>}
    </Page>
  );
}
const clockTime = (at: string) => new Date(at).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' });
const hours = (minutes: number) => `${quantity(Math.round((minutes * 1000) / 60))} h`;

function OvertimeForm({ minutes, late, onClose, onSave }: { minutes: number; late: number; onClose: () => void; onSave: (minutes: number, late: number) => Promise<void> }) {
  const [behind, setBehind] = useState<number | null>(late || null);
  const [value, setValue] = useState<number | null>(minutes ? Math.round((minutes * 100) / 60) : null);
  return (
    <Form onCancel={onClose} save={() => onSave(Math.round(((value ?? 0) * 60) / 100), behind ?? 0)}>
      <Amount label="Hours" value={value} onChange={setValue} autoFocus hint="1.5 is an hour and a half" />
      <Amount label="Came late by minutes" value={behind} onChange={setBehind} places={0} hint="What it costs is set under “Business”" />
    </Form>
  );
}

function MonthGrid({ data, month, marks, chosen, onDay }: {
  data: MonthMarks; month: string; marks: Map<string, Mark>; chosen: string; onDay: (day: string) => void;
}) {
  const days = Array.from({ length: daysIn(month) }, (_, place) => `${month}-${String(place + 1).padStart(2, '0')}`);
  if (!data.employees.length) return null;
  return (
    <div className="table-box"><table className="month">
      <thead><tr><th>Name</th>{days.map((one) => (
        <th key={one}><button type="button" className="plain" aria-label={day(one)} aria-pressed={one === chosen} onClick={() => onDay(one)}>{Number(one.slice(8))}</button></th>
      ))}</tr></thead>
      <tbody>{data.employees.map((person) => (
        <tr key={person.id}><td>{person.name}</td>{days.map((one) => {
          const status = marks.get(`${person.id} ${one}`)?.status;
          const works = person.joined <= one && (!person.left_on || person.left_on >= one);
          return <td key={one} className={status}>{status ? LETTER[status] : works && person.weekly_off === weekDay(one) ? <small>O</small> : ''}</td>;
        })}</tr>
      ))}</tbody>
    </table></div>
  );
}

// ---- Advances ----

interface AdvanceRow { id: string; name: string; title: string; store: string; advance_cut: number | null; balance: number }
interface Entry { id: string; at: string; kind: string; amount: number; note: string; method: string | null; by: string; month: string | null; cancelled: boolean }
const ADVANCE: Record<string, string> = { given: 'Given', repaid: 'Paid back', opening: 'From before this software', recovered: 'Taken from salary' };

export function AdvancesPage() {
  const { can, several } = useMe();
  const { data, error, reload } = useLoad<AdvanceRow[]>('staff-advances');
  const [open, setOpen] = useState<AdvanceRow>();
  const [giving, setGiving] = useState(false);
  const edit = can('staff.advances.edit');
  return (
    <Page title="Advances" actions={edit && !!data?.length && <button className="primary" onClick={() => setGiving(true)}>Give advance</button>}>
      <p className="quiet">Money given before the salary. It is taken back from the next salaries.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={setOpen} name="Advances" total empty="Add people under “Employees” first." columns={[
          { title: 'Name', get: (row) => row.name },
          { title: 'Work', get: (row) => row.title },
          ...(several ? [storeColumn] : []),
          { title: 'Taken back each month', get: (row) => (row.balance ? row.advance_cut ?? 'All of it' : ''), show: (row) => (!row.balance ? '' : row.advance_cut == null ? 'All of it' : rupees(row.advance_cut)) },
          { title: 'Owes the shop', get: (row) => row.balance, kind: 'money' },
        ]} />
      )}
      {giving && data && <Dialog title="Give advance" onClose={() => setGiving(false)}>
        <AdvanceForm people={data} onClose={() => setGiving(false)} onSaved={() => { setGiving(false); reload(); }} /></Dialog>}
      {open && <AdvanceDialog person={open} onClose={() => setOpen(undefined)} onChanged={reload} />}
    </Page>
  );
}

function AdvanceForm({ people, only, onClose, onSaved }: { people: AdvanceRow[]; only?: AdvanceRow; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [person, setPerson] = useState(only?.id ?? '');
  const [kind, setKind] = useState(only ? 'repaid' : 'given');
  const [method, setMethod] = useState('cash');
  const [amount, setAmount] = useState<number | null>(null);
  const [cut, setCut] = useState<number | null>(null);
  const [note, setNote] = useState('');
  return (
    <Form onCancel={onClose} save={async () => {
      await post('staff-advances', { id, employee_id: person, kind, method: kind === 'opening' ? null : method, amount, note });
      if (kind !== 'repaid') await patch(`staff-advances/${person}`, { advance_cut: cut });
      onSaved();
    }}>
      {!only && <>
        <Pick label="Employee" value={person} required options={[['', 'Choose…'], ...people.map((one): [string, string] => [one.id, one.name])]}
          onChange={(chosen) => { setPerson(chosen); setCut(people.find((one) => one.id === chosen)?.advance_cut ?? null); }} />
        <Pick label="What is it?" value={kind} onChange={setKind} options={[['given', 'Money given now'], ['opening', 'An advance from before this software']]} />
      </>}
      <div className="two">
        <Amount label="Amount" value={amount} onChange={setAmount} required />
        {kind !== 'opening' && <MethodPick value={method} onChange={setMethod} />}
      </div>
      {kind !== 'repaid' && <Amount label="Take back from each salary" value={cut} onChange={setCut} hint="Leave empty to take back all of it from the next salary" />}
      <Text label="Note" value={note} onChange={setNote} maxLength={300} />
    </Form>
  );
}

function AdvanceDialog({ person, onClose, onChanged }: { person: AdvanceRow; onClose: () => void; onChanged: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Entry[]>(`staff-advances/${person.id}`);
  const [back, setBack] = useState(false);
  const [cancel, setCancel] = useState<Entry>();
  const [cut, setCut] = useState(person.advance_cut);
  const [saved, setSaved] = useState(false);
  const edit = can('staff.advances.edit');
  const owes = (data ?? []).filter((one) => !one.cancelled).reduce((all, one) => all + one.amount, 0);
  const changed = () => { reload(); onChanged(); };
  return (
    <Dialog title={`Advances of ${person.name}`} onClose={onClose} wide>
      {!data ? <Loading error={error} /> : <>
        <div className="summary"><div>Owes the shop<strong>{rupees(owes)}</strong></div>
          {edit && owes > 0 && !back && <button onClick={() => setBack(true)}>They pay some back now</button>}</div>
        {back && <AdvanceForm people={[person]} only={person} onClose={() => setBack(false)} onSaved={() => { setBack(false); changed(); }} />}
        <Table rows={data} rowKey={(row) => row.id} empty="No advances yet." columns={[
          { title: 'Date', get: (row) => row.at, kind: 'time' },
          { title: 'What', get: (row) => ADVANCE[row.kind], show: (row) => <>{ADVANCE[row.kind]} {row.month && `for ${monthName(row.month)}`} {row.cancelled && <Tag tone="warn">Cancelled</Tag>}</> },
          { title: 'Paid by', get: (row) => (row.method ? METHODS[row.method] : '') },
          { title: 'Note', get: (row) => row.note },
          { title: 'Entered by', get: (row) => row.by },
          { title: 'Amount', get: (row) => row.amount, kind: 'money' },
          { title: ' ', get: () => '', show: (row) => edit && !row.cancelled && row.kind !== 'recovered' && <button className="plain link" onClick={() => setCancel(row)}>Cancel</button> },
        ]} />
        {edit && owes > 0 && !back && <Form label="Save" save={async () => { await patch(`staff-advances/${person.id}`, { advance_cut: cut }); setSaved(true); onChanged(); }}>
          <Amount label="Take back from each salary" value={cut} onChange={(value) => { setCut(value); setSaved(false); }} hint="Empty takes back all of it from the next salary" />
          {saved && <p className="good" role="status">Saved.</p>}
        </Form>}
      </>}
      {cancel && <Confirm title="Cancel this entry?" text={`${ADVANCE[cancel.kind]}: ${rupees(Math.abs(cancel.amount))}. The money goes back to where it was.`} label="Cancel the entry"
        onClose={() => setCancel(undefined)} action={async () => { await post(`staff-advances/${cancel.id}/cancel`); setCancel(undefined); changed(); }} />}
    </Dialog>
  );
}

// ---- Salaries ----

type Figures = Omit<Payslip, 'id' | 'number' | 'month' | 'note' | 'name' | 'title' | 'store' | 'store_address' | 'joined' | 'extras'>;
interface SalaryRow extends Figures {
  id: string; name: string; phone: string; title: string; store: string; ready: boolean; advance: number; due: number; pay_to: string; no_terms: number; payslip: Payslip | null; extras: { id: string; day: string; amount: number; note: string }[];
}
interface Salaries { supported: boolean; people: SalaryRow[]; left: Owed[] }
const add = (rows: SalaryRow[], value: (row: SalaryRow) => number) => rows.reduce((all, row) => all + value(row), 0);
const paidDays = (one: { half_days: number }) => one.half_days / 2;

export function SalariesPage() {
  const { can, several } = useMe();
  // Salaries are mostly made in the first days of the next month.
  const [month, setMonth] = useState(() => (isoDay(1).slice(8) === '01' ? thisMonth() : moved(thisMonth(), -1)));
  const { data, error, reload } = useLoad<Salaries>(`salaries?month=${month}`);
  const [open, setOpen] = useState<string>();
  const [making, setMaking] = useState(false);
  const [paying, setPaying] = useState(false);
  const [noting, setNoting] = useState(false);
  const edit = can('staff.salaries.edit');
  const people = data?.people ?? [];
  const made = people.filter((one) => one.payslip);
  const waiting = data?.supported ? people.filter((one) => !one.payslip && one.ready && !one.no_terms && one.net >= 0) : [];
  const due: Owed[] = [...people.filter((one) => one.due > 0), ...(data?.left ?? [])];
  const chosen = people.find((one) => one.id === open);
  return (
    <Page title="Salaries" actions={edit && <>
      {people.length > 0 && <button onClick={() => setNoting(true)}>Bonus or deduction</button>}
      {due.length > 0 && <button onClick={() => setPaying(true)}>Pay everyone ({due.length})</button>}
      {waiting.length > 0 && <button className="primary" onClick={() => setMaking(true)}>Make payslips ({waiting.length})</button>}
    </>}>
      <div className="filters"><MonthPick value={month} onChange={setMonth} /></div>
      {!data ? <Loading error={error} /> : <>
        {!data.supported && <div className="warning">Payslips can be made from October 2026 on.</div>}
        {people.length > 0 && <div className="tiles">
          <Tile label="Still to pay, all months">{rupees(due.reduce((all, one) => all + one.due, 0))}</Tile>
          <Tile label="Earned this month">{rupees(add(people, (one) => (one.payslip ?? one).gross))}<small>{made.length} of {people.length} payslips made</small></Tile>
          <Tile label="To deposit for this month">{rupees(add(made, (one) => {
            const slip = one.payslip!;
            return slip.pf + slip.employer_pf + slip.esi + slip.employer_esi + slip.ptax + slip.tds;
          }))}<small>PF, ESI, professional and income tax</small></Tile>
        </div>}
        <Table rows={people} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name={`Salaries ${month}`} total empty="Nobody worked here in this month. Add people under “Employees”." columns={[
          { title: 'Name', get: (row) => row.name, show: (row) => <>{row.name}<small>{row.title}</small></> },
          ...(several ? [storeColumn] : []),
          { title: 'State', get: (row) => stateOf(row)[0], show: (row) => { const [text, tone] = stateOf(row); return <Tag tone={tone}>{text}</Tag>; } },
          { title: 'Days paid', get: (row) => paidDays(row.payslip ?? row), kind: 'count' },
          { title: 'Earned', get: (row) => (row.payslip ?? row).gross, kind: 'money' },
          { title: 'PF', get: (row) => (row.payslip ?? row).pf, kind: 'money' },
          { title: 'ESI', get: (row) => (row.payslip ?? row).esi, kind: 'money' },
          { title: 'Prof. tax', get: (row) => (row.payslip ?? row).ptax, kind: 'money' },
          ...(people.some((row) => (row.payslip ?? row).tds) ? [{ title: 'Income tax', get: (row: SalaryRow) => (row.payslip ?? row).tds, kind: 'money' as const }] : []),
          { title: 'Advance', get: (row) => (row.payslip ?? row).recovered, kind: 'money' },
          { title: 'Salary to pay', get: (row) => (row.payslip ?? row).net, kind: 'money' },
        ]} />
      </>}
      {chosen && <SalaryDialog key={`${chosen.id} ${chosen.payslip?.id}`} month={month} row={chosen} supported={data!.supported} onClose={() => setOpen(undefined)} onChanged={reload} />}
      {making && <MakeAll month={month} rows={waiting} onClose={() => setMaking(false)} onSaved={() => { setMaking(false); reload(); }} />}
      {noting && <Dialog title="Bonus or deduction" onClose={() => setNoting(false)}><ExtraForm people={people.filter((one) => !one.payslip)} month={month} onClose={() => setNoting(false)} onSaved={() => { setNoting(false); reload(); }} /></Dialog>}
      {paying && <PayAll rows={due} onClose={() => { setPaying(false); reload(); }} />}
    </Page>
  );
}

function stateOf(row: SalaryRow): [string, 'warn' | 'good' | ''] {
  if (row.payslip) return row.due > 0 ? ['To pay', 'warn'] : ['Paid', 'good'];
  if (row.no_terms) return ['No salary set', 'warn'];
  return row.ready ? ['Ready to make', ''] : ['Month not over', ''];
}

function MakeAll({ month, rows, onClose, onSaved }: { month: string; rows: SalaryRow[]; onClose: () => void; onSaved: () => void }) {
  const [ids] = useState(() => new Map(rows.map((row) => [row.id, crypto.randomUUID()])));
  const unmarked = rows.filter((row) => row.days.unmarked > 0);
  return (
    <Dialog title={`Make ${rows.length === 1 ? '1 payslip' : `${rows.length} payslips`}?`} onClose={onClose}>
      <Form label="Make payslips" onCancel={onClose} save={async () => {
        await post('payslips', { month, slips: rows.map((row) => ({ id: ids.get(row.id), employee_id: row.id, net: row.net })) });
        onSaved();
      }}>
        <p>Salaries for {monthName(month)}: <b>{rupees(add(rows, (one) => one.net))}</b> to pay. To add a bonus or take something off, open that person first.</p>
        {unmarked.length > 0 && <div className="warning">Some days have no attendance: {unmarked.map((row) => `${row.name} (${row.days.unmarked})`).join(', ')}.
          A monthly salary counts them as worked, a daily wage does not.</div>}
      </Form>
    </Dialog>
  );
}

/** Noted when it happens, so nobody has to remember it at the end of the month. */
function ExtraForm({ people, month, onClose, onSaved }: { people: SalaryRow[]; month: string; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [who, setWho] = useState('');
  const [sign, setSign] = useState('more');
  const [amount, setAmount] = useState<number | null>(null);
  const [note, setNote] = useState('');
  const [on, setOn] = useState(() => (isoDay().startsWith(month) ? isoDay() : `${month}-01`));
  return (
    <Form onCancel={onClose} save={async () => {
      await post('staff-extras', { id, employee_ids: who ? [who] : people.map((one) => one.id), day: on, amount: sign === 'more' ? amount : -amount!, note });
      onSaved();
    }} disabled={!people.length}>
      <p>The payslip of that month counts it by itself.</p>
      <Pick label="Who" value={who} onChange={setWho} options={[['', `Everybody without a payslip yet (${people.length})`], ...people.map((one): [string, string] => [one.id, one.name])]} />
      <Pick label="What" value={sign} onChange={setSign} options={[['more', 'Bonus or incentive'], ['less', 'Take off, such as for damage']]} />
      <div className="two"><Amount label="Amount for each" value={amount} onChange={setAmount} required /><Text label="Date" type="date" value={on} onChange={setOn} required /></div>
      <Text label="For" value={note} onChange={setNote} required maxLength={300} placeholder="Diwali" />
    </Form>
  );
}

type Owed = Pick<SalaryRow, 'id' | 'name' | 'due' | 'pay_to'>;
function PayAll({ rows: given, onClose }: { rows: Owed[]; onClose: () => void }) {
  const [rows] = useState(() => given.map((row) => ({ ...row, payment: crypto.randomUUID() })));
  const [method, setMethod] = useState('bank');
  const [account, setAccount] = useState('');
  const [skipped, setSkipped] = useState<Set<string>>(new Set());
  const chosen = rows.filter((row) => !skipped.has(row.id));
  return (
    <Dialog title="Pay everyone" onClose={onClose}>
      <Form label="Record as paid" onCancel={onClose} save={async () => {
        // If one fails, the same ids make sure that nobody is paid twice.
        if (!chosen.length) throw new Error('Choose at least one person');
        for (const row of chosen) await post('salary-payments', { id: row.payment, employee_id: row.id, method, amount: row.due, account: method === 'cash' ? null : account || null });
        onClose();
      }}>
        <Table rows={rows} rowKey={(row) => row.id} total columns={[{ title: 'Name', get: (row) => row.name, show: (row) => <label className="check"><input type="checkbox" checked={!skipped.has(row.id)}
          onChange={(event) => setSkipped((old) => new Set(event.target.checked ? [...old].filter((id) => id !== row.id) : [...old, row.id]))} /> {row.name}</label> },
          { title: 'Pay to', get: (row) => row.pay_to }, { title: 'To pay', get: (row) => (skipped.has(row.id) ? 0 : row.due), kind: 'money' }]} />
        <button type="button" onClick={() => downloadCsv(`Salaries ${isoDay()}.csv`, [['Name', 'Pay to', 'Amount'], ...chosen.map((row) => [row.name, row.pay_to, row.due / 100])])}>Save the list for the bank</button>
        <MethodPick value={method} onChange={setMethod} />
        <BankPick method={method} value={account} onChange={setAccount} />
        <p className="quiet">This only records the payments. Send the money yourself.</p>
      </Form>
    </Dialog>
  );
}

function SalaryDialog({ month, row, supported, onClose, onChanged }: { month: string; row: SalaryRow; supported: boolean; onClose: () => void; onChanged: () => void }) {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<History>(`salary-payments/${row.id}`);
  const [cancel, setCancel] = useState<'slip' | Entry>();
  const [paying, setPaying] = useState(false);
  const edit = can('staff.salaries.edit');
  const slip = row.payslip;
  const changed = () => { reload(); onChanged(); };
  return (
    <Dialog title={`${row.name}, ${monthName(month)}`} onClose={onClose} wide>
      {slip ? <>
        <Breakdown one={slip} />
        {slip.note && <p>{slip.note}</p>}
        <div className="actions end">
          {edit && <button onClick={() => setCancel('slip')}>Cancel payslip</button>}
          <button onClick={() => whatsapp(row.phone, [`${me.business}: payslip for ${monthName(month)}`, `${row.name}, ${paidDays(slip)} days paid`, `Earned: ${rupees(slip.gross)}`,
            `Taken off: ${rupees(slip.gross - slip.net)}`, `To pay: ${rupees(slip.net)}`].join('\n'))}>WhatsApp</button>
          <button onClick={() => printPayslip(slip, me.business)}>Print</button>
          {edit && row.due > 0 && !paying && <button className="primary" onClick={() => setPaying(true)}>Pay</button>}
        </div>
      </> : row.no_terms ? <p>{row.name} has no salary for {row.no_terms === 1 ? '1 day' : `${row.no_terms} days`} of this month. Set it under “Employees”, from the day they joined.</p>
        : edit && row.ready && supported ? <SlipForm month={month} row={row} onSaved={changed} />
          : <><Breakdown one={row} />{!row.ready && <p className="quiet">The payslip can be made when the month is over, or after their last day of work. This is what it says if nobody marks anything else.</p>}</>}
      {paying && <PayForm row={row} onClose={() => setPaying(false)} onSaved={() => { setPaying(false); changed(); }} />}
      <h2>Earned and paid</h2>
      {!data ? <Loading error={error} /> : <SalaryEntries entries={data.entries} onCancel={edit ? setCancel : undefined} />}
      {cancel && <Confirm title={cancel === 'slip' ? 'Cancel this payslip?' : 'Cancel this payment?'} label={cancel === 'slip' ? 'Cancel the payslip' : 'Cancel the payment'}
        text={cancel === 'slip' ? 'The accounts and the advance go back to how they were. You can then correct the attendance and make a new one.' : `${rupees(Math.abs(cancel.amount))} goes back to where it was.`}
        onClose={() => setCancel(undefined)} action={async () => {
          await post(cancel === 'slip' ? `payslips/${slip!.id}/cancel` : `salary-payments/${cancel.id}/cancel`);
          setCancel(undefined);
          changed();
        }} />}
    </Dialog>
  );
}

function SlipForm({ month, row, onSaved }: { month: string; row: SalaryRow; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [bonus, setBonus] = useState<number | null>(null);
  const [deduction, setDeduction] = useState<number | null>(null);
  const [recover, setRecover] = useState<number | null>(row.recovered);
  const [note, setNote] = useState('');
  const [shown, setShown] = useState<{ key: string; figures?: Figures; error?: string }>();
  const slip = { id, employee_id: row.id, bonus: bonus ?? 0, deduction: deduction ?? 0, recover: row.advance ? recover ?? 0 : null, note };
  const key = `${slip.bonus} ${slip.deduction} ${slip.recover}`;
  useEffect(() => {
    let current = true;
    const wait = setTimeout(() => {
      post<Figures>('payslips/preview', { month, slip: { ...slip, note: '', net: 0 } }).then(
        (figures) => current && setShown({ key, figures }), (error) => current && setShown({ key, error: error.message }));
    }, 250);
    return () => { current = false; clearTimeout(wait); };
  }, [key, month]);
  const ready = shown?.key === key ? shown : undefined;
  return (
    <Form label="Make payslip" save={async () => {
      if (ready?.error) throw new Error(ready.error);
      if (!ready?.figures) throw new Error('Wait for the new figures, then try again');
      await post('payslips', { month, slips: [{ ...slip, net: ready.figures.net }] });
      onSaved();
    }}>
      <Breakdown one={shown?.figures ?? row} />
      {row.extras.length > 0 && <><p>Noted during the month, and counted above:</p><ul className="plain-list">{row.extras.map((one) => (
        <li key={one.id}><span>{one.note} <small>{day(one.day)}</small></span><b>{rupees(one.amount)}</b>
          <button type="button" className="plain" aria-label={`Remove ${one.note}`} onClick={() => void remove(`staff-extras/${one.id}`).then(onSaved)}>✕</button></li>))}</ul></>}
      {row.days.unmarked > 0 && <div className="warning">{row.days.unmarked === 1 ? '1 day has' : `${row.days.unmarked} days have`} no attendance.
        {row.pay_type === 'monthly' ? ' They count as worked.' : ' They are not paid.'}</div>}
      <div className="grid">
        <Amount label="Bonus or incentive" value={bonus} onChange={setBonus} />
        <Amount label="Take off, such as for damage" value={deduction} onChange={setDeduction} />
        {row.advance > 0 && <Amount label="Take back of the advance" value={recover} onChange={setRecover} hint={`Owes ${rupees(row.advance)}`} />}
      </div>
      <Text label="Note on the payslip" value={note} onChange={setNote} maxLength={300} />
      <Problem text={ready?.error} />
    </Form>
  );
}

function PayForm({ row, onClose, onSaved }: { row: SalaryRow; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [amount, setAmount] = useState<number | null>(row.due);
  const [method, setMethod] = useState('bank');
  const [account, setAccount] = useState('');
  const [note, setNote] = useState('');
  return (
    <Form label="Record as paid" onCancel={onClose} save={async () => { await post('salary-payments', { id, employee_id: row.id, method, amount, note, account: method === 'cash' ? null : account || null }); onSaved(); }}>
      <div className="two"><Amount label="Amount" value={amount} onChange={setAmount} required hint={`${rupees(row.due)} is still to pay`} />
        <MethodPick value={method} onChange={setMethod} /></div>
      <BankPick method={method} value={account} onChange={setAccount} />
      {row.pay_to && <p>Pay to <b>{row.pay_to}</b></p>}
      <Text label="Note" value={note} onChange={setNote} maxLength={300} />
    </Form>
  );
}

const DAY_NAMES: [string, string][] = [['present', 'present'], ['half', 'half days'], ['absent', 'absent'], ['leave', 'paid leave'], ['half_leave', 'half days on leave'], ['off', 'days off'], ['holiday', 'shop holidays'], ['unmarked', 'not marked']];

function Breakdown({ one }: { one: Figures }) {
  const line = (label: string, amount: number, sign = 1) => (amount ? <><dt>{label}</dt><dd>{sign < 0 ? '− ' : ''}{rupees(amount)}</dd></> : null);
  return (
    <div className="two">
      <div>
        <p><b>{paidDays(one)} days paid</b></p>
        <p className="quiet">{DAY_NAMES.filter(([key]) => one.days[key]).map(([key, label]) => `${one.days[key]} ${label}`).join(', ')}</p>
        {one.extra_halves > 0 && <p>{one.extra_halves / 2} more days paid for work on days off</p>}
        {one.late > 0 && <p>Late {one.late} times{one.late_halves > 0 && `: ${one.late_halves / 2} days taken off`}</p>}
        {one.rate != null && <p>{rupees(one.rate)} {PER[one.pay_type!]}</p>}
        {one.employer_pf + one.employer_esi > 0 && <p className="quiet">The shop also pays {[one.employer_pf && `${rupees(one.employer_pf)} PF`, one.employer_esi && `${rupees(one.employer_esi)} ESI`].filter(Boolean).join(' and ')}.</p>}
      </div>
      <dl className="totals">
        {line('Salary', one.salary)}
        {line(`Overtime, ${hours(one.overtime_minutes)}`, one.overtime)}
        {line('Commission', one.commission)}
        {line('Bonus', one.bonus)}
        {line('Taken off', one.deduction, -1)}
        <dt><b>Earned</b></dt><dd><b>{rupees(one.gross)}</b></dd>
        {line('PF', one.pf, -1)}{line('ESI', one.esi, -1)}{line('Professional tax', one.ptax, -1)}{line('Income tax (TDS)', one.tds, -1)}
        {line('Advance taken back', one.recovered, -1)}
        <dt><b>To pay</b></dt><dd><b data-testid="net">{rupees(one.net)}</b></dd>
      </dl>
    </div>
  );
}

interface History { due: number; advance: number; entries: Entry[]; payslips: Payslip[] }
const SALARY: Record<string, string> = { earned: 'Earned', paid: 'Paid', recovered: 'Advance taken back', spent: 'Spent for the shop' };

const SalaryEntries = ({ entries, onCancel }: { entries: Entry[]; onCancel?: (entry: Entry) => void }) => (
  <Table rows={entries} rowKey={(row) => row.id} empty="Nothing yet." columns={[
    { title: 'Date', get: (row) => row.at, kind: 'day' },
    { title: 'What', get: (row) => SALARY[row.kind], show: (row) => <>{SALARY[row.kind]} {row.month && `for ${monthName(row.month)}`} {row.cancelled && <Tag tone="warn">Cancelled</Tag>}</> },
    { title: 'Paid by', get: (row) => (row.method ? METHODS[row.method] : '') },
    { title: 'Note', get: (row) => row.note },
    { title: 'Amount', get: (row) => row.amount, kind: 'money' },
    ...(onCancel ? [{ title: ' ', get: () => '', show: (row: Entry) => row.kind === 'paid' && !row.cancelled && <button type="button" className="plain link" onClick={() => onCancel(row)}>Cancel</button> }] : []),
  ]} />
);

// ---- For the staff themselves ----

export function MyPayPage() {
  const { me } = useMe();
  const { data, error, reload } = useLoad<History & MyTime & { name: string; leave_days: number; marks: Omit<Mark, 'employee_id' | 'by'>[] }>('me/pay');
  if (!data) return <Page title="My pay"><Loading error={error} /></Page>;
  return (
    <Page title="My pay">
      <div className="tiles">
        <Tile label="The shop still has to pay you">{rupees(data.due)}</Tile>
        <Tile label="Advance you owe">{rupees(data.advance)}</Tile>
        <Tile label="Paid leave left this year">{data.leave_left / 2}</Tile>
      </div>
      <MyLeave data={data} onChanged={reload} />
      <h2>Payslips</h2>
      <Table rows={data.payslips} rowKey={(row) => row.id} empty="No payslips yet." columns={[
        { title: 'Month', get: (row) => monthName(row.month) },
        { title: 'Days paid', get: paidDays, kind: 'count' },
        { title: 'Earned', get: (row) => row.gross, kind: 'money' },
        { title: 'To pay', get: (row) => row.net, kind: 'money' },
        { title: ' ', get: () => '', show: (row) => <button className="plain link" onClick={() => printPayslip(row, me.business)}>Print</button> },
      ]} />
      <h2>Earned and paid</h2>
      <SalaryEntries entries={data.entries} />
      <h2>Attendance</h2>
      <Table rows={data.marks} rowKey={(row) => row.day} empty="No days are marked yet." columns={[
        { title: 'Day', get: (row) => row.day, kind: 'day' },
        { title: 'Marked as', get: (row) => STATUS[row.status] },
        { title: 'Overtime', get: (row) => (row.overtime ? hours(row.overtime) : '') },
      ]} />
    </Page>
  );
}
