import { useState } from 'react';
import { Bars } from '../charts';
import { forGstin, GstinPick, type Gstins } from '../gstins';
import { post, remove } from '../api';
import { day, isoDay, packs, percent, rupees, STATES } from '../format';
import {
  Amount, Dialog, Form, lastMonth, Loading, matches, Page, PeriodPick, Pick, Problem, query, Table, Tag, Text, Tile, useAction, useLoad, useMe,
} from '../ui';

interface Trend {
  days: { day: string; total: number }[]; months: { day: string; total: number }[]; best: { label: string; total: number }[];
  this_month: number; last_month: number; last_year: number;
}
const monthName = new Intl.DateTimeFormat('en-IN', { month: 'short', year: 'numeric', timeZone: 'UTC' });

function Change({ now, before }: { now: number; before: number }) {
  if (before <= 0) return <small>Nothing to compare with</small>;
  const change = Math.round((now - before) * 100 / before);
  return <small>{change >= 0 ? `▲ ${change}% more` : `▼ ${-change}% less`} this month</small>;
}

export function TrendCharts() {
  const { data, error } = useLoad<Trend>('reports/trend');
  if (!data) return <Loading error={error} />;
  return <>
    <h2>How sales are going</h2>
    <div className="tiles">
      <Tile label="This month so far">{rupees(data.this_month)}</Tile>
      <Tile label="Same days last month">{rupees(data.last_month)}<Change now={data.this_month} before={data.last_month} /></Tile>
      <Tile label="Same days last year">{rupees(data.last_year)}<Change now={data.this_month} before={data.last_year} /></Tile>
    </div>
    <div className="halves">
      <Bars title="Sales by day, last 30 days" bars={data.days.map((one, place) => ({ label: day(one.day), value: one.total, short: place % 7 === 1 ? day(one.day).slice(0, 6) : '' }))} />
      <Bars title="Sales by month" bars={data.months.map((one) => { const label = monthName.format(new Date(one.day)); return { label, value: one.total, short: label.slice(0, 3) }; })} />
    </div>
    {data.best.length > 0 && <><h2>Best sellers this month</h2>
      <Table rows={data.best} rowKey={(row) => row.label} columns={[{ title: 'Item', get: (row) => row.label }, { title: 'Sales', get: (row) => row.total, kind: 'money' }]} /></>}
  </>;
}

interface Slow { id: string; name: string; unit: string; category: string; brand: string; pack: number; qty: number; last_sold: string | null; first_in: string; value?: number | null }

export function SlowStockPage() {
  const { can } = useMe();
  const [days, setDays] = useState('60');
  const { data, error } = useLoad<Slow[]>(`reports/slow-stock?days=${days}`);
  const cost = can('items.cost.view');
  const value = (data ?? []).reduce((all, row) => all + (row.value ?? 0), 0);
  return (
    <Page title="Slow stock">
      <div className="filters"><Pick label="Not sold for" value={days} onChange={setDays} options={[['30', '30 days'], ['60', '60 days'], ['90', '90 days'], ['180', '6 months'], ['365', '1 year']]} /></div>
      <p className="quiet">Goods that are in stock and that nobody bought for this long. New goods appear only when they had as long to sell.</p>
      {!data ? <Loading error={error} /> : <>
        {cost && data.length > 0 && <div className="tiles"><Tile label="Money in these goods">{rupees(value)}<small>{data.length} items, at cost</small></Tile></div>}
        <Table rows={data} rowKey={(row) => row.id} name="Slow stock" total={cost} empty="Everything in stock was sold in this time." columns={[
          { title: 'Item', get: (row) => row.name, show: (row) => <>{row.name}<small>{[row.category, row.brand].filter(Boolean).join(' · ')}</small></> },
          { title: 'Stock', get: (row) => row.qty, kind: 'qty', show: (row) => packs(row.qty, row.pack, row.unit) },
          { title: 'Last sold', get: (row) => row.last_sold, kind: 'day', show: (row) => (row.last_sold ? day(row.last_sold) : <Tag tone="warn">Never</Tag>) },
          { title: 'First came in', get: (row) => row.first_in, kind: 'day' },
          ...(cost ? [{ title: 'Value at cost', get: (row: Slow) => row.value, kind: 'money' as const }] : []),
        ]} /></>}
    </Page>
  );
}

