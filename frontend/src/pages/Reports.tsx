import { useState } from 'react';
import { get } from '../api';
import { forGstin, GstinPick, type Gstins } from '../gstins';
import { FirstSteps } from './FirstSteps';
import { LicenceNotice, type Licence } from './FollowUp';
import { TrendCharts } from './Insights';
import { METHODS, day, download, rupees, STATES, whatsapp } from '../format';
import {
  lastMonth, Loading, Page, PeriodPick, Pick, Problem, query, Table, thisMonth, Tile, useAction, useLoad, useMe, type Column,
} from '../ui';

interface Today {
  bills: number; sales: number; returns: number; to_check: number; low_stock?: number; customer_dues?: number; supplier_dues?: number; licences?: Licence[];
  received: { method: string; amount: number }[];
}

export function HomePage() {
  const { me, store, can } = useMe();
  const { data, error } = useLoad<Today>('reports/today');
  return (
    <Page title={`Today at ${me.stores.length > 1 && store ? store.name : me.business}`}>
      {!data ? <Loading error={error} /> : <>
        <LicenceNotice rows={data.licences} />
        {can('business.details.edit') && <FirstSteps />}
        <div className="tiles">
          <Tile label="Sales today">{rupees(data.sales)}<small>{data.bills} {data.bills === 1 ? 'bill' : 'bills'}</small></Tile>
          <Tile label="Returned today">{rupees(data.returns)}</Tile>
          {data.customer_dues != null && <Tile label="Customers owe" href="#/customers">{rupees(data.customer_dues)}</Tile>}
          {data.supplier_dues != null && <Tile label="Shop owes suppliers" href="#/suppliers">{rupees(data.supplier_dues)}</Tile>}
          {data.low_stock != null && <Tile label="Items running low" href="#/stock?low">{data.low_stock}</Tile>}
          {can('billing.bills.view') && <Tile label="Today's bills to check" href="#/bills?check">{data.to_check}</Tile>}
        </div>
        <h2>Money received today</h2>
        <div className="tiles">{data.received.length ? data.received.map((one) => <Tile key={one.method} label={METHODS[one.method]}>{rupees(one.amount)}</Tile>)
          : <p className="quiet">Nothing yet.</p>}</div>
        <TrendCharts />
      </>}
    </Page>
  );
}

const GOODS: [string, string][] = [['item', 'Item'], ['category', 'Category'], ['brand', 'Brand'], ['style', 'Style']];

interface SalesRow { label: string; bills?: number; sales?: number; returns?: number; qty?: number; unit?: string; total: number }

export function SalesPage() {
  const { me, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [by, setBy] = useState('day');
  const { data, error } = useLoad<SalesRow[]>(`reports/sales?${query(period)}&by=${by}`);
  const first: Column<SalesRow> = {
    day: { title: 'Day', get: (row: SalesRow) => row.label, show: (row: SalesRow) => day(row.label) },
    item: { title: 'Item', get: (row: SalesRow) => row.label },
    category: { title: 'Category', get: (row: SalesRow) => row.label || 'Not set' },
    brand: { title: 'Brand', get: (row: SalesRow) => row.label || 'Not set' },
    style: { title: 'Style', get: (row: SalesRow) => row.label || 'Items without sizes' },
    cashier: { title: 'Cashier', get: (row: SalesRow) => row.label },
    customer: { title: 'Customer', get: (row: SalesRow) => row.label || 'Not named' },
    beat: { title: 'Beat', get: (row: SalesRow) => row.label || 'Not on a beat' },
    store: { title: 'Store', get: (row: SalesRow) => row.label },
    payment: { title: 'Received by', get: (row: SalesRow) => METHODS[row.label] },
  }[by]!;
  const middle: Column<SalesRow>[] = ['item', 'category', 'brand', 'style'].includes(by)
    ? [{ title: 'Quantity', get: (row) => row.qty, kind: 'qty' }, { title: 'Unit', get: (row) => row.unit }]
    : by === 'payment' ? [] : [
      { title: 'Bills', get: (row) => row.bills, kind: 'count' },
      { title: 'Sales', get: (row) => row.sales, kind: 'money' },
      { title: 'Returns', get: (row) => row.returns, kind: 'money' },
    ];
  return (
    <Page title="Sales report">
      <div className="filters">
        <PeriodPick value={period} onChange={setPeriod} />
        <Pick label="Group by" value={by} onChange={setBy} options={[['day', 'Day'], ...GOODS, ['customer', 'Customer'], ...(me.distributor ? [['beat', 'Beat'] as [string, string]] : []), ['cashier', 'Cashier'], ['payment', 'Payment method'], ...(several ? [['store', 'Store'] as [string, string]] : [])]} />
      </div>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row, place) => `${row.label}${place}`} name={`Sales by ${by}`} total empty="No sales in this period."
          columns={[first, ...middle, { title: by === 'payment' ? 'Received less refunds' : 'Net sales', get: (row) => row.total, kind: 'money' }]} />
      )}
      {['item', 'category', 'brand', 'style'].includes(by) && <p className="quiet">Item amounts are before each bill's round-off to the rupee, so they can differ slightly from the other views.</p>}
    </Page>
  );
}

