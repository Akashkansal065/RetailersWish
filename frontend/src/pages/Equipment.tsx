import { useState } from 'react';
import { patch, post } from '../api';
import { day, isoDay, percent, rupees } from '../format';
import { Amount, Confirm, Dialog, Form, Loading, Page, Pick, Table, Tag, Text, useLoad, useMe } from '../ui';

interface Asset {
  id: string; service_on: string | null; warranty_until: string | null; insured_until: string | null; name: string; bought: string; cost: number; scrap: number; method: 'line' | 'falling'; months: number | null; rate_bp: number | null;
  lost: number; worth: number; ended: string | null;
}

export function EquipmentPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Asset[]>('assets');
  const [adding, setAdding] = useState(false);
  const [gone, setGone] = useState<Asset>();
  const [wrong, setWrong] = useState<Asset>();
  const [dates, setDates] = useState<Asset>();
  const edit = can('money.accounts.edit');
  return (
    <Page title="Equipment" actions={edit && <button className="primary" onClick={() => setAdding(true)}>Add equipment</button>}>
      <p className="quiet">Fridges, computers, furniture and vehicles lose value every month. The entry for each month is written by itself once the month is over. Ask your accountant which rate to use. Income tax may need other rates.</p>
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} name="Equipment" total empty="Nothing here yet." columns={[
        { title: 'Name', get: (row) => row.name, show: (row) => <>{row.name} {row.ended && <Tag>Gone on {day(row.ended)}</Tag>}</> },
        { title: 'Bought', get: (row) => row.bought, kind: 'day' },
        { title: 'Loses', get: (row) => (row.method === 'line' ? `Equal amounts for ${row.months} months` : `${percent(row.rate_bp!)} of its value a year`) },
        { title: 'Cost', get: (row) => row.cost, kind: 'money' },
        { title: 'Lost so far', get: (row) => row.lost, kind: 'money' },
        { title: 'Worth now', get: (row) => (row.ended ? 0 : row.worth), kind: 'money' },
        { title: ' ', get: () => '', show: (row) => edit && <>{!row.ended && <><button className="plain link" onClick={() => setDates(row)}>Dates</button> <button className="plain link" onClick={() => setGone(row)}>Sold or thrown away</button></>}
          <button className="plain link" onClick={() => setWrong(row)}>Remove</button></> },
      ]} />}
      {adding && <Dialog title="Add equipment" onClose={() => setAdding(false)}><AssetForm onClose={() => setAdding(false)} onSaved={() => { setAdding(false); reload(); }} /></Dialog>}
      {wrong && <Confirm title={`Remove ${wrong.name}?`} text="Only if it was entered by mistake. Everything that it wrote in the books is cancelled with today's date." label="Remove" onClose={() => setWrong(undefined)}
        action={async () => { await post(`assets/${wrong.id}/remove`); setWrong(undefined); reload(); }} />}
      {dates && <Dialog title={dates.name} onClose={() => setDates(undefined)}><AssetDates asset={dates} onClose={() => setDates(undefined)} onSaved={() => { setDates(undefined); reload(); }} /></Dialog>}
      {gone && <Dialog title={gone.name} onClose={() => setGone(undefined)}><GoneForm asset={gone} onClose={() => setGone(undefined)} onSaved={() => { setGone(undefined); reload(); }} /></Dialog>}
    </Page>
  );
}

