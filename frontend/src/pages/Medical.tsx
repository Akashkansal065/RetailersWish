// What a medical store needs besides an ordinary shop: prescriptions, the registers that a
// drugs inspector asks for, and reminders when a patient's medicine runs out.
import { useState } from 'react';
import { get, post, type Business, type Customer, type Doctor, type Item, type Prescription } from '../api';
import { day, isoDay, monthOf, packs, rupees, whatsapp } from '../format';
import { printRegister } from '../printing';
import {
  Amount, Dialog, Form, Loading, Page, PeriodPick, Pick, Problem, query, Table, Tag, Text, thisMonth, useAction, useLoad, useMe,
} from '../ui';

const PHONE = '[0-9+ \\-]{0,20}';

/** The doctor and patient of the bill that is being made. */
export function PrescriptionForm({ rx, doctors, customer, onClose, onSaved }: {
  rx: Prescription | null; doctors: Doctor[]; customer: Customer | null; onClose: () => void; onSaved: (rx: Prescription) => void;
}) {
  const [form, setForm] = useState<Prescription>(rx ?? {
    patient: customer?.name ?? '', patient_address: customer?.address ?? '', phone: customer?.phone ?? '',
    doctor: '', doctor_reg: '', doctor_address: '', day: isoDay(), refill_on: null,
  });
  const [days, setDays] = useState<number | null>(null);
  const [child, setChild] = useState(Boolean(rx?.guardian));
  const reminds = Boolean(days || form.refill_on);
  const set = (part: Partial<Prescription>) => setForm((old) => ({ ...old, ...part }));
  const name = (doctor: string) => {
    const known = doctors.find((one) => one.doctor.toLowerCase() === doctor.trim().toLowerCase());
    set({ doctor, ...(known ? { doctor_reg: known.doctor_reg, doctor_address: known.doctor_address } : {}) });
  };
  return (
    <Dialog title="Doctor and patient" onClose={onClose}>
      <Form label="Add to the bill" onCancel={onClose} save={async () => onSaved({ ...form, patient: form.patient.trim(), doctor: form.doctor.trim(),
        day: form.day || null, refill_on: days ? isoDay(days) : form.refill_on,
        refill_ok: reminds && Boolean(form.refill_ok), ...(child ? {} : { guardian: '', guardian_proof: '' }) })}>
        <div className="two">
          <Text label="Patient" value={form.patient} onChange={(patient) => set({ patient })} required maxLength={120} autoFocus={!form.patient} />
          <Text label="Patient's phone" value={form.phone} onChange={(phone) => set({ phone })} type="tel" pattern={PHONE} hint="For the refill reminder" />
        </div>
        <Text label="Patient's address" value={form.patient_address} onChange={(patient_address) => set({ patient_address })} maxLength={500} />
        <div className="two">
          <Text label="Doctor" value={form.doctor} onChange={name} required maxLength={120} list="doctors" autoFocus={Boolean(form.patient)} />
          <Text label="Doctor's registration number" value={form.doctor_reg} onChange={(doctor_reg) => set({ doctor_reg })} maxLength={60} />
        </div>
        <datalist id="doctors">{doctors.map((one) => <option key={one.doctor} value={one.doctor} />)}</datalist>
        <Text label="Doctor's address" value={form.doctor_address} onChange={(doctor_address) => set({ doctor_address })} maxLength={500} />
        <div className="two">
          <Text label="Date on the prescription" type="date" value={form.day ?? ''} onChange={(value) => set({ day: value || null })} max={isoDay()} />
          <Amount label="Medicine lasts (days)" places={0} value={days} onChange={setDays} max={366}
            hint={days ? `Reminds you before ${day(isoDay(days))}` : form.refill_on ? `Runs out on ${day(form.refill_on)}` : 'Leave empty for no reminder'} />
        </div>
        {reminds && <label className="check"><input type="checkbox" checked={form.refill_ok ?? false} onChange={(event) => set({ refill_ok: event.target.checked })} /> The patient agrees to a refill reminder. Without this there is none.</label>}
        <label className="check"><input type="checkbox" checked={child} onChange={(event) => setChild(event.target.checked)} /> The patient is under 18</label>
        {child && <div className="two">
          <Text label="Parent or guardian who agrees" value={form.guardian ?? ''} onChange={(guardian) => set({ guardian })} required maxLength={120} />
          <Text label="How you know them" value={form.guardian_proof ?? ''} onChange={(guardian_proof) => set({ guardian_proof })} required maxLength={120} list="proofs" hint="Never write down the number of an ID" />
          <datalist id="proofs"><option value="Known customer, an adult" /><option value="Saw their ID" /><option value="DigiLocker" /></datalist>
        </div>}
      </Form>
    </Dialog>
  );
}

