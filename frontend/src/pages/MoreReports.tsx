// Stock on an earlier day, losses by reason, cash flow, and profit month by month.
import { useState } from 'react';
import { packs, rupees } from '../format';
import { lastMonth, Loading, Page, PeriodPick, query, Table, thisMonth, Tile, useLoad, useMe } from '../ui';

interface StockDay { id: string; name: string; unit: string; pack: number; before: number; came: number; sold: number; corrected: number; other: number; after: number; value?: number | null }
interface Loss { reason: string; name: string; unit: string; pack: number; qty: number; value?: number }

export function StockDaysPage() {
  const { can } = useMe();
  const [period, setPeriod] = useState(lastMonth);
  const { data, error } = useLoad<StockDay[]>(`reports/stock-days?${query(period)}`);
  const lost = useLoad<Loss[]>(`reports/losses?${query(period)}`);
  const cost = can('items.cost.view');
  const count = (title: string, get: (row: StockDay) => number) => ({ title, get, kind: 'qty' as const, show: (row: StockDay) => (get(row) ? packs(get(row), row.pack) : '') });
  const reasons = [...new Set((lost.data ?? []).map((one) => one.reason))].map((reason) => ({ reason, value: lost.data!.filter((one) => one.reason === reason).reduce((all, one) => all + (one.value ?? 0), 0) }));
  return (
    <Page title="Stock on a day">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">What was there before the first day, what moved, and what was there at the end of the last day. Goods on the way between stores are not counted.</p>
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} name={`Stock ${period.end}`} total={cost} empty="No stock in this period." columns={[
        { title: 'Item', get: (row) => row.name }, { title: 'Unit', get: (row) => row.unit },
        count('Before', (row) => row.before), count('Bought', (row) => row.came), count('Sold', (row) => row.sold), count('Corrected', (row) => row.corrected),
        count('Moved or made', (row) => row.other), count('At the end', (row) => row.after),
        ...(cost ? [{ title: 'Value at cost', get: (row: StockDay) => row.value, kind: 'money' as const }] : []),
      ]} />}
      <h2>Losses and corrections</h2>
      {!lost.data ? <Loading error={lost.error} /> : <>
        {cost && reasons.length > 0 && <div className="tiles">{reasons.map((one) => <Tile key={one.reason} label={one.reason}>{rupees(one.value)}</Tile>)}</div>}
        <Table rows={lost.data} rowKey={(row, place) => `${row.name}${place}`} name="Losses" total={cost} empty="No corrections in this period." columns={[
          { title: 'Reason', get: (row) => row.reason }, { title: 'Item', get: (row) => row.name },
          { title: 'Change', get: (row) => row.qty, kind: 'qty', show: (row) => packs(row.qty, row.pack, row.unit) },
          ...(cost ? [{ title: 'Value at cost', get: (row: Loss) => row.value, kind: 'money' as const }] : []),
        ]} /></>}
    </Page>
  );
}

interface Flow { before: number; after: number; parts: { code: string; name: string; group: string; amount: number }[] }
interface Month { month: string; sales: number; cost: number; income: number; expenses: number; profit: number }

export function CashFlowPage() {
  const [period, setPeriod] = useState(thisMonth);
  const { data, error } = useLoad<Flow>(`reports/cash-flow?${query(period)}`);
  const months = useLoad<Month[]>('reports/months');
  const list = (rows: Flow['parts'], name: string) => <Table rows={rows} rowKey={(row) => row.code} name={name} total empty="Nothing." columns={[
    { title: 'For', get: (row) => row.name }, { title: 'Amount', get: (row) => Math.abs(row.amount), kind: 'money' }]} />;
  return (
    <Page title="Money in and out">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">A shop can make a profit and still run out of money, because it sits in stock and dues. This shows where the money came from and where it went. Card and UPI money counts when it is paid, also while it is on the way to the bank.</p>
      {!data ? <Loading error={error} /> : <>
        <div className="tiles"><Tile label="Money at the start">{rupees(data.before)}</Tile><Tile label="Money at the end">{rupees(data.after)}</Tile><Tile label="Change">{rupees(data.after - data.before)}</Tile></div>
        <div className="halves">
          <section className="card"><h2>Came in</h2>{list(data.parts.filter((one) => one.amount > 0), 'Money in')}</section>
          <section className="card"><h2>Went out</h2>{list(data.parts.filter((one) => one.amount < 0), 'Money out')}</section>
        </div></>}
      <h2>Profit month by month</h2>
      {!months.data ? <Loading error={months.error} /> : <Table rows={months.data} rowKey={(row) => row.month} name="Profit by month" total columns={[
        { title: 'Month', get: (row) => new Date(row.month).toLocaleDateString('en-IN', { month: 'short', year: 'numeric' }) },
        { title: 'Sales before GST', get: (row) => row.sales, kind: 'money' }, { title: 'Cost', get: (row) => row.cost, kind: 'money' },
        { title: 'Gross profit', get: (row) => row.sales - row.cost, kind: 'money' }, { title: 'Other income', get: (row) => row.income || null, kind: 'money' },
        { title: 'Expenses', get: (row) => row.expenses, kind: 'money' }, { title: 'Profit', get: (row) => row.profit, kind: 'money' },
      ]} />}
    </Page>
  );
}
