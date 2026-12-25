import { useState } from 'react';
import { rupees } from '../format';
import { exportTable, Loading, Page, PeriodPick, query, thisMonth, useLoad, type Column } from '../ui';

interface Store { id: string | null; name: string; sales: number; cost: number; unknown_cost: number; corrections: number; extra: number; income: number; expenses: { name: string; amount: number }[]; profit: number }

/** Stores side by side, so that a store that loses money stands out. */
export function StoreProfitPage() {
  const [period, setPeriod] = useState(thisMonth);
  const { data, error } = useLoad<Store[]>(`reports/stores?${query(period)}`);
  const names = [...new Set((data ?? []).flatMap((one) => one.expenses.map((each) => each.name)))].sort();
  const rows: { name: string; get: (one: Store) => number; strong?: boolean }[] = [
    { name: 'Sales before GST', get: (one) => one.sales },
    { name: 'Cost of the goods sold', get: (one) => -one.cost },
    { name: 'Freight and other costs of buying', get: (one) => 0 - one.extra },
    { name: 'Gross profit', get: (one) => one.sales - one.cost - one.extra, strong: true },
    { name: 'Stock corrections', get: (one) => one.corrections },
    { name: 'Other income', get: (one) => one.income },
    ...names.map((name) => ({ name, get: (one: Store) => -one.expenses.filter((each) => each.name === name).reduce((all, each) => all + each.amount, 0) })),
    { name: 'Profit', get: (one) => one.profit, strong: true },
  ];
  const shown = rows.filter((row) => row.strong || data?.some((one) => row.get(one)));
  const title = (one: Store) => one.name || 'Not of one store';
  const unknown = (data ?? []).reduce((all, one) => all + one.unknown_cost, 0);
  const columns: Column<(typeof rows)[number]>[] = [{ title: ' ', get: (row) => row.name }, ...(data ?? []).map((one) => ({ title: title(one), get: (row: (typeof rows)[number]) => row.get(one), kind: 'money' as const }))];
  return (
    <Page title="Profit by store" actions={data && <button onClick={() => exportTable('Profit by store', columns, shown)}>Save as CSV</button>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">Goods count at what they cost when they were sold, so the total can differ a little from “Profit and balance”. Journal entries belong to no store.</p>
      {unknown > 0 && <div className="warning">{unknown} sold {unknown === 1 ? 'line has' : 'lines have'} no cost price, so the profit looks too high.</div>}
      {!data ? <Loading error={error} /> : (
        <div className="table-box"><table>
          <thead><tr><th />{data.map((one) => <th key={title(one)} className="number">{title(one)}</th>)}<th className="number">Total</th></tr></thead>
          <tbody>{shown.map((row) => { const cell = (text: string) => (row.strong ? <b>{text}</b> : text); return (
            <tr key={row.name}><td>{cell(row.name)}</td>{data.map((one) => <td key={title(one)} className="number">{cell(rupees(row.get(one) || 0))}</td>)}
              <td className="number">{cell(rupees(data.reduce((all, one) => all + row.get(one), 0) || 0))}</td></tr>); })}</tbody>
        </table></div>
      )}
    </Page>
  );
}
