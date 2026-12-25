import { useState } from 'react';
import { get, patch, post, type Customer, type PriceList } from '../api';
import { day, downloadCsv, isoDay, METHODS, rupees, whatsapp, when } from '../format';
import { gstinProblem, pinProblem } from '../gst';
import { ImportDialog } from '../importing';
import {
  Amount, Confirm, Dialog, Field, Form, Loading, matches, MethodPick, Page, Pick, Problem, Table, Tag, Text, useAction, useLoad, useMe, BankPick,
} from '../ui';
import { SetOffDialog } from './Cheques';
import { OpenBills } from './SellingMore';

import type { Level } from './Members';
import { ConsentDialog, EraseDialog } from './Privacy';
import { TheirShop } from './TheirShop';

export type Kind = 'customer' | 'supplier';
export interface Party extends Customer { address: string; city: string; pincode: string; active: boolean; balance: number; credit_limit?: number | null; beat_id?: string | null; offers?: boolean | null; licence_until?: string | null; erase_on?: string | null; erased_at?: string | null }
interface Entry {
  id: string; at: string; kind: string; amount: number; note: string; by: string; number: string | null;
  document_kind: string | null; document_total: number | null; method: string | null; cancelled: boolean;
}

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

export function PartyForm({ kind, party, onSaved, onClose }: {
  kind: Kind; party?: Party; onSaved: (party: Customer) => void; onClose: () => void;
}) {
  const { me, can } = useMe();
  const [id] = useState(() => party?.id ?? crypto.randomUUID());
  const [name, setName] = useState(party?.name ?? '');
  const [phone, setPhone] = useState(party?.phone ?? '');
  const [gstin, setGstin] = useState(party?.gstin ?? '');
  const [address, setAddress] = useState(party?.address ?? '');
  const [city, setCity] = useState(party?.city ?? '');
  const [pincode, setPincode] = useState(party?.pincode ?? '');
  const [active, setActive] = useState(party?.active ?? true);
  const [opening, setOpening] = useState<number | null>(null);
  const [wholesale, setWholesale] = useState(party?.wholesale ?? false);
  const [limit, setLimit] = useState<number | null>(party?.credit_limit ?? null);
  const [licence, setLicence] = useState(party?.drug_licence ?? '');
  const [days, setDays] = useState<number | null>(party?.credit_days ?? null);
  const [list, setList] = useState(party?.price_list_id ?? '');
  const [beat, setBeat] = useState(party?.beat_id ?? '');
  const [licenceUntil, setLicenceUntil] = useState(party?.licence_until ?? '');
  const [birth, setBirth] = useState(party?.birthday ?? '');
  const [level, setLevel] = useState(party?.level_id ?? '');
  const [until, setUntil] = useState(party?.member_until ?? '');
  const terms = kind === 'customer' && can('customers.limits.edit');
  const trade = kind === 'customer' && me.distributor;
  const lists = useLoad<PriceList[]>(terms && me.distributor ? 'price-lists' : null);
  const beats = useLoad<{ id: string; name: string; active: boolean }[]>(trade ? 'beats' : null);
  const levels = useLoad<Level[]>(terms ? 'member-levels' : null);
  const [month, date] = birth.split('-');
  const others = useLoad<Customer[]>(gstin.trim().length === 15 && can(`${kind}s.list.view`) ? `${kind}s` : null);
  const lookup = useLoad<{ ready: boolean }>('gstin-lookup').data?.ready;
  const [known, setKnown] = useState<{ gstin: string; status: string; active: boolean; composition: boolean }>();
  const asking = useAction();
  const twin = others.data?.find((one) => one.id !== id && one.gstin === gstin.trim().toUpperCase());
  return (
    <Form onCancel={onClose} save={async () => {
      if (Boolean(month) !== Boolean(date)) throw new Error('Enter both the day and the month of the birthday');
      const body = { name, phone, ...(kind === 'customer' ? { birthday: month && date ? birth : '' } : {}), gstin: gstin.trim() || null, address, city, pincode, ...(me.medical ? { drug_licence: licence, licence_until: licenceUntil || null } : {}), ...(trade && beats.data ? { beat_id: beat || null } : {}),
        ...(kind === 'supplier' ? { credit_days: days } : {}), ...(terms ? { wholesale, credit_limit: limit, credit_days: days, ...(levels.data ? { level_id: level || null, member_until: level && until ? until : null } : {}), ...(lists.data ? { price_list_id: list || null } : {}) } : {}) };
      if (party) await patch(`${kind}s/${id}`, { ...body, active });
      else await post(`${kind}s`, { ...body, id, opening: opening ?? 0 });
      onSaved({ id, name: name.trim(), phone: phone.trim(), gstin: gstin.trim().toUpperCase() || null, wholesale, address: address.trim(), drug_licence: licence.trim(), credit_days: days, price_list_id: list || null, level_id: level || null, member_until: until || null, points: party?.points ?? 0, credit_left: limit === null ? null : limit - (party?.balance ?? opening ?? 0) });
    }}>
      <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus />
      <Text label="Phone" value={phone} onChange={setPhone} type="tel" pattern="[0-9+ \-]{0,20}" />
      <Text label="GSTIN" value={gstin} onChange={setGstin} maxLength={15} hint={gstinProblem(gstin) ?? (twin ? `${twin.name} has the same GSTIN already` : 'Only for a GST-registered business')} />
      {lookup && gstin.trim().length === 15 && !gstinProblem(gstin) && <button type="button" disabled={asking.busy} onClick={() => void asking.run(async () => {
        const found = await post<{ name: string; address: string; city: string; pincode: string; status: string; active: boolean; composition: boolean }>(`gstin-lookup/${gstin.trim().toUpperCase()}`);
        setName(name || found.name); setAddress(address || found.address); setCity(city || found.city); setPincode(pincode || found.pincode);
        setKnown({ ...found, gstin });
      })}>{asking.busy ? 'Asking…' : 'Fill in from the GSTIN'}</button>}
      <Problem text={asking.error} />
      {known?.gstin === gstin && <p className={known.active ? 'good' : 'warning'} role="status">This GSTIN is: {known.status}.{known.composition && ' They are under the composition scheme, so their bills have no GST.'}</p>}
      <Field label="Address"><textarea value={address} maxLength={500} onChange={(e) => setAddress(e.target.value)} /></Field>
      <div className="two"><Text label="Town" value={city} onChange={setCity} maxLength={50} />
        <Text label="PIN code" value={pincode} onChange={setPincode} pattern="[1-9][0-9]{5}" inputMode="numeric" hint={pinProblem(gstin, pincode)} /></div>
      {me.medical && <Text label="Drug licence number" value={licence} onChange={setLicence} maxLength={120} hint="For chemists, hospitals and distributors. It is printed on their bills." />}
      {me.medical && licence && <Field label="Licence valid until" hint="The page “Today” warns 60 days before"><input type="date" value={licenceUntil} onChange={(event) => setLicenceUntil(event.target.value)} /></Field>}
      {trade && <Pick label="Beat" value={beat} onChange={setBeat} options={[['', 'None'], ...(beats.data ?? []).filter((one) => one.active || one.id === beat).map((one): [string, string] => [one.id, one.name])]} />}
      {kind === 'customer' && <div className="two">
        <Pick label="Birthday: month" value={month ?? ''} onChange={(value) => setBirth(value || date ? `${value}-${date ?? ''}` : '')} options={[['', 'Not known'], ...MONTHS.map((one, place): [string, string] => [String(place + 1).padStart(2, '0'), one])]} />
        <Pick label="Day" value={date ?? ''} onChange={(value) => setBirth(value || month ? `${month ?? ''}-${value}` : '')} options={[['', 'Not known'], ...Array.from({ length: 31 }, (_, place): [string, string] => [String(place + 1).padStart(2, '0'), String(place + 1)])]} /></div>}
      {terms && Boolean(levels.data?.length) && <div className="two">
        <Pick label="Member level" value={level} onChange={setLevel} options={[['', 'Not a member'], ...levels.data!.filter((one) => one.active || one.id === level).map((one): [string, string] => [one.id, one.name])]} />
        {level && <Field label="Member until" hint="Empty means always"><input type="date" value={until} onChange={(event) => setUntil(event.target.value)} /></Field>}</div>}
      {kind === 'supplier' && <Amount label="The shop pays within (days)" places={0} value={days} onChange={setDays} max={3650} hint="“Dues by age” then shows what has to be paid soon. Empty means not agreed." />}
      {terms && <>
        <div className="two"><Amount label="Credit limit" value={limit} onChange={setLimit} hint="The most this customer may owe. Empty means the usual limit under Business details, or none." />
          <Amount label="Pays within (days)" places={0} value={days} onChange={setDays} max={3650} hint="Bills print the due date. Empty means not agreed." /></div>
        {me.distributor && <Pick label="Price list" value={list} onChange={setList} options={[['', 'Ordinary prices'], ...(lists.data ?? []).filter((one) => one.active || one.id === list).map((one): [string, string] => [one.id, one.name])]} />}
        <label className="check"><input type="checkbox" checked={wholesale} onChange={(e) => setWholesale(e.target.checked)} /> Wholesale customer: gets wholesale prices</label>
      </>}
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
  const [open, setOpen] = useState<string | 'new' | 'import'>();
  const label = kind === 'customer' ? 'Customers' : 'Suppliers';
  let rows = data ?? [];
  if (search) rows = matches(rows, search);
  else rows = rows.filter((party) => party.active || party.balance);
  if (dues) rows = rows.filter((party) => party.balance > 0).sort((a, b) => b.balance - a.balance);
  return (
    <Page title={label} actions={can(`${kind}s.list.edit`) && <>
      <button onClick={() => setOpen('import')}>Import from Excel</button>
      <button className="primary" onClick={() => setOpen('new')}>Add {kind}</button></>}>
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
            ...(rows.some((row) => row.points) ? [{ title: 'Points', get: (row: Party) => row.points }] : []),
            ...(rows.some((row) => row.offers != null) ? [{ title: 'Agreed to offers', get: (row: Party) => (row.offers == null ? '' : row.offers ? 'Yes' : 'No') }] : []),
            { title: kind === 'customer' ? 'Owes the shop' : 'Shop owes', get: (row) => row.balance, kind: 'money' },
          ]} />
      )}
      {open === 'new' && (
        <Dialog title={`Add ${kind}`} onClose={() => setOpen(undefined)}>
          <PartyForm kind={kind} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} />
        </Dialog>
      )}
      {open === 'import' && <ImportParties kind={kind} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} />}
      {open && open !== 'new' && open !== 'import' && <Ledger kind={kind} id={open} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

function ImportParties({ kind, onClose, onSaved }: { kind: Kind; onClose: () => void; onSaved: () => void }) {
  const { me, can } = useMe();
  return <ImportDialog<{ new: number; changed: number; errors: { row: number; problem: string }[]; saved: boolean; opening: number; skipped: number }>
    what={`${kind}s`} path={`${kind}s/import`} onClose={onClose} onSaved={onSaved}
    required={`Only Name is required. Opening due is what ${kind === 'customer' ? 'the customer already owes the shop' : 'the shop already owes the supplier'}.`}
    found={({ opening, skipped }) => <>{opening !== 0 && <>The new ones {opening < 0 ? 'have paid in advance' : kind === 'customer' ? 'owe the shop' : 'are owed'} <b>{rupees(Math.abs(opening))}</b> in all. </>}
      {skipped > 0 && `The opening due of ${skipped} who ${skipped === 1 ? 'is' : 'are'} already here is left out, because it would count twice.`}</>}
    columns={['Name', 'Phone', 'GSTIN', 'Address', 'Town', 'PIN code', 'Opening due', ...(me.medical ? ['Drug licence'] : []),
      ...(kind === 'customer' && can('customers.limits.edit') ? ['Credit limit', 'Pays within (days)'] : [])]} />;
}

const ENTRY: Record<string, string> = { set_off: 'Set off',
  let_go: 'Let go', opening: 'Opening balance', payment: 'Payment', reversal: 'Payment cancelled', deposit: 'Crate deposit',
  sale: 'Bill', sale_return: 'Return', purchase: 'Purchase', purchase_return: 'Return to supplier',
  sale_credit: 'Credit note', sale_debit: 'Debit note', purchase_credit: 'Supplier reduced', purchase_debit: 'Supplier added',
};
const entryName = (entry: Entry) => ENTRY[entry.document_kind ?? entry.kind];

function Ledger({ kind, id, onClose }: { kind: Kind; id: string; onClose: () => void }) {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Party & { entries: Entry[]; open: Parameters<typeof OpenBills>[0]['rows']; other: { id: string; name: string; balance: number } | null }>(`${kind}s/${id}`);
  const [paid, setPaid] = useState<number>();
  const [action, setAction] = useState<'edit' | 'pay' | 'let_go' | 'points' | 'offers' | 'erase' | 'same' | 'shop' | Entry | null>(null);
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
        <div><p>{[data.phone, data.gstin].filter(Boolean).join(' · ')}</p><p>{[data.address, data.city, data.pincode].filter(Boolean).join(', ')}</p>
          {kind === 'customer' && <p>{data.wholesale && <Tag>Wholesale</Tag>} {data.credit_limit != null && `Credit limit ${rupees(data.credit_limit)}`} {data.credit_days != null && `Pays within ${data.credit_days} days`}</p>}
          {data.erased_at ? <p><Tag>Erased</Tag></p> : data.erase_on && <p><Tag tone="warn">Erased on {day(data.erase_on)}</Tag></p>}
          {data.drug_licence && <p>Drug licence {data.drug_licence}</p>}</div>
        <div><small>{data.balance < 0 ? 'Advance' : kind === 'customer' ? 'Owes the shop' : 'Shop owes'}</small><strong>{rupees(Math.abs(data.balance))}</strong></div>
      </div>
      <div className="actions">
        {can(`${kind}s.payments.edit`) && <button className="primary" onClick={() => setAction('pay')}>{payText}</button>}
        {data.balance > 0 && can(`${kind}s.payments.edit`) && <button onClick={() => setAction('let_go')}>Let go of dues</button>}
        {can(`${kind}s.list.edit`) && !data.erased_at && <button onClick={() => setAction('edit')}>Edit details</button>}
        {kind === 'customer' && <button onClick={() => setAction('points')}>Points: {data.points}</button>}
        {kind === 'customer' && !data.erased_at && <button onClick={() => setAction('offers')}>Offers</button>}
        {kind === 'customer' && can('customers.payments.edit') && can('suppliers.payments.edit') && <button onClick={() => setAction('same')}>{data.other ? `Also supplier: ${rupees(data.other.balance)}` : 'Also a supplier'}</button>}
        {kind === 'supplier' && !data.erased_at && (can('purchases.bills.edit') || can('suppliers.list.edit')) && <button onClick={() => setAction('shop')}>Their shop in this app</button>}
        {can('privacy.requests.edit') && !data.erase_on && !data.erased_at && <button onClick={() => setAction('erase')}>Erase</button>}
        {kind === 'customer' && data.balance > 0 && <button onClick={() => whatsapp(data.phone, `Dear ${data.name}, ${rupees(data.balance)} is due at ${me.business}. Please pay when you can. Thank you.`)}>Remind on WhatsApp</button>}
        {kind === 'customer' && !data.erased_at && <button onClick={() => void post<{ token: string }>(`customers/${id}/statement-link`).then(({ token }) =>
          whatsapp(data.phone, `Dear ${data.name}, your account at ${me.business}: ${location.origin}/#/statement/${token}`))}>Send account on WhatsApp</button>}
        <button onClick={() => downloadCsv(`${data.name} statement.csv`, [['Date', 'Entry', 'Number', 'Amount', 'Balance', 'Note'],
          ...rows.map((row) => [when(row.at), entryName(row), row.number, row.amount / 100, row.balance / 100, row.note])])}>Save statement</button>
      </div>
      {paid !== undefined && kind === 'customer' && data.phone && <div className="done" role="status"><div>{rupees(paid)} received. {data.balance > 0 ? `${rupees(data.balance)} is left.` : 'Nothing is left to pay.'}</div>
        <button onClick={() => whatsapp(data.phone, `Dear ${data.name}, we received ${rupees(paid)} on ${day(isoDay())}. ${data.balance > 0 ? `${rupees(data.balance)} is left to pay.` : data.balance < 0 ? `You have ${rupees(-data.balance)} in advance.` : 'Nothing is left to pay.'} Thank you. ${me.business}`)}>Send a receipt on WhatsApp</button></div>}
      <OpenBills rows={data.open} />
      <Table rows={rows} rowKey={(row) => row.id} columns={[
        { title: 'Date', get: (row) => row.at, kind: 'time' },
        { title: 'Entry', get: entryName, show: (row) => <>{entryName(row)} {row.number}
          {row.method && ` by ${METHODS[row.method]}`} {row.cancelled && <Tag tone="warn">Cancelled</Tag>}
          {row.document_total != null && row.document_total !== Math.abs(row.amount) && <small>of {rupees(row.document_total)}, rest settled at once</small>}
          {row.note && <small>{row.note}</small>}</> },
        { title: 'Amount', get: (row) => row.amount, kind: 'money' },
        { title: 'Balance', get: (row) => row.balance, kind: 'money' },
        { title: ' ', get: () => '', show: (row) => (row.kind === 'payment' || row.kind === 'let_go' || (row.kind === 'set_off' && kind === 'customer')) && !row.cancelled && can(`${kind}s.payments.edit`)
          && <button className="plain link" onClick={() => setAction(row)}>Cancel</button> },
      ]} />
      {entries.length >= 500 && entries.length % 500 === 0 && (
        <button onClick={() => void get<{ entries: Entry[] }>(`${kind}s/${id}?before=${encodeURIComponent(entries.at(-1)!.at)}`)
          .then((more) => setOlder([...older, ...more.entries]))}>Show older</button>
      )}
      {action === 'shop' && <TheirShop id={id} onClose={() => setAction(null)} />}
      {action === 'edit' && (
        <Dialog title="Edit details" onClose={() => setAction(null)}>
          <PartyForm kind={kind} party={data} onSaved={done} onClose={() => setAction(null)} />
        </Dialog>
      )}
      {action === 'same' && <SetOffDialog id={id} name={data.name} balance={data.balance} other={data.other} onClose={() => setAction(null)} onDone={done} />}
      {action === 'let_go' && (
        <Dialog title="Let go of dues" onClose={() => setAction(null)}>
          <LetGoForm path={`${kind}s/${id}/let-go`} balance={data.balance} onSaved={done} onClose={() => setAction(null)} />
        </Dialog>
      )}
      {action === 'pay' && (
        <Dialog title={payText} onClose={() => setAction(null)}>
          <PaymentForm path={`${kind}s/${id}/payments`} balance={data.balance} onSaved={(amount) => { setPaid(amount); done(); }} onClose={() => setAction(null)} />
        </Dialog>
      )}
      {action === 'points' && <PointsDialog id={id} balance={data.points ?? 0} onClose={done} />}
      {action === 'offers' && <ConsentDialog customer={data} onClose={() => setAction(null)} />}
      {action === 'erase' && <EraseDialog party={data} onClose={() => setAction(null)} onDone={done} />}
      {action && typeof action === 'object' && (
        <Confirm title="Cancel this payment?" label="Cancel payment" onClose={() => setAction(null)}
          text={`${rupees(Math.abs(action.amount))} of ${when(action.at)} will be reversed. Both entries stay in the ledger.`}
          action={async () => { await post(`${kind}s/${id}/payments/${action.id}/cancel`); done(); }} />
      )}
    </Dialog>
  );
}

