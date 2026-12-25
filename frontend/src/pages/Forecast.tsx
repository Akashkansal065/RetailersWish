import { useState } from 'react';
import { put, remove } from '../api';
import { Line } from '../charts';
import { day, isoDay, rupees, wholeRupees } from '../format';
import { Amount, Confirm, Dialog, Field, Form, Loading, Page, Pick, Table, Text, Tile, useLoad, useMe, type Column } from '../ui';

interface Week { start: string; end: string; sales: number; customers: number; suppliers: number; expenses: number; gst: number; planned: number; balance: number }
interface Answer {
  money: { name: string; amount: number }[]; now: number; weeks: Week[]; late: number; undated: number; pace_days: number;
  dated: { day: string; kind: string; name: string; amount: number }[];
}
interface Plan { id: string; name: string; day: string; monthly: boolean; amount: number }

const KINDS: Record<string, string> = {
  customer: 'Customer pays a bill', instalment: 'Instalment of a customer', supplier: 'Supplier bill to pay', cheque_customer: 'Cheque from a customer', cheque_supplier: 'Cheque to a supplier', gst: 'GST to pay', plan: 'Planned',
};
const brief = (date: string) => new Date(`${date}T00:00Z`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: 'UTC' });

export function ForecastPage() {
  const { can } = useMe();
  const [weeks, setWeeks] = useState('8');
  const { data, error, reload } = useLoad<Answer>(`forecast?weeks=${weeks}`);
  const plans = useLoad<Plan[]>('cash-plans');
  const [editing, setEditing] = useState<Plan | 'new'>();
  const [dropping, setDropping] = useState<Plan>();
  const again = () => { reload(); plans.reload(); };
  const edit = can('money.forecast.edit');
  const money = (title: string, get: (row: Week) => number): Column<Week> => ({ title, get: (row) => get(row) || null, kind: 'money', show: (row) => (get(row) ? wholeRupees(get(row)) : '') });
  const lowest = data?.weeks.reduce((low, week) => (week.balance < low.balance ? week : low));
  return (
    <Page title="Cash forecast" actions={edit && <button className="primary" onClick={() => setEditing('new')}>Add planned money</button>}>
      <div className="filters"><Pick label="Look ahead" value={weeks} onChange={setWeeks} options={[['4', '4 weeks'], ['8', '8 weeks'], ['13', '3 months']]} /></div>
      {!data ? <Loading error={error} /> : <>
        <div className="tiles">
          <Tile label="Cash and bank now">{wholeRupees(data.now)}<small>{data.money.map((one) => `${one.name} ${wholeRupees(one.amount)}`).join(', ')}</small></Tile>
          <Tile label={`Expected on ${day(data.weeks.at(-1)!.end)}`}>{wholeRupees(data.weeks.at(-1)!.balance)}</Tile>
          <Tile label="Lowest point">{wholeRupees(Math.min(lowest!.balance, data.now))}<small>{lowest!.balance < data.now ? `in the week of ${brief(lowest!.start)}` : 'now'}</small></Tile>
        </div>
        {lowest!.balance < 0 && data.now >= 0 && <div className="warning"><b>Money may run out in the week of {brief(data.weeks.find((week) => week.balance < 0)!.start)}.</b> Collect dues earlier, order less, or agree on later dates with suppliers.</div>}
        {data.pace_days < 7 && <div className="warning">There is less than a week of sales here, so usual sales and payments are missing from this forecast.</div>}
        <Line title="Cash and bank at the end of each week" points={[{ label: 'Now', short: 'Now', value: data.now },
          ...data.weeks.map((week) => ({ label: day(week.end), short: brief(week.end), value: week.balance }))]} />
        <h2>Week by week</h2>
        <Table rows={data.weeks} rowKey={(row) => row.start} name="Cash forecast" columns={[
          { title: 'Week', get: (row) => row.start, show: (row) => <>{brief(row.start)} to {brief(row.end)}</> },
          money('Sales', (row) => row.sales), money('Customers pay', (row) => row.customers), money('Suppliers', (row) => row.suppliers), money('Expenses and salaries', (row) => row.expenses),
          ...(data.weeks.some((row) => row.gst) ? [money('GST', (row) => row.gst)] : []), ...(data.weeks.some((row) => row.planned) ? [money('Planned', (row) => row.planned)] : []),
          { title: 'Left at the end', get: (row) => row.balance, kind: 'money', show: (row) => <b className={row.balance < 0 ? 'problem' : ''}>{wholeRupees(row.balance)}</b> },
        ]} />
        <h2>How this is worked out</h2>
        <ul className="quiet">
          {data.pace_days >= 7 && <li>Sales, payments from customers and payments to suppliers are at least as usual, which is the average of the last {data.pace_days} days. A week with more dues or cheques shows those.</li>}
          <li>Every expense and salary of the last month is expected again on the same day of the month.</li>
          <li>A supplier without agreed days is counted at 30 days. GST is expected on the 20th, as much as for last month.</li>
          {data.late > 0 && <li><b>{wholeRupees(data.late)} that customers owe is late.</b> It is not counted, because nobody knows when it comes.</li>}
          {data.undated > 0 && <li>{wholeRupees(data.undated)} is owed by customers without agreed days. It is not counted either. Set “Pays within” on the customer to count it.</li>}
          <li>It is an estimate. Festivals, loans and new equipment are only in it if you add them as planned money.</li>
        </ul>
        <h2>Planned money</h2>
        {!plans.data ? <Loading error={plans.error} /> : <Table rows={plans.data} rowKey={(row) => row.id} empty="Nothing planned. Add loan instalments, taxes, or a big purchase here." columns={[
          { title: 'What', get: (row) => row.name }, { title: 'Day', get: (row) => row.day, show: (row) => <>{day(row.day)}{row.monthly && <small>and every month after</small>}</> },
          { title: 'Comes in', get: (row) => (row.amount > 0 ? row.amount : null), kind: 'money' }, { title: 'Goes out', get: (row) => (row.amount < 0 ? -row.amount : null), kind: 'money' },
          ...(edit ? [{ title: ' ', get: () => '', show: (row: Plan) => <><button className="plain link" onClick={() => setEditing(row)}>Change</button><button className="plain link" onClick={() => setDropping(row)}>Remove</button></> }] : []),
        ]} />}
        <h2>What has a date already</h2>
        <Table rows={data.dated} rowKey={(_, at) => String(at)} name="Expected money" empty="Nothing with a date in these weeks." columns={[
          { title: 'Day', get: (row) => row.day, kind: 'day' }, { title: 'What', get: (row) => KINDS[row.kind] }, { title: 'Name', get: (row) => row.name }, { title: 'Amount', get: (row) => row.amount, kind: 'money' },
        ]} />
      </>}
      {editing && <EditPlan plan={editing === 'new' ? undefined : editing} onClose={() => setEditing(undefined)} onSaved={() => { setEditing(undefined); again(); }} />}
      {dropping && <Confirm title="Remove this?" text={`${dropping.name}, ${rupees(Math.abs(dropping.amount))}, will not be in the forecast any more.`} label="Remove" onClose={() => setDropping(undefined)}
        action={async () => { await remove(`cash-plans/${dropping.id}`); setDropping(undefined); again(); }} />}
    </Page>
  );
}

