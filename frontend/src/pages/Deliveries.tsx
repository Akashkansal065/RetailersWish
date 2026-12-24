import { useState } from 'react';
import { post, type Delivery } from '../api';
import { day, isoDay, rupees, when } from '../format';
import { Amount, Dialog, Field, Form, Loading, MethodPick, Page, PeriodPick, Pick, query, storeColumn, Table, Tag, Text, today, useLoad, useMe } from '../ui';

interface Row {
  id: string; number: string; at: string; party_id: string | null; party_name: string; total: number; address: string; phone: string; due: string | null;
  store: string; state: 'waiting' | 'sent' | 'delivered' | 'came_back'; person: string | null; note: string | null; changed_at: string | null; to_collect: number;
}
const STATES = { waiting: 'To send', sent: 'On the way', delivered: 'Delivered', came_back: 'Came back' };

export function DeliveriesPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(today);
  const [open, setOpen] = useState<Row>();
  const { data, error, reload } = useLoad<Row[]>(`deliveries?${query(period)}`);
  return (
    <Page title="Home deliveries">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">Everything still to be delivered, and the bills of this period.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={can('billing.deliveries.edit') ? setOpen : undefined} name="Deliveries" empty="No deliveries. Choose “Home delivery” while making a bill." columns={[
          { title: 'Bill', get: (row) => row.number },
          { title: 'Customer', get: (row) => row.party_name, show: (row) => <>{row.party_name}<small>{row.phone}</small></> },
          { title: 'Address', get: (row) => row.address },
          { title: 'Deliver by', get: (row) => row.due, show: (row) => <>{row.due && day(row.due)} {row.due && row.state !== 'delivered' && row.due < isoDay() && <Tag tone="warn">Late</Tag>}</> },
          { title: 'State', get: (row) => STATES[row.state], show: (row) => <><Tag tone={row.state === 'delivered' ? 'good' : 'warn'}>{STATES[row.state]}</Tag>{row.changed_at && <small>{when(row.changed_at)} {row.note}</small>}</> },
          { title: 'Taken by', get: (row) => row.person },
          ...(several ? [storeColumn] : []),
          { title: 'To collect', get: (row) => row.to_collect || null, kind: 'money' },
        ]} />
      )}
      {open && <StepForm row={open} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

function StepForm({ row, onClose, onSaved }: { row: Row; onClose: () => void; onSaved: () => void }) {
  const [kind, setKind] = useState(row.state === 'sent' ? 'delivered' : 'sent');
  const [person, setPerson] = useState(row.person ?? '');
  const [collected, setCollected] = useState<number | null>(row.to_collect || null);
  const [method, setMethod] = useState('cash');
  const [note, setNote] = useState('');
  return (
    <Dialog title={`Delivery of ${row.number}`} onClose={onClose}>
      <p><b>{row.party_name}</b> {row.phone && <a href={`tel:${row.phone.replaceAll(' ', '')}`}>{row.phone}</a>}<br />{row.address}</p>
      {row.state === 'delivered' ? <p><Tag tone="good">Delivered</Tag> {when(row.changed_at!)} {row.person && `by ${row.person}`}</p> : (
        <Form onCancel={onClose} save={async () => {
          await post(`deliveries/${row.id}/steps`, { kind, person, note, collected: kind === 'delivered' && row.party_id && collected ? { method, amount: collected } : null });
          onSaved();
        }}>
          <Pick label="What happened" value={kind} onChange={setKind} options={[
            ...(row.state === 'sent' ? [] : [['sent', 'It left the shop'] as [string, string]]), ['delivered', 'It was delivered'],
            ...(row.state === 'sent' ? [['came_back', 'It came back'] as [string, string]] : [])]} />
          <Text label="Who takes it" value={person} onChange={setPerson} maxLength={120} />
          {kind === 'delivered' && row.to_collect > 0 && row.party_id && <>
            <Amount label="Money collected" value={collected} onChange={setCollected} hint={`${rupees(row.to_collect)} is still to be paid. What is not collected stays on the customer's dues.`} />
            <MethodPick value={method} onChange={setMethod} /></>}
          <Text label="Note" value={note} onChange={setNote} maxLength={300} />
        </Form>
      )}
    </Dialog>
  );
}

/** Where to take the bill that is being made. */
export function DeliveryForm({ delivery, phone: known, onClose, onSaved }: { delivery: Delivery | null; phone: string; onClose: () => void; onSaved: (delivery: Delivery) => void }) {
  const [address, setAddress] = useState(delivery?.address ?? '');
  const [phone, setPhone] = useState(delivery?.phone ?? known);
  const [due, setDue] = useState(delivery?.due ?? '');
  return (
    <Dialog title="Home delivery" onClose={onClose}>
      <Form label="Add to the bill" onCancel={onClose} save={async () => onSaved({ address: address.trim(), phone: phone.trim(), due: due || null })}>
        <Field label="Address"><textarea value={address} required autoFocus maxLength={500} onChange={(e) => setAddress(e.target.value)} /></Field>
        <Text label="Phone" value={phone} onChange={setPhone} type="tel" pattern="[0-9+ \-]{0,20}" />
        <Text label="Deliver by" type="date" value={due} onChange={setDue} min={isoDay()} />
        <p className="quiet">To collect the money at the door, choose the customer and leave the bill on credit. For a delivery charge, add it as an item.</p>
      </Form>
    </Dialog>
  );
}
