import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, get, Offline, post, type Batch, type Me, type Credit, type Customer, type Delivery, type Document, type Item, type Payment, type Prescription } from '../api';
import { addQty, belowCost, billLines, discountOf, freeOf, keyOf, offersUsed, priceCart, settleUp, takeCredits, voucherCode, type CartLine, type Paying, type PayBy, type Priced } from '../cart';
import {
  read, recentBills, refreshData, retryRefused, sendBills, storeBill, takeCounter, totals, unsent, write,
  type Counter, type CounterData, type StoredBill,
} from '../device';
import { day, isoDay, monthOf, packs, quantity, rupees, STATES, whatsapp, when } from '../format';
import { forMember, nearly, runningOn, withCoupon } from '../offers';
import { billMessage, billText, fromCounter, printDocument, shopDetails, usePrinters } from '../printing';
import { AskApproval, askingFor, type Asking } from '../approval';
import { sum } from '../taxes';
import { Amount, byCode, Dialog, Finder, Form, NumberInput, Page, Pick, Problem, QtyInput, Tag, Text, useAction, useMe, useTyping } from '../ui';
import { Qr, upiLink } from '../qr';
import { asRefund, MoneyBack, useReturn } from './Bills';
import { cashTaken, useScale } from '../devices';
import { readScale, weighed } from '../scale';
import { openSecondScreen, shows } from '../second';
import { DeliveryForm } from './Deliveries';
import { PrescriptionForm, SameSalt } from './Medical';
import { PartyForm } from './Parties';
import { OrderForm } from './SaleOrders';
import { LastBills } from './SellingMore';

interface Cart {
  lines: CartLine[]; customer: Customer | null; coupon: string; discount: string; place: string; note: string; paying: Paying;
  credits: Credit[]; exchange: Exchange | null; points: number | null;
  from: string | null; // The repair or online order whose agreed prices these are.
  order: { id: string; number: string; advance: number } | null; ref: string; salesperson: string; delivery: Delivery | null; rx: Prescription | null;
  approval?: { id: string; plan: string; unpaid: number }; // Someone agreed to exactly these goods.
}
/** Old goods coming back while this bill sells their replacement. */
interface Exchange { id: string; code: string; bill_id: string; number: string; lines: { line: number; qty: number }[]; total: number; dues: boolean; how: string }
/** A line after its offers and its own discount. A discount on the whole bill is shown below. */
function lineTotal(line: CartLine, { gross, off }: Priced): number {
  return gross - off - (discountOf(line.discount, gross - off) ?? 0);
}
const EMPTY: Cart = {
  lines: [], customer: null, coupon: '', discount: '', place: '', note: '',
  paying: { by: 'cash', cash: null, upi: null, card: null },
  credits: [], exchange: null, points: null, from: null, order: null, ref: '', salesperson: '', delivery: null, rx: null,
};
interface Held { at: string; cart: Cart }

/** Puts something to bill on this device's counter. A bill that was being made there is held. */
export async function openOnCounter(me: Me, cart: Partial<Cart>) {
  const cartKey = `cart:${me.business_id}`, heldKey = `held:${me.business_id}`;
  const [now, held] = await Promise.all([read<Cart>(cartKey), read<Held[]>(heldKey)]);
  if (now?.lines.length) await write(heldKey, [...(held ?? []), { at: new Date().toISOString(), cart: now }]);
  await write(cartKey, { ...EMPTY, ...cart } satisfies Cart);
  location.hash = '#/counter';
}

export function CounterPage() {
  const { me, store } = useMe();
  const [counter, setCounter] = useState<Counter | null>();
  const [data, setData] = useState<CounterData>();
  const [error, setError] = useState('');
  const [moving, setMoving] = useState(false);

  const refresh = useCallback(async (from: Counter) => {
    try {
      setData(await refreshData(from));
      setError('');
    } catch (problem) {
      if (!(problem instanceof Offline)) setError((problem as Error).message);
    }
  }, []);

  useEffect(() => {
    void (async () => {
      const saved = await read<Counter>(`counter:${me.business_id}`);
      if (!saved) return setCounter(null);
      setData(await read<CounterData>(`data:${me.business_id}`));
      setCounter(saved);
      await refresh(saved);
    })();
  }, [me.business_id, refresh]);

  // Prices change during the day.
  useEffect(() => {
    if (!counter) return;
    const timer = setInterval(() => void refresh(counter), 5 * 60_000);
    return () => clearInterval(timer);
  }, [counter, refresh]);

  if (counter === undefined) return null;
  const elsewhere = data && store && data.store.id !== store.id ? data.store.name : '';
  if (counter === null || moving || (elsewhere && me.store_id)) {
    return <SetUp from={elsewhere} onReady={(ready) => { setMoving(false); setData(undefined); setCounter(ready); void refresh(ready); }} />;
  }
  if (!data) {
    return (
      <Page title="Make bills">
        <p>This device needs the internet once to load the item list.</p>
        <Problem text={error} />
        <button className="primary" onClick={() => void refresh(counter)}>Try again</button>
      </Page>
    );
  }
  return <>{elsewhere && (
    <div className="warning">This device makes bills for <b>{elsewhere}</b>, not for {store!.name}.{' '}
      <button className="plain link" onClick={() => setMoving(true)}>Set it up for {store!.name}</button></div>
  )}<Billing counter={counter} data={data} problem={error} onRefresh={() => refresh(counter)} /></>;
}

function SetUp({ from, onReady }: { from: string; onReady: (counter: Counter) => void }) {
  const { me, store, several } = useMe();
  const [name, setName] = useState('Counter 1');
  if (several) return <Page title="Set up this counter"><p>Choose this device's store at the top of the menu.</p></Page>;
  return (
    <Page title="Set up this counter">
      <div className="card narrow">
        {from && <p>This device made bills for {from}. It gets a new bill number series for {store!.name}. Bills not sent yet still go to {from}.</p>}
        <Form label="Start billing" save={async () => onReady(await takeCounter(name, me))}>
          <Text label="Counter name" value={name} onChange={setName} required maxLength={120} autoFocus
            hint="Each device gets its own bill number series, so two counters never use the same number." />
        </Form>
      </div>
    </Page>
  );
}