function AssetDates({ asset, onClose, onSaved }: { asset: Asset; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({ service_on: asset.service_on ?? '', warranty_until: asset.warranty_until ?? '', insured_until: asset.insured_until ?? '' });
  return <Form onCancel={onClose} save={async () => { await patch(`assets/${asset.id}/dates`, Object.fromEntries(Object.entries(form).map(([key, value]) => [key, value || null]))); onSaved(); }}>
    <p>The page of the day reminds you 60 days before each of them.</p>
    <Text label="Next service" type="date" value={form.service_on} onChange={(service_on) => setForm({ ...form, service_on })} />
    <div className="two"><Text label="Warranty until" type="date" value={form.warranty_until} onChange={(warranty_until) => setForm({ ...form, warranty_until })} />
      <Text label="Insured until" type="date" value={form.insured_until} onChange={(insured_until) => setForm({ ...form, insured_until })} /></div>
  </Form>;
}

function AssetForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [name, setName] = useState('');
  const [bought, setBought] = useState(isoDay);
  const [cost, setCost] = useState<number | null>(null);
  const [paid, setPaid] = useState('bank');
  const [method, setMethod] = useState('line');
  const [months, setMonths] = useState<number | null>(60);
  const [rate, setRate] = useState<number | null>(1500);
  const [scrap, setScrap] = useState<number | null>(0);
  const [before, setBefore] = useState<number | null>(0);
  const [taxed, setTaxed] = useState(false);
  const [tax, setTax] = useState({ supplier: '', gstin: '', bill_number: '', bill_day: isoDay(), gst_bp: 1800, interstate: false });
  const part = (more: Partial<typeof tax>) => setTax({ ...tax, ...more });
  const [starts, setStarts] = useState(() => isoDay().slice(0, 7));
  return (
    <Form onCancel={onClose} save={async () => {
      await post('assets', { id, name, bought, cost, scrap: scrap ?? 0, lost_before: before ?? 0, method, months: method === 'line' ? months : null, rate_bp: method === 'falling' ? rate : null, starts: `${starts}-01`, paid_by: paid || null,
        tax: paid && taxed ? tax : null });
      onSaved();
    }}>
      <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus placeholder="Deep freezer" />
      <div className="two"><Text label="Bought on" type="date" value={bought} max={isoDay()} required onChange={(value) => { setBought(value); if (value) setStarts(value.slice(0, 7)); }} />
        <Amount label="Cost, without GST that you claim" value={cost} onChange={setCost} required /></div>
      <Pick label="Paid from" value={paid} onChange={setPaid} options={[['bank', 'Bank: enter it now'], ['cash', 'Cash: enter it now'], ['', 'It is in the books already']]} />
      {paid && <label className="check"><input type="checkbox" checked={taxed} onChange={(event) => setTaxed(event.target.checked)} /> There is GST on the bill that you claim</label>}
      {paid && taxed && <>
        <div className="two"><Text label="Supplier" value={tax.supplier} onChange={(supplier) => part({ supplier })} required maxLength={120} /><Text label="Supplier's GSTIN" value={tax.gstin} onChange={(gstin) => part({ gstin })} required maxLength={15} /></div>
        <div className="two"><Text label="Bill number" value={tax.bill_number} onChange={(bill_number) => part({ bill_number })} required maxLength={60} /><Text label="Bill date" type="date" value={tax.bill_day} max={isoDay()} onChange={(bill_day) => part({ bill_day })} required /></div>
        <Amount label="GST %" value={tax.gst_bp} onChange={(gst_bp) => part({ gst_bp: gst_bp ?? 0 })} required hint={cost ? `${rupees(cost + Math.round((cost * tax.gst_bp) / 10000))} leaves the ${paid === 'cash' ? 'drawer' : 'bank'}` : undefined} />
        <label className="check"><input type="checkbox" checked={tax.interstate} onChange={(event) => part({ interstate: event.target.checked })} /> The supplier is in another state (IGST)</label>
      </>}
      <Pick label="How it loses value" value={method} onChange={setMethod} options={[['line', 'The same amount every month'], ['falling', 'A yearly rate of what is left']]} />
      <div className="two">{method === 'line' ? <Amount label="For how many months" places={0} value={months} onChange={setMonths} required max={600} /> : <Amount label="Rate in a year %" value={rate} onChange={setRate} required max={100} />}
        <Text label="First month" type="month" value={starts} min={bought.slice(0, 7)} required onChange={setStarts} /></div>
      <div className="two"><Amount label="Worth in the end" value={scrap} onChange={setScrap} /><Amount label="Lost before this software" value={before} onChange={(value) => { if (value && !before) setStarts(isoDay().slice(0, 7)); setBefore(value); }} hint="For old equipment. Start with the month after that." /></div>
    </Form>
  );
}

function GoneForm({ asset, onClose, onSaved }: { asset: Asset; onClose: () => void; onSaved: () => void }) {
  const [on, setOn] = useState(isoDay);
  const [amount, setAmount] = useState<number | null>(0);
  const [method, setMethod] = useState('bank');
  return (
    <Form label="Save" onCancel={onClose} save={async () => { await post(`assets/${asset.id}/gone`, { day: on, amount: amount ?? 0, method }); onSaved(); }}>
      <p>It is worth {rupees(asset.worth)} in the books. The difference to what you get is a gain or a loss.</p>
      <Text label="Date" type="date" value={on} max={isoDay()} required onChange={setOn} />
      <Amount label="Money you got" value={amount} onChange={setAmount} hint="0 if it was thrown away. Also 0 if you make a bill for it because GST applies: then the bill is the income." />
      {Boolean(amount) && <Pick label="Into" value={method} onChange={setMethod} options={[['bank', 'Bank'], ['cash', 'Cash']]} />}
    </Form>
  );
}