interface ProfitRow { label: string; sales: number; cost: number; unknown_cost: number }

const WHO: [string, string][] = [['customer', 'Customer'], ['salesperson', 'Salesperson'], ['beat', 'Beat'], ['store', 'Store']];

export function ProfitPage() {
  const [period, setPeriod] = useState(thisMonth);
  const [by, setBy] = useState('day');
  const { data, error } = useLoad<ProfitRow[]>(`reports/profit?${query(period)}&by=${by}`);
  const unknown = (data ?? []).reduce((all, row) => all + row.unknown_cost, 0);
  return (
    <Page title="Gross profit">
      <div className="filters">
        <PeriodPick value={period} onChange={setPeriod} />
        <Pick label="Group by" value={by} onChange={setBy} options={[['day', 'Day'], ...GOODS, ...WHO]} />
      </div>
      <p className="quiet">Sales before tax, less what the goods cost. Expenses such as rent are not taken off.</p>
      {unknown !== 0 && <div className="warning">{rupees(unknown)} of sales had no cost price, so they are left out. Add the cost on the Items screen for future bills.</div>}
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row, place) => `${row.label}${place}`} name={`Profit by ${by}`} total empty="No sales in this period." columns={[
          { title: by === 'day' ? 'Day' : Object.fromEntries([...GOODS, ...WHO])[by], get: (row) => row.label || 'Not set', show: (row) => (by === 'day' ? day(row.label) : row.label || 'Not set') },
          { title: 'Sales before tax', get: (row) => row.sales, kind: 'money' },
          { title: 'Cost', get: (row) => row.cost, kind: 'money' },
          { title: 'Gross profit', get: (row) => row.sales - row.cost, kind: 'money' },
          { title: 'Margin %', get: (row) => (row.sales > 0 ? Math.round(((row.sales - row.cost) * 10000) / row.sales) : null), kind: 'rate' },
          { title: 'Cost not known', get: (row) => row.unknown_cost || null, kind: 'money' },
        ]} />
      )}
    </Page>
  );
}

interface Due { id: string; name: string; phone: string; credit_days: number | null; beat: string; balance: number; overdue: number; within_7: number; over_30: number; over_60: number; over_90: number; last_paid: string | null }

