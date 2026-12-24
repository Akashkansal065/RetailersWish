import { readFileSync } from 'node:fs';
import {
  BinaryBitmap, HybridBinarizer, MultiFormatReader, RGBLuminanceSource,
} from '@zxing/library';
import { expect, test } from 'vitest';
import type { Item } from '../src/api';
import { bars, isEan13 } from '../src/barcode';
import { billLines, discountOf, settleUp } from '../src/cart';
import { csvCell, financialYear, parseDecimal } from '../src/format';
import { bestOffers } from '../src/offers';
import { inside, onTop, roundOff, sum, taxOf, times } from '../src/taxes';

test('the tax sums match the server', () => {
  const cases = JSON.parse(readFileSync('../shared/tax_cases.json', 'utf8'));
  expect(cases.length).toBeGreaterThan(50);
  for (const one of cases) {
    const amount = times(one.price, one.qty);
    const within = inside(amount, one.gst_bp, one.interstate);
    const added = onTop(amount, one.gst_bp, one.interstate);
    expect(amount).toBe(one.amount);
    expect(within.taxable).toBe(one.inside_taxable);
    expect(taxOf(within)).toBe(2 * one.inside_half);
    expect(within.igst > 0 && within.cgst > 0).toBe(false);
    expect(taxOf(added)).toBe(2 * one.on_top_half);
    expect(roundOff(amount)).toBe(one.round_off);
  }
});

test('offers match the server', () => {
  const cases = JSON.parse(readFileSync(process.env.OFFER_CASES ?? '../shared/offer_cases.json', 'utf8'));
  expect(cases.length).toBeGreaterThan(50);
  for (const one of cases) expect(bestOffers(one.lines, one.offers)).toEqual(one.expected);
});

const item = (price: number, gst_bp = 1800) => ({ id: `${price}`, name: 'x', price, gst_bp, unit: 'PCS', hsn: '' }) as Item;

test('a discount on the whole bill is spread without losing a paisa', () => {
  const cart = [333, 9999, 1, 25050].map((price) => ({ item: item(price), qty: 1000, discount: '' }));
  for (const text of ['10', '7%', '353.83']) {
    const lines = billLines(cart, text, true)!;
    expect(sum(lines.map((line) => line.discount))).toBe(discountOf(text, 35383));
    expect(lines.every((line, place) => line.discount >= 0 && line.discount <= cart[place].item.price)).toBe(true);
  }
  expect(billLines(cart, '354', true)).toBeNull();
  expect(billLines([{ item: item(100), qty: null, discount: '' }], '', true)).toBeNull();
  expect(billLines(cart, '', false)!.every((line) => line.gst_bp === 0)).toBe(true);
});

test('payments, change and credit', () => {
  const none = { cash: null, upi: null, card: null };
  expect(settleUp(14500, { ...none, by: 'cash' })).toEqual({ payments: [{ method: 'cash', amount: 14500 }], change: 0, due: 0 });
  expect(settleUp(14500, { ...none, by: 'cash', cash: 20000 })).toMatchObject({ payments: [{ method: 'cash', amount: 14500 }], change: 5500 });
  expect(settleUp(14500, { ...none, by: 'cash', cash: 100 }).error).toBeTruthy();
  expect(settleUp(14500, { by: 'split', cash: 10000, upi: 10000, card: null })).toMatchObject({ change: 5500, due: 0 });
  expect(settleUp(14500, { by: 'split', cash: null, upi: 4500, card: null })).toMatchObject({ payments: [{ method: 'upi', amount: 4500 }], due: 10000 });
  expect(settleUp(14500, { by: 'split', cash: null, upi: 14600, card: null }).error).toBeTruthy();
});

test('reading what people type', () => {
  expect(parseDecimal('1,250.50', 2)).toBe(125050);
  expect(parseDecimal('.5', 3)).toBe(500);
  for (const bad of ['', '.', '1.234', '-5', '1e3', 'abc']) expect(parseDecimal(bad, 2)).toBeNull();
  expect(financialYear(new Date('2027-03-31T18:29:00Z'))).toBe('2627');
  expect(financialYear(new Date('2027-03-31T18:31:00Z'))).toBe('2728');
  expect(csvCell('=HYPERLINK("x")')).toBe(`"'=HYPERLINK(""x"")"`);
  expect(csvCell(-5)).toBe('-5');
});

test('barcode patterns', () => {
  expect(isEan13('2000000000015')).toBe(true);
  expect(isEan13('2000000000016')).toBe(false);
  expect(bars('2000000000015')).toHaveLength(95);
  expect(bars('ABC')).toHaveLength(11 * 5 + 13);
  expect(bars('हिंदी')).toBeNull();
  for (const code of ['2000000000015', '8901234567894', '12345670', '012345678905', 'ABC-12 x', '7', '1234']) {
    const row = [...`${'0'.repeat(12)}${bars(code)}${'0'.repeat(12)}`].flatMap((bar) => Array(3).fill(bar === '1' ? 0 : 255));
    const image = new RGBLuminanceSource(new Uint8ClampedArray(Array(60).fill(row).flat()), row.length, 60);
    expect(new MultiFormatReader().decode(new BinaryBitmap(new HybridBinarizer(image))).getText()).toBe(code);
  }
});
