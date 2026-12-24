import { useState } from 'react';
import { get, post } from '../api';
import { day, download, downloadCsv, isoDay, rupees } from '../format';
import { printOn } from '../printing';
import { Dialog, Form, lastMonth, Loading, Page, PeriodPick, Pick, Problem, query, useAction, useLoad, useMe, type Period } from '../ui';
import { EntriesDialog } from './Accounts';

interface Amount { code: string | null; name: string; group: string; amount: number }
interface Books {
  profit_and_loss: {
    sales: Amount[]; income: Amount[]; cost: Amount[]; expenses: Amount[]; opening_stock: number; closing_stock: number; gross_profit: number; net_profit: number;
  };
  balance_sheet: { assets: Amount[]; liabilities: Amount[] };
  unknown_cost: number;
}
interface Part { title: string; rows: Amount[]; total: string; amount: number }
const add = (rows: Amount[]) => rows.reduce((all, row) => all + row.amount, 0);
const plain = (name: string, amount: number): Amount => ({ code: null, name, group: '', amount });

/** The Indian financial year, so far. */
function thisYear(): Period {
  const end = isoDay();
  const year = Number(end.slice(0, 4)) - (Number(end.slice(5, 7)) < 4 ? 1 : 0);
  return { start: `${year}-04-01`, end };
}

function parts({ profit_and_loss: pl, balance_sheet: sheet }: Books): { profit: Part[]; balance: Part[] } {
  const cost = [plain('Stock at the start', pl.opening_stock), ...pl.cost, plain('Less stock at the end', -pl.closing_stock)];
  return {
    profit: [
      { title: 'Sales before GST', rows: pl.sales, total: 'Sales', amount: add(pl.sales) },
      { title: 'Cost of the goods sold', rows: cost, total: 'Cost', amount: add(cost) },
      { title: '', rows: [], total: 'Gross profit', amount: pl.gross_profit },
      ...(pl.income.length ? [{ title: 'Other income', rows: pl.income, total: 'Other income', amount: add(pl.income) }] : []),
      { title: 'Expenses', rows: pl.expenses, total: 'Expenses', amount: add(pl.expenses) },
      { title: '', rows: [], total: pl.net_profit < 0 ? 'Net loss' : 'Net profit', amount: pl.net_profit },
    ],
    balance: [
      { title: 'What the business has', rows: sheet.assets, total: 'Total', amount: add(sheet.assets) },
      { title: 'Where the money came from', rows: sheet.liabilities.filter((row) => row.amount), total: 'Total', amount: add(sheet.liabilities) },
    ],
  };
}

function Statement({ list, onRow }: { list: Part[]; onRow?: (row: Amount) => void }) {
  return (
    <table className="statement"><tbody>{list.map((part) => [
      part.title && <tr key={`${part.title}h`}><th colSpan={2}>{part.title}</th></tr>,
      ...part.rows.map((row) => <tr key={part.title + row.name}><td>{row.code && onRow ? <button className="plain link" onClick={() => onRow(row)}>{row.name}</button> : row.name}</td><td className="number">{rupees(row.amount)}</td></tr>),
      <tr key={part.title + part.total} className="total"><td>{part.total}</td><td className="number">{rupees(part.amount)}</td></tr>,
    ])}</tbody></table>
  );
}