function EditPlan({ plan, onClose, onSaved }: { plan?: Plan; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => plan?.id ?? crypto.randomUUID());
  const [name, setName] = useState(plan?.name ?? '');
  const [out, setOut] = useState(!plan || plan.amount < 0);
  const [amount, setAmount] = useState<number | null>(plan ? Math.abs(plan.amount) : null);
  const [date, setDate] = useState(plan?.day ?? isoDay());
  const [monthly, setMonthly] = useState(plan?.monthly ?? false);
  return (
    <Dialog title={plan ? 'Change planned money' : 'Add planned money'} onClose={onClose}>
      <Form onCancel={onClose} save={async () => { await put(`cash-plans/${id}`, { name, day: date, monthly, amount: (amount ?? 0) * (out ? -1 : 1) }); onSaved(); }}>
        <div className="segments wide"><button type="button" aria-pressed={out} onClick={() => setOut(true)}>Goes out</button><button type="button" aria-pressed={!out} onClick={() => setOut(false)}>Comes in</button></div>
        <Text label="What" value={name} onChange={setName} required maxLength={120} placeholder="Loan instalment" autoFocus hint="Not rent or salaries that you already enter here every month. Those are counted by themselves." />
        <div className="two"><Amount label="Amount" value={amount} onChange={setAmount} required />
          <Field label="Day"><input type="date" required value={date} onChange={(event) => setDate(event.target.value)} /></Field></div>
        <label className="check"><input type="checkbox" checked={monthly} onChange={(event) => setMonthly(event.target.checked)} /> Every month on this day</label>
      </Form>
    </Dialog>
  );
}