const saltOf = (item: Item) => item.salt.toLowerCase().replace(/[^a-z0-9+.]/g, '');
const each = (item: Item) => item.price / item.pack;

/** Other brands with the same salt, the cheapest first. */
export function SameSalt({ item, items, onPick, onClose }: { item: Item; items: Item[]; onPick: (item: Item) => void; onClose: () => void }) {
  const others = items.filter((one) => one.id !== item.id && one.salt && saltOf(one) === saltOf(item)).sort((a, b) => each(a) - each(b));
  return (
    <Dialog title={`Same salt as ${item.name}`} onClose={onClose}>
      <p>{item.salt}. A pharmacist decides whether another brand may be given.</p>
      {!others.length && <p className="quiet empty">No other item has exactly this salt.</p>}
      <div className="choices">{others.map((one) => (
        <button key={one.id} onClick={() => onPick(one)}>
          <b>{one.name}</b>
          <small>{[rupees(one.price) + (one.pack > 1 ? ` for ${one.pack}, ${rupees(Math.round(each(one)))} each` : ''), one.brand, one.rack && `Rack ${one.rack}`,
            one.stock != null && (one.stock > 0 ? `${packs(one.stock, one.pack)} in stock` : 'Not in stock')].filter(Boolean).join('. ')}</small>
        </button>
      ))}</div>
    </Dialog>
  );
}

// ---- The registers ----

export interface Entry {
  id: string; number: string; at: string; party_name: string; patient: string; patient_address: string; phone: string; doctor: string; doctor_reg: string;
  doctor_address: string; line: number; name: string; schedule: string; brand: string; pack: number; unit: string; batches: string | null; expires: string | null;
  licence: string; // Of another chemist who bought it.
  qty: number; returned: number; made_by: string; store: string;
}
interface ByDoctor { doctor: string; doctor_reg: string; bills: number; patients: number; total: number }
const BOOKS: [string, string][] = [['H1', 'Schedule H1 register'], ['X', 'Schedule X'], ['H', 'Schedule H'], ['all', 'All prescription medicines'], ['doctors', 'By doctor']];

