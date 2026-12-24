// A bill that a customer opens from a link, without signing in.
import type { Business, Document } from '../api';
import { METHODS, packs, percent, rupees, when } from '../format';
import { printDocument } from '../printing';
import { Loading, Table, useLoad } from '../ui';

export function BillPage({ token }: { token: string }) {
  const { data, error } = useLoad<{ bill: Document; shop: Business }>(`bill-link/${encodeURIComponent(token)}`);
  if (!data) return <main className="shop"><Loading error={error} /></main>;
  const { bill, shop } = data;
  document.title = `${bill.number}, ${shop.name}`;
  const paid = bill.payments.reduce((all, one) => all + one.amount, bill.advance ?? 0);
  return (
    <main className="shop">
      <header><h1>{shop.name}</h1>{shop.phone && <a href={`tel:${shop.phone.replaceAll(' ', '')}`}>{shop.phone}</a>}</header>
      <p>{bill.store_address}{shop.gstin && <small className="block">GSTIN {shop.gstin}</small>}</p>
      <h2>Bill {bill.number}</h2><p>{when(bill.at)}{bill.party_name && `, for ${bill.party_name}`}</p>
      <Table rows={bill.lines} rowKey={(line) => String(line.line)} columns={[
        { title: 'Item', get: (line) => line.name }, { title: 'Quantity', get: (line) => line.qty, kind: 'qty', show: (line) => packs(line.qty, 1, line.unit) },
        { title: 'Price', get: (line) => line.price, kind: 'money' }, { title: 'GST', get: (line) => line.gst_bp, kind: 'rate', show: (line) => percent(line.gst_bp) }, { title: 'Amount', get: (line) => line.total, kind: 'money' },
      ]} />
      <dl className="totals">
        {bill.discount > 0 && <><dt>You saved</dt><dd>{rupees(bill.discount)}</dd></>}
        <dt>GST included</dt><dd>{rupees(bill.lines.reduce((all, line) => all + line.cgst + line.sgst + line.igst, 0))}</dd>
        <dt><b>Total</b></dt><dd><b>{rupees(bill.total)}</b></dd>
        {bill.payments.map((one, place) => <Pair key={place} label={METHODS[one.method]} amount={one.amount} />)}
        {paid < bill.total && <Pair label="To be paid" amount={bill.total - paid} />}
      </dl>
      <button className="primary" onClick={() => printDocument(bill, { business: shop, store: { name: bill.store, address: bill.store_address, drug_licence: bill.drug_licence, pharmacist: bill.pharmacist, fssai: bill.fssai } }, 'A4')}>Print or save as PDF</button>
      {shop.bill_footer && <p>{shop.bill_footer}</p>}
      {shop.code && <p><a href={`#/privacy/${shop.code}`}>Privacy notice</a></p>}
    </main>
  );
}
const Pair = ({ label, amount }: { label: string; amount: number }) => <><dt>{label}</dt><dd>{rupees(amount)}</dd></>;
