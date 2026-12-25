import { useState } from 'react';
import { post } from '../api';
import { download, rupees } from '../format';
import {
  Dialog, Field, Form, lastMonth, Loading, NumberInput, Page, PeriodPick, query, Table, Tag, Text, useLoad, useMe,
} from '../ui';

interface Row { id: string; kind: string; number: string; at: string; party_name: string; party_gstin: string; total: number; irn: string; missing: string[] }

export function EinvoicesPage() {
  const { can } = useMe();
  const edit = can('billing.einvoices.edit');
  const [period, setPeriod] = useState(lastMonth);
  const [open, setOpen] = useState<Row>();
  const { data, error, reload } = useLoad<{ documents: Row[]; files: Record<string, unknown[]>; can_send: boolean; eway: { id: string; number: string; at: string; party_name: string; total: number }[] }>(`einvoices?${query(period)}`);
  return (
    <Page title="E-invoices" actions={data && Object.entries(data.files).map(([gstin, file], _, all) => <button className="primary" key={gstin}
      onClick={() => download(`e-invoices-${all.length > 1 ? `${gstin}-` : ''}${period.start}-${period.end}.json`, JSON.stringify(file), 'application/json')}>Save file for {file.length} {file.length === 1 ? 'document' : 'documents'}{all.length > 1 && ` of ${gstin}`}</button>)}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">Only for businesses above the government's turnover limit, and only for bills and notes to GST-registered customers.
        Upload the file on the e-invoice portal under “Bulk upload”. Then enter the number and QR text that it gives, so that they print on the bill.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data.documents} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} name="E-invoices" empty="No bills to registered customers in this period." columns={[
          { title: 'Number', get: (row) => row.number }, { title: 'Date', get: (row) => row.at, kind: 'day' },
          { title: 'Customer', get: (row) => row.party_name }, { title: 'GSTIN', get: (row) => row.party_gstin },
          { title: 'State', get: (row) => (row.irn ? 'Done' : row.missing.length ? `Missing: ${row.missing.join('; ')}` : 'In the file'),
            show: (row) => <>{(row.irn ? <Tag tone="good">Done</Tag> : row.missing.length ? <Tag tone="warn">Missing: {row.missing.join('; ')}</Tag> : <Tag>In the file</Tag>)}{!row.irn && daysOld(row.at) > 20 && <small>{daysOld(row.at)} days old. Large businesses have 30 days.</small>}</> },
          { title: 'Total', get: (row) => row.total, kind: 'money' },
        ]} />
      )}
      {Boolean(data?.eway.length) && <><h2>Bills that may need an e-way bill</h2>
        <p className="quiet">Goods worth ₹50,000 or more need one to travel to another state. Inside a state the limit can be higher. Goods that the customer carries home may not need one. Open the bill to make it.</p>
        <Table rows={data!.eway} rowKey={(row) => row.id} name="Without an e-way bill" columns={[
          { title: 'Number', get: (row) => row.number }, { title: 'Date', get: (row) => row.at, kind: 'day' }, { title: 'Customer', get: (row) => row.party_name }, { title: 'Total', get: (row) => row.total, kind: 'money' }]} /></>}
      {open && <Dialog title={`E-invoice for ${open.number}`} onClose={() => setOpen(undefined)}>
        {data?.can_send && !open.irn && (open.missing.length ? <p className="warning">Fill in first: {open.missing.join('; ')}.</p>
          : <><p>Send it to the government now, or enter the number by hand below. A sent e-invoice can only be cancelled on the portal, within 24 hours.</p>
            <Form label="Send to the government" save={async () => { await post(`einvoices/${open.id}/send`); setOpen(undefined); reload(); }}>{null}</Form></>)}
        <CodeForm id={open.id} kind="einvoice" known={open.irn} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} /></Dialog>}
    </Page>
  );
}

function CodeForm({ id, kind, known, onClose, onSaved }: { id: string; kind: 'einvoice' | 'eway'; known: string; onClose: () => void; onSaved: () => void }) {
  const [number, setNumber] = useState(known);
  const [ack, setAck] = useState('');
  const [day, setDay] = useState('');
  const [qr, setQr] = useState('');
  return (
    <Form onCancel={onClose} save={async () => { await post(`documents/${id}/codes`, { kind, number, ack, day: day || null, qr }); onSaved(); }}>
      {kind === 'einvoice' ? <>
        <Text label="Invoice reference number (IRN)" value={number} onChange={setNumber} maxLength={64} hint="64 letters and digits. Empty it if it was cancelled." />
        <Text label="Acknowledgement number" value={ack} onChange={setAck} maxLength={20} inputMode="numeric" />
        <Text label="Acknowledgement date" type="date" value={day} onChange={setDay} />
        <Field label="Signed QR text" hint="The long text called SignedQRCode in the portal's answer"><textarea value={qr} maxLength={3000} onChange={(event) => setQr(event.target.value)} /></Field>
      </> : <>
        <Text label="E-way bill number" value={number} onChange={setNumber} maxLength={12} inputMode="numeric" hint="12 digits, from the portal" />
        <Text label="Valid until" type="date" value={day} onChange={setDay} /></>}
    </Form>
  );
}

