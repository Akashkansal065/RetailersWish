import { useEffect, useState } from 'react';
import { get, post, type Document, type Payment } from '../api';
import { METHODS, percent, quantity, rupees, STATES, when } from '../format';
import { printDocument, shopDetails, usePrinters } from '../printing';
import {
  Dialog, Form, Loading, MethodPick, NumberInput, Page, PeriodPick, Problem, query, storeColumn, Table, Tag, Text, thisMonth, today,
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
        <input type="search" aria-label="Search bills" placeholder="Bill number or customer, any date" value={search} onChange={(e) => setSearch(e.target.value)} />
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

const TITLES = { sale: 'Bill', sale_return: 'Customer return', purchase: 'Purchase', purchase_return: 'Return to supplier' };

/** Any saved bill, purchase or return, with printing and returning. */
export function DocumentDialog({ path, onClose, extra }: {
  path: string; onClose: () => void; extra?: (document: Document) => React.ReactNode;
}) {
  const { me, can } = useMe();
  const { data: doc, error, reload } = useLoad<Document>(path);
  const [printers] = usePrinters();
  const [returning, setReturning] = useState(false);
  const { busy, error: problem, run } = useAction();
  if (!doc) return <Dialog title="Loading" onClose={onClose}><Loading error={error} /></Dialog>;
  const bought = doc.kind.startsWith('purchase');
  const left = doc.lines.some((line) => line.returned < line.qty);
  const mayReturn = left && ((doc.kind === 'sale' && can('billing.returns.edit')) || (doc.kind === 'purchase' && can('purchases.bills.edit')));
  const paid = doc.payments.reduce((all, one) => all + one.amount, 0);
  return (
    <Dialog title={`${TITLES[doc.kind]} ${doc.number}`} onClose={onClose} wide>
      {doc.flags.length > 0 && <div className="warning"><b>Please check:</b> {doc.flags.join('. ')}.</div>}
      <dl className="facts">
        <dt>Date</dt><dd>{when(doc.at)} by {doc.made_by}{me.stores.length > 1 && ` at ${doc.store}`}</dd>
        {doc.party_name && <><dt>{bought ? 'Supplier' : 'Customer'}</dt><dd>{doc.party_name} {doc.party_gstin}</dd></>}
        {doc.supplier_ref && <><dt>Supplier bill</dt><dd>{doc.supplier_ref}{doc.supplier_date && ` of ${doc.supplier_date.split('-').reverse().join('-')}`}</dd></>}
        {doc.original_number && <><dt>Against</dt><dd>{doc.original_number}</dd></>}
        {doc.place && <><dt>Place of supply</dt><dd>{STATES[doc.place]}</dd></>}
        {doc.note && <><dt>Note</dt><dd>{doc.note}</dd></>}
      </dl>
      <Table rows={doc.lines} rowKey={(line) => String(line.line)} columns={[
        { title: 'Item', get: (line) => line.name, show: (line) => <>{line.name}{line.returned > 0 && <Tag>{quantity(line.returned)} returned</Tag>}</> },
        { title: 'Quantity', get: (line) => line.qty, kind: 'qty' },
        { title: bought ? 'Rate before tax' : 'Price', get: (line) => line.price, kind: 'money' },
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
        {paid < doc.total && <Pair label={doc.kind.endsWith('return') ? 'Taken off dues' : 'Added to dues'} amount={doc.total - paid} />}
      </dl>
      <Problem text={problem} />
      <div className="actions end">
        {extra?.(doc)}
        {mayReturn && <button onClick={() => setReturning(true)}>{bought ? 'Send goods back' : 'Take goods back'}</button>}
        {doc.kind !== 'purchase' && (
          <button className="primary" disabled={busy} onClick={() => void run(async () => printDocument(doc, await shopDetails(me, doc), printers.paper))}>Print</button>
        )}
      </div>
      {returning && <ReturnForm doc={doc} onClose={() => setReturning(false)} onSaved={() => { setReturning(false); reload(); }} />}
    </Dialog>
  );
}
const Pair = ({ label, amount }: { label: string; amount: number }) => <><dt>{label}</dt><dd>{rupees(amount)}</dd></>;

function ReturnForm({ doc, onClose, onSaved }: { doc: Document; onClose: () => void; onSaved: () => void }) {
  const { me } = useMe();
  const sale = doc.kind === 'sale';
  const [id] = useState(() => crypto.randomUUID());
  const [qty, setQty] = useState<Record<number, number | null>>({});
  const [note, setNote] = useState('');
  const [how, setHow] = useState<string>(doc.payments[0]?.method ?? (doc.party_id ? 'dues' : 'cash'));
  const [total, setTotal] = useState<number>();
  const [error, setError] = useState('');
  const [saved, setSaved] = useState<Document>();
  const [printers] = usePrinters();
  const lines = doc.lines.filter((line) => qty[line.line]).map((line) => ({ line: line.line, qty: qty[line.line] }));
  const asked = JSON.stringify(lines);
  useEffect(() => {
    setTotal(undefined);
    setError('');
    if (!sale || asked === '[]') return;
    let current = true;
    const timer = setTimeout(() => {
      post<{ total: number }>('returns/preview', { bill_id: doc.id, lines: JSON.parse(asked) }).then(
        (answer) => current && setTotal(answer.total), (reason) => current && setError(reason.message));
    }, 250);
    return () => { current = false; clearTimeout(timer); };
  }, [asked, sale, doc.id]);

  if (saved) {
    return (
      <Dialog title="Goods taken back" onClose={onSaved}>
        <p>Credit note <b>{saved.number}</b> for {rupees(saved.total)} is saved. {how === 'dues' ? "It came off the customer's dues." : `Give back ${rupees(saved.total)} by ${METHODS[how]}.`}</p>
        <div className="actions end">
          <button onClick={onSaved}>Close</button>
          <button className="primary" onClick={() => void shopDetails(me, saved).then((shop) => printDocument(saved, shop, printers.paper))}>Print credit note</button>
        </div>
      </Dialog>
    );
  }
  return (
    <Dialog title={sale ? 'Take goods back' : 'Send goods back'} onClose={onClose}>
      <Form label={sale ? 'Save return' : 'Save'} onCancel={onClose} save={async () => {
        if (!lines.length) throw new Error('Enter how many are coming back');
        if (!sale) {
          await post('purchase-returns', { id, purchase_id: doc.id, lines, note });
          return onSaved();
        }
        if (total === undefined) throw new Error(error || 'Wait for the amount to appear, then save');
        const refunds: Payment[] = how === 'dues' || !total ? [] : [{ method: how, amount: total }];
        await post('returns', { id, bill_id: doc.id, lines, refunds, note });
        setSaved(await get<Document>(`returns/${id}`));
      }}>
        <table><thead><tr><th>Item</th><th className="number">Can return</th><th>Returning</th></tr></thead>
          <tbody>{doc.lines.filter((line) => line.returned < line.qty).map((line) => (
            <tr key={line.line}>
              <td>{line.name}</td><td className="number">{quantity(line.qty - line.returned)}</td>
              <td><NumberInput places={3} aria-label={`Returning ${line.name}`} value={qty[line.line] ?? null}
                onChange={(value) => setQty((old) => ({ ...old, [line.line]: value }))} /></td>
            </tr>
          ))}</tbody></table>
        <button type="button" className="plain link" onClick={() => setQty(Object.fromEntries(doc.lines.map((line) => [line.line, line.qty - line.returned])))}>Everything</button>
        {sale && (
          doc.party_id ? (
            <label className="field"><span>Give the money back</span>
              <select value={how} onChange={(event) => setHow(event.target.value)}>
                <option value="dues">Take it off the customer's dues</option>
                {Object.entries(METHODS).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
              </select></label>
          ) : <MethodPick label="Give the money back by" value={how} onChange={setHow} />
        )}
        <Text label="Reason" value={note} onChange={setNote} maxLength={300} />
        <Problem text={error} />
        {total !== undefined && <div className="grand"><span>Refund</span><strong>{rupees(total)}</strong></div>}
        {!sale && <p className="quiet">The value comes off what the shop owes this supplier.</p>}
      </Form>
    </Dialog>
  );
}

interface ReturnRow { id: string; number: string; at: string; bill: string; party_name: string; total: number; note: string; made_by: string; store: string }

export function ReturnsPage() {
  const { several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [open, setOpen] = useState<string>();
  const { data, error } = useLoad<ReturnRow[]>(`returns?${query(period)}`);
  return (
    <Page title="Customer returns">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">To take goods back, open the bill on the Bills screen.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Returns" total empty="No returns in this period." columns={[
          { title: 'Number', get: (row) => row.number },
          { title: 'Time', get: (row) => row.at, kind: 'time' },
          { title: 'Bill', get: (row) => row.bill },
          { title: 'Customer', get: (row) => row.party_name },
          { title: 'Reason', get: (row) => row.note },
          ...(several ? [storeColumn] : []),
          { title: 'By', get: (row) => row.made_by },
          { title: 'Amount', get: (row) => row.total, kind: 'money' },
        ]} />
      )}
      {open && <DocumentDialog path={`returns/${open}`} onClose={() => setOpen(undefined)} />}
    </Page>
  );
}