function LetGoForm({ path, balance, onSaved, onClose }: { path: string; balance: number; onSaved: () => void; onClose: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [amount, setAmount] = useState<number | null>(balance);
  const [note, setNote] = useState('');
  return (
    <Form label="Let go" onCancel={onClose} save={async () => { await post(path, { id, amount, note }); onSaved(); }}>
      <p>For what will never be paid, such as the last few rupees or a bad debt. It counts as an expense of the shop. The GST of the bills stays the same.</p>
      <Amount label="Amount" value={amount} onChange={setAmount} required autoFocus hint={`${rupees(balance)} is owed`} />
      <Text label="Reason" value={note} onChange={setNote} required maxLength={300} />
    </Form>
  );
}

function PaymentForm({ path, balance, onSaved, onClose }: { path: string; balance: number; onSaved: (amount: number) => void; onClose: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [amount, setAmount] = useState<number | null>(balance > 0 ? balance : null);
  const [method, setMethod] = useState('cash');
  const [on, setOn] = useState(isoDay);
  const [note, setNote] = useState('');
  const [account, setAccount] = useState('');
  return (
    <Form onCancel={onClose} save={async () => { await post(path, { id, amount, method, note, account: method === 'cash' ? null : account || null, day: method !== 'cash' && on !== isoDay() ? on : null }); onSaved(amount!); }}>
      <Amount label="Amount" value={amount} onChange={setAmount} required autoFocus
        hint={amount && amount > balance ? `${rupees(amount - Math.max(balance, 0))} will be kept as an advance` : undefined} />
      <MethodPick value={method} onChange={setMethod} />
      <BankPick method={method} value={account} onChange={setAccount} />
      {method !== 'cash' && <Text label="Paid on" type="date" value={on} onChange={setOn} max={isoDay()} required />}
      <Text label="Note" value={note} onChange={setNote} maxLength={300} placeholder="UPI reference, cheque number" />
    </Form>
  );
}

interface PointEntry { id: string; at: string; points: number; amount: number; kind: string; note: string; number: string | null; by: string }
const POINTS: Record<string, string> = { earned: 'Earned', used: 'Used', returned: 'Taken back after a return', correction: 'Correction', expired: 'Expired' };

function PointsDialog({ id, balance, onClose }: { id: string; balance: number; onClose: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<PointEntry[]>(`customers/${id}/points`);
  const [entry, setEntry] = useState(() => crypto.randomUUID());
  const [less, setLess] = useState('add');
  const [points, setPoints] = useState<number | null>(null);
  const [note, setNote] = useState('');
  const left = data && data.length < 500 ? data.reduce((all, one) => all + one.points, 0) : balance;
  return (
    <Dialog title={`Points: ${left}`} onClose={onClose}>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} empty="No points yet." columns={[
          { title: 'Date', get: (row) => row.at, kind: 'time' },
          { title: 'Entry', get: (row) => POINTS[row.kind], show: (row) => <>{POINTS[row.kind]} {row.number}{row.note && <small>{row.note}</small>}</> },
          { title: 'Points', get: (row) => row.points },
        ]} />
      )}
      {can('customers.points.edit') && (
        <Form label="Save points" save={async () => {
          await post(`customers/${id}/points`, { id: entry, points: less === 'add' ? points : -points!, note });
          setEntry(crypto.randomUUID());
          setPoints(null);
          setNote('');
          reload();
        }}>
          <Pick label="Change points by hand" value={less} onChange={setLess} options={[['add', 'Add'], ['remove', 'Take away']]} />
          <Amount label="Points" places={0} value={points} onChange={setPoints} required />
          <Text label="Reason" value={note} onChange={setNote} required maxLength={300} placeholder="Points from the old card" />
        </Form>
      )}
    </Dialog>
  );
}