interface Trip { number: string; total: number; eway: string; irn: string; to_address: string; to_city: string; to_pincode: string; missing: string[] }

/** The e-way bill for goods that go out with a bill. */
export function EwayDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, error } = useLoad<Trip>(`eway/${id}`);
  return (
    <Dialog title={`E-way bill${data ? ` for ${data.number}` : ''}`} onClose={onClose}>
      {!data ? <Loading error={error} /> : <>
        <p className="quiet">Usually needed when goods worth more than ₹50,000 travel. This bill is {rupees(data.total)}. States set their own limits inside the state.</p>
        {data.missing.length > 0 && <div className="warning">Fill in first: {data.missing.join('; ')}.</div>}
        <TripForm id={id} trip={data} onClose={onClose} />
        <h3>After you upload the file</h3>
        <CodeForm id={id} kind="eway" known={data.eway} onClose={onClose} onSaved={onClose} />
      </>}
    </Dialog>
  );
}

const daysOld = (at: string) => Math.floor((Date.now() - Date.parse(at)) / 86_400_000);

/** For goods that go to another store of the shop. */
export function TransferEway({ id, number, address, city, pincode, onClose }: { id: string; number: string; address: string; city: string; pincode: string; onClose: () => void }) {
  return <Dialog title={`E-way bill for ${number}`} onClose={onClose}>
    <p className="quiet">Goods worth more than ₹50,000 may need one, also between your own stores. States set their own limits inside the state.</p>
    <TripForm id={id} path={`transfers/${id}/eway-file`} trip={{ number, total: 0, eway: '', irn: '', to_address: address, to_city: city, to_pincode: pincode, missing: [] }} onClose={onClose} /></Dialog>;
}

function TripForm({ id, trip, path = `eway/${id}/file`, onClose }: { id: string; trip: Trip; path?: string; onClose: () => void }) {
  const [address, setAddress] = useState(trip.to_address);
  const [city, setCity] = useState(trip.to_city);
  const [pincode, setPincode] = useState(trip.to_pincode);
  const [km, setKm] = useState<number | null>(null);
  const [vehicle, setVehicle] = useState('');
  const [transporter, setTransporter] = useState('');
  const [transporterId, setTransporterId] = useState('');
  const direct = Boolean(trip.irn && !trip.eway);
  const [send, setSend] = useState(direct);
  return (
    <Form label={send ? 'Send to the government' : 'Save file for the portal'} onCancel={onClose} save={async () => {
      const body = { to_address: address, to_city: city, to_pincode: pincode, km: km ?? 0, vehicle, transporter, transporter_id: transporterId };
      if (send) { await post(`eway/${id}/send`, body); return onClose(); }
      const file = await post(path, body);
      download(`e-way-${trip.number.replaceAll('/', '-')}.json`, JSON.stringify(file), 'application/json');
    }}>
      <Field label="Goods go to"><textarea value={address} required maxLength={500} onChange={(event) => setAddress(event.target.value)} /></Field>
      <div className="two"><Text label="Town" value={city} onChange={setCity} required maxLength={50} />
        <Text label="PIN code" value={pincode} onChange={setPincode} required pattern="[1-9][0-9]{5}" inputMode="numeric" /></div>
      <div className="two"><Text label="Vehicle number" value={vehicle} onChange={setVehicle} maxLength={15} placeholder="MH12AB1234" />
        <Field label="Distance in km" hint="Empty lets the portal work it out"><NumberInput places={0} value={km} onChange={setKm} /></Field></div>
      <details><summary>Sent with a transporter</summary>
        <Text label="Transporter's name" value={transporter} onChange={setTransporter} maxLength={100} />
        <Text label="Transporter's GSTIN or ID" value={transporterId} onChange={setTransporterId} maxLength={15} /></details>
      {direct && <label className="check"><input type="checkbox" checked={send} onChange={(event) => setSend(event.target.checked)} /> Send it straight away. This bill has an e-invoice, so that works without a file.</label>}
    </Form>
  );
}
