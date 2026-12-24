import { useState } from 'react';
import { post, put, remove } from '../api';
import { rupees } from '../format';
import { PAID_BY, PAYMENT_STATES, printInvoice, type PlanPayment } from '../pages/Subscription';
import { Amount, Confirm, Dialog, Field, Form, Loading, NumberInput, Page, PeriodPick, Problem, query, Table, Tag, Text, thisMonth, Tile, useAction, useLoad, useMe } from '../ui';
import type { Shop } from './Shops';

// ---- Payments ----

export interface Payment extends PlanPayment { reference: string; shop: string; shop_id: string }

export function PaymentTable({ rows, shop, onChange }: { rows: Payment[]; shop?: boolean; onChange: () => void }) {
  const { can } = useMe();
  const { busy, error, run } = useAction();
  return <><Problem text={error} /><Table rows={rows} rowKey={(row) => row.id} name="Subscription payments" empty="No payments." columns={[
    { title: 'Date', get: (row) => row.paid_at ?? row.at, kind: 'day' },
    ...(shop ? [{ title: 'Shop', get: (row: Payment) => row.shop, show: (row: Payment) => <a href={`#/shop?${row.shop_id}`}>{row.shop}</a> }] : []),
    { title: 'Plan', get: (row) => row.plan }, { title: 'Months', get: (row) => row.months, kind: 'count' }, { title: 'Paid by', get: (row) => PAID_BY[row.method] },
    { title: 'State', get: (row) => PAYMENT_STATES[row.state], show: (row) => <><Tag tone={row.state === 'paid' ? 'good' : row.state === 'started' ? 'warn' : ''}>{PAYMENT_STATES[row.state]}</Tag>
      {row.state !== 'paid' && row.method === 'razorpay' && can('money.payments.edit') && <button className="plain link" disabled={busy} onClick={() => void run(async () => {
        const { paid } = await post<{ paid: boolean }>(`payments/${row.id}/check`);
        if (!paid) throw new Error('Razorpay says that this is not paid.');
        onChange();
      })}>Ask Razorpay</button>}</> },
    { title: 'Reference', get: (row) => row.reference },
    { title: 'Before GST', get: (row) => row.invoice?.taxable, kind: 'money' },
    { title: 'GST', get: (row) => row.invoice && row.invoice.cgst + row.invoice.sgst + row.invoice.igst, kind: 'money' },
    { title: 'Amount', get: (row) => row.amount, kind: 'money' },
    { title: 'Invoice', get: (row) => row.number, show: (row) => row.invoice && <button className="plain link" onClick={() => printInvoice(row)}>{row.number}</button> },
  ]} /></>;
}

export function PaymentsPage() {
  const [period, setPeriod] = useState(thisMonth);
  const { data, error, reload } = useLoad<Payment[]>(`payments?${query(period)}`);
  const paid = (data ?? []).filter((one) => one.state === 'paid');
  return (
    <Page title="Payments">
      <div className="filters"><PeriodPick value={period} onChange={setPeriod} /></div>
      {!data ? <Loading error={error} /> : <>
        <div className="tiles"><Tile label="Received">{rupees(paid.reduce((all, one) => all + one.amount, 0))}<small>{paid.length} {paid.length === 1 ? 'payment' : 'payments'}</small></Tile></div>
        <PaymentTable rows={data} shop onChange={reload} />
      </>}
    </Page>
  );
}

// ---- Plans ----

interface Plan {
  id: string; name: string; about: string; price_month: number | null; price_year: number | null; max_users: number | null; max_stores: number | null;
  left_out: string[]; on_sale: boolean; position: number; shops: number;
}
interface Tabs { feature: string; tabs: { code: string; label: string; fixed: boolean }[] }

/** For choosing a shop's plan. Someone who may not see the plans still sees the present one. */
export function usePlans(shop: Shop): [string, string][] {
  const { can } = useMe();
  const { data } = useLoad<{ plans: Plan[] }>(can('money.plans.view') ? 'plans' : null);
  return data ? data.plans.map((one) => [one.id, one.on_sale ? one.name : `${one.name} (not on sale)`]) : [[shop.plan_id, shop.plan]];
}

