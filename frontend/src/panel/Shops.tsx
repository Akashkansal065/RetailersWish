import { useState } from 'react';
import { get, post } from '../api';
import { rupees } from '../format';
import { SignInTable, type SignIn } from '../pages/Admin';
import { Dialog, Form, Loading, Page, Pick, Problem, Table, Tag, Text, Tile, useLoad, useMe } from '../ui';
import { PersonActions } from './Shop';

export type Standing = 'waiting' | 'blocked' | 'closed' | 'free' | 'ended' | 'grace' | 'trial' | 'paid';
export const STANDINGS: Record<Standing, string> = {
  waiting: 'Waiting for approval', trial: 'Free trial', paid: 'Paid', free: 'No end date', grace: 'Days of grace', ended: 'Ended', blocked: 'Blocked', closed: 'Closed',
};
export interface Shop {
  id: string; code: string; name: string; gstin: string | null; created_at: string; state: string; reason: string; trial: boolean; ends_on: string | null;
  contact_phone: string; contact_email: string; plan: string; plan_id: string; standing: Standing;
  users: number; stores: number; items: number; bills: number; recent_bills: number; last_bill: string | null; erase_on: string | null;
}
export const StandingTag = ({ of }: { of: Standing }) =>
  <Tag tone={of === 'paid' ? 'good' : ['waiting', 'grace', 'ended', 'blocked'].includes(of) ? 'warn' : ''}>{STANDINGS[of]}</Tag>;
const goTo = (id: string) => { location.hash = `#/shop?${id}`; };

// ---- Overview ----

interface Overview {
  shops: { standing: Standing; shops: number }[]; new: number; received?: number; questions?: number; problems?: number;
  ending: Pick<Shop, 'id' | 'name' | 'code' | 'plan' | 'trial' | 'ends_on' | 'contact_phone'>[];
}

export function OverviewPage() {
  const { data, error } = useLoad<Overview>('overview');
  if (!data) return <Page title="Overview"><Loading error={error} /></Page>;
  const count = (...kinds: Standing[]) => data.shops.filter((one) => kinds.includes(one.standing)).reduce((all, one) => all + one.shops, 0);
  return (
    <Page title="Overview">
      <div className="tiles">
        <Tile label="Shops in use" href="#/shops">{count('trial', 'paid', 'free', 'grace')}<small>{data.new} new in 30 days</small></Tile>
        <Tile label="Paid" href="#/shops?paid">{count('paid')}</Tile>
        <Tile label="On a free trial" href="#/shops?trial">{count('trial')}</Tile>
        {count('waiting') > 0 && <Tile label="Waiting for approval" href="#/shops?waiting">{count('waiting')}</Tile>}
        <Tile label="Ended" href="#/shops?ended">{count('ended')}</Tile>
        {data.received !== undefined && <Tile label="Received this month" href="#/payments">{rupees(data.received)}</Tile>}
        {data.questions !== undefined && <Tile label="Questions to answer" href="#/questions">{data.questions}</Tile>}
        {data.problems !== undefined && <Tile label="Errors to look at" href="#/problems">{data.problems}</Tile>}
      </div>
      <h2>Ending within 7 days, or ended in the last 30</h2>
      <Table rows={data.ending} rowKey={(row) => row.id} onRow={(row) => goTo(row.id)} name="Shops to call" empty="No shop needs a call now." columns={[
        { title: 'Shop', get: (row) => row.name }, { title: 'Phone', get: (row) => row.contact_phone },
        { title: 'Plan', get: (row) => (row.trial ? `${row.plan} (trial)` : row.plan) }, { title: 'Last day', get: (row) => row.ends_on, kind: 'day' },
      ]} />
    </Page>
  );
}

// ---- Shops ----