interface Offer { supplier: string; price: number; day: string }
interface Compared { item_id: string; name: string; unit: string; suppliers: Offer[]; last: Offer }
interface Bought { id: string; number: string; day: string; supplier: string; qty: number; free: number; unit: string; price: number }

export function SupplierPricesPage() {
  const { data, error } = useLoad<Compared[]>('reports/supplier-prices');
  const [search, setSearch] = useState('');
  const [several, setSeveral] = useState(true);
  const [open, setOpen] = useState<Compared>();
  let rows = data ?? [];
  if (search) { const found = new Set(matches(rows.map((row) => ({ id: row.item_id, name: `${row.name} ${row.suppliers.map((one) => one.supplier).join(' ')}` })), search).map((one) => one.id)); rows = rows.filter((row) => found.has(row.item_id)); }
  if (several) rows = rows.filter((row) => row.suppliers.length > 1);
  return (
    <Page title="Supplier prices">
      <div className="filters">
        <input type="search" aria-label="Search" placeholder="Item or supplier" value={search} onChange={(event) => setSearch(event.target.value)} />
        <label className="check"><input type="checkbox" checked={several} onChange={(event) => setSeveral(event.target.checked)} /> Only items with more than one supplier</label>
      </div>
      <p className="quiet">The last price of each supplier for one unit, before GST. Discounts and free goods are counted.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={rows} rowKey={(row) => row.item_id} name="Supplier prices" onRow={setOpen} empty="No items to compare. Prices come from the supplier bills." columns={[
          { title: 'Item', get: (row) => row.name },
          { title: 'Cheapest', get: (row) => row.suppliers[0].supplier, show: (row) => <>{row.suppliers[0].supplier}<small>{day(row.suppliers[0].day)}</small></> },
          { title: 'Price', get: (row) => row.suppliers[0].price, kind: 'money' },
          { title: 'Last bought from', get: (row) => row.last.supplier, show: (row) => <>{row.last.supplier}<small>{day(row.last.day)}</small></> },
          { title: 'Last price', get: (row) => row.last.price, kind: 'money' },
          { title: 'More than cheapest', get: (row) => row.last.price - row.suppliers[0].price || null, kind: 'money', show: (row) => row.last.price > row.suppliers[0].price && <Tag tone="warn">{rupees(row.last.price - row.suppliers[0].price)}</Tag> },
        ]} />
      )}
      {open && <Dialog title={open.name} wide onClose={() => setOpen(undefined)}><History id={open.item_id} /></Dialog>}
    </Page>
  );
}

function History({ id }: { id: string }) {
  const { data, error } = useLoad<Bought[]>(`reports/supplier-prices?item_id=${id}`);
  if (!data) return <Loading error={error} />;
  return <Table rows={data} rowKey={(row, place) => `${row.id}${place}`} columns={[
    { title: 'Date', get: (row) => row.day, kind: 'day' }, { title: 'Supplier', get: (row) => row.supplier }, { title: 'Purchase', get: (row) => row.number },
    { title: 'Quantity', get: (row) => row.qty, kind: 'qty' }, { title: 'Free', get: (row) => row.free || null, kind: 'qty' }, { title: 'Price of one', get: (row) => row.price, kind: 'money' },
  ]} />;
}

interface Taxes { cgst: number; sgst: number; igst: number }
interface Part extends Taxes { taxable: number }
interface Sheet3b extends Gstins {
  outward: Part; without_gst: number; reverse: Part; to_other_states: (Part & { place: string })[];
  portal: { claim: Taxes; check: Taxes; missing: number } | null; given_back: Part; reversals: (Taxes & { id: string; day: string; note: string })[]; share_without_gst: number; bought_without_gst: number;
  credit: { reverse: Part; other: Part }; to_pay: { cash: Taxes; credit_left: Taxes };
}
interface Row extends Partial<Part> { table: string; what: string }

export function GstReturnsPage() {
  const { data: business, error } = useLoad<{ gst_scheme: string }>('business');
  if (!business) return <Page title="GST returns"><Loading error={error} /></Page>;
  if (business.gst_scheme === 'unregistered') return <Page title="GST returns"><p className="quiet">The shop is not registered for GST, so it files no returns.</p></Page>;
  return business.gst_scheme === 'regular' ? <Gstr3b /> : <Cmp08 />;
}

