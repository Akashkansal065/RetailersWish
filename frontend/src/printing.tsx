// Printed bills, credit notes and barcode labels.
import { useEffect, useState, type ReactNode } from 'react';
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { get, post, type Business, type Document, type Me } from './api';
import { bars } from './barcode';
import { NO_DEVICES, printReceipt, printsDirect, useThese, type Devices } from './devices';
import { read, write, type CounterData, type StoredBill } from './device';
import { day, METHODS, monthOf, packs, percent, quantity, rupees, STATES, when } from './format';
import { Qr, upiLink } from './qr';
import type { Entry } from './pages/Medical';
import { inside, sum, times } from './taxes';

// ---- Sending something to the printer ----

const root = createRoot(document.getElementById('print')!);
const pageRule = document.head.appendChild(document.createElement('style'));

/** Prints the content on pages of this size in millimetres. No height means a till roll. */
export function printOn(content: ReactNode, width: number, height?: number) {
  const box = document.getElementById('print')!;
  box.style.width = `${width}mm`;
  flushSync(() => root.render(content));
  const roll = Math.ceil((box.getBoundingClientRect().height * 25.4) / 96) + 2;
  const inWindow = () => {
    pageRule.textContent = `@page { size: ${width}mm ${height ?? roll}mm; margin: 0 }`;
    window.print();
  };
  const receipt = height ? null : box.querySelector('.receipt');
  // When the printer does not answer, the print window is still there.
  if (receipt && printsDirect()) printReceipt(receipt, width).catch(inWindow); else inWindow();
}

// ---- This device's printers ----

export interface Printers extends Devices { paper: '80' | '58' | 'A4'; auto: boolean; label: string }
const DEFAULTS: Printers = { ...NO_DEVICES, paper: '80', auto: true, label: 'roll-50x25' };

export function usePrinters(): [Printers, (change: Partial<Printers>) => void] {
  const [printers, set] = useState(DEFAULTS);
  useEffect(() => { void read<Printers>('printers').then((saved) => saved && set({ ...DEFAULTS, ...saved })); }, []);
  return [printers, (change) => {
    const next = { ...printers, ...change };
    set(next);
    useThese(next);
    void write('printers', next);
  }];
}

// ---- Bills ----

