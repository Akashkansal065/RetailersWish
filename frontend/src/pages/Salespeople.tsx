import { useState } from 'react';
import { patch, post } from '../api';
import { percent } from '../format';
import { Amount, Dialog, Form, Loading, Page, PeriodPick, Pick, query, Table, Tag, Text, thisMonth, useLoad, useMe } from '../ui';

interface Person { id: string; name: string; phone: string; commission_bp: number; user_id: string | null; active: boolean }
interface User { id: string; name: string; username: string; active: boolean }

export function SalespeoplePage() {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Person[]>('salespeople');
  const [open, setOpen] = useState<Person | 'new'>();
  const edit = can('staff.salespeople.edit');
  return (
    <Page title="Salespeople" actions={edit && <button className="primary" onClick={() => setOpen('new')}>Add salesperson</button>}>
      <p className="quiet">People who help customers on the floor. They need no sign-in: the cashier chooses their name on the bill.{me.distributor && ' People who take orders outside need a sign-in of their own with the role “Field salesperson”. Add it under Staff, then choose it here.'}</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} name="Salespeople" columns={[
          { title: 'Name', get: (row) => row.name, show: (row) => <>{row.name} {!row.active && <Tag>Left</Tag>}</> },
          { title: 'Phone', get: (row) => row.phone },
          { title: 'Commission', get: (row) => row.commission_bp, kind: 'rate', show: (row) => percent(row.commission_bp) },
        ]} />
      )}
      {open && <Dialog title={open === 'new' ? 'Add salesperson' : open.name} onClose={() => setOpen(undefined)}>
        <PersonForm person={open === 'new' ? undefined : open} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} /></Dialog>}
    </Page>
  );
}

function PersonForm({ person, onClose, onSaved }: { person?: Person; onClose: () => void; onSaved: () => void }) {
  const { me, can } = useMe();
  const users = useLoad<User[]>(me.distributor && can('staff.people.view') ? 'users' : null);
  const [user, setUser] = useState(person?.user_id ?? '');
  const [id] = useState(() => person?.id ?? crypto.randomUUID());
  const [name, setName] = useState(person?.name ?? '');
  const [phone, setPhone] = useState(person?.phone ?? '');
  const [rate, setRate] = useState<number | null>(person?.commission_bp ?? 0);
  const [active, setActive] = useState(person?.active ?? true);
  return (
    <Form onCancel={onClose} save={async () => {
      const body = { name, phone, commission_bp: rate ?? 0, ...(users.data ? { user_id: user || null } : {}) };
      if (person) await patch(`salespeople/${id}`, { ...body, active });
      else await post('salespeople', { ...body, id });
      onSaved();
    }}>
      <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus />
      <Text label="Phone" value={phone} onChange={setPhone} type="tel" pattern="[0-9+ \-]{0,20}" />
      <Amount label="Commission %" value={rate} onChange={setRate} max={100} hint="Of the sale before GST" />
      {users.data && <Pick label="Signs in as" value={user} onChange={setUser} options={[['', 'Does not take orders outside'],
        ...users.data.filter((one) => one.active || one.id === user).map((one): [string, string] => [one.id, `${one.name} (${one.username})`])]} />}
      {person && <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Works here</label>}
    </Form>
  );
}

interface Earned { id: string | null; name: string | null; commission_bp: number | null; bills: number; total: number; taxable: number; commission: number }

export function CommissionPage() {
  const [period, setPeriod] = useState(thisMonth);
  const { data, error } = useLoad<Earned[]>(`reports/salespeople?${query(period)}`);
  return (
    <Page title="Commission">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">Returned goods are taken off. The commission uses today's rate of each person.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id ?? 'nobody'} name="Commission" total empty="No sales in this period." columns={[
          { title: 'Salesperson', get: (row) => row.name ?? 'Nobody chosen' },
          { title: 'Bills', get: (row) => row.bills },
          { title: 'Sales with GST', get: (row) => row.total, kind: 'money' },
          { title: 'Sales before GST', get: (row) => row.taxable, kind: 'money' },
          { title: 'Rate', get: (row) => row.commission_bp, kind: 'rate', show: (row) => (row.commission_bp == null ? '' : percent(row.commission_bp)) },
          { title: 'Commission', get: (row) => row.commission, kind: 'money' },
        ]} />
      )}
    </Page>
  );
}
