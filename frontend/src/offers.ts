// What offers, wholesale prices, price lists and schemes do to a bill. backend/app/offers.py must
// give the same answers, and shared/offer_cases.json and price_cases.json check both.
import type { Customer, Item, PriceList } from './api';
import { share, sum, times } from './taxes';

export type OfferKind = 'percent' | 'price' | 'buy_get' | 'combo' | 'bill_percent' | 'bill_amount' | 'other_free';
export interface Offer {
  id: string; name: string; kind: OfferKind; scope: 'items' | 'category' | 'brand' | 'all'; scope_name: string;
  value: number; buy: number; get: number; spend: number; least?: number; gift_id?: string | null; // The other item that is free.
  starts: string; ends: string | null; active: boolean; level_id?: string | null; // Only for members of this level.
  code?: string; max_uses?: number | null; used?: number | null; // An offer that needs a coupon code.
  items: { item_id: string; qty: number }[];
}
export interface OfferLine { item: Pick<Item, 'id' | 'category' | 'brand'>; price: number; qty: number; wholesale: boolean }
type Off = [string, number];

/** Whether this many of an item go at its wholesale price. */
export const wholesaleFor = (item: Item, qty: number, customer: boolean) =>
  item.wholesale_price != null && (customer || (item.wholesale_qty != null && qty >= item.wholesale_qty));

/** What this customer pays for one, and whether that is a trade price, which no offer lowers further. */
export function priceFor(item: Item, qty: number, usual: number, wholesale: boolean, list?: PriceList | null): [number, boolean] {
  if (list) {
    const own = list.items[item.id];
    if (own !== undefined) return [own, true];
    const base = list.base === 'wholesale' ? item.wholesale_price ?? usual : usual;
    return [base - share(base, list.less_bp, 10000), true];
  }
  return wholesaleFor(item, qty, wholesale) ? [item.wholesale_price!, true] : [usual, false];
}

/** The free pieces that come with this many, for a scheme such as 10 + 1. */
export const freeFor = (item: Pick<Item, 'scheme_buy' | 'scheme_free'>, qty: number) =>
  (item.scheme_buy ? Math.floor(qty / (item.scheme_buy * 1000)) * item.scheme_free * 1000 : 0);

export const runningOn = (offers: Offer[], day: string) =>
  offers.filter((offer) => offer.starts <= day && (!offer.ends || offer.ends >= day));

/** Leaves out the offers of member levels that this customer does not have on this day. */
/** Offers with a code count only when that code is on the bill, and not more often than allowed. */
export const withCoupon = (offers: Offer[], coupon: string) =>
  offers.filter((offer) => !offer.code || (offer.code === coupon && !(offer.max_uses && (offer.used ?? 0) >= offer.max_uses)));

export function forMember(offers: Offer[], customer: Pick<Customer, 'level_id' | 'member_until'> | null | undefined, day: string): Offer[] {
  const level = customer && (!customer.member_until || customer.member_until >= day) ? customer.level_id : null;
  return offers.filter((offer) => !offer.level_id || offer.level_id === level);
}

function covers(offer: Offer, item: OfferLine['item']): boolean {
  if (offer.scope === 'items') return offer.items.some((one) => one.item_id === item.id);
  if (offer.scope === 'all') return true;
  return item[offer.scope].trim().toLowerCase() === offer.scope_name.trim().toLowerCase();
}

/** What a buy-and-get offer or a combo takes off each of the lines it uses. */
function group(offer: Offer, lines: OfferLine[], free: number[]): Map<number, number> {
  const used = free.filter((i) => covers(offer, lines[i].item));
  const off = new Map<number, number>();
  if (offer.kind === 'buy_get') {
    const pieces = (i: number) => Math.floor(lines[i].qty / 1000);
    let left = Math.floor(sum(used.map(pieces)) / (offer.buy + offer.get)) * offer.get;
    if (!left) return off;
    for (const i of [...used].sort((a, b) => lines[a].price - lines[b].price || a - b)) { // The cheapest are free.
      const count = Math.min(left, pieces(i));
      left -= count;
      off.set(i, share(lines[i].price * count, offer.value, 10000));
    }
    return off;
  }
  if (offer.kind === 'other_free') {
    const gifts = free.filter((i) => lines[i].item.id === offer.gift_id);
    const bought = offer.spend ? [] : used.filter((i) => !gifts.includes(i));
    let left = offer.spend
      ? (sum(lines.filter((_, i) => !gifts.includes(i)).map((line) => times(line.price, line.qty))) >= offer.spend ? offer.get : 0)
      : Math.floor(sum(bought.map((i) => Math.floor(lines[i].qty / 1000))) / offer.buy) * offer.get;
    if (!left || !gifts.length) return off;
    for (const i of bought) off.set(i, 0);
    for (const i of gifts) {
      const count = Math.min(left, Math.floor(lines[i].qty / 1000));
      left -= count;
      off.set(i, share(lines[i].price * count, offer.value, 10000));
    }
    return off;
  }
  const have = new Map(used.map((i) => [lines[i].item.id, i]));
  if (have.size < offer.items.length) return off;
  const sets = Math.min(...offer.items.map((part) => Math.floor(lines[have.get(part.item_id)!].qty / part.qty)));
  const worth = offer.items.map((part): [number, number] => {
    const i = have.get(part.item_id)!;
    return [i, times(lines[i].price, part.qty * sets)];
  }).sort((a, b) => a[0] - b[0]);
  const amount = sum(worth.map((one) => one[1])) - offer.value * sets;
  return sets && amount > 0 ? spread(amount, worth) : off;
}

