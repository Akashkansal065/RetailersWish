import { useEffect, useState } from 'react';
import { post, type Standing } from '../api';
import { day, percent, rupees, STATES } from '../format';
import { printOn } from '../printing';
import { Dialog, Form, Loading, NumberInput, Page, Problem, Table, Tag, useAction, useLoad, useMe } from '../ui';

export interface Plan {
  id: string; name: string; about: string; price_month: number | null; price_year: number | null;
  max_users: number | null; max_stores: number | null; missing: string[]; fits: string[];
}
export interface Addon {
  id: string; name: string; about: string; price_month: number | null; price_year: number | null; users: number; stores: number; on_sale: boolean;
  tabs: string[]; paid: number; given: number; now: number | null;
}
export interface Invoice {
  seller: { name: string; address: string; gstin: string | null };
  buyer: { name: string; gstin: string | null; state_code: string; address: string | null };
  sac: string; gst_bp: number; text: string; until: string | null; taxable: number; cgst: number; sgst: number; igst: number;
}
export interface PlanPayment {
  id: string; at: string; paid_at: string | null; months: number | null; addons: { id: string; name: string; quantity: number }[]; amount: number; method: string; state: 'started' | 'paid' | 'given up';
  number: string | null; invoice: Invoice | null; ends_on: string | null; link: string; plan: string;
}
export interface Subscription extends Standing {
  plan_id: string; usage: { users: number; stores: number }; max_users: number | null; max_stores: number | null;
  missing: string[]; can_pay_online: boolean; plans: Plan[]; addons: Addon[]; fits: string[]; payments: PlanPayment[];
}
export const PAID_BY: Record<string, string> = { razorpay: 'Razorpay', upi: 'UPI', bank: 'Bank', cash: 'Cash', card: 'Card', other: 'Other' };
export const PAYMENT_STATES = { started: 'Not finished', paid: 'Paid', 'given up': 'Not paid' };
/** "Starter, 1 year, 2 × Extra person". Without months it was for add-ons only. */
export const paidFor = ({ plan, months, addons }: Pick<PlanPayment, 'plan' | 'months' | 'addons'>) => [
  ...(months ? [plan, months % 12 ? `${months} ${months === 1 ? 'month' : 'months'}` : `${months / 12} ${months === 12 ? 'year' : 'years'}`] : []),
  ...addons.map((one) => (one.quantity === 1 ? one.name : `${one.quantity} × ${one.name}`)),
].join(', ');
const room = (most: number | null, one: string, many: string) => (most === null ? `Any number of ${many}` : `${most} ${most === 1 ? one : many}`);

