// The sums behind the counter screen.
import type { Batch, Credit, Item, Line, OfferUsed, Payment, PriceList } from './api';
import { ofTablets, parseDecimal, tablets } from './format';
import { bestOffers, freeFor, priceFor, type Offer } from './offers';
import { inside, share, sum, times } from './taxes';

export interface CartLine {
  item: Item; qty: number | null; discount: string;
  batch?: Batch; // Chosen by the cashier. Without it, the first to expire is sold.
  serials?: string[];
  free?: number; // Typed by the cashier. Without it, the item's scheme decides.
  key?: string; // Tells apart two lines of an order with the same item.
  agreed?: number; // The price on the customer's order. Offers of the day do not change it.
}
export const keyOf = (line: CartLine) => line.key ?? line.item.id + (line.batch?.id ?? '');
export const freeOf = (line: CartLine) => line.free ?? freeFor(line.item, line.qty ?? 0);
/** Two quantities of an item together, or apart, without losing part of a tablet. */
export const addQty = (item: Pick<Item, 'pack'>, one: number, other: number) => (item.pack > 1
  ? ofTablets(Math.max(0, tablets(one, item.pack) + tablets(other, item.pack)), item.pack) : Math.max(0, one + other));
/** The last day of a warranty that starts today. */
export function warrantyEnd(months: number, from = new Date()): string {
  const last = new Date(Date.UTC(from.getFullYear(), from.getMonth() + months, 1));
  const days = new Date(Date.UTC(last.getUTCFullYear(), last.getUTCMonth() + 1, 0)).getUTCDate();
  last.setUTCDate(Math.min(from.getDate(), days));
  return last.toISOString().slice(0, 10);
}
export type PayBy = 'cash' | 'upi' | 'card' | 'split';

/** Reads "25" as rupees and "10%" as a share of the amount. Null when it makes no sense. */
export function discountOf(text: string, amount: number): number | null {
  const typed = text.trim();
  if (!typed) return 0;
  const isShare = typed.endsWith('%');
  const value = parseDecimal(isShare ? typed.slice(0, -1) : typed, 2);
  if (value === null) return null;
  const discount = isShare ? share(amount, value, 10000) : value;
  return discount <= amount ? discount : null;
}

/** The price of each line, and what the offers of the day take off it. */
export interface Priced { price: number; wholesale: boolean; gross: number; off: number; offers: [string, number][] }
export function priceCart(cart: CartLine[], offers: Offer[] = [], wholesale = false, list?: PriceList | null): Priced[] {
  const lines = cart.map(({ item, qty, batch, agreed }) => {
    if (agreed !== undefined) return { item, qty: qty ?? 0, wholesale: true, tag: false, price: agreed };
    const [price, trade] = priceFor(item, qty ?? 0, batch?.price ?? item.price, wholesale, list);
    return { item, qty: qty ?? 0, wholesale: trade, tag: trade, price };
  });
  const found = bestOffers(lines, offers);
  return lines.map((line, i) => ({
    price: line.price, wholesale: line.tag, gross: times(line.price, line.qty),
    offers: found[i], off: sum(found[i].map(([, amount]) => amount)),
  }));
}
/** How much each offer took off the whole bill. */
export function offersUsed(priced: Priced[], offers: Offer[]): OfferUsed[] {
  const all = new Map<string, number>();
  for (const [id, amount] of priced.flatMap((line) => line.offers)) all.set(id, (all.get(id) ?? 0) + amount);
  return [...all].map(([id, amount]) => ({ id, name: offers.find((offer) => offer.id === id)!.name, amount }));
}

/** Turns the cart into bill lines. A discount on the whole bill is spread over the lines. */
export function billLines(cart: CartLine[], billDiscount: string, taxed: boolean, priced = priceCart(cart)): Line[] | null {
  if (cart.some((line) => !line.qty)) return null;
  const gross = priced.map((line) => line.gross - line.off); // Typed discounts come after the offers.
  const own = cart.map((line, place) => discountOf(line.discount, gross[place]));
  if (own.includes(null)) return null;
  const nets = gross.map((amount, place) => amount - own[place]!);
  const net = sum(nets);
  const extra = discountOf(billDiscount, net);
  if (extra === null) return null;
  let upTo = 0;
  return cart.map((line, place) => {
    const { item, qty, batch, serials } = line;
    const free = freeOf(line);
    const before = share(extra, upTo, net);
    upTo += nets[place];
    return {
      item_id: item.id, name: item.name, hsn: item.hsn, unit: item.unit, gst_bp: taxed ? item.gst_bp : 0,
      qty: qty!, price: priced[place].price, discount: priced[place].off + own[place]! + share(extra, upTo, net) - before,
      ...(free ? { free } : {}), ...(batch ? { batch_id: batch.id } : {}), ...(serials?.length ? { serials } : {}),
      ...(item.warranty_months ? { warranty: warrantyEnd(item.warranty_months) } : {}),
    };
  });
}

/** Whether a line brings in less, before GST, than its goods cost. A paisa per unit is only rounding. */
export const belowCost = (line: Line, cost?: number | null) => cost != null
  && inside(times(line.price, line.qty) - line.discount, line.gst_bp, false).taxable < times(Math.max(cost - 1, 0), line.qty + (line.free ?? 0));

/** Takes store credit off a bill, oldest first, never more than the bill. */
export function takeCredits(total: number, credits: Credit[]): Credit[] {
  let left = total;
  return credits.map(({ code, amount }) => {
    const used = Math.min(left, amount);
    left -= used;
    return { code, amount: used };
  }).filter((credit) => credit.amount > 0);
}

/** The digits of a new voucher. Random, so nobody can guess one from another. */
export const voucherCode = () =>
  String(crypto.getRandomValues(new BigUint64Array(1))[0] % 1_000_000_000_000n).padStart(12, '0');

export interface Paying { by: PayBy; cash: number | null; upi: number | null; card: number | null }

/** Splits what the customer hands over into payments, change to give back, and what stays due. */
export function settleUp(total: number, paying: Paying): { payments: Payment[]; change: number; due: number; error?: string } {
  const { by, cash, upi, card } = paying;
  if (by === 'upi' || by === 'card') {
    return { payments: total ? [{ method: by, amount: total }] : [], change: 0, due: 0 };
  }
  const other = by === 'split' ? (upi ?? 0) + (card ?? 0) : 0;
  if (other > total) return { payments: [], change: 0, due: 0, error: 'UPI and card come to more than the bill' };
  const needed = total - other;
  const given = by === 'cash' ? cash ?? needed : cash ?? 0;
  if (by === 'cash' && given < needed) {
    return { payments: [], change: 0, due: needed - given, error: 'The cash received is less than the bill. Use Split or credit.' };
  }
  const kept = Math.min(given, needed);
  const payments = [
    { method: 'cash', amount: kept },
    { method: 'upi', amount: by === 'split' ? upi ?? 0 : 0 },
    { method: 'card', amount: by === 'split' ? card ?? 0 : 0 },
  ].filter((payment) => payment.amount > 0);
  return { payments, change: given - kept, due: needed - kept };
}
