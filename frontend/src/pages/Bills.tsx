import { Fragment, useEffect, useState } from 'react';
import { get, post, type Document, type Kind, type Payment } from '../api';
import { voucherCode } from '../cart';
import { day, isoDay, METHODS, monthOf, packs, percent, tablets, rupees, STATES, whatsapp, when } from '../format';
import { billMessage, billText, printDocument, shopDetails, usePrinters } from '../printing';
import { EwayDialog } from './Government';
import {
  Confirm, Dialog, Form, Loading, MONEY, NumberInput, Page, PeriodPick, Pick, Problem, QtyInput, query, storeColumn, Table, Tag, Text, thisMonth, today,
  useAction, useLoad, useMe,
} from '../ui';

interface BillRow {
  id: string; number: string; at: string; party_name: string; total: number; flags: string[]; made_by: string; returned: number; store: string;
}

export function BillsPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(today);
  const [search, setSearch] = useState('');
  const [asked, setAsked] = useState('');
  const [check, setCheck] = useState(location.hash.includes('check'));
  const [open, setOpen] = useState<string>();
  useEffect(() => {
    const timer = setTimeout(() => setAsked(search.trim()), 300);
    return () => clearTimeout(timer);
  }, [search]);
  const { data, error, reload } = useLoad<BillRow[]>(
    `bills?${query(period)}&search=${encodeURIComponent(asked)}&to_check=${check}`);
  return (
    <Page title={can('billing.bills.view') ? 'Bills' : 'My bills'}>
      <div className="filters">
        <input type="search" aria-label="Search bills" placeholder="Bill number, customer, phone, item or serial number, any date" value={search} onChange={(e) => setSearch(e.target.value)} />
        {!asked && <PeriodPick value={period} onChange={setPeriod} />}
        <label className="check"><input type="checkbox" checked={check} onChange={(e) => setCheck(e.target.checked)} /> Only bills to check</label>
      </div>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Bills" total empty="No bills here." columns={[
          { title: 'Number', get: (row) => row.number },
          { title: 'Time', get: (row) => row.at, kind: 'time' },
          { title: 'Customer', get: (row) => row.party_name },
          { title: 'Cashier', get: (row) => row.made_by },
          ...(several ? [storeColumn] : []),
          { title: 'To check', get: (row) => row.flags.join('; '), show: (row) => row.flags.map((flag) => <Tag key={flag} tone="warn">{flag}</Tag>) },
          { title: 'Total', get: (row) => row.total, kind: 'money' },
          { title: 'Returned', get: (row) => row.returned || null, kind: 'money' },
        ]} />
      )}
      {data?.length === 300 && <p className="quiet">Only the newest 300 are listed. Choose a shorter period to see the rest.</p>}
      {open && <DocumentDialog path={`bills/${open}`} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

const TITLES: Record<Kind, string> = {
  sale: 'Bill', sale_return: 'Customer return', sale_credit: 'Credit note', sale_debit: 'Debit note',
  purchase: 'Purchase', purchase_return: 'Return to supplier', purchase_credit: 'Supplier bill reduced', purchase_debit: 'Supplier bill raised',
};

/** Any saved bill, purchase or return, with printing and returning. */
export function DocumentDialog({ path, onClose, extra }: {
  path: string; onClose: () => void; extra?: (document: Document) => React.ReactNode;
}) {
  const { me, can } = useMe();
  const { data: doc, error, reload } = useLoad<Document>(path);
  const [printers] = usePrinters();
  const [returning, setReturning] = useState<'goods' | 'value' | 'eway'>();
  const { busy, error: problem, run } = useAction();
  if (!doc) return <Dialog title="Loading" onClose={onClose}><Loading error={error} /></Dialog>;
  const bought = doc.kind.startsWith('purchase');
  const left = doc.lines.some((line) => line.returned < line.qty);
  const mayChange = (doc.kind === 'sale' && can('billing.returns.edit')) || (doc.kind === 'purchase' && can('purchases.bills.edit'));
  const paid = doc.payments.reduce((all, one) => all + one.amount, doc.advance ?? 0);
  return (
    <Dialog title={`${TITLES[doc.kind]} ${doc.number}`} onClose={onClose} wide>
      {doc.flags.length > 0 && <div className="warning"><b>Please check:</b> {doc.flags.join('. ')}.</div>}
      <dl className="facts">
        <dt>Date</dt><dd>{when(doc.at)} by {doc.made_by}{me.stores.length > 1 && ` at ${doc.store}`}</dd>
        {doc.party_name && <><dt>{bought ? 'Supplier' : 'Customer'}</dt><dd>{doc.party_name} {doc.party_gstin}</dd></>}
        {doc.supplier_ref && <><dt>Supplier bill</dt><dd>{doc.supplier_ref}{doc.supplier_date && ` of ${doc.supplier_date.split('-').reverse().join('-')}`}</dd></>}
        {doc.original_number && <><dt>Against</dt><dd>{doc.original_number}</dd></>}
        {doc.place && <><dt>Place of supply</dt><dd>{STATES[doc.place]}</dd></>}
        {Boolean(doc.offers?.length) && <><dt>Offers</dt><dd>{doc.offers!.map((one) => `${one.name}, ${rupees(one.amount)}`).join('; ')}</dd></>}
        {Boolean(doc.points) && <><dt>Points earned</dt><dd>{doc.points}</dd></>}
        {doc.due && <><dt>To be paid by</dt><dd>{day(doc.due)}</dd></>}
        {doc.rx && <><dt>Patient</dt><dd>{[doc.rx.patient, doc.rx.patient_address, doc.rx.phone].filter(Boolean).join(', ')}</dd>
          <dt>Doctor</dt><dd>{[doc.rx.doctor, doc.rx.doctor_reg, doc.rx.doctor_address].filter(Boolean).join(', ')}</dd></>}
        {doc.salesperson && <><dt>Sold by</dt><dd>{doc.salesperson}</dd></>}
        {doc.order_number && <><dt>Order</dt><dd>{doc.order_number}</dd></>}
        {doc.delivery_address && <><dt>Deliver to</dt><dd>{doc.delivery_address}</dd></>}
        {doc.codes.map((one) => <Fragment key={one.kind}><dt>{one.kind === 'eway' ? 'E-way bill' : 'E-invoice'}</dt><dd className="irn">{one.number}</dd></Fragment>)}
        {Boolean(doc.receipts?.length) && <><dt>Goods came on</dt><dd>{doc.receipts!.join(', ')}</dd></>}
        {Boolean(doc.charges?.length) && <><dt>Charges added later</dt><dd>{doc.charges!.map((one) => <div key={one.id}>{one.name}, {rupees(one.amount)}, {when(one.at)}</div>)}</dd></>}
        {doc.note && <><dt>Note</dt><dd>{doc.note}</dd></>}
        {doc.changes.length > 0 && <><dt>Changed by</dt><dd>{doc.changes.map((one) => (
          <div key={one.id}>{TITLES[one.kind]} {one.number}, {rupees(one.total)}, {when(one.at)}</div>))}</dd></>}
      </dl>
      <Table rows={doc.lines} rowKey={(line) => String(line.line)} columns={[
        { title: 'Item', get: (line) => line.name, show: (line) => <>{line.name}{line.schedule && <Tag>{line.schedule}</Tag>}{line.returned > 0 && <Tag>{packs(line.returned, line.pack)} returned</Tag>}
          {line.batches?.map((one) => <small key={one.number}>Batch {one.number}{one.expires && `, expires ${monthOf(one.expires)}`}{line.batches!.length > 1 && `, ${packs(one.qty, line.pack)}`}</small>)}{Boolean(line.serials?.length) && <small>Serial no. {line.serials!.join(', ')}</small>}</> },
        { title: 'Quantity', get: (line) => line.qty || null, kind: 'qty', show: (line) => <>{line.qty ? packs(line.qty, line.pack) : ''}{Boolean(line.free) && <small>+ {packs(line.free, line.pack)} free</small>}</> },
        { title: bought ? 'Rate before tax' : 'Price', get: (line) => (line.qty ? line.price : null), kind: 'money' },
        { title: 'Discount', get: (line) => line.discount || null, kind: 'money' },
        { title: 'GST %', get: (line) => line.gst_bp, kind: 'rate', show: (line) => percent(line.gst_bp) },
        { title: 'Taxable', get: (line) => line.taxable, kind: 'money' },
        { title: 'GST', get: (line) => line.cgst + line.sgst + line.igst, kind: 'money' },
        { title: 'Amount', get: (line) => line.total, kind: 'money' },
      ]} />
      <dl className="totals">
        {doc.round_off !== 0 && <><dt>Round off</dt><dd>{rupees(doc.round_off)}</dd></>}
        <dt><b>Total</b></dt><dd><b>{rupees(doc.total)}</b></dd>
        {doc.payments.map((one, place) => <Pair key={place} label={METHODS[one.method]} amount={one.amount} />)}
        {Boolean(doc.advance) && <Pair label="Paid in advance" amount={doc.advance!} />}
        {paid < doc.total && <Pair label={/return|credit/.test(doc.kind) ? 'Taken off dues' : 'Added to dues'} amount={doc.total - paid} />}
      </dl>
      <Problem text={problem} />
      <div className="actions end">
        {extra?.(doc)}
        {doc.kind === 'purchase_return' && <SendBack id={doc.id} />}
        {!bought && <button onClick={() => void (doc.kind === 'sale' ? billMessage(doc.id, billText(doc, me.business)) : Promise.resolve(billText(doc, me.business))).then((text) => whatsapp(doc.party_phone, text))}>WhatsApp</button>}
        {doc.kind === 'sale' && doc.gst_scheme !== 'unregistered' && can('billing.ewaybills.edit') && <button onClick={() => setReturning('eway')}>E-way bill</button>}
        {mayChange && <button onClick={() => setReturning('value')}>Correct the amount</button>}
        {mayChange && left && <button onClick={() => setReturning('goods')}>{bought ? 'Send goods back' : 'Take goods back'}</button>}
        {!['purchase', 'purchase_debit'].includes(doc.kind) && (
          <button className="primary" disabled={busy} onClick={() => void run(async () => printDocument(doc, await shopDetails(me, doc), printers.paper))}>Print</button>
        )}
      </div>
      {returning === 'eway' && <EwayDialog id={doc.id} onClose={() => { setReturning(undefined); reload(); }} />}
      {returning === 'goods' && <ReturnForm doc={doc} onClose={() => setReturning(undefined)} onSaved={() => { setReturning(undefined); reload(); }} />}
      {returning === 'value' && <NoteForm doc={doc} onClose={() => setReturning(undefined)} onSaved={() => { setReturning(undefined); reload(); }} />}
    </Dialog>
  );
}
const Pair = ({ label, amount }: { label: string; amount: number }) => <><dt>{label}</dt><dd>{rupees(amount)}</dd></>;

/** After this day a credit note no longer lowers the GST on a bill. */
function pastCutOff(doc: Document): string {
  const [year, month] = new Date(new Date(doc.at).getTime() + 19_800_000).toISOString().split('-').map(Number);
  const last = `${year + (month >= 4 ? 1 : 0)}-11-30`;
  return doc.kind === 'sale' && doc.taxable !== doc.total - doc.round_off && isoDay() > last ? last : '';
}
const CutOff = ({ doc }: { doc: Document }) => {
  const last = pastCutOff(doc);
  return last ? <div className="warning">The last day for lowering the GST on this bill was {day(last)}. The customer gets the full amount, but your GST stays the same.</div> : null;
};

const dearest = (doc: Document) => (doc.payments.find((one) => !['credit', 'points'].includes(one.method))?.method ?? (doc.party_id ? 'dues' : 'cash'));

/** How the customer gets the money: dues, store credit, or real money. */
export function MoneyBack({ dues, value, onChange }: { dues: boolean; value: string; onChange: (value: string) => void }) {
  return <Pick label="Give the money back" value={value} onChange={onChange} options={[
    ...(dues ? [['dues', "Take it off the customer's dues"] as [string, string]] : []), ['credit', 'As store credit'], ...MONEY]} />;
}
/** The same choice as the server wants it. */
export const asRefund = (how: string, amount: number, code: string) => ({
  payments: how === 'dues' || how === 'credit' || !amount ? [] : [{ method: how, amount }] as Payment[],
  credit: how === 'credit' && amount ? { code, amount } : null,
});

/** The last tablets of a line are all that is left of it, whatever their fraction of a strip. */
function whole({ qty, returned, pack = 1 }: Document['lines'][number], asked: number): number {
  const left = qty - returned;
  return pack > 1 && tablets(asked, pack) === tablets(left, pack) ? left : asked;
}

/** What a connected shop wrote about the same bill. It fills in the form, and its ID keeps it from being entered twice. */
export interface Asked { id: string; lines: { line: number; qty?: number; amount?: number; serials: string[] }[]; note: string }

/** Which goods come back, and what the server says they are worth. */
export function useReturn(doc: Document, priced: boolean, asked0: Asked['lines'] = []) {
  const [qty, setQty] = useState<Record<number, number | null>>(() => Object.fromEntries(asked0.map((one) => [one.line, one.qty ?? null])));
  const [serials, setSerials] = useState<Record<number, string[]>>(() => Object.fromEntries(asked0.map((one) => [one.line, one.serials])));
  const [answer, setAnswer] = useState<{ total: number; points: number }>();
  const [error, setError] = useState('');
  const lines = doc.lines.filter((line) => qty[line.line]).map((line) => ({ line: line.line, qty: qty[line.line]!, serials: serials[line.line] ?? [] }));
  const pick = (line: number, chosen: string[]) => {
    setSerials((old) => ({ ...old, [line]: chosen }));
    setQty((old) => ({ ...old, [line]: chosen.length * 1000 }));
  };
  const asked = JSON.stringify(lines);
  useEffect(() => {
    setAnswer(undefined);
    setError('');
    if (!priced || asked === '[]') return;
    let current = true;
    const timer = setTimeout(() => {
      post<{ total: number; points: number }>('returns/preview', { bill_id: doc.id, lines: JSON.parse(asked) }).then(
        (found) => current && setAnswer(found), (reason) => current && setError(reason.message));
    }, 250);
    return () => { current = false; clearTimeout(timer); };
  }, [asked, priced, doc.id]);
  const boxes = (
    <>
      <table><thead><tr><th>Item</th><th className="number">Can return</th><th>Returning</th></tr></thead>
        <tbody>{doc.lines.filter((line) => tablets(line.qty - line.returned, (line.pack ?? 1) > 1 ? line.pack! : 1000) > 0).map((line) => (
          <tr key={line.line}>
            <td>{line.name}{Boolean(line.free) && <small>Free goods come back in the same share</small>}</td><td className="number">{packs(line.qty - line.returned, line.pack)}</td>
            <td>{line.serials?.length ? line.serials.map((one) => {
              const chosen = serials[line.line] ?? [];
              return <label className="check" key={one}><input type="checkbox" checked={chosen.includes(one)}
                onChange={(e) => pick(line.line, e.target.checked ? [...chosen, one] : chosen.filter((other) => other !== one))} /> {one}</label>;
            }) : <QtyInput pack={line.pack} label={`Returning ${line.name}`} value={qty[line.line] ?? null}
              onChange={(value) => setQty((old) => ({ ...old, [line.line]: value && whole(line, value) }))} />}</td>
          </tr>
        ))}</tbody></table>
      <button type="button" className="plain link" onClick={() => {
        setQty(Object.fromEntries(doc.lines.map((line) => [line.line, line.qty - line.returned])));
        setSerials(Object.fromEntries(doc.lines.map((line) => [line.line, line.serials ?? []])));
      }}>Everything</button>
    </>
  );
  // What points paid goes back as points. The rest is money.
  return { lines, total: answer && answer.total - answer.points, points: answer?.points ?? 0, error, boxes };
}

function Saved({ saved, onDone, children }: { saved: Document; onDone: () => void; children: React.ReactNode }) {
  const { me } = useMe();
  const [printers] = usePrinters();
  const name = saved.kind === 'sale_debit' ? 'debit note' : 'credit note';
  return (
    <Dialog title="Saved" onClose={onDone}>
      <p>{name[0].toUpperCase() + name.slice(1)} <b>{saved.number}</b> for {rupees(saved.total)} is saved. {children}</p>
      <div className="actions end">
        <button onClick={onDone}>Close</button>
        <button className="primary" onClick={() => void shopDetails(me, saved).then((shop) => printDocument(saved, shop, printers.paper))}>Print {name}</button>
      </div>
    </Dialog>
  );
}
const givenBack = (how: string, total: number) => (how === 'dues' ? "It came off the customer's dues."
  : how === 'credit' ? 'Print it now: the customer needs its code to spend the store credit.' : `Give back ${rupees(total)} by ${METHODS[how]}.`);

export function ReturnForm({ doc, asked, onClose, onSaved }: { doc: Document; asked?: Asked; onClose: () => void; onSaved: () => void }) {
  const sale = doc.kind === 'sale';
  const [id] = useState(() => asked?.id ?? crypto.randomUUID());
  const [code] = useState(voucherCode);
  const { lines, total, points, error, boxes } = useReturn(doc, sale, asked?.lines);
  const [note, setNote] = useState(asked?.note ?? '');
  const [how, setHow] = useState<string>(dearest(doc));
  const [saved, setSaved] = useState<Document>();
  if (saved) return <Saved saved={saved} onDone={onSaved}>{givenBack(how, saved.total - points)}{points > 0 && ` ${rupees(points)} went back as points.`}</Saved>;
  return (
    <Dialog title={sale ? 'Take goods back' : 'Send goods back'} onClose={onClose}>
      <Form label={sale ? 'Save return' : 'Save'} onCancel={onClose} save={async () => {
        if (!lines.length) throw new Error('Enter how many are coming back');
        if (!sale) {
          await post('purchase-returns', { id, purchase_id: doc.id, lines, note });
          return onSaved();
        }
        if (total === undefined) throw new Error(error || 'Wait for the amount to appear, then save');
        const { payments, credit } = asRefund(how, total, code);
        await post('returns', { id, bill_id: doc.id, lines, refunds: payments, credit, note });
        setSaved(await get<Document>(`returns/${id}`));
      }}>
        <CutOff doc={doc} />
        {boxes}
        {sale && <MoneyBack dues={Boolean(doc.party_id)} value={how} onChange={setHow} />}
        <Text label="Reason" value={note} onChange={setNote} maxLength={300} />
        <Problem text={error} />
        {points > 0 && <p>{rupees(points)} of this was paid with points, and goes back as points.</p>}
        {total !== undefined && <div className="grand"><span>Refund</span><strong>{rupees(total)}</strong></div>}
        {!sale && <p className="quiet">The value comes off what the shop owes this supplier.</p>}
      </Form>
    </Dialog>
  );
}

/** Corrects the value of a bill when no goods move. */
export function NoteForm({ doc, asked, onClose, onSaved }: { doc: Document; asked?: Asked & { kind: string }; onClose: () => void; onSaved: () => void }) {
  const sale = doc.kind === 'sale';
  const [id] = useState(() => asked?.id ?? crypto.randomUUID());
  const [code] = useState(voucherCode);
  const [change, setChange] = useState(asked?.kind ?? 'less');
  const [amounts, setAmounts] = useState<Record<number, number | null>>(() => Object.fromEntries((asked?.lines ?? []).map((one) => [one.line, one.amount ?? null])));
  const [note, setNote] = useState(asked?.note ?? '');
  const [how, setHow] = useState<string>(dearest(doc));
  const [saved, setSaved] = useState<Document>();
  const lines = doc.lines.filter((line) => amounts[line.line]).map((line) => ({ line: line.line, amount: amounts[line.line]! }));
  const total = lines.reduce((all, one) => all + one.amount, 0);
  if (saved) return <Saved saved={saved} onDone={onSaved}>{change === 'less' ? givenBack(how, saved.total) : how === 'dues' ? "It was added to the customer's dues." : `Take ${rupees(saved.total)} by ${METHODS[how]}.`}</Saved>;
  return (
    <Dialog title="Correct the amount" onClose={onClose}>
      <Form onCancel={onClose} save={async () => {
        if (!lines.length) throw new Error('Enter an amount for at least one item');
        const body = { id, original_id: doc.id, change, lines, note };
        if (!sale) {
          await post('purchase-notes', body);
          return onSaved();
        }
        const { payments, credit } = asRefund(how, total, code);
        await post('bill-notes', { ...body, payments, credit });
        setSaved(await get<Document>(`returns/${id}`));
      }}>
        <p className="quiet">For a wrong price, a discount given later, or goods billed but not received. No stock moves.</p>
        <Pick label="What changes" value={change} onChange={(value) => { setChange(value); if (value === 'more' && how === 'credit') setHow('cash'); }} options={sale
          ? [['less', 'The customer pays less (credit note)'], ['more', 'The customer pays more (debit note)']]
          : [['less', 'The shop owes the supplier less (debit note)'], ['more', 'The shop owes the supplier more']]} />
        {change === 'less' && <CutOff doc={doc} />}
        <table><thead><tr><th>Item</th><th className="number">Billed</th><th>{change === 'less' ? 'Less by' : 'More by'} ₹ {sale ? 'with GST' : 'before GST'}</th></tr></thead>
          <tbody>{doc.lines.map((line) => (
            <tr key={line.line}><td>{line.name}</td><td className="number">{rupees(sale ? line.total : line.taxable)}</td>
              <td><NumberInput places={2} aria-label={`Change for ${line.name}`} value={amounts[line.line] ?? null}
                onChange={(value) => setAmounts((old) => ({ ...old, [line.line]: value }))} /></td></tr>
          ))}</tbody></table>
        {sale && (change === 'less' ? <MoneyBack dues={Boolean(doc.party_id)} value={how} onChange={setHow} />
          : <Pick label="The customer pays the extra" value={how} onChange={setHow}
            options={[...(doc.party_id ? [['dues', 'Later, add it to the dues'] as [string, string]] : []), ...MONEY]} />)}
        <Text label="Reason" value={note} onChange={setNote} required maxLength={300} />
        {sale && total > 0 && <div className="grand"><span>{change === 'less' ? 'Give back' : 'Extra to pay'}</span><strong>{rupees(total)}</strong></div>}
      </Form>
    </Dialog>
  );
}

interface ReturnRow { id: string; kind: Kind; number: string; at: string; bill: string; party_name: string; total: number; note: string; made_by: string; store: string }

interface Coming { id: string; at: string; number: string; note: string; bill: string; bill_id: string; party_name: string; lines: Asked['lines'] }

/** Goods that shops connected to this one are sending back. */
function ComingBack({ onSaved }: { onSaved: () => void }) {
  const { can } = useMe();
  const { data, reload } = useLoad<Coming[]>('returns-sent');
  const [open, setOpen] = useState<{ asked: Coming; doc: Document }>();
  const [refusing, setRefusing] = useState<Coming>();
  const { busy, error, run } = useAction();
  if (!data?.length) return null;
  return (
    <section className="card" aria-label="Coming back"><h2>Customers are sending goods back</h2>
      <Problem text={error} />
      <Table rows={data} rowKey={(row) => row.id} columns={[
        { title: 'Customer', get: (row) => row.party_name }, { title: 'Their note', get: (row) => row.number }, { title: 'Time', get: (row) => row.at, kind: 'time' },
        { title: 'Bill', get: (row) => row.bill }, { title: 'Reason', get: (row) => row.note },
        ...(can('billing.returns.edit') ? [{ title: ' ', get: () => '', show: (row: Coming) => <>
          <button disabled={busy} onClick={() => void run(async () => setOpen({ asked: row, doc: await get<Document>(`bills/${row.bill_id}`) }))}>Take goods back</button>{' '}
          <button className="plain link" onClick={() => setRefusing(row)}>Refuse</button></> }] : []),
      ]} />
      {open && <ReturnForm doc={open.doc} asked={open.asked} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); onSaved(); }} />}
      {refusing && <Confirm title="Refuse these goods?" text="They stay on the customer's dues. The customer sees that you refused, so tell them why." label="Refuse" onClose={() => setRefusing(undefined)}
        action={async () => { await post(`returns-sent/${refusing.id}/refuse`); setRefusing(undefined); reload(); }} />}
    </section>
  );
}