export function ShopsPage() {
  const { can } = useMe();
  const { data, error } = useLoad<Shop[]>('shops');
  const [search, setSearch] = useState('');
  const [standing, setStanding] = useState(() => location.hash.split('?')[1] ?? '');
  const [adding, setAdding] = useState(false);
  const words = search.toLowerCase().trim();
  const rows = (data ?? []).filter((one) => (standing ? one.standing === standing : one.standing !== 'closed')
    && `${one.name} ${one.code} ${one.contact_phone} ${one.contact_email} ${one.gstin ?? ''}`.toLowerCase().includes(words));
  return (
    <Page title="Shops" actions={can('shops.list.edit') && <button className="primary" onClick={() => setAdding(true)}>Add shop</button>}>
      <div className="filters">
        <input type="search" aria-label="Search shops" placeholder="Name, shop code, phone, email or GSTIN" value={search} onChange={(event) => setSearch(event.target.value)} />
        <Pick label="Show" value={standing} onChange={setStanding} options={[['', 'All but closed'], ...Object.entries(STANDINGS)]} />
      </div>
      {!data ? <Loading error={error} /> : <Table rows={rows} rowKey={(row) => row.id} onRow={(row) => goTo(row.id)} name="Shops" empty="No shops found." columns={[
        { title: 'Shop', get: (row) => row.name },
        { title: 'Code', get: (row) => row.code },
        { title: 'State', get: (row) => STANDINGS[row.standing], show: (row) => <StandingTag of={row.standing} /> },
        { title: 'Plan', get: (row) => row.plan },
        { title: 'Last day', get: (row) => row.ends_on, kind: 'day' },
        { title: 'Phone', get: (row) => row.contact_phone },
        { title: 'People', get: (row) => row.users, kind: 'count' },
        { title: 'Bills in 30 days', get: (row) => row.recent_bills, kind: 'count' },
        { title: 'Last bill', get: (row) => row.last_bill, kind: 'day' },
        { title: 'Joined', get: (row) => row.created_at, kind: 'day' },
      ]} />}
      {adding && <AddShop onClose={() => setAdding(false)} />}
    </Page>
  );
}

function AddShop({ onClose }: { onClose: () => void }) {
  const [form, setForm] = useState({ name: '', code: '', owner: '', username: 'owner', password: '', contact_phone: '', contact_email: '' });
  const field = (key: keyof typeof form) => ({ value: form[key], onChange: (value: string) => setForm((old) => ({ ...old, [key]: value })) });
  return (
    <Dialog title="Add shop" onClose={onClose}>
      <Form onCancel={onClose} save={async () => goTo((await post<{ id: string }>('shops', form)).id)}>
        <Text label="Shop name" {...field('name')} required maxLength={120} autoFocus />
        <Text label="Shop code" {...field('code')} required pattern="\s*[A-Za-z0-9\-]{3,40}\s*" title="3 to 40 letters, digits and dashes" hint="Everyone in the shop types this to sign in" />
        <div className="two"><Text label="Owner's name" {...field('owner')} required maxLength={120} /><Text label="Owner's username" {...field('username')} required pattern="\s*[A-Za-z0-9._\-]{2,40}\s*" /></div>
        <Text label="First password" {...field('password')} required minLength={8} autoComplete="off" hint="The owner has to choose a new one at the first sign-in" />
        <div className="two"><Text label="Phone" {...field('contact_phone')} type="tel" pattern="[0-9+ \-]{0,20}" /><Text label="Email" {...field('contact_email')} type="email" /></div>
        <p className="quiet">The shop starts with the usual free trial.</p>
      </Form>
    </Dialog>
  );
}

// ---- People in the shops ----

export interface Person {
  id: string; name: string; username: string; active: boolean; blocked_reason: string | null; removed_at: string | null; created_at: string;
  role: string; is_owner: boolean; permissions: string[] | null; shop_id: string; shop: string; shop_code: string; last_sign_in: string | null; devices: number;
}

export function PeopleTable({ rows, onRow, shop }: { rows: Person[]; onRow: (row: Person) => void; shop?: boolean }) {
  const state = (row: Person) => (row.removed_at ? 'Removed' : row.blocked_reason != null ? 'Blocked by us' : row.active ? 'Can sign in' : 'Turned off by the shop');
  return <Table rows={rows} rowKey={(row) => row.id} onRow={onRow} name="People" empty="Nobody found." columns={[
    { title: 'Name', get: (row) => row.name }, { title: 'Username', get: (row) => (row.removed_at ? '' : row.username) },
    ...(shop ? [{ title: 'Shop', get: (row: Person) => row.shop }, { title: 'Shop code', get: (row: Person) => row.shop_code }] : []),
    { title: 'Role', get: (row) => row.role },
    { title: 'State', get: state, show: (row) => <Tag tone={row.blocked_reason != null && !row.removed_at ? 'warn' : ''}>{state(row)}</Tag> },
    { title: 'Last sign-in', get: (row) => row.last_sign_in, kind: 'time' }, { title: 'Devices', get: (row) => row.devices, kind: 'count' },
  ]} />;
}