function Billing({ counter, data, problem, onRefresh }: {
  counter: Counter; data: CounterData; problem: string; onRefresh: () => Promise<void>;
}) {
  const { me, can } = useMe();
  const { business } = data;
  const [cart, setCartState] = useState<Cart>(EMPTY);
  const [held, setHeldState] = useState<Held[]>([]);
  const [ready, setReady] = useState(false);
  const [last, setLast] = useState<{ stored: StoredBill; change: number; returned?: string; kept: number }>();
  const [waiting, setWaiting] = useState<StoredBill[]>([]);
  const [online, setOnline] = useState(true);
  const [error, setError] = useState('');
  const [dialog, setDialog] = useState<'bills' | 'held' | 'customer' | 'credit' | 'exchange' | 'order' | 'delivery' | 'rx' | 'last' | null>(null);
  const [choosing, setChoosing] = useState<{ item: Item; batches: Batch[]; line?: string }>();
  const [swapping, setSwapping] = useState<CartLine>();
  const [asking, setAsking] = useState<{ item: Item; qty: number }>();
  const [approving, setApproving] = useState<{ asking: Asking; approved: (id: string) => Promise<unknown> | void }>();
  const [printers] = usePrinters();
  const scale = useScale();
  const scan = useRef<HTMLInputElement>(null);
  const saving = useRef(false);
  const typing = useTyping();

  // The bill being made survives a closed tab or a power cut.
  const cartKey = `cart:${me.business_id}`, heldKey = `held:${me.business_id}`;
  const setCart = (change: Cart | ((old: Cart) => Cart)) => {
    setError('');
    setCartState((old) => (typeof change === 'function' ? change(old) : change));
  };
  useEffect(() => { if (ready) void write(cartKey, cart); }, [cart, cartKey, ready]);
  const setHeld = (next: Held[]) => { setHeldState(next); void write(heldKey, next); };
  useEffect(() => {
    void (async () => {
      const [savedCart, savedHeld] = await Promise.all([read<Cart>(cartKey), read<Held[]>(heldKey)]);
      if (savedCart) setCartState({ ...EMPTY, ...savedCart });
      if (savedHeld) setHeldState(savedHeld);
      setReady(true);
    })();
  }, [cartKey, heldKey]);

  const send = useCallback(async () => {
    try {
      await sendBills(me);
      setOnline(true);
    } catch (reason) {
      setOnline(!(reason instanceof Offline));
      if (reason instanceof ApiError) setError(reason.message);
    }
    setWaiting(await unsent(me.business_id));
  }, [me]);
  useEffect(() => {
    void send();
    const timer = setInterval(() => void send(), 15_000);
    const now = () => void send();
    window.addEventListener('online', now);
    return () => { clearInterval(timer); window.removeEventListener('online', now); };
  }, [send]);

  // Use today's prices for an unfinished bill, and drop items that are gone.
  const items = useMemo(() => new Map(data.items.map((item) => [item.id, item])), [data.items]);
  const lines = cart.lines.flatMap((line) => {
    const item = items.get(line.item.id);
    return item ? [{ ...line, item }] : [];
  });
  const interstate = Boolean(cart.place && cart.place !== business.state_code);
  // Points and prices may have changed since the customer was chosen.
  const customer = cart.customer && (data.customers.find((one) => one.id === cart.customer!.id) ?? cart.customer);
  const coupon = cart.coupon.trim().toUpperCase();
  const offers = withCoupon(forMember(runningOn(data.offers ?? [], isoDay()), customer, isoDay()), coupon);
  const level = customer?.level_id && (!customer.member_until || customer.member_until >= isoDay()) ? data.levels?.find((one) => one.id === customer.level_id)?.name : '';
  const list = data.price_lists?.find((one) => one.id === customer?.price_list_id) ?? null;
  const priced = priceCart(lines, offers, customer?.wholesale, list);
  const given = offersUsed(priced, offers);
  const couponWorks = given.some((one) => offers.find((offer) => offer.id === one.id)?.code);
  const bill = billLines(lines, cart.discount, business.gst_scheme === 'regular', priced);
  const sums = totals(bill ?? [], interstate);
  const back = cart.exchange ? Math.min(cart.exchange.total, sums.total) : 0;
  const credits = takeCredits(sums.total - back, cart.credits);
  const unpaid = sums.total - back - sum(credits.map((one) => one.amount));
  const worth = business.point_spend ? business.point_value : 0;
  const mostPoints = worth ? Math.max(0, Math.min(customer?.points ?? 0, Math.floor(unpaid / worth))) : 0;
  const points = Math.min(cart.points ?? 0, mostPoints);
  // An advance is already on the customer's account, so this part of the bill goes there too.
  const advance = customer && cart.order ? Math.min(cart.order.advance, unpaid - points * worth) : 0;
  const settled = settleUp(unpaid - points * worth - advance, cart.paying);
  const upi = sum(settled.payments.filter((one) => one.method === 'upi').map((one) => one.amount));
  const spare = cart.exchange ? cart.exchange.total - back : 0;
  // Some items have a limit of their own, such as none on milk.
  const mayGive = sum(priced.map((line, place) => line.gross * (lines[place].item.discount_limit ?? business.discount_limit)));
  const overLimit = (sums.discount - sum(given.map((one) => one.amount))) * 100 > mayGive && !can('billing.discounts.edit');
  const hints = cart.exchange ? [] : nearly(lines.map((line, place) => ({ item: line.item, price: priced[place].price, qty: line.qty ?? 0, wholesale: priced[place].wholesale || line.agreed !== undefined })),
    offers, priced.map((line) => line.gross - line.off), (id) => items.get(id)?.name ?? '');
  const refused = waiting.filter((one) => one.state === 'refused');

  /** Too few would be left for the customers who ordered it. */
  const heldBack = (item: Item) => Boolean(item.held) && item.stock != null
    && item.stock - sum(lines.filter((line) => line.item.id === item.id).map((line) => line.qty ?? 0)) < item.held!;
  /** More on the bill than the store has. A kit is as short as its scarcest part. */
  const lacking = (item: Item) => business.stock_check !== 'off' && item.stock != null && (!item.is_service || Boolean(item.parts?.length))
    && sum(lines.filter((line) => line.item.id === item.id).map((line) => (line.qty ?? 0) + freeOf(line))) > Math.max(item.stock, 0);
  const batchesOf = (item: Item) => (data.batches ?? []).filter((one) => one.item_id === item.id && (!one.expires || one.expires >= isoDay()));
  /** Free goods come out of the same batch. */
  const short = (line: CartLine) => Boolean(line.batch) && (line.qty ?? 0) + freeOf(line) > line.batch!.qty;
  // Another chemist buys on a licence. Everyone else needs a prescription.
  const controlled = business.medical && !customer?.wholesale && lines.some((line) => line.item.schedule
    && (business.rx_ask !== 'H1' || line.item.schedule !== 'H'));
  const unlicensed = business.medical && customer?.wholesale && !customer.drug_licence && lines.some((line) => line.item.schedule);
  /** A registered customer of another state pays IGST, unless the goods stay here. The cashier can change it. */
  const placeOf = ({ gstin }: Customer) => (business.gst_scheme === 'regular' && business.state_code && gstin && gstin.slice(0, 2) !== business.state_code ? gstin.slice(0, 2) : '');
  const withFree = business.distributor || lines.some((line) => line.item.scheme_buy || line.free);

  // Above a limit someone can agree, to these goods for this customer and to this much credit.
  const owed = settled.due + advance;
  const plan = { lines: bill ?? [], offers: given, party_id: customer?.id ?? null, advance };
  const agreed = Boolean(cart.approval && cart.approval.plan === JSON.stringify(plan) && owed <= cart.approval.unpaid);
  const tooMuch = customer && settled.due > 0 && !can('customers.limits.edit')
    ? customer.credit_left != null && owed > customer.credit_left ? `${customer.name} may only take ${rupees(Math.max(0, customer.credit_left))} more on credit.`
      : (customer.overdue ?? 0) > 0 ? `${customer.name} has ${rupees(customer.overdue)} overdue. Take a payment first.` : '' : '';
  const limit = agreed ? '' : overLimit ? (lines.some((line) => line.item.discount_limit != null) ? 'The discount is above the limit for these items.' : `Your discount limit is ${business.discount_limit}%.`) : settled.error ? '' : tooMuch;

  const stop = !lines.length ? 'Scan an item to start a bill.'
    : !bill ? 'Check the quantities and discounts.'
      : lines.some((line) => line.item.tracks_serials && (line.serials?.length ?? 0) * 1000 !== line.qty) ? 'Scan the serial number of each piece.'
      : controlled && !cart.rx ? 'Enter the doctor and patient for the prescription medicines.'
      : business.stock_check === 'stop' && !can('stock.adjustments.edit') && lines.some((line) => lacking(line.item)) ? `There is not enough ${lines.find((line) => lacking(line.item))!.item.name} in stock.`
      : settled.error ?? (settled.due > 0 && !customer ? 'Choose a customer to give credit.' : limit);

  /** Goods with several MRPs need a choice, and expired goods are stopped here. */
  function add(item: Item, count = 1000) {
    // With a scale, one of something sold by weight is what lies on it.
    const lies = count === 1000 && scale.weight?.grams ? weighed(item, scale.weight) : null;
    if (lies && !scale.weight!.steady) return setError('The scale is still moving. Add the item when it rests.');
    const qty = lies || count;
    if (item.ask_price && !cart.lines.some((line) => line.item.id === item.id)) return setAsking({ item, qty });
    if (item.tracks_batches) {
      const mine = (data.batches ?? []).filter((one) => one.item_id === item.id);
      const fresh = mine.filter((one) => !one.expires || one.expires >= isoDay());
      if (mine.length && !fresh.length) return setError(`${item.name} expired on ${day(mine.at(-1)!.expires!)}. Do not sell it.`);
      if (new Set(fresh.map((one) => `${one.price}/${one.mrp}`)).size > 1) return setChoosing({ item, batches: fresh });
      // The bill must name the batch, also when it is printed without internet.
      if (business.medical && fresh.length) {
        const free = fresh.filter((one) => sum(cart.lines.filter((line) => line.batch?.id === one.id).map((line) => line.qty ?? 0)) < one.qty);
        return put(item, free[0] ?? fresh[0], undefined, qty);
      }
    }
    put(item, undefined, undefined, qty);
  }
  /** A serial number both finds the item and marks which piece is sold. */
  function addSerial(text: string): boolean {
    const found = data.serials?.find((one) => one.number.toLowerCase() === text.toLowerCase());
    const item = found && items.get(found.item_id);
    if (!item) return false;
    if (cart.lines.some((line) => line.item.id === item.id && line.serials?.includes(found.number))) setError(`${found.number} is already on the bill`);
    else put(item, undefined, found.number);
    return true;
  }
  /** What a scanned code can be besides an item's barcode. */
  function addOther(text: string): boolean {
    const weighed = readScale(text, business, data.items);
    if (!weighed) return addSerial(text);
    if (typeof weighed === 'string') setError(weighed);
    else put(weighed.item, undefined, undefined, weighed.qty);
    return true;
  }
  function put(item: Item, batch?: Batch, serial?: string, qty = 1000) {
    setLast(undefined);
    setCart((old) => {
      const place = old.lines.findIndex((line) => line.item.id === item.id && line.batch?.id === batch?.id);
      if (serial) {
        const line = old.lines[place] ?? { item, qty: 0, discount: '' };
        const serials = [...(line.serials ?? []), serial];
        // Scanning the barcode first and then the number is still one piece.
        const next = { ...line, serials, qty: Math.max(line.qty ?? 0, serials.length * 1000) };
        return { ...old, lines: place < 0 ? [...old.lines, next] : old.lines.map((one, i) => (i === place ? next : one)) };
      }
      if (place < 0) return { ...old, lines: [...old.lines, { item, qty, discount: '', batch }] };
      return { ...old, lines: old.lines.map((line, i) => (i === place ? { ...line, qty: addQty(item, line.qty ?? 0, qty) } : line)) };
    });
  }
  /** Sells what this batch has, and takes the rest from the next to expire. */
  function split(line: CartLine, next: Batch) {
    setCart((old) => ({ ...old, lines: old.lines.flatMap((one) => (keyOf(one) === keyOf(line)
      ? [{ ...one, qty: one.batch!.qty, free: undefined }, { ...one, batch: next, qty: addQty(one.item, one.qty ?? 0, -one.batch!.qty), free: undefined }] : [one])) }));
  }
  const change = (key: string, part: Partial<CartLine>) =>
    setCart((old) => ({ ...old, lines: old.lines.map((line) => (keyOf(line) === key ? { ...line, ...part } : line)) }));
  const nextBatch = (line: CartLine) => batchesOf(line.item).find((one) => !cart.lines.some((other) => other.batch?.id === one.id));
  const drop = (key: string) => {
    setCart((old) => ({ ...old, lines: old.lines.filter((line) => keyOf(line) !== key) }));
    scan.current?.focus();
  };
  const pay = (part: Partial<Paying>) => setCart((old) => ({ ...old, paying: { ...old.paying, ...part } }));

  /** The scanner may fire while the cursor is still in a quantity or discount box. */
  function boxEnter(code?: string) {
    scan.current?.focus();
    if (!code) return;
    const found = byCode(data.items, code);
    if (found) add(...found);
    else if (!addOther(code)) setError(`Nothing found for “${code}”`);
  }

  async function finish(): Promise<void> {
    if (stop || saving.current) { setError(stop); return; }
    saving.current = true;
    try {
      let paidWith = credits;
      if (cart.exchange) {
        // The old goods go back first. If this stops halfway, their value stays on the bill as store credit.
        const { id, code, bill_id, lines: returned, total, how } = cart.exchange;
        const { payments } = asRefund(how, spare, code);
        const amount = how === 'credit' ? total : back;
        await post('returns', { id, bill_id, lines: returned, refunds: payments, credit: amount ? { code, amount } : null, note: 'Replacement' });
        setCartState((old) => ({ ...old, exchange: null, credits: [{ code, amount }, ...old.credits] }));
        paidWith = [...(back ? [{ code, amount: back }] : []), ...credits];
      }
      const stored = await storeBill(
        { lines: bill!, coupon: couponWorks ? coupon : '', from: cart.from, order: cart.order, advance, salesperson: cart.salesperson, delivery: cart.delivery, rx: cart.rx, ref: (cart.ref ?? '').trim(),
          goods: lines.map(({ item, batch, qty }) => ({ brand: item.brand, pack: item.pack, schedule: item.schedule,
            batches: batch ? [{ number: batch.number, expires: batch.expires, mrp: batch.mrp, qty: qty! }] : [] })), offers: given, points: points ? { points, amount: points * worth } : null, customer, approval: agreed ? cart.approval!.id : undefined, place: cart.place, payments: settled.payments, credits: paidWith, note: cart.note },
        counter, data, me,
      );
      setLast({ stored, returned: cart.exchange?.id, kept: cart.exchange?.how === 'credit' ? spare : 0, change: settled.change + (cart.exchange && !['dues', 'credit'].includes(cart.exchange.how) ? spare : 0) });
      setCart({ ...EMPTY, salesperson: cart.salesperson }); // Often the same person helps the next customer.
      setWaiting(await unsent(me.business_id));
      if (settled.payments.some((one) => one.method === 'cash')) cashTaken();
      if (printers.auto) printDocument(fromCounter(stored), data, printers.paper);
      scan.current?.focus();
      void send().then(() => customer && onRefresh()); // Their points and dues are different now.
    } catch (reason) {
      const back = askingFor(reason);
      if (back) return setApproving({ asking: back, approved: () => finish() }); // The old goods are worth more than the limit.
      // Nothing was saved, so the bill stays on the screen.
      setError(`The bill was not saved: ${(reason as Error).message}`);
    } finally {
      saving.current = false;
    }
  }
  async function printReturn(id: string) {
    try {
      const doc = await get<Document>(`returns/${id}`);
      printDocument(doc, await shopDetails(me, doc), printers.paper);
    } catch (reason) {
      setError((reason as Error).message);
    }
  }
  function hold() {
    if (!lines.length) return;
    setHeld([...held, { at: new Date().toISOString(), cart }]);
    setCart(EMPTY);
    scan.current?.focus();
  }

  const second = useRef<ReturnType<typeof shows>>(null);
  useEffect(() => {
    const showing = second.current = shows();
    return () => showing.close(business.name);
  }, [business.name]);
  useEffect(() => second.current?.tell({
    shop: business.name, total: sums.total, saved: sums.discount, pay: settled.due + sum(settled.payments.map((one) => one.amount)),
    lines: lines.map((line, place) => ({ name: line.item.name, qty: `${packs(line.qty, line.item.pack)} ${line.item.unit}`, amount: lineTotal(line, priced[place]) })),
    upi: upi > 0 && business.upi_id ? upiLink(business.upi_id, business.name, upi, counter.name) : '',
    ...(last && !lines.length ? { done: { total: last.stored.bill.total, change: last.change } } : {}),
  }));

  const keys = useRef<(event: KeyboardEvent) => void>(() => {});
  keys.current = (event) => {
    if (dialog || choosing || swapping || asking || approving) return;
    const action = { F2: () => scan.current?.focus(), F4: hold, F9: () => void finish() }[event.key];
    if (action) {
      event.preventDefault();
      if (!event.repeat) action();
    } else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey
      && !(event.target as HTMLElement).closest('input, select, textarea, dialog')) {
      scan.current?.focus(); // A scan goes to the scan box wherever the last click was.
    }
  };
  useEffect(() => {
    const listen = (event: KeyboardEvent) => keys.current(event);
    window.addEventListener('keydown', listen);
    return () => window.removeEventListener('keydown', listen);
  }, []);

  return (
    <div className="counter">
      <section>
        <header className="page-head">
          <h1>{counter.name} <Tag>{counter.code}</Tag>{me.stores.length > 1 && <Tag>{data.store.name}</Tag>}</h1>
          <div className="actions">
            <button className="plain" onClick={() => setDialog('bills')}>
              {!online && <Tag tone="warn">No internet, billing works</Tag>}
              {refused.length > 0 ? <Tag tone="warn">{refused.length} not accepted</Tag>
                : waiting.length > 0 ? <Tag tone="warn">{waiting.length} to send</Tag> : <Tag tone="good">All bills sent</Tag>}
            </button>
            {scale.on && <Tag tone={scale.weight?.steady ? 'good' : ''}>{scale.weight ? `Scale ${quantity(scale.weight.grams)} kg` : 'Scale is quiet'}</Tag>}
            <button onClick={openSecondScreen}>Customer's screen</button>
            <button onClick={() => setDialog('held')} disabled={!held.length}>Held bills ({held.length})</button>
          </div>
        </header>
        <Problem text={problem} />
        <Finder list={data.items} onPick={add} onUnknown={addOther} inputRef={scan} autoFocus label="Scan or search items"
          placeholder={business.medical ? 'Scan a barcode, or type a medicine or its salt (F2)' : 'Scan a barcode, or type an item name (F2)'} />
        {last && (
          <div className="done" role="status">
            <div><b>{last.stored.bill.number}</b> saved, {rupees(last.stored.bill.total)}</div>
            {last.change > 0 && <div className="change">Give back {rupees(last.change)}</div>}
            {last.kept > 0 && <div className="change">{rupees(last.kept)} stays as store credit. Print the credit note: the customer needs its code.</div>}
            {last.returned && <button onClick={() => void printReturn(last.returned!)}>Print credit note</button>}
            <button onClick={() => printDocument(fromCounter(last.stored), data, printers.paper)}>Print{printers.auto ? ' again' : ''}</button>
            <button onClick={() => void billMessage(last.stored.bill.id, billText(fromCounter(last.stored), business.name, business.bill_footer)).then((text) => whatsapp(data.customers.find((one) => one.id === last.stored.bill.party_id)?.phone ?? '', text))}>WhatsApp</button>
          </div>
        )}
        {lines.length > 0 && (
          <div className="table-box">
            <table className="cart">
              <thead><tr><th>Item</th><th className="number">Price</th><th>Quantity</th>{withFree && <th>Free</th>}<th>Discount</th><th className="number">Amount</th><th /></tr></thead>
              <tbody>{lines.map((line, place) => (
                <tr key={keyOf(line)}>
                  <td>{line.item.name}<small>{line.batch ? [`Batch ${line.batch.number}`, line.batch.mrp != null && `MRP ${rupees(line.batch.mrp)}`, line.batch.expires && `expires ${business.medical ? monthOf(line.batch.expires) : day(line.batch.expires)}`].filter(Boolean).join(', ')
                    : line.item.mrp != null && `MRP ${rupees(line.item.mrp)}`}</small>
                    {line.serials?.map((one) => <Tag key={one}>{one} <button className="plain" aria-label={`Remove ${one}`}
                      onClick={() => change(keyOf(line), { serials: line.serials!.filter((other) => other !== one), qty: Math.max(0, line.qty! - 1000) || null })}>✕</button></Tag>)}
                    {line.item.schedule && business.medical && <Tag tone="warn">Schedule {line.item.schedule}</Tag>}
                    {short(line) && <Tag tone="warn">Only {packs(line.batch!.qty, line.item.pack)} in this batch</Tag>}
                    {short(line) && nextBatch(line) && line.batch!.qty > 0 && (line.qty ?? 0) > line.batch!.qty && <button className="plain link" onClick={() => split(line, nextBatch(line)!)}>Take the rest from batch {nextBatch(line)!.number}</button>}
                    {business.medical && <div className="under">
                      {line.batch && batchesOf(line.item).length > 1 && <button className="plain link" tabIndex={-1} onClick={() => setChoosing({ item: line.item, line: keyOf(line),
                        batches: batchesOf(line.item).filter((one) => one.id === line.batch!.id || !cart.lines.some((other) => other.batch?.id === one.id)) })}>Other batch</button>}
                      {line.item.salt && <button className="plain link" tabIndex={-1} onClick={() => setSwapping(line)}>Same salt</button>}
                    </div>}
                    {lacking(line.item) && <Tag tone="warn">Only {packs(Math.max(line.item.stock!, 0), line.item.pack)} in stock</Tag>}
                    {!lacking(line.item) && heldBack(line.item) && !cart.order && <Tag tone="warn">{packs(line.item.held!, line.item.pack)} held for orders</Tag>}
                    {Boolean(line.item.parts?.length) && <small>{line.item.parts!.map((part) => `${quantity(part.qty)} × ${items.get(part.item_id)?.name ?? ''}`).join(', ')}</small>}
                    {bill && belowCost(bill[place], line.item.avg_cost) && <Tag tone="warn">Below cost {rupees(line.item.avg_cost)}</Tag>}
                    {priced[place].wholesale && <Tag>{list?.name ?? 'Wholesale'}</Tag>}
                    {priced[place].offers.map(([id, amount]) => <Tag key={id} tone="good">{offers.find((one) => one.id === id)!.name} {rupees(-amount)}</Tag>)}</td>
                  <td className="number">{rupees(priced[place].price)}</td>
                  <td className="qty">
                    <button className="plain" tabIndex={-1} aria-label={`One less ${line.item.name}`} disabled={(line.qty ?? 0) <= 1000}
                      onClick={() => change(keyOf(line), { qty: addQty(line.item, line.qty!, -1000) })}>−</button>
                    <QtyInput pack={line.item.pack} value={line.qty} label={`Quantity of ${line.item.name}`}
                      onChange={(qty) => change(keyOf(line), { qty })} onEnter={boxEnter} />
                    <button className="plain" tabIndex={-1} aria-label={`One more ${line.item.name}`}
                      onClick={() => change(keyOf(line), { qty: addQty(line.item, line.qty ?? 0, 1000) })}>+</button>
                    <small>{line.item.unit}</small>
                    {scale.weight && weighed(line.item, scale.weight) !== null && <button className="plain link" tabIndex={-1} disabled={!scale.weight.grams || !scale.weight.steady}
                      onClick={() => { change(keyOf(line), { qty: weighed(line.item, scale.weight!) }); scan.current?.focus(); }}>Weigh</button>}
                    {business.distributor && line.item.case_size > 1 && <button className="plain link case" tabIndex={-1} title={`${line.item.case_size} in a case`}
                      onClick={() => change(keyOf(line), { qty: addQty(line.item, line.qty ?? 0, line.item.case_size * 1000) })}>+1 case</button>}
                  </td>
                  {withFree && <td><NumberInput className="short" places={3} aria-label={`Free ${line.item.name}`} value={freeOf(line) || null}
                    onChange={(free) => change(keyOf(line), { free: free ?? 0 })} onEnter={boxEnter} /></td>}
                  <td><input className="discount" aria-label={`Discount on ${line.item.name}`} placeholder="₹ or %" value={line.discount}
                    onChange={(event) => { typing.changed(event.target.value); change(keyOf(line), { discount: event.target.value }); }}
                    onKeyDown={(event) => {
                      if (event.key !== 'Enter') return;
                      const scan = typing.scanned(event.currentTarget.value);
                      if (scan) change(keyOf(line), { discount: scan.typed });
                      boxEnter(scan?.code);
                    }} /></td>
                  <td className="number">{rupees(lineTotal(line, priced[place]))}</td>
                  <td><button className="plain" aria-label={`Remove ${line.item.name}`} onClick={() => drop(keyOf(line))}>✕</button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>

      <aside className="card pay">
        {customer ? (
          <div className="customer">
            <div><b>{customer.name}</b><small>{[customer.phone, customer.gstin, customer.wholesale && 'Wholesale',
              worth > 0 && `${customer.points ?? 0} points`, customer.credit_left != null && `Credit left ${rupees(customer.credit_left)}`, list?.name].filter(Boolean).join(' · ')}</small>
              {level && <Tag tone="good">{level}</Tag>} {(customer.overdue ?? 0) > 0 && <Tag tone="warn">Overdue {rupees(customer.overdue)}</Tag>}</div>
            {online && <button className="plain link" onClick={() => setDialog('last')}>Last bills</button>}
            <button className="plain" onClick={() => setCart((old) => ({ ...old, customer: null, points: null, order: null }))}>Remove</button>
          </div>
        ) : (
          <div>
            <Finder list={data.customers} label="Find a customer" placeholder="Customer name or phone (optional)"
              onPick={(customer) => setCart((old) => ({ ...old, customer, place: placeOf(customer) }))} />
            {can('customers.list.edit') && <button className="plain link" onClick={() => setDialog('customer')}>New customer</button>}
          </div>
        )}
        {Boolean(data.salespeople?.length) && <Pick label="Salesperson" value={cart.salesperson} onChange={(salesperson) => setCart((old) => ({ ...old, salesperson }))}
          options={[['', 'Nobody'], ...data.salespeople!.map((one): [string, string] => [one.id, one.name])]} />}
        {cart.order && <div className="pay-line off"><span>For {cart.order.number}</span>
          <button className="plain" aria-label="Remove the order" onClick={() => setCart((old) => ({ ...old, order: null, lines: old.lines.map((line) => ({ ...line, agreed: undefined })) }))}>✕</button></div>}
        {customer?.gstin && <Text label="The customer's own order number" value={cart.ref ?? ''} maxLength={60} onChange={(ref) => setCart((old) => ({ ...old, ref }))} />}
        {unlicensed && <div className="warning">Enter {customer!.name}'s drug licence number on the Customers screen. It must be on this bill.</div>}
        {business.medical && !customer?.wholesale && (cart.rx ? (
          <div className="pay-line off"><span>For {cart.rx.patient}<small className="block">Dr {cart.rx.doctor.replace(/^dr\.?\s+/i, '')}</small></span>
            <button className="plain link" onClick={() => setDialog('rx')}>Change</button>
            <button className="plain" aria-label="Remove the prescription" onClick={() => setCart((old) => ({ ...old, rx: null }))}>✕</button></div>
        ) : <button className={controlled ? 'primary' : ''} onClick={() => setDialog('rx')}>Doctor and patient</button>)}
        {cart.delivery && <div className="pay-line off"><span>Deliver to {cart.delivery.address}</span>
          <button className="plain" aria-label="Remove the delivery" onClick={() => setCart((old) => ({ ...old, delivery: null }))}>✕</button></div>}
        <Text label="Discount on the whole bill" placeholder="₹ or %" value={cart.discount}
          onChange={(discount) => setCart((old) => ({ ...old, discount }))} />
        {data.offers?.some((one) => one.code) && <Text label="Coupon code" value={cart.coupon} maxLength={20} onChange={(next) => setCart((old) => ({ ...old, coupon: next }))}
          hint={coupon && !couponWorks ? 'This code gives nothing on this bill' : undefined} />}
        {business.gst_scheme === 'regular' && business.state_code && (
          <details open={interstate}><summary>Sold to another state</summary>
            <Pick label="Place of supply" value={cart.place} onChange={(place) => setCart((old) => ({ ...old, place }))}
              options={[['', `This shop's state`], ...Object.entries(STATES).filter(([code]) => code !== business.state_code)]} />
          </details>
        )}
        {hints.map((one) => <p className="good" key={one}>{one}</p>)}
        <dl>
          {sums.discount > 0 && <><dt>Discount</dt><dd>{rupees(-sums.discount)}</dd></>}
          {business.gst_scheme === 'regular' && <><dt>GST included</dt><dd>{rupees(sums.tax)}</dd></>}
          {sums.round_off !== 0 && <><dt>Round off</dt><dd>{rupees(sums.round_off)}</dd></>}
        </dl>
        <div className="grand"><span>Total</span><strong data-testid="total">{rupees(sums.total)}</strong></div>
        {cart.exchange && (
          <div className="pay-line off"><span>Bill {cart.exchange.number}, goods back</span><b>{rupees(-back)}</b>
            <button className="plain" aria-label="Remove the replacement" onClick={() => setCart((old) => ({ ...old, exchange: null }))}>✕</button></div>
        )}
        {cart.credits.map((one) => (
          <div className="pay-line off" key={one.code}><span>Store credit of {rupees(one.amount)}</span>
            <b>{rupees(-(credits.find((used) => used.code === one.code)?.amount ?? 0))}</b>
            <button className="plain" aria-label="Remove store credit" onClick={() => setCart((old) => ({ ...old, credits: old.credits.filter((other) => other !== one) }))}>✕</button></div>
        ))}
        {mostPoints > 0 && (
          <label className="pay-line"><span>Use points (up to {mostPoints}){points > 0 && <b> {rupees(-points * worth)}</b>}</span>
            <NumberInput places={0} aria-label="Points to use" value={cart.points} onChange={(value) => setCart((old) => ({ ...old, points: value }))} /></label>
        )}
        {advance > 0 && <div className="pay-line off"><span>Paid in advance</span><b>{rupees(-advance)}</b></div>}
        {(cart.exchange || cart.credits.length > 0 || points > 0 || advance > 0) && <div className="pay-line off"><span><b>To pay</b></span><b data-testid="to-pay">{rupees(settled.due + sum(settled.payments.map((one) => one.amount)))}</b></div>}
        <div className="segments wide" role="group" aria-label="Payment">
          {([['cash', 'Cash'], ['upi', 'UPI'], ['card', 'Card'], ['split', 'Split or credit']] as [PayBy, string][]).map(([by, label]) => (
            <button key={by} aria-pressed={cart.paying.by === by} onClick={() => pay({ by })}>{label}</button>
          ))}
        </div>
        {(cart.paying.by === 'cash' || cart.paying.by === 'split') && (
          <PayBox label={cart.paying.by === 'cash' ? 'Cash received (empty means exact)' : 'Cash'} value={cart.paying.cash} onChange={(cash) => pay({ cash })} />
        )}
        {cart.paying.by === 'split' && <>
          <PayBox label="UPI" value={cart.paying.upi} onChange={(upi) => pay({ upi })} />
          <PayBox label="Card" value={cart.paying.card} onChange={(card) => pay({ card })} />
        </>}
        {upi > 0 && business.upi_id && <div className="scan-pay"><Qr text={upiLink(business.upi_id, business.name, upi, counter.name)} size="11rem" label="Pay by UPI" />
          <p>The customer scans this to pay <b>{rupees(upi)}</b>. Check that the money arrived before you save.</p></div>}
        {upi >= 100 && business.pays && <ProvenPayment key={upi} amount={upi} />}
        {settled.change > 0 && <div className="change">Give back {rupees(settled.change)}</div>}
        {spare > 0 && <>
          <div className="change">Old goods were worth {rupees(spare)} more</div>
          <MoneyBack dues={cart.exchange!.dues} value={cart.exchange!.how} onChange={(how) => setCart((old) => ({ ...old, exchange: { ...old.exchange!, how } }))} />
        </>}
        {settled.due > 0 && !settled.error && <div className="change">On credit {rupees(settled.due)}</div>}
        <Problem text={error} />
        {stop && !error && <p className="quiet">{stop}</p>}
        {agreed && <div className="pay-line off"><span>Approved</span></div>}
        {limit && stop === limit && <button disabled={!online} title={online ? undefined : 'This needs the internet'} onClick={() => {
          const asked = { plan: JSON.stringify(plan), unpaid: owed };
          setApproving({ asking: { kind: 'bill', target: null, body: { ...plan, unpaid: owed } }, approved: (id) => setCart((old) => ({ ...old, approval: { id, ...asked } })) });
        }}>Ask for an approval</button>}
        <button className="primary big" onClick={() => void finish()}>Save {printers.auto ? 'and print ' : ''}(F9)</button>
        <div className="actions">
          <button onClick={hold} disabled={!lines.length}>Hold (F4)</button>
          <button onClick={() => setCart(EMPTY)} disabled={!lines.length && !cart.exchange && !cart.credits.length}>Clear</button>
        </div>
        <div className="actions">
          {can('billing.returns.edit') && <button onClick={() => setDialog('exchange')} disabled={Boolean(cart.exchange)}>Replacement</button>}
          <button onClick={() => setDialog('credit')}>Use store credit</button>
        </div>
        <div className="actions">
          {can('billing.orders.edit') && <button onClick={() => setDialog('order')} disabled={!bill || !lines.length || Boolean(cart.order || cart.exchange)}>Quotation or order</button>}
          <button onClick={() => setDialog('delivery')}>Home delivery</button>
        </div>
      </aside>

      {approving && <AskApproval asking={approving.asking} onClose={() => setApproving(undefined)}
        onApproved={(id) => { setApproving(undefined); return approving.approved(id); }} />}
      {dialog === 'last' && customer && <LastBills customer={customer} onClose={() => setDialog(null)} onAgain={(again) => {
        for (const one of again) { const item = items.get(one.item_id); if (item) add(item, one.qty); }
        setDialog(null);
      }} />}
      {choosing && (
        <Dialog title={`Which ${choosing.item.name}?`} onClose={() => setChoosing(undefined)}>
          <p>Look at the MRP on the pack.</p>
          <div className="choices">{choosing.batches.map((one, place) => (
            <button key={one.id} autoFocus={place === 0} onClick={() => {
              if (choosing.line) change(choosing.line, { batch: one }); else put(choosing.item, one);
              setChoosing(undefined); setTimeout(() => scan.current?.focus()); }}>
              <b>{one.mrp != null ? `MRP ${rupees(one.mrp)}` : rupees(one.price ?? choosing.item.price)}</b>
              <small>Sells for {rupees(one.price ?? choosing.item.price)}. Batch {one.number}{one.expires && `, expires ${day(one.expires)}`}. {packs(one.qty, choosing.item.pack)} in stock</small>
            </button>
          ))}</div>
        </Dialog>
      )}
      {asking && <AskPrice item={asking.item} onClose={() => { setAsking(undefined); setTimeout(() => scan.current?.focus()); }} onPrice={(agreed) => {
        setCart((old) => ({ ...old, lines: [...old.lines, { item: asking.item, qty: asking.qty, discount: '', agreed }] }));
        setLast(undefined);
        setAsking(undefined);
        setTimeout(() => scan.current?.focus());
      }} />}
      {swapping && <SameSalt item={swapping.item} items={data.items} onClose={() => setSwapping(undefined)}
        onPick={(item) => { drop(keyOf(swapping)); setSwapping(undefined); add(item); }} />}
      {dialog === 'rx' && <PrescriptionForm rx={cart.rx} doctors={data.doctors ?? []} customer={customer} onClose={() => setDialog(null)}
        onSaved={(rx) => { setCart((old) => ({ ...old, rx })); setDialog(null); setTimeout(() => scan.current?.focus()); }} />}
      {dialog === 'bills' && <DeviceBills refused={refused} onClose={() => setDialog(null)} onSend={send}
        onPrint={(one) => printDocument(fromCounter(one), data, printers.paper)} />}
      {dialog === 'held' && (
        <Dialog title="Held bills" onClose={() => setDialog(null)}>
          <ul className="plain-list">{held.map((one, place) => (
            <li key={one.at}>
              <span>{one.cart.customer?.name ?? 'No customer'}, {one.cart.lines.length} items <small>{when(one.at)}</small></span>
              <button onClick={() => {
                const rest = held.filter((_, i) => i !== place);
                setHeld(lines.length ? [...rest, { at: new Date().toISOString(), cart }] : rest);
                setCart({ ...EMPTY, ...one.cart });
                setDialog(null);
              }}>Open</button>
            </li>
          ))}</ul>
          {lines.length > 0 && <p className="quiet">The bill on the screen will be held when you open another.</p>}
        </Dialog>
      )}
      {dialog === 'order' && bill && <OrderForm lines={bill} total={sums.total} customer={customer} salesperson={cart.salesperson} onClose={() => setDialog(null)}
        onSaved={() => { setDialog(null); setCart(EMPTY); void onRefresh(); }} />}
      {dialog === 'delivery' && <DeliveryForm delivery={cart.delivery} phone={customer?.phone ?? ''} onClose={() => setDialog(null)}
        onSaved={(delivery) => { setCart((old) => ({ ...old, delivery })); setDialog(null); }} />}
      {dialog === 'credit' && <UseCredit used={cart.credits.map((one) => one.code)} onClose={() => setDialog(null)}
        onFound={(credit) => { setCart((old) => ({ ...old, credits: [...old.credits, credit] })); setDialog(null); }} />}
      {dialog === 'exchange' && <StartExchange onClose={() => setDialog(null)}
        onReady={(exchange) => { setCart((old) => ({ ...old, exchange })); setDialog(null); scan.current?.focus(); }} />}
      {dialog === 'customer' && (
        <Dialog title="New customer" onClose={() => setDialog(null)}>
          <PartyForm kind="customer" onClose={() => setDialog(null)} onSaved={(customer) => {
            setCart((old) => ({ ...old, customer, place: placeOf(customer) }));
            setDialog(null);
            void onRefresh();
          }} />
        </Dialog>
      )}
    </div>
  );
}

/** For goods whose price changes every day, such as loose vegetables. */
function AskPrice({ item, onPrice, onClose }: { item: Item; onPrice: (price: number) => void; onClose: () => void }) {
  const [price, setPrice] = useState<number | null>(item.price || null);
  return (
    <Dialog title={item.name} onClose={onClose}>
      <Form label="Add" onCancel={onClose} save={async () => {
        if (item.mrp != null && price! > item.mrp) throw new Error(`The MRP is ${rupees(item.mrp)}`);
        onPrice(price!);
      }}><Amount label={`Price of one ${item.unit}, GST included`} value={price} onChange={setPrice} required autoFocus /></Form>
    </Dialog>
  );
}

/** Razorpay itself says that the money came, so nobody has to trust a screenshot. */
function ProvenPayment({ amount }: { amount: number }) {
  const [id] = useState(() => crypto.randomUUID());
  const [link, setLink] = useState('');
  const [paid, setPaid] = useState(false);
  const { busy, error, run } = useAction();
  useEffect(() => {
    if (!link || paid) return;
    const timer = setInterval(() => void get<{ paid: boolean }>(`payment-requests/${id}`).then((answer) => setPaid(answer.paid), () => {}), 4000);
    return () => clearInterval(timer);
  }, [id, link, paid]);
  if (paid) return <div className="done" role="status"><b>{rupees(amount)} arrived.</b> You can save the bill.</div>;
  if (!link) return <><button disabled={busy} onClick={() => void run(async () => setLink((await post<{ link: string }>('payment-requests', { id, amount })).link))}>Take it through Razorpay instead</button><Problem text={error} /></>;
  return <div className="scan-pay"><Qr text={link} size="11rem" label="Pay through Razorpay" /><p>The customer opens this with the phone's camera and pays <b>{rupees(amount)}</b> by UPI or card. This screen says when the money is there.</p></div>;
}

const PayBox = ({ label, value, onChange }: { label: string; value: number | null; onChange: (value: Payment['amount'] | null) => void }) => (
  <label className="pay-line"><span>{label}</span><NumberInput places={2} value={value} onChange={onChange} /></label>
);

function UseCredit({ used, onFound, onClose }: { used: string[]; onFound: (credit: Credit) => void; onClose: () => void }) {
  const [code, setCode] = useState('');
  return (
    <Dialog title="Use store credit or a gift voucher" onClose={onClose}>
      <Form label="Use" onCancel={onClose} save={async () => {
        const typed = code.trim();
        if (used.includes(typed)) throw new Error('This one is already on the bill');
        if (!/^\d{12}$/.test(typed)) throw new Error('The code has 12 digits');
        const { balance } = await get<{ balance: number }>(`vouchers/${typed}`);
        onFound({ code: typed, amount: balance });
      }}>
        <Text label="Code" value={code} onChange={setCode} autoFocus required inputMode="numeric" hint="Scan it from the credit note or voucher. This needs the internet." />
      </Form>
    </Dialog>
  );
}

function StartExchange({ onReady, onClose }: { onReady: (exchange: Exchange) => void; onClose: () => void }) {
  const [number, setNumber] = useState('');
  const [doc, setDoc] = useState<Document>();
  return (
    <Dialog title="Replace goods" onClose={onClose}>
      {!doc ? (
        <Form label="Find bill" onCancel={onClose} save={async () => setDoc(await get<Document>(`returns/bill?number=${encodeURIComponent(number)}`))}>
          <Text label="Number of the old bill" value={number} onChange={setNumber} autoFocus required hint="Scan the barcode at the bottom of the bill, or type its number." />
        </Form>
      ) : <ExchangeLines doc={doc} onClose={onClose} onReady={onReady} />}
    </Dialog>
  );
}

function ExchangeLines({ doc, onReady, onClose }: { doc: Document; onReady: (exchange: Exchange) => void; onClose: () => void }) {
  const { lines, total, points, error, boxes } = useReturn(doc, true);
  return (
    <Form label="Next: scan the new goods" onCancel={onClose} save={async () => {
      if (!lines.length) throw new Error('Enter how many are coming back');
      if (total === undefined) throw new Error(error || 'Wait for the amount to appear');
      onReady({ id: crypto.randomUUID(), code: voucherCode(), bill_id: doc.id, number: doc.number, lines, total, dues: Boolean(doc.party_id), how: doc.party_id ? 'dues' : 'cash' });
    }}>
      <p>Bill <b>{doc.number}</b> of {when(doc.at)} {doc.party_name}</p>
      {boxes}
      <Problem text={error} />
      {points > 0 && <p>{rupees(points)} of this was paid with points, and goes back as points.</p>}
      {total !== undefined && <div className="grand"><span>Worth</span><strong>{rupees(total)}</strong></div>}
    </Form>
  );
}

function DeviceBills({ refused, onClose, onSend, onPrint }: {
  refused: StoredBill[]; onClose: () => void; onSend: () => Promise<void>; onPrint: (bill: StoredBill) => void;
}) {
  const { me } = useMe();
  const [recent, setRecent] = useState<StoredBill[]>([]);
  const load = useCallback(() => void recentBills(me.business_id).then(setRecent), [me.business_id]);
  useEffect(load, [load]);
  const row = (one: StoredBill) => (
    <li key={one.id}>
      <span>
        <b>{one.bill.number}</b> {rupees(one.bill.total)} <small>{when(one.bill.at)}, {quantity(sum(one.bill.lines.map((l) => l.qty)))} units</small>
        {one.reason && <Problem text={`Not accepted: ${one.reason}`} />}
      </span>
      {one.state === 'sent' ? <Tag tone="good">Sent</Tag> : one.state === 'waiting' ? <Tag tone="warn">To send</Tag> : null}
      <button onClick={() => onPrint(one)}>Print</button>
    </li>
  );
  return (
    <Dialog title="Bills on this device" onClose={onClose}>
      {refused.length > 0 && (
        <>
          <p>The server did not accept these bills. They stay on this device until it does.</p>
          <ul className="plain-list">{refused.map(row)}</ul>
          <button onClick={() => void retryRefused(me.business_id).then(onSend).then(load)}>Try again</button>
          <h3>Latest bills</h3>
        </>
      )}
      <ul className="plain-list">{recent.filter((one) => one.state !== 'refused').map(row)}</ul>
      <div className="actions end"><button onClick={() => void onSend().then(load)}>Send now</button></div>
    </Dialog>
  );
}
