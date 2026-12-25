// Reads the labels that a weighing scale prints: prefix, item, weight or price, check digit.
import type { Business, Item } from './api';
import { isEan13 } from './barcode';

/** The item and its quantity, a text that says what is wrong, or null when it is no such label. */
export function readScale<T extends Pick<Item, 'name' | 'scale_code' | 'price'>>(
  code: string, business: Pick<Business, 'scale_prefix' | 'scale_holds'>, items: T[],
): { item: T; qty: number } | string | null {
  if (!business.scale_prefix || !isEan13(code) || !code.startsWith(business.scale_prefix)) return null;
  const number = code.slice(2, 7), value = Number(code.slice(7, 12));
  const item = items.find((one) => one.scale_code === number);
  if (!item) return `No item has the scale code ${number}`;
  if (!value) return `The label of ${item.name} shows no ${business.scale_holds}`;
  if (business.scale_holds === 'weight') return { item, qty: value };
  return item.price ? { item, qty: Math.max(1, Math.round((value * 1000) / item.price)) } : `${item.name} has no price for a kilo`;
}

// ---- A scale that sends the weight itself ----

export interface Weight { grams: number; steady: boolean }

/** A line such as "ST,GS,+  1.234kg". Without a unit, a number with decimals is in kilos, and any other in grams. */
export function readWeight(line: string): Weight | null {
  const found = /([-+]?)\s*(\d+(?:\.\d+)?)\s*(kg|g)?\b/i.exec(line);
  if (!found) return null;
  const [, sign, digits, unit] = found, kilos = unit ? unit.toLowerCase() === 'kg' : digits.includes('.');
  return { grams: sign === '-' ? 0 : Math.round(Number(digits) * (kilos ? 1000 : 1)), steady: !/^\s*(US|OL)\b/i.test(line) };
}

/** How much of the item lies on the scale, or null for an item that is not sold by weight. */
export function weighed(item: Pick<Item, 'unit'>, weight: Weight): number | null {
  const unit = item.unit.trim().toUpperCase().replace(/\.$/, '');
  return ['KG', 'KGS', 'KILO'].includes(unit) ? weight.grams : ['G', 'GM', 'GMS', 'GRAM', 'GRAMS'].includes(unit) ? weight.grams * 1000 : null;
}
