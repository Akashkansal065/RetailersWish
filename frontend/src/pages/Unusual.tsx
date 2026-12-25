import { useState } from 'react';
import { rupees } from '../format';
import { Loading, Page, PeriodPick, Pick, query, storeColumn, Table, Tag, thisMonth, useLoad, useMe, type Column } from '../ui';
import { DocumentDialog } from './Bills';

interface Person {
  id: string; name: string; bills?: number; sales?: number; discounts?: number; to_check?: number; returns?: number; returned?: number;
  cash_refunds?: number; written_off?: number; cancelled?: number; cancelled_amount?: number; price_cuts?: number; let_go?: number; short?: number; over?: number;
  shifts?: number; asked?: number; refused?: number;
}
interface Event { id: string; at: string; user_id: string; by: string; store: string; kind: string; text: string; amount: number | null; document_id: string | null }
const KINDS: Record<string, string> = {
  discount: 'Discount', return: 'Return or credit note', cancelled: 'Cancelled entry', stock: 'Stock taken off', price: 'Price lowered',
  short: 'Shift short', over: 'Shift over', let_go: 'Dues let go', refused: 'Approval refused',
};

export function UnusualPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [who, setWho] = useState('');
  const [kind, setKind] = useState('');
  const [open, setOpen] = useState<string>();
  const { data, error } = useLoad<{ people: Person[]; events: Event[] }>(`reports/unusual?${query(period)}`);
  const share = (part?: number, all?: number) => (part && all ? <small className="block">{((part * 100) / all).toFixed(1)}% of sales</small> : null);
  const money = (title: string, field: keyof Person, compared = false): Column<Person> => ({ title, get: (row) => (row[field] as number) || null, kind: 'money',
    show: (row) => (row[field] ? <>{rupees(row[field] as number)}{compared && share(row[field] as number, row.sales)}</> : '') });
  const count = (title: string, field: keyof Person): Column<Person> => ({ title, get: (row) => (row[field] as number) || null, kind: 'count' });
  const events = (data?.events ?? []).filter((row) => (!who || row.user_id === who) && (!kind || row.kind === kind));
  const mayOpen = (row: Event) => Boolean(row.document_id) && can(row.kind === 'return' ? 'billing.returns.view' : 'billing.bills.view');
  return (
    <Page title="Unusual activity">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">Most of this is honest work. Look for one person who stands out from the others. Stock is valued at the selling price.</p>
      {!data ? <Loading error={error} /> : <>
        <Table rows={data.people} rowKey={(row) => row.id} name="Activity by person" empty="Nothing happened in this period."
          onRow={(row) => setWho(who === row.id ? '' : row.id)} columns={[
            { title: 'Person', get: (row) => row.name }, count('Bills', 'bills'), money('Sales', 'sales'), count('Bills to check', 'to_check'),
            money('Typed discounts', 'discounts', true), count('Returns', 'returns'), money('Returned', 'returned', true), money('Cash given back', 'cash_refunds'),
            money('Stock taken off', 'written_off'), money('Cancelled entries', 'cancelled_amount'), count('Prices lowered', 'price_cuts'), money('Dues let go', 'let_go'),
            money('Shifts short', 'short'), money('Shifts over', 'over'), count('Approvals asked', 'asked'), count('Refused', 'refused')]} />
        <h2>What happened</h2>
        <div className="filters">
          <Pick label="Person" value={who} onChange={setWho} options={[['', 'Everyone'], ...data.people.map((one): [string, string] => [one.id, one.name])]} />
          <Pick label="Show" value={kind} onChange={setKind} options={[['', 'Everything'], ...Object.entries(KINDS)]} />
        </div>
        <Table rows={events} rowKey={(row) => row.id} name="Unusual activity" empty="Nothing to show." columns={[
          { title: 'Time', get: (row) => row.at, kind: 'time' },
          { title: 'Person', get: (row) => row.by },
          { title: 'Kind', get: (row) => KINDS[row.kind], show: (row) => <Tag tone={['short', 'refused'].includes(row.kind) ? 'warn' : ''}>{KINDS[row.kind]}</Tag> },
          { title: 'What', get: (row) => row.text, show: (row) => (mayOpen(row)
            ? <button className="plain link" onClick={() => setOpen(`${row.kind === 'return' ? 'returns' : 'bills'}/${row.document_id}`)}>{row.text}</button> : row.text) },
          ...(several ? [storeColumn] : []),
          { title: 'Amount', get: (row) => row.amount, kind: 'money' },
        ]} />
        {data.events.length === 1000 && <p className="quiet">Only the newest 1,000 are listed. Choose a shorter period to see the rest.</p>}
      </>}
      {open && <DocumentDialog path={open} onClose={() => setOpen(undefined)} />}
    </Page>
  );
}
