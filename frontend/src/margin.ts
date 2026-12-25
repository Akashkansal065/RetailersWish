// What a supplier's new rate does to what the shop earns on an item.
import { divide, inside, onTop, taxOf } from './taxes';

/** Everything in paise, quantities in thousandths, shares in hundredths of a percent. */
export interface Dearer { cost: number; before: number; now: number; suggested: number | null }

/** Null when the item does not cost noticeably more than last time. A shop that claims GST back
 * counts costs and prices without it. Any other pays it, so its costs include it. */
export function dearer(
  item: { cost?: number | null; price: number; mrp: number | null },
  line: { qty: number | null; free?: number | null; price: number | null; discount: number | null; gst_bp: number | null; new_price: number | null; new_mrp: number | null },
  claims: boolean,
): Dearer | null {
  if (!item.cost || !line.qty || line.price == null) return null;
  const net = onTop(Math.max(divide(BigInt(line.price) * BigInt(line.qty), 1000n) - (line.discount ?? 0), 0), line.gst_bp ?? 0, false);
  const cost = divide(BigInt(net.taxable + (claims ? 0 : taxOf(net))) * 1000n, BigInt(line.qty + (line.free ?? 0)));
  if (cost <= item.cost * 1.02) return null;
  const earned = (price: number, spent: number) => {
    const own = claims ? inside(price, line.gst_bp ?? 0, false).taxable : price;
    return own > 0 ? Math.round(((own - spent) * 10000) / own) : 0;
  };
  // The same share of the price is left when the price rises as much as the cost. Whole rupees, and never above the MRP.
  const mrp = line.new_mrp ?? item.mrp;
  const wanted = Math.min(Math.ceil((item.price * cost) / item.cost / 100) * 100, mrp ?? Infinity);
  const price = line.new_price ?? item.price;
  return { cost, before: earned(item.price, item.cost), now: earned(price, cost), suggested: wanted > price ? wanted : null };
}