const SENT = { waiting: 'It waits in their shop', taken: 'They took the goods back', refused: 'They refused it' };

/** Sends a note about goods that went back to the supplier's own shop, when the two are connected. */
function SendBack({ id }: { id: string }) {
  const { can } = useMe();
  const { data, reload } = useLoad<{ linked: boolean; state: keyof typeof SENT | null }>(`purchase-returns/${id}/sent`);
  const { busy, error, run } = useAction();
  if (!data?.linked) return null;
  if (data.state) return <Tag tone={data.state === 'taken' ? 'good' : ''}>{SENT[data.state]}</Tag>;
  return can('purchases.bills.edit') ? <><Problem text={error} /><button className="primary" disabled={busy} onClick={() => void run(async () => { await post(`purchase-returns/${id}/send`); reload(); })}>Send to the supplier's shop</button></> : null;
}

export function ReturnsPage() {
  const { several, can } = useMe();
  const [number, setNumber] = useState('');
  const [bill, setBill] = useState<string>();
  const { error: problem, run } = useAction();
  const [period, setPeriod] = useState(thisMonth);
  const [open, setOpen] = useState<string>();
  const { data, error, reload } = useLoad<ReturnRow[]>(`returns?${query(period)}`);
  return (
    <Page title="Returns, credit and debit notes">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {can('billing.returns.edit') && (
        <form className="filters" onSubmit={(event) => {
          event.preventDefault();
          void run(async () => { setBill((await get<Document>(`returns/bill?number=${encodeURIComponent(number)}`)).id); setNumber(''); });
        }}>
          <input type="search" autoFocus aria-label="Bill number" placeholder="Scan or type the bill number to change it" value={number} onChange={(e) => setNumber(e.target.value)} />
          <button disabled={!number.trim()}>Open bill</button>
        </form>
      )}
      <ComingBack onSaved={reload} />
      <Problem text={problem} />
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Returns" total empty="Nothing in this period." columns={[
          { title: 'Number', get: (row) => row.number },
          { title: 'Kind', get: (row) => TITLES[row.kind] },
          { title: 'Time', get: (row) => row.at, kind: 'time' },
          { title: 'Bill', get: (row) => row.bill },
          { title: 'Customer', get: (row) => row.party_name },
          { title: 'Reason', get: (row) => row.note },
          ...(several ? [storeColumn] : []),
          { title: 'By', get: (row) => row.made_by },
          { title: 'Given back', get: (row) => (row.kind === 'sale_debit' ? -row.total : row.total), kind: 'money' },
        ]} />
      )}
      {open && <DocumentDialog path={`returns/${open}`} onClose={() => setOpen(undefined)} />}
      {bill && <DocumentDialog path={`bills/${bill}`} onClose={() => { setBill(undefined); reload(); }} />}
    </Page>
  );
}