const COLUMNS = [
  { title: 'Table', get: (row: Row) => row.table }, { title: 'What', get: (row: Row) => row.what },
  { title: 'Taxable value', get: (row: Row) => row.taxable, kind: 'money' as const }, { title: 'IGST', get: (row: Row) => row.igst, kind: 'money' as const },
  { title: 'CGST', get: (row: Row) => row.cgst, kind: 'money' as const }, { title: 'SGST', get: (row: Row) => row.sgst, kind: 'money' as const },
];

function Gstr3b() {
  const [period, setPeriod] = useState(lastMonth);
  const { can } = useMe();
  const [portal, setPortal] = useState(false);
  const [giving, setGiving] = useState(false);
  const [gstin, setGstin] = useState('');
  const [year, setYear] = useState(false);
  const { data, error, reload } = useLoad<Sheet3b>(`reports/gstr3b?${query(period)}&by_portal=${portal}${forGstin(gstin)}`);
  const { error: problem, run } = useAction();
  const rows: Row[] = data ? [
    { table: '3.1 (a)', what: 'Sales with GST', ...data.outward }, { table: '3.1 (c)', what: 'Sales without GST', taxable: data.without_gst },
    { table: '3.1 (d)', what: 'Purchases under reverse charge', ...data.reverse },
    ...data.to_other_states.map((one) => ({ ...one, table: '3.2', what: `To customers without GSTIN in ${STATES[one.place] ?? one.place}` })),
    { table: '4 (A)(3)', what: 'Credit for reverse charge', ...data.credit.reverse }, { table: '4 (A)(5)', what: 'All other credit', ...data.credit.other },
    { table: '4 (B)', what: 'Credit given back', ...data.given_back, taxable: undefined }, { table: '5', what: 'Purchases without GST', taxable: data.bought_without_gst },
    { table: '6.1', what: 'Left to pay in cash', ...data.to_pay.cash }, { table: '', what: 'Credit left for later months', ...data.to_pay.credit_left },
  ] : [];
  if (year) return <Gstr9 onBack={() => setYear(false)} />;
  return (
    <Page title="GSTR-3B worksheet" actions={<button onClick={() => setYear(true)}>Whole year: GSTR-9</button>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /><GstinPick data={data} onChange={setGstin} />{can('money.accounts.edit') && <button onClick={() => setGiving(true)}>Give credit back</button>}</div>
      <div className="warning">This is a worksheet, not a filed return. Claim only what GSTR-2B on the portal shows, so match supplier bills first. Credit from earlier months is not counted here. Ask your accountant before you file.</div>
      {!data ? <Loading error={error} /> : <Table rows={rows} rowKey={(row) => row.table + row.what} name="GSTR-3B worksheet" columns={COLUMNS} />}
      {data?.portal && <><h2>What the portal allows</h2>
        <p>The file of GSTR-2B for this month allows {rupees(taxSum(data.portal.claim))} of credit. {taxSum(data.portal.check) > 0 && `${rupees(taxSum(data.portal.check))} is still to check. `}{data.portal.missing > 0 && `${rupees(data.portal.missing)} of your bills is not on the portal yet.`}</p>
        <label className="check"><input type="checkbox" checked={portal} onChange={(event) => setPortal(event.target.checked)} /> Count the credit of the portal instead of your own bills</label></>}
      {data && data.share_without_gst > 0 && <p className="quiet">{percent(data.share_without_gst)} of these sales had no GST. The credit on what you use for all sales, such as rent, has to be given back in that share (rule 42). Credit on goods that you sell only without GST cannot be claimed at all. Ask your accountant for the sum.</p>}
      <Problem text={problem} />
      {Boolean(data?.reversals.length) && <><h2>Credit given back</h2><Table rows={data!.reversals} rowKey={(row) => row.id} total columns={[
        { title: 'Month', get: (row) => row.day, kind: 'day' }, { title: 'Why', get: (row) => row.note }, { title: 'IGST', get: (row) => row.igst, kind: 'money' }, { title: 'CGST', get: (row) => row.cgst, kind: 'money' }, { title: 'SGST', get: (row) => row.sgst, kind: 'money' },
        { title: ' ', get: () => '', show: (row) => can('money.accounts.edit') && <button className="plain" aria-label={`Remove ${row.note}`} onClick={() => void run(async () => { await remove(`credit-reversals/${row.id}`); reload(); })}>✕</button> }]} /></>}
      {giving && data && <Dialog title="Give credit back" onClose={() => setGiving(false)}><GiveBack gstin={data.gstin} end={period.end} share={data.share_without_gst} onClose={() => setGiving(false)} onSaved={() => { setGiving(false); reload(); }} /></Dialog>}
    </Page>
  );
}

interface Sheet9 extends Gstins {
  to_public: Part; bills: Part; reverse: Part; credits: Part; debits: Part; taxed: Part; without: { exempt: number; nil: number; outside: number }; turnover: number; may_skip: boolean;
  credit: { goods: Part; reverse: Part; expenses: Part }; credit_all: Part; given_back: Part; credit_left: Part; portal: (Taxes & { months: number }) | null;
  hsn: (Part & { buyer: string; hsn: string; unit: string; gst_bp: number; qty: number })[];
}

function Gstr9({ onBack }: { onBack: () => void }) {
  const now = isoDay(), current = Number(now.slice(0, 4)) - (Number(now.slice(5, 7)) < 4 ? 1 : 0);
  const [year, setYear] = useState(String(current - 1));
  const [gstin, setGstin] = useState('');
  const { data, error } = useLoad<Sheet9>(`reports/gstr9?year=${year}${forGstin(gstin)}`);
  const rows: Row[] = data ? [
    { table: '4A', what: 'Sales to customers without GSTIN, less returns', ...data.to_public }, { table: '4B', what: 'Sales to customers with GSTIN', ...data.bills },
    { table: '4G', what: 'Purchases under reverse charge', ...data.reverse }, { table: '4I', what: 'Credit notes to customers with GSTIN', ...data.credits },
    { table: '4J', what: 'Debit notes to customers with GSTIN', ...data.debits }, { table: '4N', what: 'Everything with GST', ...data.taxed },
    { table: '5D', what: 'Exempt sales', taxable: data.without.exempt }, { table: '5E', what: 'Nil-rated sales', taxable: data.without.nil }, { table: '5F', what: 'Sales outside GST', taxable: data.without.outside },
    { table: '5N', what: 'Turnover of the year', taxable: data.turnover },
    { table: '6B', what: 'Credit on goods bought', ...data.credit.goods }, { table: '6B', what: 'Credit on services and expenses', ...data.credit.expenses },
    { table: '6C, 6D', what: 'Credit for reverse charge', ...data.credit.reverse }, { table: '6O', what: 'All credit', ...data.credit_all },
    { table: '7', what: 'Credit given back', ...data.given_back, taxable: undefined }, { table: '7J', what: 'Credit that is left', ...data.credit_left, taxable: undefined },
    ...(data.portal ? [{ ...data.portal, table: '8A', what: `Allowed by GSTR-2B, from the files of ${data.portal.months} months` }] : []),
    { table: '9', what: 'Tax to be paid for the year', ...data.taxed, taxable: undefined },
  ] : [];
  return (
    <Page title="GSTR-9 worksheet" actions={<button onClick={onBack}>Back to GSTR-3B</button>}>
      <div className="filters"><Pick label="Year" value={year} onChange={setYear} options={Array.from({ length: 5 }, (_, back): [string, string] => [String(current - back), `April ${current - back} to March ${current - back + 1}`])} /><GstinPick data={data} onChange={setGstin} /></div>
      <div className="warning">This is a worksheet from your own bills, not a filed return. GSTR-9 follows what you filed month by month, so compare the two first. Ask your accountant before you file.</div>
      {data?.may_skip && <p className="quiet">As we read the rules, a business with up to ₹2 crore of turnover does not have to file GSTR-9. Your accountant can confirm that.</p>}
      {!data ? <Loading error={error} /> : <><Table rows={rows} rowKey={(row) => row.table + row.what} name="GSTR-9 worksheet" columns={COLUMNS} />
        <h2>Table 17: sales by HSN code</h2>
        <Table rows={data.hsn} rowKey={(row) => `${row.buyer} ${row.hsn} ${row.unit} ${row.gst_bp}`} name="GSTR-9 HSN" empty="No sales in this year." columns={[
          { title: 'HSN', get: (row) => row.hsn || 'No code' }, { title: 'Customers', get: (row) => (row.buyer === 'B2B' ? 'With GSTIN' : 'Without GSTIN') }, { title: 'Quantity', get: (row) => row.qty, kind: 'qty' }, { title: 'Unit', get: (row) => row.unit },
          { title: 'GST', get: (row) => row.gst_bp, kind: 'rate', show: (row) => percent(row.gst_bp) }, { title: 'Taxable value', get: (row) => row.taxable, kind: 'money' }, { title: 'IGST', get: (row) => row.igst, kind: 'money' },
          { title: 'CGST', get: (row) => row.cgst, kind: 'money' }, { title: 'SGST', get: (row) => row.sgst, kind: 'money' }]} /></>}
    </Page>
  );
}

const taxSum = (one: Taxes) => one.cgst + one.sgst + one.igst;

/** The sum comes from the accountant. The button only works out the share of the sales without GST. */
function GiveBack({ gstin, end, share, onClose, onSaved }: { gstin: string | null; end: string; share: number; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [common, setCommon] = useState<number | null>(null);
  const [form, setForm] = useState<{ cgst: number | null; sgst: number | null; igst: number | null }>({ cgst: null, sgst: null, igst: null });
  const [note, setNote] = useState(share ? 'Goods sold without GST' : '');
  return <Form onCancel={onClose} save={async () => { await post('credit-reversals', { id, gstin, day: end, note, cgst: form.cgst ?? 0, sgst: form.sgst ?? 0, igst: form.igst ?? 0 }); onSaved(); }}>
    <p>GST on purchases that the shop may not keep. It becomes an expense, and more GST is left to pay.</p>
    {share > 0 && <Amount label="GST on what is used for all sales, such as rent" value={common} onChange={(value) => { setCommon(value); const half = Math.round(((value ?? 0) * share) / 20000); setForm({ ...form, cgst: half, sgst: half }); }} hint={`${percent(share)} of it is filled in below, as half CGST and half SGST`} />}
    <div className="grid"><Amount label="CGST" value={form.cgst} onChange={(cgst) => setForm({ ...form, cgst })} /><Amount label="SGST" value={form.sgst} onChange={(sgst) => setForm({ ...form, sgst })} /><Amount label="IGST" value={form.igst} onChange={(igst) => setForm({ ...form, igst })} /></div>
    <Text label="Why" value={note} onChange={setNote} required maxLength={300} />
  </Form>;
}

function lastQuarter() {
  const now = isoDay(), start = Math.floor((Number(now.slice(5, 7)) - 1) / 3) * 3;
  const make = (month: number, date: number) => new Date(Date.UTC(Number(now.slice(0, 4)), month, date)).toISOString().slice(0, 10);
  return { start: make(start - 3, 1), end: make(start, 0) };
}

function Cmp08() {
  const [period, setPeriod] = useState(lastQuarter);
  const [rate, setRate] = useState<number | null>(100);
  const [exempt, setExempt] = useState(false);
  const [gstin, setGstin] = useState('');
  const { data, error } = useLoad<Gstins & { sales: number; taxed: number; cgst: number; sgst: number; reverse: Part; to_pay: number }>(`reports/cmp08?${query(period)}&rate_bp=${rate ?? 0}&without_exempt=${exempt}${forGstin(gstin)}`);
  return (
    <Page title="CMP-08 worksheet">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /><GstinPick data={data} onChange={setGstin} /><Amount label="Rate %" value={rate} onChange={setRate} />
        <label className="check"><input type="checkbox" checked={exempt} onChange={(event) => setExempt(event.target.checked)} /> Leave out goods with 0% GST</label></div>
      <p className="quiet">For each quarter. Most traders under the composition scheme pay 1%. Traders pay nothing on exempt goods. Leave them out only if the GST rates of all your items are filled in. Ask your accountant before you file.</p>
      {!data ? <Loading error={error} /> : <>
        <Table rows={[
          { table: '1', what: 'Sales, less returns', taxable: exempt ? data.taxed : data.sales, cgst: data.cgst, sgst: data.sgst, igst: 0 },
          { table: '2', what: 'Purchases under reverse charge', ...data.reverse },
        ]} rowKey={(row) => row.table} name="CMP-08 worksheet" total columns={COLUMNS} />
        <div className="tiles"><Tile label="To pay for the period">{rupees(data.to_pay)}</Tile></div></>}
    </Page>
  );
}