export function SubscriptionPage({ onPaid }: { onPaid: () => void }) {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Subscription>('subscription');
  const [buying, setBuying] = useState<{ plan?: Plan; months?: 1 | 12; first?: Addon }>();
  const [result, setResult] = useState('');
  const checking = useAction();
  const edit = can('subscription.plan.edit');

  const check = () => checking.run(async () => {
    const { paid } = await post<{ paid: number }>('subscription/check');
    setResult(paid ? 'Thank you, your payment has arrived.' : 'Razorpay has not received a payment yet. If you did pay, check again in a few minutes.');
    if (paid) onPaid();
    reload();
  });
  // Back from Razorpay's page.
  useEffect(() => {
    if (!location.hash.endsWith('?paid')) return;
    history.replaceState(null, '', '#/subscription');
    void check();
  }, []);

  if (!data) return <Page title="Subscription"><Loading error={error} /></Page>;
  const contact = [data.support_phone, data.support_email].filter(Boolean).join(' or ');
  const held = data.addons.filter((one) => one.paid + one.given > 0);
  const more = data.addons.filter((one) => one.on_sale && data.fits.includes(one.id) && one.now !== null && (one.users + one.stores > 0 || !one.paid && !one.given));
  const canPay = edit && data.can_pay_online;
  const waiting = data.payments.some((one) => one.state === 'started');
  return (
    <Page title="Subscription" actions={edit && waiting && <button disabled={checking.busy} onClick={() => void check()}>{checking.busy ? 'Checking…' : 'Check my payment'}</button>}>
      {result && <div className="done" role="status">{result}</div>}
      <Problem text={checking.error} />
      <div className="card narrow">
        <h2>{data.plan} {data.trial && <Tag>Free trial</Tag>} {data.state === 'ended' && <Tag tone="warn">Ended</Tag>}</h2>
        <dl className="facts">
          <dt>{data.state === 'grace' || data.state === 'ended' ? 'Ended on' : 'Last day'}</dt><dd>{data.ends_on ? day(data.ends_on) : 'No end'}{data.state === 'active' && <small> ({data.days_left} {data.days_left === 1 ? 'day' : 'days'} left)</small>}</dd>
          <dt>People who can sign in</dt><dd>{data.usage.users}{data.max_users !== null && ` of ${data.max_users}`}</dd>
          <dt>Stores</dt><dd>{data.usage.stores}{data.max_stores !== null && ` of ${data.max_stores}`}</dd>
          {held.length > 0 && <><dt>Add-ons</dt><dd>{held.map((one) => <div key={one.id}>{one.paid + one.given > 1 && `${one.paid + one.given} × `}{one.name}{one.given > 0 && <small> ({one.paid ? `${one.given} ` : ''}free)</small>}</div>)}</dd></>}
          {data.missing.length > 0 && <><dt>Not included</dt><dd>{data.missing.join(', ')}</dd></>}
        </dl>
        {contact && <p className="quiet">Questions about your plan? {contact}</p>}
      </div>
      {data.ends_on && <>
        <h2>Plans</h2>
        {!data.plans.length && <p>{contact ? `To renew, contact us: ${contact}` : 'To renew, write to us under Help.'}</p>}
        <div className="plans">{data.plans.map((plan) => (
          <div key={plan.id} className="card">
            <h3>{plan.name} {plan.id === data.plan_id && <Tag tone="good">Your plan</Tag>}</h3>
            {plan.about && <p>{plan.about}</p>}
            <ul>
              <li>{room(plan.max_users, 'person', 'people')}</li><li>{room(plan.max_stores, 'store', 'stores')}</li>
              <li>{plan.missing.length ? `Everything except: ${plan.missing.join(', ')}` : 'Every feature'}</li>
            </ul>
            {([[plan.price_month, 1, 'month'], [plan.price_year, 12, 'year']] as const).map(([price, months, label]) => price !== null && (
              <button key={months} className={plan.id === data.plan_id ? 'primary' : ''} disabled={!canPay}
                onClick={() => setBuying({ plan, months })}>{rupees(price)} for a {label}</button>
            ))}
          </div>
        ))}</div>
        {data.plans.length > 0 && <p className="quiet">Prices include GST.{!data.can_pay_online && ` Online payment is not set up yet. ${contact ? `To pay, contact us: ${contact}` : 'To pay, write to us under Help.'}`}</p>}
      </>}
      {data.ends_on && more.length > 0 && <>
        <h2>Add-ons</h2>
        <div className="plans">{more.map((one) => (
          <div key={one.id} className="card">
            <h3>{one.name}</h3>
            {one.about && <p>{one.about}</p>}
            {one.tabs.length > 0 && <ul>{one.tabs.map((tab) => <li key={tab}>{tab}</li>)}</ul>}
            <p className="quiet">{prices(one)}</p>
            {data.trial ? <p>Choose it together with a plan above.</p>
              : <button disabled={!canPay} onClick={() => setBuying({ first: one })}>{one.paid ? 'Add more' : 'Add'}</button>}
          </div>
        ))}</div>
      </>}
      <h2>Payments</h2>
      <Payments rows={data.payments} />
      {buying && <Buy {...buying} data={data} onClose={() => setBuying(undefined)} />}
    </Page>
  );
}

function Payments({ rows }: { rows: PlanPayment[] }) {
  return <Table rows={rows} rowKey={(row) => row.id} name="Subscription payments" empty="No payments yet." columns={[
    { title: 'Date', get: (row) => row.paid_at ?? row.at, kind: 'day' },
    { title: 'For', get: paidFor },
    { title: 'Paid by', get: (row) => PAID_BY[row.method] },
    { title: 'State', get: (row) => PAYMENT_STATES[row.state], show: (row) => <Tag tone={row.state === 'paid' ? 'good' : row.state === 'started' ? 'warn' : ''}>{PAYMENT_STATES[row.state]}</Tag> },
    { title: 'Paid until', get: (row) => row.ends_on, kind: 'day' },
    { title: 'Amount', get: (row) => row.amount, kind: 'money' },
    { title: 'Invoice', get: (row) => row.number, show: (row) => row.invoice && <button className="plain link" onClick={() => printInvoice(row)}>{row.number}</button> },
  ]} />;
}

const prices = (one: Addon) => [[one.price_month, 'month'], [one.price_year, 'year']].filter(([price]) => price !== null).map(([price, label]) => `${rupees(price as number)} a ${label}`).join(' or ');