export function MedicineRegisterPage() {
  const { me, store, several } = useMe();
  const [period, setPeriod] = useState(thisMonth);
  const [book, setBook] = useState('H1');
  const doctors = book === 'doctors';
  const entries = useLoad<Entry[]>(doctors ? null : `medical/register?${query(period)}&schedule=${book}`);
  const people = useLoad<ByDoctor[]>(doctors ? `medical/doctors?${query(period)}` : null);
  const { busy, error: problem, run } = useAction();
  const title = Object.fromEntries(BOOKS)[book];
  const missing = (entries.data ?? []).filter((row) => !row.licence && (!row.patient || !row.doctor)).length;
  return (
    <Page title="Medicine register" actions={!doctors && Boolean(entries.data?.length) && (
      <button className="primary" disabled={busy} onClick={() => void run(async () => {
        const [stores, business] = await Promise.all([
          get<{ id: string; name: string; address: string; drug_licence: string }[]>('stores').catch(() => []), get<Business>('business').catch(() => null)]);
        printRegister(title, period, entries.data!, business?.name ?? me.business, stores.find((one) => one.id === store?.id));
      })}>Print</button>)}>
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /><Pick label="Show" value={book} onChange={setBook} options={BOOKS} /></div>
      {book === 'H1' && <p className="quiet">The law asks for a separate register of Schedule H1 sales, kept for three years. This one fills itself from your bills.</p>}
      {book === 'X' && <p className="quiet">Keep a copy of each Schedule X prescription for two years as well.</p>}
      {missing > 0 && <div className="warning">{missing} {missing === 1 ? 'sale has' : 'sales have'} no doctor or patient.</div>}
      <Problem text={problem} />
      {doctors ? !people.data ? <Loading error={people.error} /> : (
        <Table rows={people.data} rowKey={(row) => row.doctor} name="Sales by doctor" total empty="No prescriptions in this period." columns={[
          { title: 'Doctor', get: (row) => row.doctor }, { title: 'Registration', get: (row) => row.doctor_reg },
          { title: 'Bills', get: (row) => row.bills, kind: 'count' }, { title: 'Patients', get: (row) => row.patients, kind: 'count' },
          { title: 'Worth', get: (row) => row.total, kind: 'money' }]} />
      ) : !entries.data ? <Loading error={entries.error} /> : (
        <Table rows={entries.data} rowKey={(row) => `${row.id}${row.line}`} name={title} empty="No sales of these medicines in this period." columns={[
          { title: 'Date', get: (row) => row.at, kind: 'day' },
          { title: 'Bill', get: (row) => row.number },
          { title: 'Patient', get: (row) => [row.patient || row.party_name, row.patient_address, row.phone, row.licence && `Drug licence ${row.licence}`].filter(Boolean).join(', '),
            show: (row) => (row.patient ? <>{row.patient}<small>{[row.patient_address, row.phone].filter(Boolean).join(', ')}</small></> : <>{row.party_name} {row.licence ? <small>Drug licence {row.licence}</small> : <Tag tone="warn">Not entered</Tag>}</>) },
          { title: 'Doctor', get: (row) => [row.doctor, row.doctor_reg, row.doctor_address].filter(Boolean).join(', '),
            show: (row) => <>{row.doctor}<small>{[row.doctor_reg, row.doctor_address].filter(Boolean).join(', ')}</small></> },
          { title: 'Medicine', get: (row) => row.name, show: (row) => <>{row.name} {book === 'all' && <Tag>{row.schedule}</Tag>}<small>{row.brand}</small></> },
          { title: 'Batch', get: (row) => row.batches },
          { title: 'Expiry', get: (row) => row.expires && monthOf(row.expires) },
          { title: 'Quantity', get: (row) => packs(row.qty, row.pack), show: (row) => <>{packs(row.qty, row.pack, row.unit)}{row.returned > 0 && <small>{packs(row.returned, row.pack)} returned</small>}</> },
          ...(several && me.stores.length > 1 ? [{ title: 'Store', get: (row: Entry) => row.store }] : []),
        ]} />
      )}
    </Page>
  );
}

// ---- Refills ----

interface Refill { id: string; patient: string; phone: string; doctor: string; refill_on: string; number: string; at: string; medicines: string }

export function RefillsPage() {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Refill[]>('medical/refills');
  const { busy, error: problem, run } = useAction();
  const done = (row: Refill) => run(async () => { await post(`medical/refills/${row.id}/done`); reload(); });
  return (
    <Page title="Refill reminders">
      <p className="quiet">Patients whose medicine runs out within a week, or ran out in the last month. Enter how many days it lasts, and that the patient agrees, when you add the doctor and patient to a bill.</p>
      <Problem text={problem} />
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} empty="Nobody to remind now." columns={[
          { title: 'Runs out', get: (row) => row.refill_on, show: (row) => <>{day(row.refill_on)} {row.refill_on < isoDay() && <Tag tone="warn">Over</Tag>}</> },
          { title: 'Patient', get: (row) => row.patient, show: (row) => <>{row.patient}<small>{row.phone}</small></> },
          { title: 'Medicines', get: (row) => row.medicines, show: (row) => <>{row.medicines}<small>Bill {row.number} of {day(row.at)}, {row.doctor}</small></> },
          ...(can('medical.refills.edit') ? [{ title: ' ', get: () => '', show: (row: Refill) => <div className="actions">
            {row.phone && <button onClick={() => whatsapp(row.phone, `Dear ${row.patient}, your medicines from ${me.business} may run out around ${day(row.refill_on)}. Reply here or visit us for a refill, and bring your prescription. Reply STOP for no more reminders.`)}>WhatsApp</button>}
            {row.phone && <button disabled={busy} onClick={() => void run(async () => { await post('medical/refill-stops', { phone: row.phone }); reload(); })}>Stop reminding</button>}
            <button disabled={busy} onClick={() => void done(row)}>Done</button></div> }] : []),
        ]} />
      )}
    </Page>
  );
}
