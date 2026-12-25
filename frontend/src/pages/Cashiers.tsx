import { useState } from 'react';
import { rupees } from '../format';
import { Dialog, Loading, Page, PeriodPick, query, Table, Tag, thisMonth, useLoad, useMe, type Column, type Period } from '../ui';
import { DocumentDialog } from './Bills';

interface Row {
  id: string; name: string; bills: number; sales: number; discount: number; discounted: number; over_limit: number; price_changed: number;
  below_cost?: number; returns: number; returned: number; same_day: number; drawer: number | null; odd: string[];
}
interface Behind { id: string; kind: string; number: string; at: string; party_name: string; total: number; discount: number; flags: string[]; original_number: string | null; same_day: boolean }

const share = (part: number, whole: number) => (whole > 0 ? `${((part * 100) / whole).toFixed(1)}%` : '');

export function CashiersPage() {
  const { can } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [open, setOpen] = useState<Row>();
  const { data, error } = useLoad<Row[]>(`reports/cashiers?${query(period)}`);
  const odd = (row: Row, field: string, text: string) => (row.odd.includes(field) ? <Tag tone="warn">{text}</Tag> : text);
  const columns: Column<Row>[] = [
    { title: 'Cashier', get: (row) => row.name },
    { title: 'Bills', get: (row) => row.bills, kind: 'count' },
    { title: 'Sales', get: (row) => row.sales, kind: 'money' },
    { title: 'Discount by hand', get: (row) => row.discount, kind: 'money', show: (row) => odd(row, 'discount', rupees(row.discount)) },
    { title: 'Of the sales', get: (row) => share(row.discount, row.sales) },
    { title: 'Above the limit', get: (row) => row.over_limit, kind: 'count' },
    { title: 'Price changed', get: (row) => row.price_changed, kind: 'count', show: (row) => odd(row, 'price_changed', String(row.price_changed)) },
    ...(can('items.cost.view') ? [{ title: 'Below cost', get: (row: Row) => row.below_cost, kind: 'count' as const }] : []),
    { title: 'Returns', get: (row) => row.returned, kind: 'money', show: (row) => odd(row, 'returned', rupees(row.returned)) },
    { title: 'Returned the same day', get: (row) => row.same_day, kind: 'count', show: (row) => odd(row, 'same_day', String(row.same_day)) },
    ...(can('money.closing.view') ? [{ title: 'Cash over or short', get: (row: Row) => row.drawer, kind: 'money' as const, show: (row: Row) => (row.drawer == null ? '' : row.drawer < 0 ? <Tag tone="warn">{rupees(row.drawer)}</Tag> : rupees(row.drawer)) }] : []),
  ];
  return (
    <Page title="Compare cashiers">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">A marked figure is more than twice the share of all the others. That proves nothing by itself: whoever takes back goods has more returns. Open a name to see the bills. Offers of the shop are not counted as a discount by hand.</p>
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={setOpen} name="Compare cashiers" empty="No bills in this period." columns={columns} />}
      {open && <TheirBills row={open} period={period} onClose={() => setOpen(undefined)} />}
    </Page>
  );
}

function TheirBills({ row, period, onClose }: { row: Row; period: Period; onClose: () => void }) {
  const { data, error } = useLoad<Behind[]>(`reports/cashiers/${row.id}?${query(period)}`);
  const [open, setOpen] = useState<Behind>();
  if (open) return <DocumentDialog path={`${open.kind === 'sale' ? 'bills' : 'returns'}/${open.id}`} onClose={() => setOpen(undefined)} />;
  return (
    <Dialog title={row.name} onClose={onClose} wide>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(one) => one.id} onRow={setOpen} name={`Bills to look at, ${row.name}`} empty="No discounts, changed prices or returns." columns={[
          { title: 'Number', get: (one) => one.number },
          { title: 'When', get: (one) => one.at, kind: 'time' },
          { title: 'Customer', get: (one) => one.party_name },
          { title: 'Total', get: (one) => one.total, kind: 'money' },
          { title: 'Discount by hand', get: (one) => one.discount || null, kind: 'money' },
          { title: 'Why', get: (one) => [one.kind === 'sale_return' ? `Return of ${one.original_number}${one.same_day ? ', the same day' : ''}` : '', ...one.flags].filter(Boolean).join('; ') },
        ]} />
      )}
    </Dialog>
  );
}
