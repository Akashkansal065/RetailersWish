import { useState } from 'react';
import { patch, post, type Customer, type Item } from '../api';
import { day, isoDay, METHODS, percent, rupees, whatsapp } from '../format';
import {
  Amount, Confirm, Dialog, Field, Finder, Form, Loading, MethodPick, Page, Pick, Table, Tag, Text, Tile, useLoad, useMe,
} from '../ui';
import { LateInterest } from './SellingMore';

// ---- Member levels, shown on the Offers page ----

export interface Level { id: string; name: string; months: number; item_id: string | null; item: string | null; price: number | null; active: boolean; members: number; spend: number | null; points_percent: number }

export function LevelsDialog({ items, onClose }: { items: Item[]; onClose: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Level[]>('member-levels');
  const [open, setOpen] = useState<Level | 'new'>();
  const edit = can('billing.offers.edit');
  return (
    <Dialog title="Member levels" wide onClose={onClose}>
      <p className="quiet">First add a level, such as Gold. Then add offers that only this level gets. Put a customer on a level under Customers, or sell the membership as a service on a bill.</p>
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} empty="No levels yet." columns={[
        { title: 'Level', get: (row) => row.name, show: (row) => <>{row.name} {!row.active && <Tag>Closed</Tag>}</> },
        { title: 'Lasts', get: (row) => (row.months ? `${row.months} months` : 'Always') },
        { title: 'Sold as', get: (row) => row.item, show: (row) => (row.item ? <>{row.item}<small>{rupees(row.price)}</small></> : 'Not sold') },
        { title: 'Comes by itself from', get: (row) => row.spend, kind: 'money' },
        { title: 'Points', get: (row) => `${row.points_percent / 100} ×` },
        { title: 'Members', get: (row) => row.members, kind: 'count' },
      ]} />}
      {edit && <button className="primary" onClick={() => setOpen('new')}>Add level</button>}
      {open && <Dialog title={open === 'new' ? 'Add level' : open.name} onClose={() => setOpen(undefined)}>
        <LevelForm level={open === 'new' ? undefined : open} items={items} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} /></Dialog>}
    </Dialog>
  );
}

function LevelForm({ level, items, onClose, onSaved }: { level?: Level; items: Item[]; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => level?.id ?? crypto.randomUUID());
  const [name, setName] = useState(level?.name ?? '');
  const [months, setMonths] = useState<number | null>(level?.months ?? 12);
  const [item, setItem] = useState(level?.item_id ?? '');
  const [active, setActive] = useState(level?.active ?? true);
  const [spend, setSpend] = useState<number | null>(level?.spend ?? null);
  const [points, setPoints] = useState<number | null>(level?.points_percent ?? 100);
  const services = items.filter((one) => one.is_service);
  return (
    <Form onCancel={onClose} save={async () => {
      const body = { name, months: months ?? 0, item_id: item || null, spend, points_percent: points ?? 100 };
      await (level ? patch(`member-levels/${id}`, { ...body, active }) : post('member-levels', { ...body, id }));
      onSaved();
    }}>
      <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus placeholder="Gold" />
      <Amount label="Lasts (months)" places={0} value={months} onChange={setMonths} max={120} hint="0 never ends" />
      <Amount label="Comes by itself when they buy for" value={spend} onChange={setSpend} hint="In 12 months, with GST. Empty means it does not. A level that was paid for is never replaced." />
      <Amount label="Loyalty points, times the usual" value={points} onChange={setPoints} max={10} hint="2 gives two points where others get one. 0 gives none." />
      <Pick label="Sold as this service" value={item} onChange={setItem} options={[['', 'It is not sold'], ...services.map((one): [string, string] => [one.id, `${one.name}, ${rupees(one.price)}`])]} />
      <p className="quiet">For a paid membership, first add an item such as “Gold card” and tick that it is a service. A bill with it, for a chosen customer, starts the membership or makes it longer. If you take a membership back, change the customer’s level yourself.</p>
      {level && <label className="check"><input type="checkbox" checked={active} onChange={(event) => setActive(event.target.checked)} /> New members can join</label>}
    </Form>
  );
}

// ---- Birthdays, and customers who stay away ----

interface Person { id: string; name: string; phone: string }
interface Touch { birthdays: (Person & { birthday: string })[]; away: (Person & { last: string; bills: number; total: number })[] }

