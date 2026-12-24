import { useState } from 'react';
import { get, patch, post, type Customer } from '../api';
import { downloadCsv, METHODS, rupees, when } from '../format';
import {
  Amount, Confirm, Dialog, Field, Form, Loading, matches, MethodPick, Page, Table, Tag, Text, useLoad, useMe,
} from '../ui';

export type Kind = 'customer' | 'supplier';
export interface Party extends Customer { address: string; active: boolean; balance: number }
interface Entry {
  id: string; at: string; kind: string; amount: number; note: string; by: string; number: string | null;
  document_kind: string | null; document_total: number | null; method: string | null; cancelled: boolean;
}

export function PartyForm({ kind, party, onSaved, onClose }: {
  kind: Kind; party?: Party; onSaved: (party: Customer) => void; onClose: () => void;
}) {
  const [id] = useState(() => party?.id ?? crypto.randomUUID());
  const [name, setName] = useState(party?.name ?? '');
  const [phone, setPhone] = useState(party?.phone ?? '');
  const [gstin, setGstin] = useState(party?.gstin ?? '');
  const [address, setAddress] = useState(party?.address ?? '');
  const [active, setActive] = useState(party?.active ?? true);
  const [opening, setOpening] = useState<number | null>(null);
  return (
    <Form onCancel={onClose} save={async () => {
      const body = { name, phone, gstin: gstin.trim() || null, address };
      if (party) await patch(`${kind}s/${id}`, { ...body, active });
      else await post(`${kind}s`, { ...body, id, opening: opening ?? 0 });
      onSaved({ id, name: name.trim(), phone: phone.trim(), gstin: gstin.trim().toUpperCase() || null });
    }}>
      <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus />
      <Text label="Phone" value={phone} onChange={setPhone} type="tel" pattern="[0-9+ \-]{0,20}" />
      <Text label="GSTIN" value={gstin} onChange={setGstin} maxLength={15} hint="Only for a GST-registered business" />
      <Field label="Address"><textarea value={address} maxLength={500} onChange={(e) => setAddress(e.target.value)} /></Field>
      {party ? <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> In use</label>
        : <Amount label={kind === 'customer' ? 'Already owes the shop' : 'Shop already owes'} value={opening} onChange={setOpening}
          hint="The balance from before you started here" />}
    </Form>
  );
}