export function BooksPage() {
  const { me, can } = useMe();
  const [period, setPeriod] = useState(thisYear);
  const [open, setOpen] = useState<Amount>();
  const { data, error } = useLoad<Books>(`reports/books?${query(period)}`);
  const list = data && parts(data);
  const rows = can('money.accounts.view') ? setOpen : undefined;
  const name = `Profit and balance ${period.start} to ${period.end}`;
  return (
    <Page title="Profit and loss, balance sheet" actions={list && <>
      <button onClick={() => downloadCsv(`${name}.csv`, [...list.profit, ...list.balance].flatMap((part) => [
        ...(part.title ? [[part.title]] : []), ...part.rows.map((row) => [row.name, row.amount / 100]), [part.total, part.amount / 100], []]))}>Save as CSV</button>
      <button onClick={() => printOn(<div className="sheet">
        <h1>{me.business}</h1>
        <h2>Profit and loss, {day(period.start)} to {day(period.end)}</h2><Statement list={list.profit} />
        <h2>Balance sheet at {day(period.end)}</h2><Statement list={list.balance} /></div>, 210, 297)}>Print</button></>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} />
        <button onClick={() => setPeriod(thisYear())}>This financial year</button></div>
      <BooksLock />
      <p className="quiet">Made from your bills, purchases, expenses and journal entries, for all stores. Have your accountant check it before you use it for tax.</p>
      {data && data.unknown_cost > 0 && <div className="warning">{data.unknown_cost === 1 ? '1 item has' : `${data.unknown_cost} items have`} no cost price, so that stock counts as nothing and the profit is too low.</div>}
      {!list ? <Loading error={error} /> : (
        <div className="halves">
          <section className="card"><h2>Profit and loss</h2><Statement list={list.profit} onRow={rows} /></section>
          <section className="card"><h2>Balance sheet at {day(period.end)}</h2><Statement list={list.balance} onRow={rows} /></section>
        </div>
      )}
      {open && <EntriesDialog code={open.code!} name={open.name} first={period} onClose={() => setOpen(undefined)} />}
    </Page>
  );
}

/** Closes the months whose returns are filed, so that nobody changes them by mistake. */
function BooksLock() {
  const { can } = useMe();
  const { data, reload } = useLoad<{ until: string | null }>('books-lock');
  const [open, setOpen] = useState(false);
  const [until, setUntil] = useState('');
  if (!data || !(data.until || can('money.lock.edit'))) return null;
  const months = [...new Set([...(data.until ? [data.until] : []), ...Array.from({ length: 24 }, (_, back) => {
    const [year, month] = isoDay().split('-').map(Number);
    return new Date(Date.UTC(year, month - 1 - back, 0)).toISOString().slice(0, 10);
  })])].sort().reverse();
  return (
    <div className="bar"><span>{data.until ? <>The books are locked up to <b>{day(data.until)}</b>.</> : 'No month is locked.'}</span>
      {can('money.lock.edit') && <button onClick={() => { setUntil(data.until ?? months[0]); setOpen(true); }}>{data.until ? 'Change' : 'Lock finished months'}</button>}
      {open && (
        <Dialog title="Lock finished months" onClose={() => setOpen(false)}>
          <Form onCancel={() => setOpen(false)} save={async () => { await post('books-lock', { until: until || null }); setOpen(false); reload(); }}>
            <p>Lock a month once its GST return is filed.</p>
            <ul>
              <li>Journal entries and payslips in locked months are refused.</li>
              <li>A supplier's bill with a locked date can still be added. Its GST counts on the day you enter it.</li>
              <li>A bill that a counter sends late is kept, because the goods are sold. It is marked for you to check.</li>
            </ul>
            <Pick label="Locked up to" value={until} onChange={setUntil} options={[...months.map((one): [string, string] => [one, day(one)]), ['', 'Nothing. Open every month']]} />
          </Form>
        </Dialog>
      )}
    </div>
  );
}

export function TallyPage() {
  const { me } = useMe();
  const [period, setPeriod] = useState(lastMonth);
  const { busy, error, run } = useAction();
  const save = (what: 'masters' | 'vouchers') => void run(async () => {
    const text = await get<string>(`reports/tally?${query(period)}&what=${what}`);
    download(`tally-${me.shop_code}-${what}-${period.start}-${period.end}.xml`, text, 'application/xml');
  });
  return (
    <Page title="Tally export">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <div className="card narrow">
        <p>Two files for TallyPrime. Try them in a copy of your company first.</p>
        <ol>
          <li>Save the ledgers, and in Tally choose Import, then Masters.</li>
          <li>Save the vouchers, and in Tally choose Import, then Transactions.</li>
        </ol>
        <Problem text={error} />
        <div className="actions"><button disabled={busy} onClick={() => save('masters')}>1. Save ledgers</button>
          <button className="primary" disabled={busy} onClick={() => save('vouchers')}>2. Save vouchers</button></div>
        <p className="quiet">Every bill, return, payment, expense and journal entry of the period is one voucher, with amounts but without stock items. In Tally, enter the closing stock value yourself.</p>
      </div>
    </Page>
  );
}
