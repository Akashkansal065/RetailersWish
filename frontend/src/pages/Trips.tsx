import { useState } from 'react';
import { get, post } from '../api';
import { packs, rupees, when } from '../format';
import { cases, printTrip, type Trip } from '../printing';
import { sum } from '../taxes';
import {
  Amount, Dialog, Form, Loading, MethodPick, Page, PeriodPick, Pick, Problem, query, storeColumn, Table, Tag, Text, today, useAction, useLoad, useMe,
} from '../ui';

interface Row { id: string; number: string; at: string; vehicle: string; driver: string; note: string; store: string; bills: number; on_the_way: number; total: number }
interface Ready { id: string; number: string; at: string; party_name: string; total: number; beat: string; address: string }
type Stop = Trip['bills'][number];
const STATES = { waiting: 'To send', sent: 'On the way', delivered: 'Delivered', came_back: 'Came back' };

export function TripsPage() {
  const { can, several } = useMe();
  const [period, setPeriod] = useState(today);
  const [open, setOpen] = useState<string>();
  const { data, error, reload } = useLoad<Row[]>(`trips?${query(period)}`);
  return (
    <Page title="Loading sheets" actions={can('field.trips.edit') && !several && <button className="primary" onClick={() => setOpen('new')}>New loading sheet</button>}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      <p className="quiet">Bills that go out together in one vehicle. Vehicles that are still out are always listed.{several && ' Choose one store at the top of the menu to load a vehicle.'}</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} name="Loading sheets" total empty="No vehicles in this period." columns={[
          { title: 'Number', get: (row) => row.number }, { title: 'Left', get: (row) => row.at, kind: 'time' },
          { title: 'Driver', get: (row) => row.driver, show: (row) => <>{row.driver}<small>{row.vehicle}</small></> },
          { title: 'Bills', get: (row) => row.bills, kind: 'count' },
          { title: 'State', get: (row) => (row.on_the_way ? `${row.on_the_way} on the way` : 'Settled'), show: (row) => (row.on_the_way ? <Tag tone="warn">{row.on_the_way} on the way</Tag> : <Tag tone="good">Settled</Tag>) },
          ...(several ? [storeColumn] : []),
          { title: 'Worth', get: (row) => row.total, kind: 'money' },
        ]} />
      )}
      {open === 'new' && <NewTrip onClose={() => setOpen(undefined)} onSaved={(id) => { reload(); setOpen(id); }} />}
      {open && open !== 'new' && <TripDialog id={open} onClose={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

function NewTrip({ onClose, onSaved }: { onClose: () => void; onSaved: (id: string) => void }) {
  const { data, error } = useLoad<Ready[]>('trips/ready');
  const [id] = useState(() => crypto.randomUUID());
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [driver, setDriver] = useState('');
  const [vehicle, setVehicle] = useState('');
  const [note, setNote] = useState('');
  const toggle = (ids: string[], on: boolean) => setChosen((old) => new Set(on ? [...old, ...ids] : [...old].filter((one) => !ids.includes(one))));
  const beats = [...new Set((data ?? []).map((one) => one.beat))];
  return (
    <Dialog title="New loading sheet" onClose={onClose} wide>
      {!data ? <Loading error={error} /> : !data.length ? <p className="quiet empty">No bills are waiting to go out. Bills for customers on a beat, and home deliveries, appear here.</p> : (
        <Form label="Load the vehicle" onCancel={onClose} save={async () => {
          if (!chosen.size) throw new Error('Choose the bills to load');
          await post('trips', { id, driver, vehicle, note, bills: [...chosen] });
          onSaved(id);
        }}>
          <div className="two"><Text label="Driver" value={driver} onChange={setDriver} required maxLength={120} autoFocus />
            <Text label="Vehicle number" value={vehicle} onChange={setVehicle} maxLength={20} /></div>
          {beats.map((beat) => {
            const mine = data.filter((one) => one.beat === beat), ids = mine.map((one) => one.id);
            return <div key={beat} className="table-box"><table>
              <thead><tr><th><label className="check"><input type="checkbox" checked={ids.every((one) => chosen.has(one))} onChange={(e) => toggle(ids, e.target.checked)} /> {beat || 'Home deliveries'}</label></th>
                <th>Address</th><th className="number">{rupees(sum(mine.filter((one) => chosen.has(one.id)).map((one) => one.total)))}</th></tr></thead>
              <tbody>{mine.map((one) => (
                <tr key={one.id}><td><label className="check"><input type="checkbox" checked={chosen.has(one.id)} onChange={(e) => toggle([one.id], e.target.checked)} />
                  <span>{one.party_name || 'No name'}<small>{one.number}, {when(one.at)}</small></span></label></td><td>{one.address}</td><td className="number">{rupees(one.total)}</td></tr>
              ))}</tbody></table></div>;
          })}
          <Text label="Note" value={note} onChange={setNote} maxLength={300} />
          <p><b>{chosen.size} {chosen.size === 1 ? 'bill' : 'bills'}, {rupees(sum(data.filter((one) => chosen.has(one.id)).map((one) => one.total)))}</b></p>
        </Form>
      )}
    </Dialog>
  );
}

function TripDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Trip>(`trips/${id}`);
  const [settling, setSettling] = useState<Stop>();
  const { busy, error: problem, run } = useAction();
  if (!data) return <Dialog title="Loading" onClose={onClose}><Loading error={error} /></Dialog>;
  const waiting = data.bills.filter((one) => one.state === 'sent');
  return (
    <Dialog title={`Loading sheet ${data.number}`} onClose={onClose} wide>
      <p>Left {when(data.at)} with <b>{data.driver}</b> {data.vehicle}. {data.note}</p>
      <Table rows={data.bills} rowKey={(row) => row.id} columns={[
        { title: 'Customer', get: (row) => row.party_name, show: (row) => <>{row.party_name}<small>{row.address}</small></> },
        { title: 'Bill', get: (row) => row.number },
        { title: 'State', get: (row) => STATES[row.state], show: (row) => <><Tag tone={row.state === 'delivered' ? 'good' : 'warn'}>{STATES[row.state]}</Tag><small>{row.note}</small></> },
        { title: 'To collect', get: (row) => (row.state === 'delivered' ? null : row.to_collect), kind: 'money' },
        ...(can('field.trips.edit') ? [{ title: ' ', get: () => '', show: (row: Stop) => row.state === 'sent' && <button onClick={() => setSettling(row)}>Settle</button> }] : []),
      ]} />
      <details><summary>Goods loaded</summary>
        <Table rows={data.goods} rowKey={(_, place) => String(place)} columns={[
          { title: 'Item', get: (row) => row.name }, { title: 'Rack', get: (row) => row.rack }, { title: 'Batch', get: (row) => row.batch },
          { title: 'Cases', get: (row) => cases(row.qty, row.case_size) }, { title: 'Quantity', get: (row) => row.qty, kind: 'qty', show: (row) => `${packs(row.qty, row.pack, row.unit)}` }]} />
      </details>
      <Problem text={problem} />
      <div className="actions end">
        {can('field.trips.edit') && waiting.length > 1 && <button disabled={busy} onClick={() => void run(async () => {
          for (const one of waiting) await post(`trips/${id}/bills/${one.id}`, { kind: 'delivered', person: data.driver });
          reload();
        })}>All delivered on credit</button>}
        <button className="primary" disabled={busy} onClick={() => void run(async () => printTrip(await get<Trip>(`trips/${id}`), me.business))}>Print loading sheet</button>
      </div>
      {settling && <Settle trip={data} stop={settling} onClose={() => setSettling(undefined)} onSaved={() => { setSettling(undefined); reload(); }} />}
    </Dialog>
  );
}

function Settle({ trip, stop, onClose, onSaved }: { trip: Trip; stop: Stop; onClose: () => void; onSaved: () => void }) {
  const [kind, setKind] = useState('delivered');
  const [collected, setCollected] = useState<number | null>(null);
  const [method, setMethod] = useState('cash');
  const [note, setNote] = useState('');
  return (
    <Dialog title={`${stop.party_name || stop.number}`} onClose={onClose}>
      <Form onCancel={onClose} save={async () => {
        await post(`trips/${trip.id}/bills/${stop.id}`, { kind, person: trip.driver, note, collected: kind === 'delivered' && stop.party_id && collected ? { method, amount: collected } : null });
        onSaved();
      }}>
        <p>Bill {stop.number}. {stop.to_collect > 0 && `${rupees(stop.to_collect)} is still to be paid.`}</p>
        <Pick label="What happened" value={kind} onChange={setKind} options={[['delivered', 'It was delivered'], ['came_back', 'It came back']]} />
        {kind === 'delivered' && stop.party_id && stop.to_collect > 0 && <><Amount label="Money the driver brought" value={collected} onChange={setCollected} autoFocus hint="The rest stays on the customer's dues" />
          <MethodPick value={method} onChange={setMethod} /></>}
        {kind === 'came_back' && <p className="quiet">The bill waits to go out again. If the customer does not want the goods, open the bill and press “Take goods back”.</p>}
        <Text label="Note" value={note} onChange={setNote} maxLength={300} />
      </Form>
    </Dialog>
  );
}