export function PeoplePage() {
  const [typed, setTyped] = useState('');
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState<Person>();
  const { data, error, reload } = useLoad<Person[]>(`users?search=${encodeURIComponent(search)}`);
  return (
    <Page title="People in the shops">
      <form className="filters" onSubmit={(event) => { event.preventDefault(); setSearch(typed); }}>
        <input type="search" aria-label="Search people" placeholder="Name, username, shop, phone or email" value={typed} onChange={(event) => setTyped(event.target.value)} />
        <button>Search</button>
      </form>
      {!data ? <Loading error={error} /> : <PeopleTable rows={data} onRow={setOpen} shop />}
      {data?.length === 300 && <p className="quiet">These are the first 300. Search to find the rest.</p>}
      {open && <PersonActions person={open} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

// ---- Logs ----

/** Lists that grow for ever: the newest first, and a button for older ones. */
export function useOlder<T extends { id: number }>(path: string, size: number) {
  const { data, error } = useLoad<T[]>(path);
  const [more, setMore] = useState<{ path: string; rows: T[]; end: boolean }>({ path, rows: [], end: false });
  const [problem, setProblem] = useState('');
  const mine = more.path === path ? more : { path, rows: [], end: false };
  const rows = data && [...data, ...mine.rows];
  const older = rows && !mine.end && rows.length >= size && (
    <button onClick={() => void get<T[]>(`${path}${path.includes('?') ? '&' : '?'}before_id=${rows.at(-1)!.id}`).then(
      (next) => setMore({ path, rows: [...mine.rows, ...next], end: next.length < size }), (reason) => setProblem(reason.message))}>Show older</button>
  );
  return { rows, error, older: <><Problem text={problem} />{older}</> };
}

export function SignInsPage() {
  const [failed, setFailed] = useState(false);
  const { rows, error, older } = useOlder<SignIn & { shop: string }>(`sign-ins?failed=${failed}`, 200);
  return (
    <Page title="Sign-ins">
      <label className="check all"><input type="checkbox" checked={failed} onChange={(event) => setFailed(event.target.checked)} /> Only refused ones</label>
      {!rows ? <Loading error={error} /> : <SignInTable rows={rows} shop={(row) => row.shop} />}{older}
    </Page>
  );
}

interface Entry { id: number; at: string; by: string; action: string; shop: string | null; details: Record<string, unknown>; ip: string }
const PAISE = new Set(['amount', 'price_month', 'price_year']);
const LISTS = new Set(['gave', 'took_away', 'permissions', 'left_out']);
function show(key: string, value: unknown): string {
  if (value === null || value === '') return 'empty';
  if (typeof value === 'boolean') return value ? 'yes' : 'no';
  if (PAISE.has(key)) return rupees(value as number);
  return Array.isArray(value) ? value.join(', ') || 'nothing' : String(value);
}
/** Two values in a list are what something was and what it is now. */
const explain = (details: Entry['details']) => Object.entries(details).flatMap(([key, value]) => {
  if (key === 'device' || value === '' || value === null) return [];
  const label = key.replaceAll('_', ' ');
  if (!Array.isArray(value) || LISTS.has(key) && !Array.isArray(value[0])) return Array.isArray(value) && !value.length ? [] : [`${label}: ${show(key, value)}`];
  return JSON.stringify(value[0]) === JSON.stringify(value[1]) ? [] : [`${label}: ${show(key, value[0])} → ${show(key, value[1])}`];
}).join('; ');

export function TeamLog({ shop }: { shop?: string }) {
  const { rows, error, older } = useOlder<Entry>(shop ? `log?shop=${shop}` : 'log', 200);
  return <>{!rows ? <Loading error={error} /> : <Table rows={rows} rowKey={(row) => String(row.id)} name="Team log" columns={[
    { title: 'Time', get: (row) => row.at, kind: 'time' }, { title: 'Who', get: (row) => row.by }, { title: 'What', get: (row) => row.action },
    ...(shop ? [] : [{ title: 'Shop', get: (row: Entry) => row.shop }]),
    { title: 'Details', get: (row) => explain(row.details) }, { title: 'Internet address', get: (row) => row.ip },
  ]} />}{older}</>;
}

export const TeamLogPage = () => <Page title="What our team did"><p className="quiet">Nobody can edit this list, not even an owner.</p><TeamLog /></Page>;