/** Divides an amount in proportion, so that the parts add up to it. */
function spread(amount: number, over: [number, number][]): Map<number, number> {
  const whole = sum(over.map((one) => one[1]));
  let upTo = 0;
  return new Map(over.map(([i, worth]) => {
    const before = share(amount, upTo, whole);
    upTo += worth;
    return [i, share(amount, upTo, whole) - before];
  }));
}

/**
 * For each line, which offers apply and how much each takes off. Each line gets one offer:
 * the best for that line alone, unless a group offer saves more on all the lines it uses.
 * Then the best offer on the whole bill.
 */
export function bestOffers(lines: OfferLine[], offers: Offer[]): Off[][] {
  const gross = lines.map((line) => times(line.price, line.qty));
  // Some offers start at a quantity, counted over everything they cover.
  const enough = new Set(offers.filter((offer) => sum(lines.filter((line) => !line.wholesale && covers(offer, line.item)).map((line) => line.qty)) >= (offer.least ?? 0)));
  const single = lines.map((line, i): Off | null => {
    let best: Off | null = null;
    if (line.wholesale) return best;
    for (const offer of offers) {
      if ((offer.kind !== 'percent' && offer.kind !== 'price') || !enough.has(offer) || !covers(offer, line.item)) continue;
      const off = offer.kind === 'percent' ? share(gross[i], offer.value, 10000) : gross[i] - times(offer.value, line.qty);
      if (off > (best?.[1] ?? 0)) best = [offer.id, off];
    }
    return best;
  });

  const result: Off[][] = lines.map(() => []);
  let free = lines.flatMap((line, i) => (line.wholesale ? [] : [i]));
  const groups = offers.filter((offer) => offer.kind === 'buy_get' || offer.kind === 'combo' || offer.kind === 'other_free');
  for (;;) {
    let chosen: { id: string; off: Map<number, number> } | null = null;
    let most = 0;
    for (const offer of groups) {
      const off = group(offer, lines, free);
      const gain = sum([...off.values()]) - sum([...off.keys()].map((i) => single[i]?.[1] ?? 0));
      if (gain > most) { chosen = { id: offer.id, off }; most = gain; }
    }
    if (!chosen) break;
    for (const [i, amount] of chosen.off) {
      single[i] = null;
      if (amount) result[i].push([chosen.id, amount]);
    }
    const { off } = chosen;
    free = free.filter((i) => !off.has(i));
  }
  single.forEach((one, i) => { if (one) result[i].push(one); });

  const nets = gross.map((amount, i) => amount - sum(result[i].map((one) => one[1])));
  const net = sum(nets);
  let best = '', most = 0;
  for (const offer of offers) {
    if (!offer.kind.startsWith('bill') || net < offer.spend) continue;
    const off = offer.kind === 'bill_percent' ? share(net, offer.value, 10000) : Math.min(offer.value, net);
    if (off > most) { best = offer.id; most = off; }
  }
  if (best) for (const [i, amount] of spread(most, nets.map((one, i) => [i, one]))) if (amount) result[i].push([best, amount]);
  return result;
}

/** Words for the cashier when one step more gets the customer something. */
export function nearly(lines: OfferLine[], offers: Offer[], nets: number[], nameOf: (id: string) => string): string[] {
  const net = sum(nets);
  const found: string[] = [];
  let bill: [number, string] | undefined;
  for (const offer of offers) {
    if (offer.kind === 'other_free') {
      const others = lines.filter((line) => line.item.id !== offer.gift_id);
      const enough = offer.spend ? sum(others.map((line) => times(line.price, line.qty))) >= offer.spend
        : sum(others.filter((line) => !line.wholesale && covers(offer, line.item)).map((line) => Math.floor(line.qty / 1000))) >= offer.buy;
      if (enough && others.length && !lines.some((line) => line.item.id === offer.gift_id)) found.push(`${offer.name}: add ${offer.get} ${nameOf(offer.gift_id!)}${offer.value === 10000 ? ', free' : ` at ${offer.value / 100}% off`}`);
    } else if (offer.kind === 'buy_get') {
      const pieces = sum(lines.filter((line) => !line.wholesale && covers(offer, line.item)).map((line) => Math.floor(line.qty / 1000)));
      const missing = (offer.buy + offer.get) - (pieces % (offer.buy + offer.get));
      if (pieces && missing <= offer.get) found.push(`${offer.name}: ${missing} more`);
    } else if (offer.kind.startsWith('bill') && net > 0 && net < offer.spend && offer.spend - net <= offer.spend / 5 && (!bill || offer.spend - net < bill[0])) {
      bill = [offer.spend - net, offer.name];
    }
  }
  return bill ? [...found, `${bill[1]}: ₹${Math.ceil(bill[0] / 100)} more`] : found;
}