export function DuesPage() {
  const { me } = useMe();
  const [kind, setKind] = useState('customer');
  const { data, error } = useLoad<Due[]>(`reports/dues?kind=${kind}`);
  const customers = kind === 'customer';
  const age = (title: string, get: (row: Due) => number): Column<Due> => ({ title, get: (row) => get(row) || null, kind: 'money' });
  return (
    <Page title="Dues by age">
      <div className="filters"><Pick label="Show" value={kind} onChange={setKind} options={[['customer', 'What customers owe'], ['supplier', 'What the shop owes suppliers']]} /></div>
      <p className="quiet">Payments settle the oldest dues first.{customers ? ' Overdue counts from the days agreed with each customer.' : ' Overdue counts from the days that you set for each supplier.'}</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} name="Dues by age" total empty="Nobody owes anything." columns={[
          { title: customers ? 'Customer' : 'Supplier', get: (row) => row.name, show: (row) => <>{row.name}<small>{row.phone}</small></> },
          ...(data.some((row) => row.beat) ? [{ title: 'Beat', get: (row: Due) => row.beat }] : []),
          age('Up to 30 days', (row) => row.balance - row.over_30), age('31 to 60', (row) => row.over_30 - row.over_60),
          age('61 to 90', (row) => row.over_60 - row.over_90), age('Over 90', (row) => row.over_90),
          age('Balance', (row) => row.balance), age('Overdue', (row) => row.overdue), ...(customers ? [] : [age('To pay within 7 days', (row) => Math.max(row.within_7 - row.overdue, 0))]),
          { title: 'Last paid', get: (row) => row.last_paid, kind: 'day' },
          ...(customers ? [{ title: ' ', get: () => '', show: (row: Due) => row.phone && <button className="plain link" onClick={() => whatsapp(row.phone,
            `Dear ${row.name}, ${rupees(row.overdue || row.balance)} is ${row.overdue ? 'overdue' : 'due'} at ${me.business}. Please pay when you can. Thank you.`)}>Remind</button> }] : []),
        ]} />
      )}
    </Page>
  );
}

interface Tax { taxable: number; cgst: number; sgst: number; igst: number }
interface Listed extends Tax { number: string; at: string; party_name: string; party_gstin: string | null; place: string; total: number; original_number: string | null; gst_bp: number }
interface Gst extends Gstins {
  b2b: Listed[]; b2b_returns: Listed[]; b2c_large: Listed[]; b2b_debits: Listed[]; b2c_large_debits: Listed[]; late: { count: number; total: number }; b2c_large_returns: Listed[];
  b2c: (Tax & { place: string; gst_bp: number })[];
  hsn: (Tax & { buyer: string; hsn: string; unit: string; gst_bp: number; qty: number })[];
  documents: { kind: string; series: string; first: string; last: string; count: number; missing: number }[];
  purchases: (Tax & { gst_bp: number })[];
  expenses: (Tax & { gst_bp: number; reverse: boolean; claimed: boolean })[];
}
const RATE: Column<{ gst_bp: number }> = { title: 'GST %', get: (row) => row.gst_bp, kind: 'rate' };
const CLAIMED: Column<{ claimed: boolean }> = { title: 'Claimed', get: (row) => (row.claimed ? 'Yes' : 'No') };
const TAX: Column<Tax>[] = [
  { title: 'Taxable value', get: (row) => row.taxable, kind: 'money' },
  { title: 'CGST', get: (row) => row.cgst, kind: 'money' },
  { title: 'SGST', get: (row) => row.sgst, kind: 'money' },
  { title: 'IGST', get: (row) => row.igst, kind: 'money' },
];
const PLACE: Column<{ place: string }> = { title: 'Place of supply', get: (row) => (row.place ? `${row.place} ${STATES[row.place]}` : "Shop's state") };
const LISTED: Column<Listed>[] = [
  { title: 'Number', get: (row) => row.number }, { title: 'Date', get: (row) => row.at, kind: 'day' },
  { title: 'Customer', get: (row) => row.party_name }, { title: 'GSTIN', get: (row) => row.party_gstin }, PLACE,
  RATE, ...TAX,
];
const RETURNED: Column<Listed>[] = [LISTED[0], { title: 'Against bill', get: (row) => row.original_number }, ...LISTED.slice(1)];