/** A plan with add-ons, or without a plan only more add-ons until the present last day. */
function Buy({ plan, months, first, data, onClose }: { plan?: Plan; months?: 1 | 12; first?: Addon; data: Subscription; onClose: () => void }) {
  // One that is only sold by the month can still go with a year of a plan.
  const each = (one: Addon) => (!plan ? one.now : months === 12 ? one.price_year ?? (one.price_month && one.price_month * 12) : one.price_month);
  const fits = plan?.fits ?? data.fits;
  const countable = (one: Addon) => one.users + one.stores > 0;
  const offered = data.addons.filter((one) => fits.includes(one.id) && each(one) && (one.on_sale || (plan && one.paid > 0)) && (countable(one) || !(one.given || (!plan && one.paid))));
  // A renewal starts with what the shop has now.
  const [chosen, setChosen] = useState<Record<string, number>>(() => Object.fromEntries(
    offered.map((one) => [one.id, plan ? (countable(one) ? one.paid : Math.min(one.paid, 1)) : one.id === first?.id ? 1 : 0])));
  const [offer, setOffer] = useState<{ for: string; amount: number; ends_on: string }>();
  const [problem, setProblem] = useState<{ for: string; text: string }>();
  const addons = Object.fromEntries(Object.entries(chosen).filter(([, quantity]) => quantity > 0));
  const choice = plan ? { plan_id: plan.id, months, addons } : { addons };
  const key = JSON.stringify(choice);
  const nothing = !plan && !Object.keys(addons).length;
  useEffect(() => {
    if (nothing) return;
    let old = false; // An answer to an earlier choice must not show for this one.
    const timer = setTimeout(() => post<{ amount: number; ends_on: string }>('subscription/quote', choice).then(
      (found) => { if (!old) setOffer({ for: key, ...found }); }, (reason) => { if (!old) setProblem({ for: key, text: reason.message }); }), 250);
    return () => { old = true; clearTimeout(timer); };
  }, [key]);
  const now = offer?.for === key ? offer : undefined;
  return (
    <Dialog title={plan ? `${plan.name}, ${months === 1 ? '1 month' : '1 year'}` : 'Add-ons'} onClose={onClose}>
      <Form label={now ? `Pay ${rupees(now.amount)}` : 'Pay'} disabled={!now} onCancel={onClose} save={async () => {
        const { link } = await post<{ link: string }>('subscription/pay', choice);
        location.href = link;
        await new Promise(() => {}); // Keeps the button busy until the browser has left.
      }}>
        {offered.length > 0 && <table className="grid-table"><thead><tr><th>Add-on</th><th>{plan ? `For a ${months === 1 ? 'month' : 'year'}` : `Until ${day(data.ends_on!)}`}</th><th>{plan ? 'How many' : 'How many more'}</th></tr></thead><tbody>
          {offered.map((one) => <tr key={one.id}><td>{one.name}{one.about && <small>{one.about}</small>}</td><td>{rupees(each(one)!)}</td><td>
            {countable(one)
              ? <NumberInput places={0} aria-label={one.name} value={chosen[one.id] || null} placeholder="0" onChange={(quantity) => setChosen({ ...chosen, [one.id]: quantity ?? 0 })} />
              : <input type="checkbox" aria-label={one.name} checked={chosen[one.id] > 0} onChange={(event) => setChosen({ ...chosen, [one.id]: event.target.checked ? 1 : 0 })} />}</td></tr>)}
        </tbody></table>}
        {plan && data.addons.filter((one) => one.paid > 0 && fits.includes(one.id) && !each(one)).map((one) => <p key={one.id} className="warning">{one.name} is only sold by the year, so it stops when you pay for a month.</p>)}
        <Problem text={problem?.for === key ? problem.text : ''} />
        {now && (plan
          ? <p>Your new last day will be <b>{day(now.ends_on)}</b>. Days that are left now are kept. With another plan or other add-ons they count for as much as they cost.</p>
          : <p>You pay only for the days until <b>{day(now.ends_on)}</b>. After that you renew add-ons together with your plan.</p>)}
        <p className="quiet">You pay on Razorpay's page, by UPI, card or net banking.</p>
      </Form>
    </Dialog>
  );
}

export function printInvoice({ number, paid_at, amount, invoice, method }: Pick<PlanPayment, 'number' | 'paid_at' | 'amount' | 'invoice' | 'method'>) {
  const { seller, buyer, sac, gst_bp, text, until, taxable, cgst, sgst, igst } = invoice!;
  const place = buyer.state_code || seller.gstin?.slice(0, 2);
  printOn(
    <div className="sheet">
      <h1>{seller.name}</h1>
      <p className="address">{seller.address}</p>
      {seller.gstin && <p>GSTIN {seller.gstin}</p>}
      <h2>{seller.gstin ? 'Tax Invoice' : 'Receipt'}</h2>
      <div className="details">
        <p>No. <b>{number}</b></p><p>{day(paid_at!)}</p>
        <p>To: <b>{buyer.name}</b> {buyer.address}</p>
        {buyer.gstin && <p>GSTIN {buyer.gstin}</p>}
        {seller.gstin && place && <p>Place of supply: {STATES[place]} ({place})</p>}
      </div>
      <table className="lines">
        <thead><tr><th>#</th><th>Service</th>{seller.gstin && <th>SAC</th>}<th>Amount</th></tr></thead>
        <tbody><tr><td>1</td><td>{text}{until && `, until ${day(until)}`}</td>{seller.gstin && <td>{sac}</td>}<td>{rupees(taxable)}</td></tr></tbody>
      </table>
      <table className="sums"><tbody>
        {igst > 0 && <tr><td>IGST {percent(gst_bp)}</td><td>{rupees(igst)}</td></tr>}
        {cgst > 0 && <><tr><td>CGST {percent(gst_bp / 2)}</td><td>{rupees(cgst)}</td></tr><tr><td>SGST {percent(gst_bp / 2)}</td><td>{rupees(sgst)}</td></tr></>}
        <tr className="grand"><td>Total</td><td>{rupees(amount)}</td></tr>
      </tbody></table>
      <p>Paid by {PAID_BY[method]}.</p>
      <p className="footer">Made by a computer. It needs no signature.</p>
    </div>, 210, 297);
}