/** Where the buyer can read what the shop does with their data. */
const NoticeLine = ({ business }: { business: Business }) => (business.privacy && business.code
  ? <p className="footer">Your personal data: {location.host}/#/privacy/{business.code}</p> : null);

export interface Shop { business: Business; store: { name: string; address: string; drug_licence?: string; pharmacist?: string; fssai?: string } }
type Printable = Pick<Document, 'kind' | 'number' | 'at' | 'made_by' | 'party_name' | 'party_gstin' | 'place'
  | 'gst_scheme' | 'original_number' | 'round_off' | 'total' | 'note'>
  & Pick<Partial<Document>, 'party_ref' | 'rx' | 'due' | 'drug_licence' | 'pharmacist' | 'fssai' | 'party_address' | 'party_licence'>
  & { payments: Document['payments']; offers?: Document['offers']; points?: number;
    advance?: number; delivery_address?: string | null; delivery?: { address: string } | null; heading?: string; until?: string;
    codes?: Document['codes'];
    lines: Omit<Document['lines'][number], 'line' | 'returned' | 'item_id'>[] };

export function fromCounter({ bill, cashier, earned, print }: StoredBill): Printable {
  return {
    ...bill, due: print?.due, party_address: print?.address, party_licence: print?.licence, points: earned, payments: [...bill.payments, ...(bill.credits ?? []).map((one) => ({ ...one, method: 'credit' })),
      ...(bill.points ? [{ method: 'points', amount: bill.points.amount }] : [])], kind: 'sale', made_by: cashier, original_number: null,
    lines: bill.lines.map((line, place) => {
      const total = times(line.price, line.qty) - line.discount;
      return { ...line, ...print?.goods[place], ...inside(total, line.gst_bp, bill.interstate), total };
    }),
  };
}

/** The shop's name, and the address of the store that made this document. */
export async function shopDetails(me: Me, doc: Pick<Document, 'store' | 'store_address' | 'own_gstin'>): Promise<Shop> {
  try {
    const business = await get<Business>('business');
    return { business: { ...business, gstin: doc.own_gstin ?? business.gstin }, store: { name: doc.store, address: doc.store_address } };
  } catch (error) {
    const saved = await read<CounterData>(`data:${me.business_id}`);
    if (saved) return saved;
    throw error;
  }
}

function titleOf(doc: Printable): string {
  if (doc.heading) return doc.heading;
  if (doc.kind === 'sale_return' || doc.kind === 'sale_credit') return 'Credit Note';
  if (doc.kind !== 'sale') return 'Debit Note';
  if (doc.gst_scheme === 'unregistered') return 'Bill';
  if (doc.gst_scheme === 'composition' || doc.lines.every((line) => !line.gst_bp)) return 'Bill of Supply';
  return 'Tax Invoice';
}

function byRate(doc: Printable) {
  const rates = [...new Set(doc.lines.map((line) => line.gst_bp))].sort((a, b) => a - b);
  return rates.map((rate) => {
    const lines = doc.lines.filter((line) => line.gst_bp === rate);
    const add = (part: 'taxable' | 'cgst' | 'sgst' | 'igst') => sum(lines.map((line) => line[part]));
    return { rate, taxable: add('taxable'), cgst: add('cgst'), sgst: add('sgst'), igst: add('igst') };
  });
}

const money = (paise: number) => (paise / 100).toLocaleString('en-IN', { minimumFractionDigits: 2 });

function Head({ doc, shop }: { doc: Printable; shop: Shop }) {
  const licence = doc.drug_licence ?? shop.store.drug_licence, fssai = doc.fssai ?? shop.store.fssai;
  return (
    <>
      <h1>{shop.business.name}</h1>
      <p className="address">{shop.store.address}</p>
      {shop.business.phone && <p>Phone {shop.business.phone}</p>}
      {shop.business.gstin && <p>GSTIN {shop.business.gstin}</p>}
      {licence && <p>Drug licence {licence}</p>}
      {fssai && <p>FSSAI {fssai}</p>}
      <h2>{titleOf(doc)}</h2>
      {doc.gst_scheme === 'composition' && <p>Composition taxable person, not eligible to collect tax on supplies</p>}
    </>
  );
}

function Totals({ doc }: { doc: Printable }) {
  const interstate = doc.lines.some((line) => line.igst);
  const discount = sum(doc.lines.map((line) => line.discount));
  const paid = sum(doc.payments.map((payment) => payment.amount));
  const refund = doc.kind !== 'sale' && doc.kind !== 'sale_debit';
  return (
    <>
      <table className="sums"><tbody>
        {doc.offers?.map((offer, place) => <tr key={`offer${place}`}><td>{offer.name}</td><td>{money(offer.amount)}</td></tr>)}
        {discount > 0 && <tr><td>{doc.offers?.length ? 'You saved' : 'Discount given'}</td><td>{money(discount)}</td></tr>}
        {doc.round_off !== 0 && <tr><td>Round off</td><td>{money(doc.round_off)}</td></tr>}
        <tr className="grand"><td>Total</td><td>{rupees(doc.total)}</td></tr>
        {doc.payments.map((payment, place) => (
          <tr key={place}><td>{refund ? 'Refunded by' : 'Paid by'} {METHODS[payment.method].toLowerCase().replace('upi', 'UPI')}</td><td>{money(payment.amount)}</td></tr>
        ))}
        {Boolean(doc.advance) && <tr><td>Paid in advance</td><td>{money(doc.advance!)}</td></tr>}
        {!(doc.heading && !doc.advance) && paid + (doc.advance ?? 0) < doc.total && <tr><td>{refund ? 'Taken off dues' : 'Balance due'}</td><td>{money(doc.total - paid - (doc.advance ?? 0))}</td></tr>}
      </tbody></table>
      {doc.gst_scheme === 'regular' && (
        <table className="taxes">
          <thead><tr><th>GST</th><th>Taxable</th>{interstate ? <th>IGST</th> : <><th>CGST</th><th>SGST</th></>}</tr></thead>
          <tbody>{byRate(doc).map((row) => (
            <tr key={row.rate}><td>{percent(row.rate)}</td><td>{money(row.taxable)}</td>
              {interstate ? <td>{money(row.igst)}</td> : <><td>{money(row.cgst)}</td><td>{money(row.sgst)}</td></>}</tr>
          ))}</tbody>
        </table>
      )}
    </>
  );
}

const Details = ({ doc }: { doc: Printable }) => {
  // Other businesses need their address and licence on the bill.
  const trade = Boolean(doc.party_gstin || doc.party_licence || doc.due);
  return <div className="details">
    <p>No. <b>{doc.number}</b></p>
    <p>{when(doc.at)}</p>
    {doc.original_number && <p>Against {doc.original_number}</p>}
    {doc.party_name && <p>To: <b>{doc.party_name}</b></p>}
    {trade && doc.party_address && <p className="address">{doc.party_address}</p>}
    {doc.party_gstin && <p>GSTIN {doc.party_gstin}</p>}{doc.party_ref && <p>Your order {doc.party_ref}</p>}
    {trade && doc.party_licence && <p>Drug licence {doc.party_licence}</p>}
    {doc.due && <p>Pay by <b>{day(doc.due)}</b></p>}
    {doc.rx && <p>Patient: <b>{doc.rx.patient}</b> {doc.rx.patient_address}</p>}
    {doc.rx && <p>Doctor: <b>{doc.rx.doctor}</b> {[doc.rx.doctor_reg && `Reg. ${doc.rx.doctor_reg}`, doc.rx.doctor_address].filter(Boolean).join(', ')}</p>}
    {doc.place && <p>Place of supply: {doc.place} {STATES[doc.place]}</p>}
    {doc.until && <p>{doc.until}</p>}
    {(doc.delivery_address ?? doc.delivery?.address) && <p>Deliver to: {doc.delivery_address ?? doc.delivery!.address}</p>}
    {doc.made_by && <p>By {doc.made_by}</p>}
  </div>;
};

const Bars = ({ code }: { code: string }) => {
  const pattern = bars(code)!;
  return (
    <svg className="bars" data-text={code} width={`${pattern.length * 0.25}mm`} height="10mm" viewBox={`0 0 ${pattern.length} 1`} preserveAspectRatio="none" shapeRendering="crispEdges">
      {[...pattern.matchAll(/1+/g)].map((bar) => <rect key={bar.index} x={bar.index} width={bar[0].length} height={1} />)}
    </svg>
  );
};

/** Codes for others to scan: the government's for an e-invoice, and one to pay what is due. */
function Scans({ doc, shop }: { doc: Printable; shop: Shop }) {
  const invoice = doc.codes?.find((one) => one.kind === 'einvoice');
  const eway = doc.codes?.find((one) => one.kind === 'eway');
  const due = doc.kind === 'sale' && !doc.heading ? doc.total - (doc.advance ?? 0) - sum(doc.payments.map((one) => one.amount)) : 0;
  return <>
    {invoice && <div className="codes"><p className="irn">IRN {invoice.number}</p>{invoice.ack && <p>Ack. {invoice.ack}{invoice.day && `, ${day(invoice.day)}`}</p>}
      {invoice.qr && <Qr text={invoice.qr} size="42mm" label="E-invoice" />}</div>}
    {eway && <p>E-way bill {eway.number}</p>}
    {due > 0 && shop.business.upi_id && <div className="codes"><p>Scan to pay {rupees(due)} by UPI</p>
      <Qr text={upiLink(shop.business.upi_id, shop.business.name, due, doc.number)} size="30mm" label="Pay by UPI" /></div>}
  </>;
}

/** The bill as a message. */
export const billText = (doc: Printable, business: string, footer = '') => {
  const due = doc.total - (doc.advance ?? 0) - sum(doc.payments.map((one) => one.amount));
  return [
    `${business}: ${titleOf(doc).toLowerCase()} ${doc.number}, ${day(doc.at)}`, '',
    ...doc.lines.map((line) => `${line.name}${line.qty ? ` × ${packs(line.qty, line.pack)}${line.free ? ` and ${packs(line.free, line.pack)} free` : ''}` : ''}: ${rupees(line.total)}`), '',
    `Total ${rupees(doc.total)}`, ...(due > 0 && doc.kind === 'sale' ? [`Still to pay ${rupees(due)}${doc.due ? ` by ${day(doc.due)}` : ''}`] : []), footer || 'Thank you.',
  ].join('\n');
};

/** A bill's number as a barcode finds it again for a return. Store credit has its own code to spend. */
function Codes({ doc, narrow }: { doc: Printable; narrow: boolean }) {
  if (doc.heading) return null;
  const credit = doc.kind.startsWith('sale_') && doc.payments.find((payment) => payment.code);
  if (credit) {
    return <div className="codes"><p>Store credit {rupees(credit.amount)}. Show this code to spend what is left.</p><Bars code={credit.code!} /><p>{credit.code}</p></div>;
  }
  return doc.kind === 'sale' && !narrow ? <div className="codes"><Bars code={doc.number} /></div> : null;
}

/** The text of a bill with a link to it. Without internet the text alone has to do. */
export async function billMessage(id: string, text: string): Promise<string> {
  try {
    const { token } = await post<{ token: string }>(`bills/${id}/link`);
    return `${text}\n\n${location.origin}/#/bill/${token}`;
  } catch { return text; }
}

export interface Voucher {
  id: string; code: string; kind: 'credit' | 'gift'; party_name: string; expires: string | null; at: string; by: string; amount: number;
  balance: number; cancelled: boolean; number: string | null;
}

export function printVoucher(voucher: Voucher, name: string, paper: Printers['paper']) {
  const width = paper === 'A4' ? 80 : Number(paper);
  printOn(
    <div className={`receipt ${paper === '58' ? 'narrow' : ''}`}>
      <h1>{name}</h1>
      <h2>{voucher.kind === 'gift' ? 'Gift Voucher' : 'Store Credit'}</h2>
      <p className="worth">{rupees(voucher.balance)}</p>
      {voucher.party_name && <p>For {voucher.party_name}</p>}
      <div className="codes"><Bars code={voucher.code} /><p>{voucher.code}</p></div>
      <p>{voucher.expires ? `Use it before ${voucher.expires.split('-').reverse().join('-')}.` : 'It does not expire.'} It can be spent in parts.</p>
    </div>, width);
}

/** Under an item's name: its serial numbers, and how long the warranty lasts. */
const Pieces = ({ line, batch = true }: { line: Printable['lines'][number]; batch?: boolean }) => <>
  {batch && line.batches?.map((one) => <small key={one.number}> {[line.brand, `Batch ${one.number}`, one.expires && `Exp ${monthOf(one.expires)}`,
    one.mrp != null && `MRP ${money(one.mrp)}`, line.schedule && `Sch. ${line.schedule}`].filter(Boolean).join(', ')}</small>)}
  {line.serials?.length || line.warranty ? <small> {line.serials?.length ? `Serial no. ${line.serials.join(', ')}.` : ''} {line.warranty && `Warranty until ${day(line.warranty)}`}</small> : null}
</>;

const Pharmacist = ({ doc, shop }: { doc: Printable; shop: Shop }) => {
  const name = doc.pharmacist ?? shop.store.pharmacist;
  return name && doc.lines.some((line) => line.schedule) ? <p className="sign"><br />Pharmacist: {name}</p> : null;
};

function Receipt({ doc, shop, narrow }: { doc: Printable; shop: Shop; narrow: boolean }) {
  return (
    <div className={`receipt ${narrow ? 'narrow' : ''}`}>
      <Head doc={doc} shop={shop} />
      <Details doc={doc} />
      <table className="lines">
        <thead><tr><th>Item</th><th>Qty × rate</th><th>Amount</th></tr></thead>
        <tbody>{doc.lines.map((line, place) => (
          <tr key={place}>
            <td>{line.name}{doc.gst_scheme !== 'unregistered' && line.hsn && <small> HSN {line.hsn}</small>}<Pieces line={line} /></td>
            <td>{line.qty > 0 ? `${packs(line.qty, line.pack)} × ${money(line.price)}` : 'Price change'}{Boolean(line.free) && <small> + {packs(line.free, line.pack)} free</small>}{line.discount > 0 && <small> less {money(line.discount)}</small>}</td>
            <td>{money(line.total)}</td>
          </tr>
        ))}</tbody>
      </table>
      <Totals doc={doc} />
      {doc.note && <p style={{ whiteSpace: 'pre-line' }}>{doc.note}</p>}
      {doc.points ? <p>Points earned: {doc.points}</p> : null}
      <Pharmacist doc={doc} shop={shop} />
      <Scans doc={doc} shop={shop} />
      <Codes doc={doc} narrow={narrow} />
      <NoticeLine business={shop.business} />
      <p className="footer">{shop.business.bill_footer || 'Thank you. Please visit again.'}</p>
    </div>
  );
}

function Sheet({ doc, shop }: { doc: Printable; shop: Shop }) {
  const taxed = doc.gst_scheme === 'regular';
  const batches = doc.lines.some((line) => line.batches?.length), free = doc.lines.some((line) => line.free);
  const net = taxed && Boolean(shop.business.distributor); // Dealers compare rates before GST.
  return (
    <div className={`sheet ${batches || free || net ? 'full' : ''}`}>
      <Head doc={doc} shop={shop} />
      <Details doc={doc} />
      <table className="lines">
        <thead><tr><th>#</th><th>Item</th><th>HSN</th>{batches && <><th>Batch</th><th>Exp</th><th>MRP</th></>}<th>Qty</th>{free && <th>Free</th>}<th>Rate</th><th>Discount</th>{net && <th>Net rate before GST</th>}
          {taxed && <><th>Taxable</th><th>GST</th><th>Tax</th></>}<th>Amount</th></tr></thead>
        <tbody>{doc.lines.map((line, place) => (
          <tr key={place}>
            <td>{place + 1}</td><td>{line.name}<small> {batches && [line.brand, line.schedule && `Sch. ${line.schedule}`].filter(Boolean).join(', ')}</small><Pieces line={line} batch={false} /></td><td>{line.hsn}</td>
            {batches && <>{(['number', 'expires', 'mrp'] as const).map((key) => <td key={key}>{line.batches?.map((one) => <div key={one.number}>{key === 'number'
              ? line.batches!.length > 1 ? `${one.number} (${packs(one.qty, line.pack)})` : one.number : key === 'expires' ? one.expires && monthOf(one.expires) : one.mrp != null && money(one.mrp)}</div>)}</td>)}</>}
            <td>{line.qty > 0 ? `${packs(line.qty, line.pack, line.unit)}` : 'Price change'}</td>{free && <td>{line.free ? packs(line.free, line.pack) : ''}</td>}
            <td>{line.qty > 0 && money(line.price)}</td><td>{line.discount ? money(line.discount) : ''}</td>{net && <td>{line.qty > 0 && money(Math.round((line.taxable * 1000) / line.qty))}</td>}
            {taxed && <><td>{money(line.taxable)}</td><td>{percent(line.gst_bp)}</td><td>{money(line.cgst + line.sgst + line.igst)}</td></>}
            <td>{money(line.total)}</td>
          </tr>
        ))}</tbody>
      </table>
      <Totals doc={doc} />
      {doc.note && <p style={{ whiteSpace: 'pre-line' }}>{doc.note}</p>}
      {doc.points ? <p>Points earned: {doc.points}</p> : null}
      <Pharmacist doc={doc} shop={shop} />
      <Scans doc={doc} shop={shop} />
      <Codes doc={doc} narrow={false} />
      <NoticeLine business={shop.business} />
      <p className="footer">{shop.business.bill_footer}</p>
      <p className="sign">For {shop.business.name}<br /><br /><br />Authorised signatory</p>
    </div>
  );
}

export function printDocument(doc: Printable, shop: Shop, paper: Printers['paper']) {
  if (paper === 'A4') printOn(<Sheet doc={doc} shop={shop} />, 210, 297);
  else printOn(<Receipt doc={doc} shop={shop} narrow={paper === '58'} />, Number(paper));
}

// ---- Delivery challan for a transfer ----

export interface Transfer {
  id: string; number: string; at: string; note: string; from_store: string; to_store: string; from_name: string; to_name: string;
  sent_by: string; ended_at: string | null; ended_by: string | null; ended_note: string | null;
  state: 'on_the_way' | 'received' | 'cancelled'; missing: number;
  gstin: string | null; to_gstin: string | null; // Only when the two stores have different ones. Then it is an invoice with GST.
}
export interface TransferLine { line: number; item_id: string; name: string; hsn: string; unit: string; qty: number; received: number | null; cost?: number | null; gst_bp?: number; taxable?: number; cgst?: number; sgst?: number; igst?: number }

export function printTransfer(doc: Transfer & { lines: TransferLine[]; codes: Document['codes'] }, business: Business, addresses: Record<string, string>) {
  if (doc.gstin) return printTransferInvoice(doc, business, addresses);
  const priced = doc.lines.every((line) => line.cost != null);
  const place = (title: string, name: string, id: string) => <p>{title}: <b>{name}</b> {addresses[id]}</p>;
  printOn(
    <div className="sheet">
      <h1>{business.name}</h1>
      {business.gstin && <p>GSTIN {business.gstin}</p>}
      <h2>Delivery Challan</h2>
      <p>Stock transfer between our own stores. Not a sale.</p>
      <div className="details">
        <p>No. <b>{doc.number}</b></p><p>{when(doc.at)}</p>
        {place('From', doc.from_name, doc.from_store)}{place('To', doc.to_name, doc.to_store)}
      </div>
      <table className="lines">
        <thead><tr><th>#</th><th>Item</th><th>HSN</th><th>Qty</th>{priced && <><th>Rate</th><th>Value</th></>}</tr></thead>
        <tbody>{doc.lines.map((line) => (
          <tr key={line.line}><td>{line.line}</td><td>{line.name}</td><td>{line.hsn}</td><td>{quantity(line.qty)} {line.unit}</td>
            {priced && <><td>{money(line.cost!)}</td><td>{money(times(line.cost!, line.qty))}</td></>}</tr>
        ))}</tbody>
      </table>
      {priced && <table className="sums"><tbody><tr className="grand"><td>Total value</td>
        <td>{rupees(sum(doc.lines.map((line) => times(line.cost!, line.qty))))}</td></tr></tbody></table>}
      {doc.note && <p>{doc.note}</p>}
      <p className="sign">Sent by {doc.sent_by}<br /><br /><br />Received by</p>
    </div>, 210, 297);
}

/** Goods for a store with another GSTIN, which is a sale for the GST law. */
function printTransferInvoice(doc: Transfer & { lines: TransferLine[]; codes: Document['codes'] }, business: Business, addresses: Record<string, string>) {
  const total = (part: 'taxable' | 'cgst' | 'sgst' | 'igst') => sum(doc.lines.map((line) => line[part] ?? 0));
  const invoice = doc.codes.find((one) => one.kind === 'einvoice');
  const party = (title: string, name: string, id: string, gstin: string) => <p>{title}: <b>{business.name}, {name}</b> {addresses[id]}<br />GSTIN {gstin}</p>;
  printOn(
    <div className="sheet">
      <h1>{business.name}</h1>
      <h2>{doc.lines.some((line) => line.gst_bp) ? 'Tax Invoice' : 'Bill of Supply'}</h2>
      <p>Goods for our own store under another GSTIN</p>
      <div className="details">
        <p>No. <b>{doc.number}</b></p><p>{when(doc.at)}</p>
        {party('From', doc.from_name, doc.from_store, doc.gstin!)}{party('To', doc.to_name, doc.to_store, doc.to_gstin!)}
        <p>Place of supply: {STATES[doc.to_gstin!.slice(0, 2)]} ({doc.to_gstin!.slice(0, 2)})</p>
      </div>
      <table className="lines">
        <thead><tr><th>#</th><th>Item</th><th>HSN</th><th>Qty</th><th>Rate</th><th>Value</th><th>GST %</th><th>GST</th></tr></thead>
        <tbody>{doc.lines.map((line) => (
          <tr key={line.line}><td>{line.line}</td><td>{line.name}</td><td>{line.hsn}</td><td>{quantity(line.qty)} {line.unit}</td><td>{money(line.cost!)}</td>
            <td>{money(line.taxable!)}</td><td>{line.gst_bp! / 100}</td><td>{money(line.cgst! + line.sgst! + line.igst!)}</td></tr>
        ))}</tbody>
      </table>
      <table className="sums"><tbody><tr><td>Taxable value</td><td>{money(total('taxable'))}</td></tr>
        {(['cgst', 'sgst', 'igst'] as const).map((part) => total(part) > 0 && <tr key={part}><td>{part.toUpperCase()}</td><td>{money(total(part))}</td></tr>)}
        <tr className="grand"><td>Total</td><td>{rupees(total('taxable') + total('cgst') + total('sgst') + total('igst'))}</td></tr></tbody></table>
      {invoice && <div className="codes"><p className="irn">IRN {invoice.number}</p>{invoice.ack && <p>Ack. {invoice.ack}{invoice.day && `, ${day(invoice.day)}`}</p>}{invoice.qr && <Qr text={invoice.qr} size="42mm" label="E-invoice" />}</div>}
      <p>Tax is payable on reverse charge: no</p>
      {doc.note && <p>{doc.note}</p>}
      <p className="sign">For {business.name}<br /><br /><br />Authorised signatory</p>
    </div>, 210, 297);
}

// ---- The shop's own invoice for a purchase under reverse charge ----

export function printOwnInvoice(one: { own_number: string; own_gstin?: string | null; supplier?: string | null; bill_number?: string | null; bill_day?: string | null; category: string; note: string; gst_bp?: number | null; taxable: number | null; cgst: number | null; sgst: number | null; igst: number | null }, business: Business) {
  const tax = (one.cgst ?? 0) + (one.sgst ?? 0) + (one.igst ?? 0);
  printOn(
    <div className="sheet">
      <h1>{business.name}</h1><p>GSTIN {one.own_gstin ?? business.gstin}</p>
      <h2>Invoice to ourselves (reverse charge)</h2>
      <div className="details"><p>No. <b>{one.own_number}</b></p><p>{one.bill_day && day(one.bill_day)}</p><p>Supplier without GSTIN: <b>{one.supplier}</b></p><p>Supplier&apos;s bill {one.bill_number}</p></div>
      <table className="lines"><thead><tr><th>What</th><th>Value</th><th>GST %</th><th>GST</th></tr></thead>
        <tbody><tr><td>{one.category}{one.note && `, ${one.note}`}</td><td>{money(one.taxable ?? 0)}</td><td>{(one.gst_bp ?? 0) / 100}</td><td>{money(tax)}</td></tr></tbody></table>
      <table className="sums"><tbody>{Boolean(one.cgst) && <tr><td>CGST</td><td>{money(one.cgst!)}</td></tr>}{Boolean(one.sgst) && <tr><td>SGST</td><td>{money(one.sgst!)}</td></tr>}{Boolean(one.igst) && <tr><td>IGST</td><td>{money(one.igst!)}</td></tr>}
        <tr className="grand"><td>Total</td><td>{rupees((one.taxable ?? 0) + tax)}</td></tr></tbody></table>
      <p>Tax is payable on reverse charge: yes</p>
      <p className="sign">For {business.name}<br /><br /><br />Authorised signatory</p>
    </div>, 210, 297);
}

// ---- Payslips ----

export interface Payslip {
  id: string; number: string; month: string; note: string; name: string; title: string; joined: string; store: string; store_address: string;
  pay_type: 'monthly' | 'daily' | null; rate: number | null; days: Record<string, number>; half_days: number; overtime_minutes: number;
  extra_halves: number; late: number; late_halves: number; extras: { note: string; amount: number }[];
  salary: number; overtime: number; commission: number; bonus: number; deduction: number; gross: number;
  pf: number; esi: number; ptax: number; tds: number; employer_pf: number; employer_esi: number; recovered: number; net: number;
}

export function printPayslip(slip: Payslip, business: string) {
  const [year, month] = slip.month.split('-').map(Number);
  const name = new Date(Date.UTC(year, month - 1)).toLocaleDateString('en-IN', { month: 'long', year: 'numeric', timeZone: 'UTC' });
  const earned: [string, number][] = [['Salary', slip.salary], ['Overtime', slip.overtime], ['Commission', slip.commission], ['Bonus', slip.bonus]];
  const off: [string, number][] = [['PF', slip.pf], ['ESI', slip.esi], ['Professional tax', slip.ptax], ['Income tax (TDS)', slip.tds], ['Advance taken back', slip.recovered], ['Other', slip.deduction]];
  const left = earned.filter(([, amount]) => amount), right = off.filter(([, amount]) => amount);
  printOn(
    <div className="sheet payslip">
      <h1>{business}</h1>
      <p>{slip.store_address || (slip.store !== business && slip.store)}</p>
      <h2>Payslip for {name}</h2>
      <div className="details">
        <p>Name: <b>{slip.name}</b></p>{slip.title && <p>Work: {slip.title}</p>}<p>Joined: {day(slip.joined)}</p>
        <p>No. {slip.number}</p><p>Days paid: <b>{slip.half_days / 2}</b></p>
        <p>Absent: {slip.days.absent}, half days: {slip.days.half}, paid leave: {slip.days.leave + (slip.days.half_leave ?? 0) / 2}</p>
        {slip.extra_halves > 0 && <p>Paid on top for work on days off: {slip.extra_halves / 2}</p>}{slip.late_halves > 0 && <p>Late {slip.late} times, days taken off: {slip.late_halves / 2}</p>}
      </div>
      <table className="lines">
        <thead><tr><th>Earned</th><th>Amount</th><th>Taken off</th><th>Amount</th></tr></thead>
        <tbody>{Array.from({ length: Math.max(left.length, right.length, 1) }, (_, place) => (
          <tr key={place}>{[left[place], right[place]].flatMap((one, side) => [
            <td key={`${side}n`}>{one?.[0]}</td>, <td key={side}>{one && money(one[1])}</td>])}</tr>
        ))}</tbody>
        <tfoot><tr><td><b>Total</b></td><td><b>{money(sum(left.map(([, amount]) => amount)))}</b></td>
          <td><b>Total</b></td><td><b>{money(sum(right.map(([, amount]) => amount)))}</b></td></tr></tfoot>
      </table>
      <table className="sums"><tbody><tr className="grand"><td>To pay</td><td>{rupees(slip.net)}</td></tr></tbody></table>
      {slip.employer_pf + slip.employer_esi > 0 && <p>Paid by the shop on top: {[slip.employer_pf && `PF ${rupees(slip.employer_pf)}`, slip.employer_esi && `ESI ${rupees(slip.employer_esi)}`].filter(Boolean).join(', ')}</p>}
      {slip.extras.length > 0 && <p>{slip.extras.map((one) => `${one.note}: ${rupees(one.amount)}`).join(', ')}</p>}
      {slip.note && <p>{slip.note}</p>}
      <p className="sign">Signature</p>
    </div>, 210, 297);
}

// ---- Purchase orders ----

export interface Order {
  id: string; number: string; at: string; expected: string | null; note: string; supplier_id: string; supplier: string; store: string;
  made_by: string; total: number | null; state: 'open' | 'partly' | 'received' | 'closed';
}
export interface WholeOrder extends Order {
  phone: string; gstin: string | null; own_gstin: string | null; address: string; store_address: string;
  lines: { line: number; item_id: string; name: string; unit: string; gst_bp: number; qty: number; price: number | null; received: number }[];
  purchases: { id: string; number: string; at: string; total: number; supplier_ref: string }[];
}

export function printOrder(order: WholeOrder, business: Business) {
  const priced = order.lines.some((line) => line.price != null);
  printOn(
    <div className="sheet">
      <h1>{business.name}</h1>
      <p className="address">{order.store_address}</p>
      {business.phone && <p>Phone {business.phone}</p>}
      {order.own_gstin && <p>GSTIN {order.own_gstin}</p>}
      <h2>Purchase Order</h2>
      <div className="details">
        <p>No. <b>{order.number}</b></p><p>{when(order.at)}</p>
        <p>To: <b>{order.supplier}</b> {order.address}</p>
        {order.gstin && <p>GSTIN {order.gstin}</p>}
        {order.expected && <p>Needed by {day(order.expected)}</p>}
      </div>
      <table className="lines">
        <thead><tr><th>#</th><th>Item</th><th>Qty</th>{priced && <><th>Rate before GST</th><th>Amount</th></>}</tr></thead>
        <tbody>{order.lines.map((line) => (
          <tr key={line.line}><td>{line.line}</td><td>{line.name}</td><td>{quantity(line.qty)} {line.unit}</td>
            {priced && <><td>{line.price != null && money(line.price)}</td><td>{line.price != null && money(times(line.price, line.qty))}</td></>}</tr>
        ))}</tbody>
      </table>
      {priced && <table className="sums"><tbody><tr className="grand"><td>Total before GST</td><td>{rupees(order.total ?? 0)}</td></tr></tbody></table>}
      {order.note && <p>{order.note}</p>}
      {business.order_terms && <p style={{ whiteSpace: 'pre-line' }}>{business.order_terms}</p>}
      <p className="sign">For {business.name}<br /><br /><br />Authorised signatory</p>
    </div>, 210, 297);
}

/** The order as a message. */
export const orderText = (order: WholeOrder, business: string) => [
  `Order ${order.number} from ${business}`, ...(order.expected ? [`Needed by ${day(order.expected)}`] : []), '',
  ...order.lines.map((line) => `${line.line}. ${line.name}: ${quantity(line.qty)} ${line.unit}`), ...(order.note ? ['', order.note] : []),
].join('\n');

// ---- Quotations and customer orders ----

export interface SaleOrder {
  id: string; kind: 'quote' | 'order'; number: string; at: string; party_id: string | null; party_name: string; phone: string; due: string | null;
  address: string; note: string; total: number; advance: number; salesperson_id: string | null; store: string; made_by: string;
  party_ref: string; state: 'open' | 'partly' | 'billed' | 'closed'; beat: string; hold: boolean; expired: boolean;
}
export interface WholeSaleOrder extends SaleOrder {
  store_address: string; refunded: boolean;
  lines: { line: number; item_id: string; name: string; hsn: string; unit: string; gst_bp: number; qty: number; free: number; price: number; discount: number; billed: number }[];
  bills: { id: string; number: string; at: string; total: number; advance: number }[];
}

export function printSaleOrder(order: WholeSaleOrder, shop: Shop, paper: Printers['paper']) {
  const taxed = shop.business.gst_scheme === 'regular';
  const lines = order.lines.map((line) => {
    const total = times(line.price, line.qty) - line.discount;
    const gst_bp = taxed ? line.gst_bp : 0;
    return { ...line, gst_bp, total, ...inside(total, gst_bp, false) };
  });
  printDocument({
    kind: 'sale', heading: order.kind === 'quote' ? 'Quotation' : 'Order', number: order.number, at: order.at, made_by: order.made_by,
    party_name: order.party_name, party_ref: order.party_ref, party_gstin: null, place: '', gst_scheme: shop.business.gst_scheme, original_number: null,
    until: order.due ? `${order.kind === 'quote' ? 'Valid until' : 'Ready by'} ${day(order.due)}` : undefined, delivery_address: order.address,
    round_off: order.total - sum(lines.map((line) => line.total)), total: order.total, note: [order.note, order.kind === 'quote' && shop.business.quote_terms].filter(Boolean).join('\n'), payments: [], advance: order.advance, lines,
  }, shop, paper);
}

/** The same as a message. */
export const saleOrderText = (order: WholeSaleOrder, business: string) => [
  `${order.kind === 'quote' ? 'Quotation' : 'Order'} ${order.number} from ${business}`, '',
  ...order.lines.map((line) => `${line.line}. ${line.name}: ${quantity(line.qty)} ${line.unit}${line.free ? ` and ${quantity(line.free)} free` : ''}, ${rupees(times(line.price, line.qty) - line.discount)}`), '',
  `Total ${rupees(order.total)}`, ...(order.advance ? [`Advance received ${rupees(order.advance)}`] : []),
  ...(order.due ? [`${order.kind === 'quote' ? 'Valid until' : 'Ready by'} ${day(order.due)}`] : []), ...(order.note ? [order.note] : []),
].join('\n');

// ---- Loading sheets ----

export interface Trip {
  id: string; number: string; at: string; vehicle: string; driver: string; note: string; store: string; store_address: string; made_by: string;
  bills: { id: string; number: string; party_id: string | null; party_name: string; address: string; phone: string; total: number; to_collect: number;
    state: 'waiting' | 'sent' | 'delivered' | 'came_back'; note: string | null }[];
  goods: { name: string; unit: string; rack: string; case_size: number; pack: number; batch: string; qty: number }[];
}
/** "3 cases + 4" for goods that come in cases. */
export const cases = (qty: number, size: number) => {
  const whole = size > 1 ? Math.floor(qty / (size * 1000)) : 0;
  const rest = qty - whole * size * 1000;
  return whole ? `${whole} ${whole === 1 ? 'case' : 'cases'}${rest ? ` + ${quantity(rest)}` : ''}` : '';
};

/** What to put in the vehicle, and then where to take it. */
export function printTrip(trip: Trip, business: string) {
  const racks = trip.goods.some((one) => one.rack), boxes = trip.goods.some((one) => one.case_size > 1), batches = trip.goods.some((one) => one.batch);
  const head = (title: string) => <>
    <h1>{business}</h1><p className="address">{trip.store_address}</p><h2>{title}</h2>
    <div className="details"><p>No. <b>{trip.number}</b></p><p>{when(trip.at)}</p><p>Driver: <b>{trip.driver}</b> {trip.vehicle}</p>{trip.note && <p>{trip.note}</p>}</div></>;
  printOn(<>
    <div className="sheet">
      {head('Loading Sheet')}
      <table className="lines"><thead><tr><th>#</th><th>Item</th>{racks && <th>Rack</th>}{batches && <th>Batch</th>}{boxes && <th>Cases</th>}<th>Qty</th><th>Loaded</th></tr></thead>
        <tbody>{trip.goods.map((one, place) => (
          <tr key={place}><td>{place + 1}</td><td>{one.name}</td>{racks && <td>{one.rack}</td>}{batches && <td>{one.batch}</td>}{boxes && <td>{cases(one.qty, one.case_size)}</td>}
            <td>{packs(one.qty, one.pack, one.unit)}</td><td>☐</td></tr>))}</tbody></table>
      <p className="sign">Loaded by<br /><br /><br />Driver</p>
    </div>
    <div className="sheet next-page">
      {head('Delivery List')}
      <table className="lines"><thead><tr><th>#</th><th>Customer</th><th>Bill</th><th>To collect</th><th>Received</th><th>Signature</th></tr></thead>
        <tbody>{trip.bills.map((one, place) => (
          <tr key={one.id} className="tall"><td>{place + 1}</td><td>{one.party_name}<small> {one.address} {one.phone}</small></td><td>{one.number}</td><td>{money(one.to_collect)}</td><td>________</td><td>________________</td></tr>))}</tbody></table>
      <table className="sums"><tbody><tr className="grand"><td>To collect</td><td>{rupees(sum(trip.bills.map((one) => one.to_collect)))}</td></tr></tbody></table>
    </div></>, 210, 297);
}

// ---- The register of prescription medicines ----

export function printRegister(title: string, period: { start: string; end: string }, rows: Entry[], business: string, store?: { name: string; address: string; drug_licence: string }) {
  printOn(
    <div className="sheet wide">
      <h1>{business}</h1>
      {store && <p className="address">{store.address}</p>}
      {store?.drug_licence && <p>Drug licence {store.drug_licence}</p>}
      <h2>{title}</h2>
      <p>{day(period.start)} to {day(period.end)}</p>
      <table className="lines register"><thead><tr><th>Date and bill</th><th>Patient</th><th>Prescribed by</th><th>Medicine</th><th>Maker</th><th>Batch</th><th>Expiry</th><th>Qty</th></tr></thead>
        <tbody>{rows.map((row) => (
          <tr key={`${row.id}${row.line}`}><td>{day(row.at)}<small> {row.number}</small></td><td>{row.patient || row.party_name}<small> {row.patient_address || (row.licence && `Drug licence ${row.licence}`)}</small></td>
            <td>{row.doctor}<small> {[row.doctor_reg, row.doctor_address].filter(Boolean).join(', ')}</small></td><td>{row.name}</td><td>{row.brand}</td><td>{row.batches}</td>
            <td>{row.expires && monthOf(row.expires)}</td><td>{packs(row.qty, row.pack, row.unit)}{row.returned > 0 && <small> {packs(row.returned, row.pack)} returned</small>}</td></tr>))}</tbody></table>
      <p className="sign"><br /><br />Signature of the registered pharmacist</p>
    </div>, 297, 210);
}

// ---- Barcode labels ----

/** Sizes in millimetres. */
export interface LabelPaper {
  name: string; page: [number, number]; label: [number, number]; across: number; down: number;
  margin: [number, number]; gap: [number, number];
}
export const LABELS: Record<string, LabelPaper> = {
  'roll-50x25': { name: 'Label printer, 50 × 25 mm', page: [50, 25], label: [50, 25], across: 1, down: 1, margin: [0, 0], gap: [0, 0] },
  'roll-38x25x2': { name: 'Label printer, 38 × 25 mm, two across', page: [78, 25], label: [38, 25], across: 2, down: 1, margin: [0, 0], gap: [2, 0] },
  'roll-50x25x2': { name: 'Label printer, 50 × 25 mm, two across', page: [102, 25], label: [50, 25], across: 2, down: 1, margin: [0, 0], gap: [2, 0] },
  'roll-100x50': { name: 'Label printer, 100 × 50 mm', page: [100, 50], label: [100, 50], across: 1, down: 1, margin: [0, 0], gap: [0, 0] },
  'a4-65': { name: 'A4 sheet, 65 labels (38.1 × 21.2 mm)', page: [210, 297], label: [38.1, 21.2], across: 5, down: 13, margin: [4.75, 10.7], gap: [2.5, 0] },
  'a4-40': { name: 'A4 sheet, 40 labels (48.5 × 25.4 mm)', page: [210, 297], label: [48.5, 25.4], across: 4, down: 10, margin: [8, 21.5], gap: [0, 0] },
  'a4-24': { name: 'A4 sheet, 24 labels (64 × 34 mm)', page: [210, 297], label: [64, 34], across: 3, down: 8, margin: [6.5, 12.5], gap: [2.5, 0] },
};

export interface LabelItem { id: string; name: string; barcode: string | null; price: number; mrp: number | null }
export interface LabelOptions { shop: string; showMrp: boolean; showPrice: boolean }

// Bars that are a whole number of printer dots wide print sharp. Label printers have
// 8 dots in a millimetre, and the office printers used for A4 sheets have 600 in an inch.
const dotOf = (paper: LabelPaper) => (paper.down > 1 ? 25.4 / 600 : 0.125);
const THINNEST = 0.249, WIDEST = 0.5; // Common scanners read bars from about 0.25 mm.
const QUIET = 20; // blank modules the scanner needs around the bars, both sides together

/** The width of one bar module in millimetres, or null when the code cannot fit. */
export function barWidth(code: string, paper: LabelPaper): number | null {
  const pattern = bars(code);
  if (!pattern) return null;
  const dot = dotOf(paper);
  const width = Math.floor(Math.min(WIDEST, (paper.label[0] - 1) / (pattern.length + QUIET)) / dot) * dot;
  return width >= THINNEST ? width : null;
}

export function Barcode({ code, paper, height }: { code: string; paper: LabelPaper; height: number }) {
  const module = barWidth(code, paper);
  if (!module) return null;
  const pattern = bars(code)!;
  return (
    <svg width={`${pattern.length * module}mm`} height={`${height}mm`} viewBox={`0 0 ${pattern.length} 1`}
      preserveAspectRatio="none" shapeRendering="crispEdges" role="img" aria-label={code}>
      {[...pattern.matchAll(/1+/g)].map((bar) => (
        <rect key={bar.index} x={bar.index} width={bar[0].length} height={1} />
      ))}
    </svg>
  );
}

export function Label({ item, paper, options }: { item: LabelItem; paper: LabelPaper; options: LabelOptions }) {
  const [width, height] = paper.label;
  const text = Math.min(height / 9.5, width / 14); // mm
  return (
    <div className="label" style={{ width: `${width}mm`, height: `${height}mm`, fontSize: `${text}mm` }}>
      {options.shop && <b className="one-line">{options.shop}</b>}
      <span className="one-line">{item.name}</span>
      <Barcode code={item.barcode ?? ''} paper={paper} height={height * 0.34} />
      <span>{item.barcode}</span>
      <span className="price">
        {options.showMrp && item.mrp != null && <>MRP {rupees(item.mrp)} </>}
        {options.showPrice && <b>{options.showMrp && item.mrp != null ? 'Our price ' : ''}{rupees(item.price)}</b>}
      </span>
    </div>
  );
}

/** skip leaves out labels that were already used on the first A4 sheet. */
export function LabelPages({ items, paper, options, skip }: {
  items: LabelItem[]; paper: LabelPaper; options: LabelOptions; skip: number;
}) {
  const each = paper.across * paper.down;
  const all = [...Array<null>(paper.down > 1 ? skip : 0).fill(null), ...items];
  return Array.from({ length: Math.ceil(all.length / each) }, (_, page) => (
    <div key={page} className="label-page" style={{ width: `${paper.page[0]}mm`, height: `${paper.page[1]}mm` }}>
      {all.slice(page * each, (page + 1) * each).map((item, place) => item && (
        <div key={place} style={{
          position: 'absolute',
          left: `${paper.margin[0] + (place % paper.across) * (paper.label[0] + paper.gap[0])}mm`,
          top: `${paper.margin[1] + Math.floor(place / paper.across) * (paper.label[1] + paper.gap[1])}mm`,
        }}><Label item={item} paper={paper} options={options} /></div>
      ))}
    </div>
  ));
}

/** Shows that the printer is the right one, with letters that it may have to draw. */
export function testPrint(paper: Printers['paper']) {
  const width = paper === '58' ? 58 : 80, box = document.getElementById('print')!;
  flushSync(() => root.render(<div className={`receipt ${paper === '58' ? 'narrow' : ''}`}><h1>RetailersWish</h1><p>The printer works.</p>
    <table className="lines"><thead><tr><th>Item</th><th>Qty × rate</th><th>Amount</th></tr></thead><tbody><tr><td>साबुन Soap</td><td>2 × 50.00</td><td>100.00</td></tr></tbody></table></div>));
  return printReceipt(box.querySelector('.receipt')!, width);
}
