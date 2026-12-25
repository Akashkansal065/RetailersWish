// What a counter keeps on its own device so that it can bill without internet.
import { ApiError, get as fetchFrom, post, type Batch, type Business, type Credit, type Customer, type Delivery, type Doctor, type Goods, type Item, type Line, type Me, type OfferUsed, type Payment, type Prescription, type PriceList } from './api';
import { financialYear, isoDay } from './format';
import type { Offer } from './offers';
import { inside, roundOff, sum, taxOf, times } from './taxes';

export interface CounterData {
  business: Business; store: { id: string; name: string; address: string; drug_licence?: string; pharmacist?: string; fssai?: string }; items: Item[]; customers: Customer[]; levels?: { id: string; name: string; points_percent?: number }[];
  salespeople?: { id: string; name: string }[]; offers?: Offer[]; batches?: Batch[]; serials?: { item_id: string; number: string }[];
  price_lists?: PriceList[]; doctors?: Doctor[];
  last_seq: { year: string; seq: number };
  marks?: { items: string; customers: string }; // Which lists these are, so that the server sends them only when they change.
}
export interface Counter { code: string; name: string; business_id: string }
export interface Bill {
  id: string; counter: string; seq: number; number: string; at: string; user_id: string;
  party_id: string | null; party_name: string; party_gstin: string | null; place: string;
  interstate: boolean; gst_scheme: Business['gst_scheme']; lines: Line[]; round_off: number;
  total: number; payments: Payment[]; credits?: Credit[]; points?: Points | null; offers?: OfferUsed[]; note: string; coupon?: string;
  order_id?: string | null; from_id?: string | null; advance?: number; salesperson_id?: string | null; delivery?: Delivery | null; rx?: Prescription | null;
}
export interface Points { points: number; amount: number }
export interface StoredBill {
  id: string; business_id: string; cashier: string; state: 'waiting' | 'sent' | 'refused';
  reason?: string; bill: Bill; earned?: number;
  print?: { address?: string; licence?: string; due: string | null; goods: Goods[] }; // Only for printing it from here.
}

