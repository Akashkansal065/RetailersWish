import { readFileSync } from 'node:fs';
import {
  BinaryBitmap, HybridBinarizer, MultiFormatReader, RGBLuminanceSource,
} from '@zxing/library';
import { expect, test, vi } from 'vitest';
import type { Item } from '../src/api';
import { bars, isEan13 } from '../src/barcode';
import { between, commands, wrap } from '../src/escpos';
import { readScale, readWeight, weighed } from '../src/scale';
import { addQty, belowCost, billLines, discountOf, settleUp } from '../src/cart';
import { csvCell, financialYear, monthEnd, monthOf, ofTablets, packs, parseDecimal, tablets } from '../src/format';
import { CELLS } from '../src/cells';
import { WORDS as GUJARATI } from '../src/gu';
import { WORDS } from '../src/hi';
import { WORDS as MARATHI } from '../src/mr';
import { WORDS as TAMIL } from '../src/ta';
import { translated } from '../src/language';
import { boardText, NOTICE, peopleText, serviceNotice, shopNotice, TERMS, type Breach, type ShopNotice } from '../src/notices';
import { bestOffers, freeFor, nearly, priceFor, withCoupon, type Offer } from '../src/offers';
import { byCode } from '../src/ui';
import { perPiece } from '../src/pages/InCases';
import { dearer } from '../src/margin';
import { gstinDigit, gstinProblem, pinProblem } from '../src/gst';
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

test('price lists and schemes match the server', () => {
  const cases = JSON.parse(readFileSync('../shared/price_cases.json', 'utf8'));
  expect(cases.length).toBeGreaterThan(5);
  for (const one of cases) {
    expect([...priceFor(one.item, one.qty, one.usual, one.wholesale, one.price_list), freeFor(one.item, one.qty)]).toEqual(one.expected);
  }
});

test('loose tablets', () => {
  for (const pack of [2, 3, 7, 10, 15, 30, 100]) {
    for (let count = 0; count <= 3 * pack; count++) {
      const qty = ofTablets(count, pack);
      expect(tablets(qty, pack)).toBe(count);
      expect(times(9999, qty)).toBeLessThanOrEqual(Math.ceil((9999 * count) / pack)); // Never above the MRP.
    }
  }
  expect(addQty({ pack: 15 }, 1933, 66)).toBe(2000); // The fifteenth tablet makes it whole again.
  expect(addQty({ pack: 1 }, 1000, -5000)).toBe(0);
  expect([2333, 333, 2000, 999, -333].map((qty) => packs(qty, 15))).toEqual(['2 + 5 loose', '5 loose', '2', '1', '-5 loose']);
  expect(packs(1500)).toBe('1.5');
});