export function GstPage() {
  const [period, setPeriod] = useState(lastMonth);
  const [notes, setNotes] = useState<string[]>();
  const { busy, error: problem, run } = useAction();
  const [gstin, setGstin] = useState('');
  const { data, error } = useLoad<Gst>(`reports/gst?${query(period)}${forGstin(gstin)}`);
  if (!data) return <Page title="GST summary"><Loading error={error} /></Page>;
  const part = <T,>(title: string, note: string, rows: T[], columns: Column<T>[], total = true) => (
    <section key={title}><h2>{title}</h2><p className="quiet">{note}</p>
      <Table rows={rows} columns={columns} rowKey={(_, place) => String(place)} name={`GST ${title}`} total={total} empty="None in this period." /></section>
  );
  return (
    <Page title="GST summary" actions={<button className="primary" disabled={busy} onClick={() => void run(async () => {
      const { file, problems } = await get<{ file: { gstin: string; fp: string }; problems: string[] }>(`reports/gstr1?${query(period)}${forGstin(data.gstin)}`);
      download(`GSTR1-${file.gstin}-${file.fp}.json`, JSON.stringify(file), 'application/json');
      setNotes(problems);
    })}>Save GSTR-1 file</button>}>
      <div className="filters"><PeriodPick value={period} onChange={(next) => { setPeriod(next); setNotes(undefined); }} /><GstinPick data={data} onChange={(one) => { setGstin(one); setNotes(undefined); }} /></div>
      <Problem text={problem} />
      {notes && <div className={notes.length ? 'warning' : 'done'} role="status"><div>The file is saved. On the GST portal, open GSTR-1, choose “Prepare offline”, then “Upload”. Compare the totals there with this page before you file.
        {notes.length > 0 && <ul>{notes.map((one) => <li key={one}>{one}</li>)}</ul>}</div></div>}
      <p className="quiet">These figures help your accountant fill in GSTR-1 and GSTR-3B. They are not a filed return. Bills still on a counter that has not reached the internet are missing.</p>
      {data.late.count > 0 && <div className="warning">{data.late.count} credit notes for {rupees(data.late.total)} came after 30 November of the next financial year. They do not lower GST, so they are left out here.</div>}
      {part('Bills to GST-registered customers', 'GSTR-1 B2B', data.b2b, LISTED)}
      {part('Large bills to other states', 'GSTR-1 B2C (Large): over ₹1 lakh, to customers without a GSTIN', data.b2c_large, LISTED)}
      {part('All other bills', 'GSTR-1 B2C (Others), less returns', data.b2c, [PLACE, RATE, ...TAX])}
      {part('Credit notes to GST-registered customers', 'Returns and price corrections. GSTR-1 credit notes, registered.', data.b2b_returns, RETURNED)}
      {part('Credit notes on large bills to other states', 'GSTR-1 credit notes, unregistered', data.b2c_large_returns, RETURNED)}
      {part('Debit notes', 'GSTR-1 debit notes: amounts added to earlier bills', [...data.b2b_debits, ...data.b2c_large_debits], RETURNED)}
      {part('HSN summary', 'GSTR-1 table 12, less returns', data.hsn, HSN)}
      {part('Bill numbers used', 'GSTR-1 table 13. A missing number may still be on a counter.', data.documents, [
        { title: 'Kind', get: (row) => (DOCUMENT_KINDS[row.kind] ?? 'Credit notes') }, { title: 'Series', get: (row) => row.series },
        { title: 'From', get: (row) => row.first }, { title: 'To', get: (row) => row.last },
        { title: 'Count', get: (row) => row.count, kind: 'count' }, { title: 'Missing', get: (row) => row.missing, kind: 'count' },
      ], false)}
      {part('Purchases', 'GST paid to suppliers, less returns and price corrections. Match it with the GST portal before claiming. A bill dated in a locked month counts on the day it was entered.', data.purchases, [RATE, ...TAX])}
      {part('Expenses', 'GST on bills for rent, courier and other expenses.', data.expenses.filter((row) => !row.reverse), [CLAIMED, RATE, ...TAX])}
      {part('Reverse charge', 'GST that the shop owes to the government for its suppliers. It has to be paid in cash, and can then be claimed.', data.expenses.filter((row) => row.reverse), [CLAIMED, RATE, ...TAX])}
    </Page>
  );
}
const DOCUMENT_KINDS: Record<string, string> = { sale: 'Bills', sale_debit: 'Debit notes', self: 'Invoices to ourselves', transfer: 'Goods for our other GSTINs' };
const HSN: Column<Gst['hsn'][number]>[] = [
  { title: 'Sold to', get: (row) => (row.buyer === 'B2B' ? 'Registered' : 'Others') }, { title: 'HSN', get: (row) => row.hsn || null, show: (row) => row.hsn || <small>Not set</small> },
  { title: 'Unit', get: (row) => row.unit }, { title: 'Quantity', get: (row) => row.qty, kind: 'qty' }, RATE, ...TAX,
];
