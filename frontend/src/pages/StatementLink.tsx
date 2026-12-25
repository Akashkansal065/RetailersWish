// A customer's own account, opened from a link without signing in.
import { useState } from 'react';
import { day, rupees } from '../format';
import { LinkOrder } from './LinkOrder';
import { Qr, upiLink } from '../qr';
import { Loading, Table, useLoad } from '../ui';

interface Entry { at: string; kind: string; amount: number; number: string; document_kind: string | null }
interface Statement { shop: { name: string; phone: string; upi_id: string; link_orders: boolean }; name: string; since: string; opening: number; entries: Entry[]; open: { at: string; number: string | null; due: string | null; left: number }[] }
const NAMES: Record<string, string> = {
  let_go: 'Let go', set_off: 'Set off', opening: 'Opening balance', payment: 'Payment', reversal: 'Payment cancelled', deposit: 'Crate deposit',
  sale: 'Bill', sale_return: 'Return', sale_credit: 'Credit note', sale_debit: 'Debit note',
};

export function StatementPage({ token }: { token: string }) {
  const { data, error } = useLoad<Statement>(`statement-link/${encodeURIComponent(token)}`);
  const [ordering, setOrdering] = useState(false);
  if (!data) return <main className="shop"><Loading error={error} /></main>;
  const { shop } = data;
  document.title = `${data.name}, ${shop.name}`;
  if (ordering) return <LinkOrder token={token} shop={shop} onBack={() => setOrdering(false)} />;
  let running = data.opening;
  const rows = data.entries.map((one) => ({ ...one, balance: (running += one.amount) })).reverse();
  return (
    <main className="shop">
      <header><h1>{shop.name}</h1>{shop.phone && <a href={`tel:${shop.phone.replaceAll(' ', '')}`}>{shop.phone}</a>}</header>
      <h2>Account of {data.name}</h2>
      {shop.link_orders && <p><button className="primary" onClick={() => setOrdering(true)}>Order goods</button></p>}
      <div className="grand"><span>{running < 0 ? 'Paid in advance' : 'To be paid'}</span><strong>{rupees(Math.abs(running))}</strong></div>
      {running > 0 && shop.upi_id && <div className="scan-pay"><Qr text={upiLink(shop.upi_id, shop.name, running, 'Dues')} size="11rem" label="Pay by UPI" /><p>Scan to pay by UPI. The shop adds your payment to this account.</p></div>}
      {data.open.length > 0 && <Table rows={data.open} rowKey={(_, place) => String(place)} columns={[
        { title: 'Not paid yet', get: (row) => row.number ?? 'Earlier dues' }, { title: 'Date', get: (row) => row.at, kind: 'day' }, { title: 'Due on', get: (row) => row.due, kind: 'day' }, { title: 'Left', get: (row) => row.left, kind: 'money' },
      ]} />}
      <Table rows={rows} rowKey={(_, place) => String(place)} empty="Nothing in the last 3 months." columns={[
        { title: 'Date', get: (row) => row.at, kind: 'day' }, { title: 'Entry', get: (row) => `${NAMES[row.document_kind ?? row.kind] ?? ''} ${row.number}` },
        { title: 'Amount', get: (row) => row.amount, kind: 'money' }, { title: 'Balance', get: (row) => row.balance, kind: 'money' },
      ]} />
      <p className="quiet">Balance before {day(data.since)}: {rupees(data.opening)}</p>
      <button className="primary" onClick={() => window.print()}>Print or save as PDF</button>
    </main>
  );
}