test('expiry as packs print it', () => {
  expect(['02/28', '2-2028', '0228', '2/28'].map(monthEnd)).toEqual(Array(4).fill('2028-02-29'));
  for (const bad of ['', '13/27', '00/27', '3', 'mar 27']) expect(monthEnd(bad)).toBeNull();
  expect(monthOf('2028-02-29')).toBe('02/28');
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

test('bank statements of different banks', async () => {
  const { readStatement } = await import('../src/statement');
  const withTwoColumns = `"Account No",123\nPeriod,01/12/2026 to 05/12/2026\n\nDate,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
01/12/26,"UPI-GUPTA, TRADERS",000123,01/12/26,"1,250.50",,10000.00\n02/12/26,CARD SETTLEMENT,,02/12/26,,"3,500.00",13500.00\nClosing,,,,,,13500.00`;
  expect(readStatement(withTwoColumns)).toEqual({ skipped: 1, lines: [
    { day: '2026-12-01', text: 'UPI-GUPTA, TRADERS 000123', amount: -125050 }, { day: '2026-12-02', text: 'CARD SETTLEMENT', amount: 350000 }] });
  const withMarks = 'Txn Date;Description;Amount;Dr / Cr\n5-Dec-2026;Rent;900;DR\n2026-12-06;Interest;1.1;CR';
  expect(readStatement(withMarks).lines.map((one) => [one.day, one.amount])).toEqual([['2026-12-05', -90000], ['2026-12-06', 110]]);
  const signed = 'Date,Details,Amount\n05/12/2026,Fee,-100.00\n05/12/2026,Refund,"250.00 Cr"\n05/12/2026,Loan,(75)';
  expect(readStatement(signed).lines.map((one) => one.amount)).toEqual([-10000, 25000, -7500]);
  expect(() => readStatement('hello,world')).toThrow('headings');
});

test('a line below cost is noticed, and a rounded cost is not', () => {
  const line = { item_id: '1', name: 'Rice', hsn: '', unit: 'PCS', gst_bp: 500, qty: 2000, price: 10500, discount: 0 };
  expect(belowCost(line, 10000)).toBe(false); // Sold for exactly what it cost before GST.
  expect(belowCost(line, 10001)).toBe(false);
  expect(belowCost(line, 10002)).toBe(true);
  expect(belowCost({ ...line, discount: 1000 }, 10000)).toBe(true);
  expect(belowCost({ ...line, free: 1000 }, 10000)).toBe(true); // Three pieces left the shop.
  expect(belowCost(line, null)).toBe(false);
  expect(belowCost(line, undefined)).toBe(false); // Someone who may not see costs.
});

test('the notices are the versions that the server records', () => {
  const server = readFileSync('../backend/app/privacy.py', 'utf8');
  expect(server).toContain(`NOTICE = "${NOTICE}"`);
  expect(server).toContain(`TERMS = "${TERMS}"`);
});

const shop: ShopNotice = {
  name: 'Asha Stores', code: 'asha', keep_bills: 8, keep_rx: 5, keep_customers: 1, medical: false, points: false, online: false,
  processor: 'RetailersWish', notice: NOTICE, privacy_name: 'Asha', privacy_phone: '98110 22222', privacy_email: '',
};

test('a notice says only what is true for this shop, in both languages', () => {
  const all = { ...shop, medical: true, points: true, online: true };
  for (const language of ['en', 'hi'] as const) {
    const [small, big] = [shop, all].map((one) => shopNotice(one, language));
    expect(small.sections[0].rows).toHaveLength(5);
    expect(big.sections[0].rows).toHaveLength(9);
  }
  const count = (language: 'en' | 'hi') => serviceNotice({ ...shop, address: '', terms: TERMS }, language).sections.map((one) => one.rows?.length ?? 0);
  expect(count('hi')).toEqual(count('en'));
  expect(shopNotice(shop, 'en').sections[0].rows![0][2]).toBe('Until 1 year after you last bought something');
  expect(shopNotice({ ...shop, keep_customers: null }, 'en').sections[0].rows![0][2]).toContain('Until you ask');
});

test('the report to the Board says what is still missing', () => {
  const breach: Breach = {
    title: 'Phone', found_at: '2026-12-24T10:00:00Z', happened: '', what: 'A stolen phone', extent: '40 customers', consequences: '', measures: '', advice: 'Ask us',
    cause: 'No lock', remedy: '', board_told_at: null, board_report_at: null, people_told_at: null, people_told_how: '', closed_at: null,
  };
  const first = boardText(breach, 'Asha Stores', shop, (iso) => iso, false), full = boardText(breach, 'Asha Stores', shop, (iso) => iso, true);
  expect(first).toContain('A stolen phone');
  expect(first).not.toContain('No lock');
  expect(full).toContain('No lock');
  expect(full).toContain('(not known yet)');
  expect(peopleText(breach, 'Asha Stores', shop)).toContain('Questions: Asha, 98110 22222');
});

test('labels of a weighing scale', () => {
  const rice = { name: 'Rice', scale_code: '00012', price: 12000, is_service: false } as Item;
  const shop = { scale_prefix: '21', scale_holds: 'weight' as const };
  expect(readScale('2100012012508', shop, [rice])).toEqual({ item: rice, qty: 1250 });
  expect(readScale('2100012012508', { ...shop, scale_holds: 'price' }, [rice])).toEqual({ item: rice, qty: 104 });
  expect(readScale('2100012012509', shop, [rice])).toBeNull(); // A wrong check digit.
  expect(readScale('2200012012507', shop, [rice])).toBeNull(); // Another prefix.
  expect(readScale('2100013012507', shop, [rice])).toMatch('00013');
});

test('sentences with values in another language', () => {
  const words = { Paid: 'चुकाया', '{} of {} bills': '{2} में से {1} बिल', '{} is {}': '{}: {}' };
  expect(translated(' Paid ', words)).toBe(' चुकाया ');
  expect(translated('3 of 10 bills', words)).toBe('10 में से 3 बिल');
  expect(translated('INV-1 is Paid', words)).toBe('INV-1: चुकाया');
  expect(translated('Paid by Ravi', words)).toBeNull();
  expect(translated('Added item Soap', { 'Added {}': '{} जोड़ा', 'item {}': 'आइटम {}' })).toBe('आइटम Soap जोड़ा');
});

test.each([['Hindi', WORDS], ['Gujarati', GUJARATI], ['Marathi', MARATHI], ['Tamil', TAMIL]])('the %s words fit the English ones', (_, words) => {
  const values = (text: string) => text.match(/\{\d*\}/g) ?? [];
  expect(Object.keys(words)).toHaveLength(Object.keys(WORDS).length);
  for (const [english, other] of Object.entries(words)) {
    expect(other.trim(), english).not.toBe('');
    const places = values(other).map((one, at) => (one === '{}' ? at + 1 : Number(one.slice(1, -1)))).sort((a, b) => a - b);
    expect(places, english).toEqual(values(english).map((_, at) => at + 1));
  }
  for (const one of CELLS) expect(WORDS, one).toHaveProperty([one]);
});

test('a scan of a case stands for all its pieces', () => {
  const items = [{ barcode: '1', barcodes: [{ code: 'CASE', qty: 12000 }] }, { barcode: '2' }];
  expect(byCode(items, 'CASE')).toEqual([items[0], 12000]);
  expect(byCode(items, '2')).toEqual([items[1], 1000]);
  expect(byCode(items, '3')).toBeUndefined();
});

test('an offer with a code needs that code, and ends when it is used up', () => {
  const offer = (id: string, more: Partial<Offer>) => ({ id, ...more }) as Offer;
  const all = [offer('a', {}), offer('b', { code: 'DIWALI' }), offer('c', { code: 'DIWALI', max_uses: 5, used: 5 })];
  expect(withCoupon(all, '').map((one) => one.id)).toEqual(['a']);
  expect(withCoupon(all, 'DIWALI').map((one) => one.id)).toEqual(['a', 'b']);
});

test('the counter says when one step more gets something', () => {
  const offer = (more: object) => ({ id: 'o', name: 'Deal', scope: 'all', scope_name: '', value: 10000, buy: 0, get: 0, spend: 0, starts: '', ends: null, active: true, items: [], ...more }) as unknown as Offer;
  const line = (id: string, price: number, qty: number) => ({ item: { id, category: '', brand: '' }, price, qty: qty * 1000, wholesale: false });
  const say = (lines: ReturnType<typeof line>[], more: object) => nearly(lines, [offer(more)], lines.map((one) => one.price * one.qty / 1000), () => 'Brush');
  expect(say([line('a', 100, 2)], { kind: 'other_free', buy: 2, get: 1, gift_id: 'g' })).toEqual(['Deal: add 1 Brush, free']);
  expect(say([line('a', 100, 2), line('g', 100, 1)], { kind: 'other_free', buy: 2, get: 1, gift_id: 'g' })).toEqual([]);
  expect(say([line('a', 100, 2)], { kind: 'buy_get', buy: 2, get: 1 })).toEqual(['Deal: 1 more']);
  expect(say([line('a', 45000, 2)], { kind: 'bill_percent', spend: 100000 })).toEqual(['Deal: ₹100 more']);
  expect(say([line('a', 5000, 2)], { kind: 'bill_percent', spend: 100000 })).toEqual([]);
});

test('cases become pieces, and the line still comes to the price of the cases', () => {
  for (const [cases, price, size] of [[2000, 100000, 24], [1000, 9999, 7], [500, 24000, 12], [3000, 1, 3]]) {
    const one = perPiece(cases, price, size);
    expect(one.qty).toBe(cases * size);
    expect(times(one.price, one.qty) - one.discount).toBe(times(price, cases));
    expect(one.discount).toBeGreaterThanOrEqual(0);
  }
});

test('a typing mistake in a GSTIN shows, and a PIN code of another state', () => {
  expect(gstinDigit('27AAPFU0939F1Z')).toBe('V');
  expect(gstinDigit('27ABCDE1234F1Z')).toBe('0');
  expect(gstinProblem('27AAPFU0939F1ZV')).toBeUndefined();
  expect(gstinProblem('27AAPFU0993F1ZV')).toBeTruthy();
  expect(gstinProblem('27AAPF')).toBeUndefined(); // Not finished yet.
  expect(pinProblem('27AAPFU0939F1ZV', '411001')).toBeUndefined();
  expect(pinProblem('27AAPFU0939F1ZV', '560001')).toBeTruthy();
});

test('a scale that sends the weight', () => {
  expect(['ST,GS,+  1.234kg', ' 1.5', '000750', 'US,NT,+0.250 kg', '-0.010 kg', '320 g', 'ERR'].map(readWeight)).toEqual([
    { grams: 1234, steady: true }, { grams: 1500, steady: true }, { grams: 750, steady: true }, { grams: 250, steady: false }, { grams: 0, steady: true }, { grams: 320, steady: true }, null]);
  const lies = { grams: 750, steady: true };
  expect(['KG', 'kgs.', 'GM', 'PCS'].map((unit) => weighed({ unit }, lies))).toEqual([750, 750, 750_000, null]);
});

test('lines of a receipt printer', () => {
  expect(between('Sugar', '45.00', 16)).toEqual(['Sugar      45.00']);
  expect(between('A very long name of an item', '1,234.00', 24)).toEqual(['A very long', 'name of an item 1,234.00']);
  expect(wrap('Supercalifragilistic', 8)).toEqual(['Supercal', 'ifragili', 'stic']);
  const draw = vi.fn(() => ({ width: 16, height: 2, dark: () => true }));
  const bytes = [...commands([{ left: 'Total', right: 'Rs.5' }, { left: 'साबुन', right: '5.00' }, { rule: true }], 16, 16, draw)];
  expect(String.fromCharCode(...bytes)).toContain('Total       Rs.5\n');
  expect(draw).toHaveBeenCalledOnce();
  expect(bytes.join()).toContain([0x1d, 0x76, 0x30, 0, 2, 0, 2, 0, 255, 255, 255, 255].join()); // Two bytes wide and two lines high.
  expect(bytes.slice(-4)).toEqual([0x1d, 0x56, 66, 0]);
});

test('a dearer supplier bill shows what is earned, and a price that earns the same share', () => {
  const soap = { cost: 4000, price: 5900, mrp: 7000 }; // 50 before 18% GST, so 20% is earned
  const line = { qty: 10000, free: null, price: 4500, discount: null, gst_bp: 1800, new_price: null, new_mrp: null };
  expect(dearer(soap, line, true)).toEqual({ cost: 4500, before: 2000, now: 1000, suggested: 6700 });
  expect(dearer(soap, { ...line, new_price: 6700 }, true)).toMatchObject({ now: 2075, suggested: null });
  expect(dearer({ ...soap, mrp: 6000 }, line, true)!.suggested).toBe(6000);
  expect(dearer({ ...soap, mrp: 5900 }, line, true)!.suggested).toBe(null);
  // Free pieces and a discount make it cheaper, and two percent are no news.
  expect(dearer(soap, { ...line, free: 2000 }, true)).toBe(null);
  expect(dearer(soap, { ...line, discount: 5000 }, true)).toBe(null);
  expect(dearer(soap, { ...line, price: 4080 }, true)).toBe(null);
  // A shop that cannot claim GST pays it, on what it buys and in its price.
  expect(dearer({ cost: 4720, price: 5900, mrp: null }, line, false)).toEqual({ cost: 5310, before: 2000, now: 1000, suggested: 6700 });
});