export function TouchPage() {
  const { me, can } = useMe();
  const [days, setDays] = useState('60');
  const { data, error, reload } = useLoad<Touch>(`keep-in-touch?days=${days}`);
  const [greeting, setGreeting] = useState(`Happy birthday, {name}! ${me.business} has a small surprise for you this week.`);
  const [missed, setMissed] = useState(`Dear {name}, we have not seen you at ${me.business} for a while. Come by soon!`);
  const write = (row: Person, text: string, kind: 'birthday' | 'away') => can('customers.touch.edit') && (
    <button className="plain link" onClick={() => { whatsapp(row.phone, text.replaceAll('{name}', row.name)); void post(`keep-in-touch/${row.id}`, { kind }).then(reload); }}>WhatsApp</button>);
  return (
    <Page title="Keep in touch">
      <p className="quiet">Only customers who agreed to get offers are here. Note that under Customers, “Offers”. Someone you wrote to leaves the list.</p>
      {!data ? <Loading error={error} /> : <>
        <h2>Birthdays this week</h2>
        <Text label="Message" value={greeting} onChange={setGreeting} maxLength={500} hint="{name} becomes the customer's name" />
        <Table rows={data.birthdays} rowKey={(row) => row.id} empty="No birthdays this week." columns={[
          { title: 'Customer', get: (row) => row.name, show: (row) => <>{row.name}<small>{row.phone}</small></> },
          { title: 'Birthday', get: (row) => day(`2028-${row.birthday}`).slice(0, 6) },
          { title: ' ', get: () => '', show: (row) => write(row, greeting, 'birthday') },
        ]} />
        <h2>Customers who stay away</h2>
        <div className="filters"><Pick label="Did not buy for" value={days} onChange={setDays} options={[['30', '30 days'], ['60', '60 days'], ['90', '90 days'], ['180', '6 months'], ['365', '1 year']]} /></div>
        <Text label="Message" value={missed} onChange={setMissed} maxLength={500} />
        <Table rows={data.away} rowKey={(row) => row.id} empty="Nobody. Everyone came by." columns={[
          { title: 'Customer', get: (row) => row.name, show: (row) => <>{row.name}<small>{row.phone}</small></> },
          { title: 'Last bill', get: (row) => row.last, kind: 'day' }, { title: 'Bills', get: (row) => row.bills, kind: 'count' },
          { title: 'Bought so far', get: (row) => row.total, kind: 'money' },
          { title: ' ', get: () => '', show: (row) => write(row, missed, 'away') },
        ]} />
      </>}
    </Page>
  );
}

// ---- Dues in instalments ----

interface Plan {
  id: string; number: string; at: string; note: string; party_id: string; name: string; phone: string; total: number; paid: number; overdue: number; rate_bp: number; interest: number; not_begun: number;
  next_due: string | null; instalments: { due: string; amount: number }[];
}

export function InstalmentsPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Plan[]>('instalments');
  const [open, setOpen] = useState<Plan | 'new'>();
  const done = () => { setOpen(undefined); reload(); };
  const total = (get: (row: Plan) => number) => (data ?? []).reduce((all, row) => all + get(row), 0);
  return (
    <Page title="Instalments" actions={can('customers.instalments.edit') && can('customers.list.view') && <button className="primary" onClick={() => setOpen('new')}>Make a plan</button>}>
      <p className="quiet">For dues that a customer pays month by month. Make the bill on credit first, then the plan. You can add interest.</p>
      {!data ? <Loading error={error} /> : <>
        {data.length > 0 && <div className="tiles"><Tile label="Still to come">{rupees(total((row) => row.total - row.paid))}</Tile><Tile label="Overdue">{rupees(total((row) => row.overdue))}</Tile></div>}
        <Table rows={data} rowKey={(row) => row.id} onRow={setOpen} name="Instalments" empty="No plans are running." columns={[
          { title: 'Customer', get: (row) => row.name, show: (row) => <>{row.name}<small>{row.phone}</small></> }, { title: 'Plan', get: (row) => row.number },
          { title: 'Total', get: (row) => row.total, kind: 'money' }, { title: 'Interest in it', get: (row) => row.interest || null, kind: 'money' }, { title: 'Paid', get: (row) => row.paid, kind: 'money' },
          { title: 'Next due', get: (row) => row.next_due, kind: 'day' },
          { title: 'Overdue', get: (row) => row.overdue || null, kind: 'money', show: (row) => row.overdue > 0 && <Tag tone="warn">{rupees(row.overdue)}</Tag> },
        ]} /></>}
      <LateInterest />
      {open === 'new' && <Dialog title="Make a plan" onClose={() => setOpen(undefined)}><PlanForm onClose={() => setOpen(undefined)} onSaved={done} /></Dialog>}
      {open && open !== 'new' && <PlanDialog plan={open} onClose={() => setOpen(undefined)} onSaved={done} />}
    </Page>
  );
}

function PlanForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { data, error } = useLoad<(Customer & { balance: number; active: boolean })[]>('customers');
  const [id] = useState(() => crypto.randomUUID());
  const [who, setWho] = useState<Customer & { balance: number }>();
  const [total, setTotal] = useState<number | null>(null);
  const [count, setCount] = useState<number | null>(3);
  const [first, setFirst] = useState(isoDay(30));
  const [rate, setRate] = useState<number | null>(null);
  const [chosen, setBill] = useState('');
  const bills = useLoad<{ id: string; number: string; at: string; total: number }[]>(who && rate ? `instalments/bills/${who.id}` : null);
  const bill = chosen || bills.data?.[0]?.id || '';
  const interest = Math.round((total ?? 0) * (rate ?? 0) * (count ?? 0) / 12_000_000) * 100;
  const all = (total ?? 0) + interest;
  const [note, setNote] = useState('');
  if (!data) return <Loading error={error} />;
  return (
    <Form label="Make the plan" disabled={!who} onCancel={onClose} save={async () => { await post('instalments', { id, party_id: who!.id, total, count, first_due: first, note, rate_bp: rate ?? 0, bill_id: rate ? bill || null : null }); onSaved(); }}>
      <Field label="Customer">{who ? <span className="chosen">{who.name}, owes {rupees(who.balance)} <button type="button" className="plain" onClick={() => { setWho(undefined); setBill(''); }}>Change</button></span>
        : <Finder list={data.filter((one) => one.balance > 0)} autoFocus label="Customer" placeholder="Name or phone of a customer with dues" onPick={(one) => { setWho(one); setTotal(one.balance); }} />}</Field>
      <div className="two"><Amount label="Amount to pay in instalments" value={total} onChange={setTotal} required />
        <Amount label="How many months" places={0} value={count} onChange={setCount} required /></div>
      <div className="two"><Field label="First instalment"><input type="date" required min={isoDay()} value={first} onChange={(event) => setFirst(event.target.value)} /></Field>
        <Amount label="Interest for a year, in % (optional)" value={rate} onChange={setRate} /></div>
      {who && rate ? !bills.data ? <Loading error={bills.error} /> : !bills.data.length ? <p className="warning">Interest goes onto a bill, and this customer has no bill with dues.</p>
        : <Pick label="Bill that gets the interest" value={bill} onChange={setBill} options={bills.data.map((one): [string, string] => [one.id, `${one.number}, ${day(one.at)}, ${rupees(one.total)}`])} /> : null}
      <Text label="Note" value={note} onChange={setNote} maxLength={300} />
      {total && count ? <p className="quiet">About {rupees(Math.floor(all / count / 100) * 100)} a month. The first one takes what is left over.</p> : null}
      {interest > 0 && <p className="quiet">Interest: {rupees(interest)}. The customer pays {rupees(all)} in all. The interest is worked out on the whole amount for all the months. It goes onto the bill as a debit note, with the GST of the goods inside it.</p>}
    </Form>
  );
}

function PlanDialog({ plan, onClose, onSaved }: { plan: Plan; onClose: () => void; onSaved: () => void }) {
  const { me, can } = useMe();
  const [id] = useState(() => crypto.randomUUID());
  let covered = plan.paid;
  const rows = plan.instalments.map((one) => { const paid = Math.min(covered, one.amount); covered -= paid; return { ...one, paid }; });
  const next = rows.find((one) => one.paid < one.amount);
  const [amount, setAmount] = useState<number | null>(plan.overdue || (next ? next.amount - next.paid : null));
  const [method, setMethod] = useState('cash');
  const [ending, setEnding] = useState(false);
  return (
    <Dialog title={`${plan.name}, plan ${plan.number}`} onClose={onClose}>
      {plan.note && <p>{plan.note}</p>}
      {plan.interest > 0 && <p className="quiet">Interest in it: {rupees(plan.interest)}, at {percent(plan.rate_bp)} a year.</p>}
      <Table rows={rows} rowKey={(row) => row.due} columns={[
        { title: 'Due', get: (row) => row.due, kind: 'day' }, { title: 'Amount', get: (row) => row.amount, kind: 'money' },
        { title: 'State', get: (row) => (row.paid === row.amount ? 'Paid' : row.due < isoDay() ? 'Overdue' : row.paid ? `${rupees(row.paid)} paid` : ''),
          show: (row) => (row.paid === row.amount ? <Tag tone="good">Paid</Tag> : row.due < isoDay() ? <Tag tone="warn">Overdue</Tag> : row.paid ? `${rupees(row.paid)} paid` : '') },
      ]} />
      {can('customers.instalments.edit') && (
        <Form label={`Receive by ${METHODS[method]}`} save={async () => { await post(`instalments/${plan.id}/payments`, { id, amount, method }); onSaved(); }}>
          <div className="two"><Amount label="Receive" value={amount} onChange={setAmount} required /><MethodPick value={method} onChange={setMethod} /></div>
        </Form>)}
      <div className="actions">
        {plan.phone && next && <button onClick={() => whatsapp(plan.phone, `Dear ${plan.name}, ${rupees(plan.overdue || next.amount - next.paid)} ${plan.overdue ? 'is overdue' : `is due on ${day(next.due)}`} at ${me.business}. Thank you.`)}>Remind on WhatsApp</button>}
        {can('customers.instalments.edit') && <button onClick={() => setEnding(true)}>End the plan</button>}
      </div>
      {ending && <Confirm title="End this plan?" label="End the plan" onClose={() => setEnding(false)}
        text={plan.not_begun ? `The customer still owes the rest, but without the agreed dates. What was paid stays paid. Interest of ${rupees(plan.not_begun)} for the months that have not begun comes off with a credit note.`
          : 'The customer still owes the rest, but without the agreed dates. What was paid stays paid.'}
        action={async () => { await post(`instalments/${plan.id}/end`); onSaved(); }} />}
    </Dialog>
  );
}
