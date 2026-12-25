import { useState } from 'react';
import { post } from '../api';
import { rupees, when } from '../format';
import { Amount, Dialog, Form, Loading, Page, PeriodPick, query, storeColumn, Table, Tag, Text, thisMonth, useLoad, useMe } from '../ui';

type Money = Record<'cash' | 'upi' | 'card', number>;
interface Shift extends Partial<Money> {
  id: string; at: string; opening: number; user_id: string; cashier: string; store: string; ended_at: string | null; note: string | null; bills: number; expected?: Money;
}
const WAYS = ['cash', 'upi', 'card'] as const;
const NAMES = { cash: 'Cash', upi: 'UPI', card: 'Card' };

export function ShiftsPage() {
  const { me, can, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [starting, setStarting] = useState(false);
  const [ending, setEnding] = useState<Shift>();
  const { data, error, reload } = useLoad<Shift[]>(`shifts?${query(period)}`);
  const sees = can('money.closing.view');
  const mine = data?.find((one) => !one.ended_at && one.user_id === me.id);
  const off = (row: Shift) => WAYS.filter((way) => row.ended_at && row.expected && row[way] !== row.expected[way]).map((way) => ({ way, amount: row[way]! - row.expected![way] }));
  const done = () => { setStarting(false); setEnding(undefined); reload(); };
  return (
    <Page title={sees ? 'Shifts of cashiers' : 'My shift'} actions={data && can('billing.counter.edit') && (mine
      ? <button className="primary" onClick={() => setEnding(mine)}>End my shift</button> : !several && <button className="primary" onClick={() => setStarting(true)}>Start my shift</button>)}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">Count what you are given at the start, and what you hand over at the end. It shows what each person took. The whole drawer is still closed under Cash closing.</p>
      {mine && <div className="bar"><span>Your shift is open since {when(mine.at)}, with {rupees(mine.opening)} in cash.</span></div>}
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} name="Shifts" empty="No shifts in this period." columns={[
        { title: 'Started', get: (row) => row.at, kind: 'time' },
        { title: 'Ended', get: (row) => row.ended_at, show: (row) => (row.ended_at ? when(row.ended_at) : <Tag tone="warn">Open</Tag>) },
        { title: 'Cashier', get: (row) => row.cashier }, ...(several ? [storeColumn] : []),
        { title: 'Bills', get: (row) => row.bills, kind: 'count' },
        { title: 'Given at the start', get: (row) => row.opening, kind: 'money' },
        ...WAYS.map((way) => ({ title: NAMES[way], get: (row: Shift) => row[way], kind: 'money' as const,
          show: (row: Shift) => <>{rupees(row[way])}{row.expected && <small className="block">Expected {rupees(row.expected[way])}</small>}</> })),
        ...(sees ? [{ title: 'Difference', get: (row: Shift) => off(row).map((one) => `${NAMES[one.way]} ${rupees(one.amount)}`).join(', '),
            show: (row: Shift) => (row.ended_at ? off(row).length ? off(row).map((one) => <Tag key={one.way} tone="warn">{NAMES[one.way]} {rupees(one.amount)}</Tag>) : <Tag tone="good">None</Tag> : '') }] : []),
        { title: 'Note', get: (row) => row.note },
        ...(can('money.closing.edit') ? [{ title: ' ', get: () => '', show: (row: Shift) => !row.ended_at && row.user_id !== me.id && <button className="plain link" onClick={() => setEnding(row)}>End it</button> }] : []),
      ]} />}
      {starting && <Dialog title="Start my shift" onClose={() => setStarting(false)}><StartForm onClose={() => setStarting(false)} onSaved={done} /></Dialog>}
      {ending && <Dialog title={ending.user_id === me.id ? 'End my shift' : `End the shift of ${ending.cashier}`} onClose={() => setEnding(undefined)}><EndForm shift={ending} onClose={() => setEnding(undefined)} onSaved={done} /></Dialog>}
    </Page>
  );
}

function StartForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [opening, setOpening] = useState<number | null>(0);
  return <Form label="Start" onCancel={onClose} save={async () => { await post('shifts', { id, opening }); onSaved(); }}>
    <Amount label="Cash you were given" value={opening} onChange={setOpening} required autoFocus />
  </Form>;
}

function EndForm({ shift, onClose, onSaved }: { shift: Shift; onClose: () => void; onSaved: () => void }) {
  const [cash, setCash] = useState<number | null>(null);
  const [upi, setUpi] = useState<number | null>(null);
  const [card, setCard] = useState<number | null>(null);
  const [note, setNote] = useState('');
  return <Form label="End the shift" onCancel={onClose} save={async () => { await post(`shifts/${shift.id}/end`, { cash, upi: upi ?? 0, card: card ?? 0, note }); onSaved(); }}>
    <p>Send every bill first: the counter should show “All bills sent”.</p>
    <Amount label="All cash you hand over, with what you were given" value={cash} onChange={setCash} required autoFocus />
    <Amount label="UPI, from the app or the sound box" value={upi} onChange={setUpi} />
    <Amount label="Card, from the slips of the machine" value={card} onChange={setCard} />
    <Text label="Note" value={note} onChange={setNote} maxLength={300} />
  </Form>;
}
