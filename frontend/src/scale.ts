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