let opening: Promise<IDBDatabase> | undefined;
function database(): Promise<IDBDatabase> {
  opening ??= new Promise((resolve, reject) => {
    const request = indexedDB.open('retailerswish', 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore('settings');
      request.result.createObjectStore('sequences');
      request.result.createObjectStore('bills', { keyPath: 'id' }).createIndex('state', 'state');
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  return opening;
}

/** Runs work and resolves only once the browser says the data is on disk. */
async function transact<T>(
  stores: string | string[], mode: IDBTransactionMode, work: (tx: IDBTransaction, done: (value: T) => void) => void,
): Promise<T> {
  const db = await database();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(stores, mode, { durability: 'strict' });
    let result: T;
    tx.oncomplete = () => resolve(result);
    tx.onabort = () => reject(tx.error ?? new Error('The device could not save this'));
    work(tx, (value) => { result = value; });
  });
}

export const read = <T>(key: string) => transact<T | undefined>('settings', 'readonly', (tx, done) => {
  const request = tx.objectStore('settings').get(key);
  request.onsuccess = () => done(request.result);
});
export const write = (key: string, value: unknown) =>
  transact<void>('settings', 'readwrite', (tx) => { tx.objectStore('settings').put(value, key); });
export const forget = (key: string) =>
  transact<void>('settings', 'readwrite', (tx) => { tx.objectStore('settings').delete(key); });

const billsIn = (state: StoredBill['state']) =>
  transact<StoredBill[]>('bills', 'readonly', (tx, done) => {
    const request = tx.objectStore('bills').index('state').getAll(state);
    request.onsuccess = () => done(request.result);
  });

/** Bills that the server does not have yet, for one shop. */
export async function unsent(businessId: string): Promise<StoredBill[]> {
  const bills = [...await billsIn('waiting'), ...await billsIn('refused')];
  return bills.filter((one) => one.business_id === businessId)
    .sort((a, b) => a.bill.at.localeCompare(b.bill.at));
}

// ---- Setting up ----

export async function takeCounter(name: string, me: Me): Promise<Counter> {
  let device = await read<string>('device');
  if (!device) {
    device = crypto.randomUUID();
    await write('device', device);
  }
  const { code } = await post<{ code: string }>('counters', { name, device_id: device });
  const counter = { code, name, business_id: me.business_id };
  await forget(`data:${me.business_id}`); // It may be about another store.
  await write(`counter:${me.business_id}`, counter);
  void navigator.storage?.persist?.(); // Ask the browser not to clear unsent bills.
  return counter;
}

/** After a clean start the numbers begin at 1 again. */
const seriesOf = (counter: Counter, year: string, { cleaned_at }: Business) => `${counter.business_id}/${counter.code}/${year}${cleaned_at ? `/${cleaned_at}` : ''}`;

/** A list as the server sends it: rows only when this device has another one, and apart from them what changes with every bill. */
interface News<T> { mark: string; rows: T[] | null; now: Record<string, unknown[]> }
export const join = <T extends object>({ rows, now }: News<T>, had: T[] = []): T[] => {
  const fields = Object.entries(now);
  return (rows ?? had).map((row, place) => ({ ...row, ...Object.fromEntries(fields.map(([field, values]) => [field, values[place]])) }));
};

export async function refreshData(counter: Counter): Promise<CounterData> {
  const had = await read<CounterData>(`data:${counter.business_id}`);
  const found = await fetchFrom<Omit<CounterData, 'items' | 'customers'> & { items: News<Item>; customers: News<Customer> }>(
    `counter-data?code=${counter.code}&items_mark=${had?.marks?.items ?? ''}&customers_mark=${had?.marks?.customers ?? ''}`);
  const data: CounterData = {
    ...found, items: join(found.items, had?.items), customers: join(found.customers, had?.customers),
    marks: { items: found.items.mark, customers: found.customers.mark },
  };
  await write(`data:${counter.business_id}`, data);
  // Never number below what the server already has, for example after the browser
  // was restored from an old backup.
  const key = seriesOf(counter, data.last_seq.year, data.business);
  const waiting = (await billsIn('waiting')).filter((one) => one.business_id === counter.business_id && one.bill.counter === counter.code
    && one.bill.number.split('/')[1] === data.last_seq.year && one.bill.at > (data.business.cleaned_at ?? '')).map((one) => one.bill.seq);
  const last = Math.max(data.last_seq.seq, ...waiting);
  await transact<void>('sequences', 'readwrite', (tx) => {
    const store = tx.objectStore('sequences');
    const request = store.get(key);
    request.onsuccess = () => {
      if ((request.result ?? 0) < last) store.put(last, key);
    };
  });
  return data;
}

// ---- Making a bill ----

export interface Draft {
  lines: Line[]; customer: Customer | null; place: string; payments: Payment[]; credits: Credit[]; points: Points | null; offers: OfferUsed[]; note: string;
  coupon?: string; from?: string | null; order: { id: string } | null; advance: number; salesperson: string; delivery: Delivery | null;
  rx?: Prescription | null; goods?: Goods[]; ref?: string;
}

export function totals(lines: Line[], interstate: boolean) {
  const nets = lines.map((line) => times(line.price, line.qty) - line.discount);
  const net = sum(nets);
  const taxes = lines.map((line, place) => inside(nets[place], line.gst_bp, interstate));
  return {
    nets, taxes, net,
    discount: sum(lines.map((line) => line.discount)),
    taxable: sum(taxes.map((tax) => tax.taxable)),
    tax: sum(taxes.map(taxOf)),
    round_off: roundOff(net),
    total: net + roundOff(net),
  };
}

/**
 * Takes the next number and stores the bill in one step. Either both happen or
 * neither does, even with two tabs open or a power cut in the middle.
 */
export function storeBill(draft: Draft, counter: Counter, { business, levels }: Pick<CounterData, 'business' | 'levels'>, me: Me): Promise<StoredBill> {
  const now = new Date();
  const year = financialYear(now);
  const interstate = Boolean(draft.place && draft.place !== business.state_code);
  const { round_off, total } = totals(draft.lines, interstate);
  const { customer } = draft;
  const paid = sum([...draft.payments, ...draft.credits].map((one) => one.amount)) + (draft.points?.amount ?? 0) + draft.advance;
  const due = customer?.credit_days != null && paid < total ? isoDay(customer.credit_days) : null;
  // The server works out the same number in app/loyalty.py.
  const level = customer?.level_id && (!customer.member_until || customer.member_until >= isoDay()) ? levels?.find((one) => one.id === customer.level_id) : undefined;
  const earned = customer && business.point_spend ? Math.floor(((total - (draft.points?.amount ?? 0)) * (level?.points_percent ?? 100)) / (business.point_spend * 100)) : 0;
  return transact(['sequences', 'bills'], 'readwrite', (tx, done) => {
    const sequences = tx.objectStore('sequences');
    const key = seriesOf(counter, year, business);
    const request = sequences.get(key);
    request.onsuccess = () => {
      const seq = (request.result ?? 0) + 1;
      const stored: StoredBill = {
        id: crypto.randomUUID(), business_id: counter.business_id, cashier: me.name, state: 'waiting',
        earned,
        print: { address: customer?.address, licence: customer?.drug_licence, due, goods: draft.goods ?? [] },
        bill: {
          id: '', counter: counter.code, seq, number: `${counter.code}/${year}/${String(seq).padStart(6, '0')}`,
          at: now.toISOString(), user_id: me.id,
          party_id: draft.customer?.id ?? null, party_name: draft.customer?.name ?? '',
          party_gstin: draft.customer?.gstin ?? null,
          place: draft.place, interstate, gst_scheme: business.gst_scheme,
          lines: draft.lines, round_off, total, payments: draft.payments, credits: draft.credits, points: draft.points, offers: draft.offers, note: draft.note, ...(draft.coupon ? { coupon: draft.coupon } : {}), ...(draft.ref ? { party_ref: draft.ref } : {}),
          order_id: draft.order?.id ?? null, ...(draft.from ? { from_id: draft.from } : {}), advance: draft.advance, salesperson_id: draft.salesperson || null, delivery: draft.delivery, rx: draft.rx ?? null,
        },
      };
      stored.bill.id = stored.id;
      sequences.put(seq, key);
      tx.objectStore('bills').add(stored);
      done(stored);
    };
  });
}

// ---- Sending to the server ----

async function settle(results: { id: string; status: string; reason?: string }[]) {
  await transact<void>('bills', 'readwrite', (tx) => {
    const store = tx.objectStore('bills');
    for (const result of results) {
      const request = store.get(result.id);
      request.onsuccess = () => {
        const bill = request.result as StoredBill | undefined;
        if (!bill) return;
        bill.state = result.status === 'refused' ? 'refused' : 'sent';
        bill.reason = result.reason;
        store.put(bill);
      };
    }
  });
}

/** The server has these, so keep only a few days of them on the device. */
async function clearOldBills() {
  const old = new Date(Date.now() - 7 * 86_400_000).toISOString();
  const ids = (await billsIn('sent')).filter((one) => one.bill.at < old).map((one) => one.id);
  if (ids.length) {
    await transact<void>('bills', 'readwrite', (tx) => {
      for (const id of ids) tx.objectStore('bills').delete(id);
    });
  }
}

/**
 * Sends waiting bills. A bill stays "waiting" until the server confirms it, so a
 * lost reply only means it is sent again, and the server ignores repeats.
 */
export async function sendBills(me: Me): Promise<void> {
  await navigator.locks.request('send bills', { ifAvailable: true }, async (lock) => {
    if (!lock) return;
    for (;;) {
      const waiting = (await billsIn('waiting'))
        .filter((one) => one.business_id === me.business_id)
        .sort((a, b) => a.bill.at.localeCompare(b.bill.at)).slice(0, 50);
      if (!waiting.length) break;
      await settle(await post('bills', waiting.map((one) => one.bill)));
    }
    await clearOldBills();
  });
}

/** Lets refused bills be tried again, for example after the owner fixed a setting. */
export async function retryRefused(businessId: string) {
  const refused = (await billsIn('refused')).filter((one) => one.business_id === businessId);
  await transact<void>('bills', 'readwrite', (tx) => {
    for (const one of refused) tx.objectStore('bills').put({ ...one, state: 'waiting', reason: undefined });
  });
}

export const recentBills = async (businessId: string) =>
  (await Promise.all([billsIn('waiting'), billsIn('refused'), billsIn('sent')])).flat()
    .filter((one) => one.business_id === businessId)
    .sort((a, b) => b.bill.at.localeCompare(a.bill.at)).slice(0, 10);

// ---- Orders, visits and collections made on a beat ----

/** Something to send to the server, in the order it was made. */
export interface Queued { id: string; path: string; body: { id: string; party_id: string }; title: string; at: string; error?: string }
const queueOf = (me: Me) => `outbox:${me.business_id}/${me.id}`;

const changeQueue = (me: Me, change: (old: Queued[]) => Queued[]) => transact<void>('settings', 'readwrite', (tx) => {
  const store = tx.objectStore('settings');
  const request = store.get(queueOf(me));
  request.onsuccess = () => { store.put(change(request.result ?? []), queueOf(me)); };
});
export const queued = async (me: Me) => (await read<Queued[]>(queueOf(me))) ?? [];
export const enqueue = (me: Me, one: Omit<Queued, 'at'>) => changeQueue(me, (old) => [...old, { ...one, at: new Date().toISOString() }]);
export const dequeue = (me: Me, id: string) => changeQueue(me, (old) => old.filter((one) => one.id !== id));

/** The server ignores repeats, so a lost reply does no harm. Without internet this throws Offline. */
export async function sendQueue(me: Me): Promise<void> {
  await navigator.locks.request('send outbox', { ifAvailable: true }, async (lock) => {
    if (!lock) return;
    for (const one of await queued(me)) {
      try {
        await post(one.path, one.body);
      } catch (reason) {
        // Signed out or a server fault may pass. Anything else needs the person.
        if (!(reason instanceof ApiError) || reason.status === 401 || reason.status >= 500) throw reason;
        await changeQueue(me, (old) => old.map((other) => (other.id === one.id ? { ...other, error: reason.message } : other)));
        continue;
      }
      await dequeue(me, one.id);
    }
  });
}