export function PlansPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<{ plans: Plan[]; tabs: Tabs[] }>('plans');
  const [open, setOpen] = useState<Plan | 'new'>();
  const [removing, setRemoving] = useState<Plan>();
  const edit = can('money.plans.edit');
  const priceless = data?.plans.every((one) => one.price_month === null && one.price_year === null);
  return (
    <Page title="Plans and prices" actions={edit && <button className="primary" onClick={() => setOpen('new')}>Add plan</button>}>
      {priceless && <div className="warning">No plan has a price yet, so shops cannot pay. Open a plan and fill in its price.</div>}
      {!data ? <Loading error={error} /> : <Table rows={data.plans} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} columns={[
        { title: 'Plan', get: (row) => row.name, show: (row) => <>{row.name}{!row.on_sale && <> <Tag>Not on sale</Tag></>}</> },
        { title: 'A month', get: (row) => row.price_month, kind: 'money' }, { title: 'A year', get: (row) => row.price_year, kind: 'money' },
        { title: 'People', get: (row) => row.max_users ?? 'Any' }, { title: 'Stores', get: (row) => row.max_stores ?? 'Any' },
        { title: 'Leaves out', get: (row) => (row.left_out.length ? `${row.left_out.length} tabs` : 'Nothing') },
        { title: 'Shops', get: (row) => row.shops, kind: 'count' },
      ]} />}
      {open && data && <PlanDialog plan={open === 'new' ? undefined : open} tabs={data.tabs} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }}
        onRemove={() => { setRemoving(open as Plan); setOpen(undefined); }} />}
      {removing && <Confirm title={`Delete ${removing.name}?`} label="Delete plan" text="Only a plan that no shop ever had can be deleted." onClose={() => setRemoving(undefined)}
        action={async () => { await remove(`plans/${removing.id}`); setRemoving(undefined); reload(); }} />}
    </Page>
  );
}

function PlanDialog({ plan, tabs, onClose, onSaved, onRemove }: { plan?: Plan; tabs: Tabs[]; onClose: () => void; onSaved: () => void; onRemove: () => void }) {
  const [form, setForm] = useState<Omit<Plan, 'id' | 'shops'>>(() => {
    if (!plan) return { name: '', about: '', price_month: null, price_year: null, max_users: null, max_stores: null, left_out: [], on_sale: true, position: 0 };
    const { id: _id, shops: _shops, ...rest } = plan;
    return rest;
  });
  const set = (part: Partial<typeof form>) => setForm((old) => ({ ...old, ...part }));
  return (
    <Dialog title={plan?.name ?? 'Add plan'} onClose={onClose} wide>
      <Form onCancel={onClose} save={async () => { await (plan ? put(`plans/${plan.id}`, form) : post('plans', form)); onSaved(); }}>
        {plan && plan.shops > 0 && <p className="quiet">{plan.shops} {plan.shops === 1 ? 'shop has' : 'shops have'} this plan. A new price counts from their next payment. Tabs and limits change for them at once.</p>}
        <div className="grid">
          <Text label="Name" value={form.name} onChange={(name) => set({ name })} required maxLength={120} autoFocus />
          <Amount label="Price for a month, ₹ with GST" hint="Empty: cannot be bought by the month" value={form.price_month} onChange={(price_month) => set({ price_month })} />
          <Amount label="Price for a year, ₹ with GST" hint="Empty: cannot be bought by the year" value={form.price_year} onChange={(price_year) => set({ price_year })} />
          <Field label="Most people who can sign in" hint="Empty: no limit"><NumberInput places={0} value={form.max_users} onChange={(max_users) => set({ max_users })} /></Field>
          <Field label="Most stores" hint="Empty: no limit"><NumberInput places={0} value={form.max_stores} onChange={(max_stores) => set({ max_stores })} /></Field>
          <Field label="Place in the list" hint="Lower comes first"><NumberInput places={0} value={form.position} onChange={(position) => set({ position: position ?? 0 })} required /></Field>
        </div>
        <Text label="In a few words" value={form.about} onChange={(about) => set({ about })} maxLength={300} placeholder="For one shop with one counter" />
        <label className="check"><input type="checkbox" checked={form.on_sale} onChange={(event) => set({ on_sale: event.target.checked })} /> On sale</label>
        <table className="grid-table"><thead><tr><th>Tab</th><th>In this plan</th></tr></thead>
          {tabs.map((group) => <tbody key={group.feature}><tr><th colSpan={2}>{group.feature}</th></tr>
            {group.tabs.map((tab) => <tr key={tab.code}><td>{tab.label}</td><td>
              <input type="checkbox" aria-label={tab.label} disabled={tab.fixed} title={tab.fixed ? 'Every plan has this' : undefined} checked={!form.left_out.includes(tab.code)}
                onChange={(event) => set({ left_out: event.target.checked ? form.left_out.filter((one) => one !== tab.code) : [...form.left_out, tab.code] })} /></td></tr>)}</tbody>)}
        </table>
        {plan && plan.shops === 0 && <button type="button" className="plain link" onClick={onRemove}>Delete this plan</button>}
      </Form>
    </Dialog>
  );
}