export function PartiesPage({ kind }: { kind: Kind }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Party[]>(`${kind}s`);
  const [search, setSearch] = useState('');
  const [dues, setDues] = useState(false);
  const [open, setOpen] = useState<string | 'new'>();
  const label = kind === 'customer' ? 'Customers' : 'Suppliers';
  let rows = data ?? [];
  if (search) rows = matches(rows, search);
  else rows = rows.filter((party) => party.active || party.balance);
  if (dues) rows = rows.filter((party) => party.balance > 0).sort((a, b) => b.balance - a.balance);
  return (
    <Page title={label} actions={can(`${kind}s.list.edit`)
      && <button className="primary" onClick={() => setOpen('new')}>Add {kind}</button>}>
      <div className="filters">
        <input type="search" placeholder="Search name or phone" aria-label="Search" value={search} onChange={(e) => setSearch(e.target.value)} />
        <label className="check"><input type="checkbox" checked={dues} onChange={(e) => setDues(e.target.checked)} /> Only with dues</label>
      </div>
      {!data ? <Loading error={error} /> : (
        <Table rows={rows} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name={label} total empty={`No ${kind}s found.`}
          columns={[
            { title: 'Name', get: (row) => row.name },
            { title: 'Phone', get: (row) => row.phone },
            { title: 'GSTIN', get: (row) => row.gstin },
            { title: kind === 'customer' ? 'Owes the shop' : 'Shop owes', get: (row) => row.balance, kind: 'money' },
          ]} />
      )}
      {open === 'new' && (
        <Dialog title={`Add ${kind}`} onClose={() => setOpen(undefined)}>
          <PartyForm kind={kind} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} />
        </Dialog>
      )}
      {open && open !== 'new' && <Ledger kind={kind} id={open} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

const ENTRY: Record<string, string> = {
  opening: 'Opening balance', payment: 'Payment', reversal: 'Payment cancelled',
  sale: 'Bill', sale_return: 'Return', purchase: 'Purchase', purchase_return: 'Return to supplier',
  sale_credit: 'Credit note', sale_debit: 'Debit note', purchase_credit: 'Supplier reduced', purchase_debit: 'Supplier added',
};
const entryName = (entry: Entry) => ENTRY[entry.document_kind ?? entry.kind];

function Ledger({ kind, id, onClose }: { kind: Kind; id: string; onClose: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Party & { entries: Entry[] }>(`${kind}s/${id}`);
  const [action, setAction] = useState<'edit' | 'pay' | Entry | null>(null);
  const [older, setOlder] = useState<Entry[]>([]);
  if (!data) return <Dialog title={kind === 'customer' ? 'Customer' : 'Supplier'} onClose={onClose}><Loading error={error} /></Dialog>;
  const done = () => { setAction(null); setOlder([]); reload(); };
  const entries = [...data.entries, ...older];
  let running = data.balance;
  const rows = entries.map((entry) => {
    const row = { ...entry, balance: running };
    running -= entry.amount;
    return row;
  });
  const payText = kind === 'customer' ? 'Receive payment' : 'Record payment';
  return (
    <Dialog title={data.name} onClose={onClose} wide>
      <div className="summary">
        <div><p>{[data.phone, data.gstin].filter(Boolean).join(' · ')}</p><p>{data.address}</p></div>
        <div><small>{data.balance < 0 ? 'Advance' : kind === 'customer' ? 'Owes the shop' : 'Shop owes'}</small><strong>{rupees(Math.abs(data.balance))}</strong></div>
      </div>
      <div className="actions">
        {can(`${kind}s.payments.edit`) && <button className="primary" onClick={() => setAction('pay')}>{payText}</button>}
        {can(`${kind}s.list.edit`) && <button onClick={() => setAction('edit')}>Edit details</button>}
        <button onClick={() => downloadCsv(`${data.name} statement.csv`, [['Date', 'Entry', 'Number', 'Amount', 'Balance', 'Note'],
          ...rows.map((row) => [when(row.at), entryName(row), row.number, row.amount / 100, row.balance / 100, row.note])])}>Save statement</button>
      </div>
      <Table rows={rows} rowKey={(row) => row.id} columns={[
        { title: 'Date', get: (row) => row.at, kind: 'time' },
        { title: 'Entry', get: entryName, show: (row) => <>{entryName(row)} {row.number}
          {row.method && ` by ${METHODS[row.method]}`} {row.cancelled && <Tag tone="warn">Cancelled</Tag>}
          {row.document_total != null && row.document_total !== Math.abs(row.amount) && <small>of {rupees(row.document_total)}, rest settled at once</small>}
          {row.note && <small>{row.note}</small>}</> },
        { title: 'Amount', get: (row) => row.amount, kind: 'money' },
        { title: 'Balance', get: (row) => row.balance, kind: 'money' },
        { title: ' ', get: () => '', show: (row) => row.kind === 'payment' && !row.cancelled && can(`${kind}s.payments.edit`)
          && <button className="plain link" onClick={() => setAction(row)}>Cancel</button> },
      ]} />
      {entries.length >= 500 && entries.length % 500 === 0 && (
        <button onClick={() => void get<{ entries: Entry[] }>(`${kind}s/${id}?before=${encodeURIComponent(entries.at(-1)!.at)}`)
          .then((more) => setOlder([...older, ...more.entries]))}>Show older</button>
      )}
      {action === 'edit' && (
        <Dialog title="Edit details" onClose={() => setAction(null)}>
          <PartyForm kind={kind} party={data} onSaved={done} onClose={() => setAction(null)} />
        </Dialog>
      )}
      {action === 'pay' && (
        <Dialog title={payText} onClose={() => setAction(null)}>
          <PaymentForm path={`${kind}s/${id}/payments`} balance={data.balance} onSaved={done} onClose={() => setAction(null)} />
        </Dialog>
      )}
      {action && typeof action === 'object' && (
        <Confirm title="Cancel this payment?" label="Cancel payment" onClose={() => setAction(null)}
          text={`${rupees(Math.abs(action.amount))} of ${when(action.at)} will be reversed. Both entries stay in the ledger.`}
          action={async () => { await post(`${kind}s/${id}/payments/${action.id}/cancel`); done(); }} />
      )}
    </Dialog>
  );
}

function PaymentForm({ path, balance, onSaved, onClose }: { path: string; balance: number; onSaved: () => void; onClose: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [amount, setAmount] = useState<number | null>(balance > 0 ? balance : null);
  const [method, setMethod] = useState('cash');
  const [note, setNote] = useState('');
  return (
    <Form onCancel={onClose} save={async () => { await post(path, { id, amount, method, note }); onSaved(); }}>
      <Amount label="Amount" value={amount} onChange={setAmount} required autoFocus
        hint={amount && amount > balance ? `${rupees(amount - Math.max(balance, 0))} will be kept as an advance` : undefined} />
      <MethodPick value={method} onChange={setMethod} />
      <Text label="Note" value={note} onChange={setNote} maxLength={300} placeholder="UPI reference, cheque number" />
    </Form>
  );
}
