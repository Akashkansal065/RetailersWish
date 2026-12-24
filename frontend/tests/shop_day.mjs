// A full day at a shop, through the real screens and server.
//   npm run build && npm run test:day
// Pictures of the screens and prints are saved in tests/out.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import zxing from '@zxing/library';
import { PNG } from 'pngjs';
import { PASSWORD, startServer } from './server.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const out = new URL('./out/', import.meta.url).pathname;
rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });

const server = await startServer(8123);
const browser = await chromium.launch();
const errors = [];
let step = 'start';
const done = (text) => { step = text; console.log(`ok  ${text}`); };

async function device(username) {
  const context = await browser.newContext({ viewport: { width: 1366, height: 768 }, locale: 'en-IN', timezoneId: 'Asia/Kolkata' });
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  page.on('pageerror', (error) => errors.push(`${step}: ${error}`));
  page.on('console', (message) => { if (message.type() === 'error' && !/Failed to load resource/.test(message.text())) errors.push(`${step}: ${message.text()}`); });
  await page.addInitScript(() => { window.prints = 0; window.print = () => { window.prints += 1; }; });
  await page.goto(server.url);
  await page.getByLabel('Shop code').fill('asha-stores');
  await page.getByLabel('Username').fill(username);
  await page.getByLabel('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByRole('button', { name: 'Sign out' }).waitFor();
  return page;
}
const go = async (page, tab) => {
  await page.getByRole('navigation').getByRole('link', { name: tab, exact: true }).click();
  await page.waitForFunction((label) => document.title.startsWith(label), tab);
  await page.getByText('Loading…').waitFor({ state: 'detached' });
};
/** What a barcode scanner does: very fast keys, then Enter, into whatever has the cursor. */
const scan = async (page, code) => { await page.waitForTimeout(100); await page.keyboard.type(code); await page.keyboard.press('Enter'); };
const save = (page, name = 'Save') => page.getByRole('button', { name, exact: true }).last().click();
const total = (page) => page.getByTestId('total').textContent();
const picture = (page, name) => page.screenshot({ path: `${out}${name}.png` });
const table = (page) => page.getByRole('main').getByRole('table').first();

/** The printed pages as pictures, at the dots per inch of a real printer. */
async function paper(page, name, dpi = 203) {
  writeFileSync(`${out}${name}.pdf`, await page.pdf({ preferCSSPageSize: true }));
  execFileSync('pdftoppm', ['-r', String(dpi), '-png', `${out}${name}.pdf`, `${out}${name}`]);
  const files = execFileSync('sh', ['-c', `ls "${out}" | grep '^${name}-.*png$'`], { encoding: 'utf8' }).trim().split('\n');
  return files.map((file) => PNG.sync.read(readFileSync(out + file)));
}
function readBarcode(png, left, top, width, height) {
  const grey = new Uint8ClampedArray(width * height);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) grey[y * width + x] = png.data[((top + y) * png.width + left + x) * 4 + 1] ?? 255;
  const reader = new zxing.MultiFormatReader();
  reader.setHints(new Map([[zxing.DecodeHintType.TRY_HARDER, true]]));
  return reader.decode(new zxing.BinaryBitmap(new zxing.HybridBinarizer(new zxing.RGBLuminanceSource(grey, width, height)))).getText();
}

try {
  // ---- The owner sets up the shop ----
  const owner = await device('asha');
  await go(owner, 'Business details');
  await owner.getByLabel('GST scheme').selectOption('regular');
  await owner.getByLabel('GSTIN').fill('27ABCDE1234F1Z5');
  await owner.getByLabel('Phone on bills').fill('98200 00000');
  await owner.getByLabel('Largest discount').fill('10');
  await save(owner);
  await owner.getByText('Saved. Counters').waitFor();
  await go(owner, 'Stores');
  await owner.getByLabel('Address on bills').fill('12 Market Road\nPune 411001');
  await save(owner);
  await owner.getByText('Saved.').waitFor();
  done('business and store details');

  await go(owner, 'Items');
  await scan(owner, '8901234567890');
  await owner.getByRole('dialog').waitFor();
  assert.equal(await owner.getByLabel('Barcode', { exact: true }).inputValue(), '8901234567890');
  await owner.getByLabel('Name', { exact: true }).fill('Bath soap 100 g');
  await owner.getByLabel('Selling price').fill('45');
  await owner.getByLabel('MRP').fill('50');
  await owner.getByLabel('GST %').fill('5');
  await owner.getByLabel('HSN code').fill('3401');
  await owner.getByLabel('Stock now').fill('20');
  await save(owner);
  await table(owner).getByText('Bath soap 100 g').waitFor();
  await owner.getByRole('button', { name: 'Add item' }).click();
  await owner.getByLabel('No barcode on the pack').check();
  await owner.getByLabel('Name', { exact: true }).fill('Loose basmati rice');
  await owner.getByLabel('Unit').fill('KGS');
  await owner.getByLabel('Selling price').fill('112.50');
  await save(owner);
  await table(owner).getByText('2000000000015').waitFor();
  done('scan a new barcode to add its item, and create a barcode for loose goods');

  await owner.getByRole('button', { name: 'Import from Excel' }).click();
  await owner.getByLabel('File').setInputFiles({ name: 'items.csv', mimeType: 'text/csv', buffer: Buffer.from('Name,Selling price,GST %,Opening stock\nSteel bottle,349,18,x\n') });
  await owner.getByRole('button', { name: 'Check the file' }).click();
  await owner.getByText("Row 2: 'x' is not a number").waitFor();
  await owner.getByLabel('File').setInputFiles({ name: 'items.csv', mimeType: 'text/csv', buffer: Buffer.from('Name,Selling price,GST %,Opening stock,Cost price\nSteel bottle,349,18,12,200\n') });
  await owner.getByRole('button', { name: 'Check the file' }).click();
  await owner.getByRole('button', { name: 'Import 1 items' }).click();
  await table(owner).getByText('Steel bottle').waitFor();
  done('import refuses a bad row, then saves a good file');

  await owner.getByLabel(/Choose all/).check();
  await owner.getByRole('button', { name: 'Create missing barcodes' }).click();
  await table(owner).getByText('2000000000022').waitFor();
  await picture(owner, 'items');
  await owner.getByRole('button', { name: 'Print barcode labels' }).click();
  await owner.getByLabel('Labels for Bath soap 100 g').fill('2');
  await picture(owner, 'labels');
  const expected = ['8901234567890', '8901234567890', '2000000000015', '2000000000022'];
  for (const [size, w, h, across, left, top, gap] of [['roll-50x25', 50, 25, 1, 0, 0, 0], ['roll-38x25x2', 38, 25, 2, 0, 0, 2], ['a4-65', 38.1, 21.2, 5, 4.75, 10.7, 2.5], ['a4-24', 64, 34, 3, 6.5, 12.5, 2.5]]) {
    await owner.getByLabel('Label size').selectOption(size);
    await owner.getByRole('button', { name: 'Print 4 labels' }).click();
    const dpi = size.startsWith('a4') ? 600 : 203; // an office printer, or a label printer
    const mm = (value) => Math.round((value * dpi) / 25.4);
    const pages = await paper(owner, `print-${size}`, dpi);
    const each = size.startsWith('a4') ? 99 : across;
    assert.equal(pages.length, Math.ceil(4 / each), `${size} pages`);
    const read = expected.map((_, place) => readBarcode(pages[Math.floor(place / each)], mm(left + ((place % each) % across) * (w + gap)), mm(top + Math.floor((place % each) / across) * h), mm(w), mm(h)));
    assert.deepEqual(read.toSorted(), expected.toSorted(), size);
  }
  done('printed labels read back as the right barcodes, on four label sizes');

  await go(owner, 'Purchases');
  await owner.getByRole('link', { name: 'Add supplier bill' }).click();
  await owner.getByRole('button', { name: 'New supplier' }).click();
  await owner.getByLabel('Name', { exact: true }).fill('Gupta Traders');
  await save(owner);
  await owner.getByText('Gupta Traders').waitFor();
  await owner.getByLabel("Supplier's bill number").fill('GT/881');
  await owner.getByLabel('Scan or search items').focus();
  await scan(owner, '8901234567890');
  await scan(owner, '8901234567890');
  await scan(owner, '2000000000015');
  assert.equal(await owner.getByLabel('Quantity of Bath soap 100 g').inputValue(), '2');
  await owner.getByLabel('Quantity of Bath soap 100 g').fill('48');
  await owner.getByLabel('Rate of Bath soap 100 g').fill('30');
  await owner.getByLabel('New selling price of Bath soap 100 g').fill('46');
  await owner.getByLabel('Quantity of Loose basmati rice').fill('50');
  await owner.getByLabel('Rate of Loose basmati rice').fill('80');
  await scan(owner, '8900000000001');
  await owner.getByText('This item is new').waitFor();
  assert.equal(await owner.getByLabel('Barcode', { exact: true }).inputValue(), '8900000000001');
  await owner.getByRole('button', { name: 'Cancel' }).last().click();
  assert.equal(await owner.getByLabel('Rate of Loose basmati rice').inputValue(), '80');
  await owner.getByLabel('Paid now').fill('1000');
  await picture(owner, 'purchase');
  assert.equal(await owner.getByLabel('Total printed on the bill').inputValue(), '5512');
  await save(owner, 'Save purchase');
  await table(owner).getByText('GT/881').waitFor();
  done('supplier bill entered by scanning');

  await go(owner, 'Staff');
  await owner.getByRole('button', { name: 'Add person' }).click();
  await owner.getByLabel('Name', { exact: true }).fill('Ravi');
  await owner.getByLabel('Username').fill('ravi');
  await owner.getByLabel('Role').selectOption({ label: 'Cashier' });
  await owner.getByLabel('Password').fill(PASSWORD);
  await save(owner);
  await table(owner).getByText('Ravi', { exact: true }).waitFor();
  await go(owner, 'Customers');
  await owner.getByRole('button', { name: 'Add customer' }).click();
  await owner.getByLabel('Name', { exact: true }).fill('Meena Joshi');
  await owner.getByLabel('Phone').fill('9811112222');
  await save(owner);
  await table(owner).getByText('Meena Joshi').waitFor();

  // ---- The cashier bills ----
  const till = await device('ravi');
  const tabs = await till.getByRole('navigation').getByRole('link').allTextContents();
  assert.deepEqual(tabs, ['Make bills', 'Bills', 'Items', 'Barcode labels', 'Stock on hand', 'Customers', 'Business details', 'Stores', 'Printing', 'My account']);
  done('a cashier sees only the tabs of the cashier role');

  await go(till, 'Make bills');
  await till.getByRole('button', { name: 'Start billing' }).click();
  await till.getByLabel('Scan or search items').waitFor();
  await scan(till, '8901234567890');
  await scan(till, '8901234567890');
  assert.equal(await total(till), '₹92.00');
  await till.getByLabel('Quantity of Bath soap 100 g').fill('3');
  await scan(till, '2000000000015'); // The cursor was still in the quantity box.
  assert.equal(await till.getByLabel('Quantity of Bath soap 100 g').inputValue(), '3');
  assert.equal(await till.getByLabel('Quantity of Loose basmati rice').inputValue(), '1');
  await till.getByLabel('Quantity of Bath soap 100 g').fill('2');
  await till.getByLabel('Quantity of Loose basmati rice').fill('1.25');
  await till.getByRole('heading', { level: 1 }).click();
  await scan(till, '1234567890128'); // Nobody has this item.
  await till.getByText('Nothing found for “1234567890128”').waitFor();
  assert.equal(await total(till), '₹233.00'); // 92 + 140.63, rounded
  await till.getByLabel('Discount on the whole bill').fill('20%');
  await till.keyboard.press('F9');
  assert.match(await till.getByRole('alert').last().textContent(), /limit is 10%/);
  await till.getByLabel('Discount on the whole bill').fill('5%');
  await till.getByLabel('Cash received').fill('500');
  await picture(till, 'counter');
  assert.equal(await total(till), '₹221.00');
  await till.keyboard.press('F9');
  await till.getByText('Give back ₹279.00').waitFor();
  await till.getByText('S1/').first().waitFor();
  assert.equal(await till.evaluate(() => window.prints), 1);
  await paper(till, 'print-receipt');
  done('scan, weigh, discount limit, change and receipt');

  // Credit for a customer, partly paid by UPI.
  await till.getByLabel('Scan or search items').focus();
  await scan(till, '2000000000022');
  await till.getByRole('button', { name: 'Split or credit' }).click();
  await till.getByLabel('UPI').fill('100');
  await till.keyboard.press('F9');
  assert.match(await till.getByRole('alert').last().textContent(), /Choose a customer/);
  await till.getByLabel('Find a customer').fill('98111');
  await till.keyboard.press('Enter');
  await till.getByText('On credit ₹249.00').waitFor();
  await till.keyboard.press('F9');
  await till.getByRole('status').getByText('000002').waitFor();
  await till.getByText('All bills sent').waitFor();
  done('part payment with the rest on credit');

  // ---- The internet goes away ----
  await till.evaluate(() => navigator.serviceWorker.ready);
  await till.context().setOffline(true);
  for (let bill = 0; bill < 3; bill++) {
    await till.getByLabel('Scan or search items').focus();
    await scan(till, '8901234567890');
    await till.keyboard.press('F9');
    await till.getByText(`S1/`).first().waitFor();
    await till.getByText(`${bill + 1} to send`).waitFor();
  }
  await scan(till, '8901234567890');
  await scan(till, '8901234567890');
  await till.waitForTimeout(200);
  await till.reload();
  await till.getByText('3 to send').waitFor();
  assert.equal(await total(till), '₹92.00');
  await picture(till, 'counter-offline');
  await till.keyboard.press('F4');
  assert.equal(await total(till), '₹0.00');
  await till.getByRole('button', { name: 'Held bills (1)' }).click();
  await till.getByRole('button', { name: 'Open' }).click();
  assert.equal(await total(till), '₹92.00');
  await till.getByRole('button', { name: 'UPI' }).click();
  await till.keyboard.press('F9');
  await till.getByText('4 to send').waitFor();
  await till.getByRole('button', { name: 'Sign out' }).click();
  await till.getByText('4 bills have not reached the server').waitFor();
  await till.getByRole('button', { name: 'Cancel' }).click();
  await till.context().setOffline(false);
  await till.getByText('All bills sent').waitFor();
  assert.equal(server.sql("SELECT string_agg(right(number, 1), '' ORDER BY number) FROM documents WHERE kind = 'sale'"), '123456');
  assert.equal(server.sql("SELECT count(*) FROM documents WHERE flags <> '{}'"), '0');
  done('billing, reopening and holding without internet, then every bill sent once');

  // ---- The owner checks the day ----
  await go(owner, 'Bills');
  await table(owner).getByRole('button', { name: /000001/ }).click();
  await owner.getByRole('button', { name: 'Take goods back' }).click();
  await owner.getByLabel('Returning Bath soap 100 g').fill('1');
  await owner.getByText('₹44.00').waitFor(); // 46 less 5% is 43.70, rounded
  await picture(owner, 'return');
  await save(owner, 'Save return');
  await owner.getByText('Credit note').first().waitFor();
  await owner.getByRole('button', { name: 'Print credit note' }).click();
  await owner.waitForFunction(() => window.prints > 4);
  await owner.getByRole('button', { name: 'Close', exact: true }).last().click();
  await owner.getByRole('dialog').getByText('1 returned').waitFor();
  await owner.getByRole('button', { name: 'Close', exact: true }).last().click();
  done('goods taken back against the bill');

  await go(owner, 'Customers');
  await table(owner).getByRole('button', { name: 'Meena Joshi' }).click();
  await owner.getByRole('button', { name: 'Receive payment' }).click();
  await owner.getByLabel('Amount', { exact: true }).fill('200');
  await save(owner);
  await owner.getByRole('dialog').getByText('₹49.00').first().waitFor();
  await picture(owner, 'ledger');
  await owner.getByRole('button', { name: 'Close', exact: true }).click();
  await go(owner, 'Expenses');
  await owner.getByRole('button', { name: 'Add expense' }).click();
  await owner.getByLabel('Amount', { exact: true }).fill('60');
  await owner.getByLabel('For').fill('Tea and snacks');
  await save(owner);
  await table(owner).getByText('Tea and snacks').waitFor();
  await go(owner, 'Stock on hand');
  await owner.getByRole('button', { name: 'Count or correct stock' }).click();
  await scan(owner, '8901234567890');
  await owner.getByRole('dialog').getByText('Stock was 62 PCS').waitFor(); // 20 + 48 - 7 + 1
  await owner.getByLabel('Quantity (PCS)').fill('60');
  await save(owner);
  await owner.getByText('Bath soap 100 g: counted 60 PCS').waitFor();
  await owner.getByRole('button', { name: 'Close', exact: true }).click();
  await table(owner).getByRole('row', { name: /Bath soap/ }).getByRole('cell', { name: '60', exact: true }).waitFor();
  done('customer payment, expense and a stock count by scanning');

  // Cash: 221 + 3 x 46 bills, - 44 refund, + 200 received, - 60 expense. The purchase was paid by bank.
  await go(owner, 'Cash closing');
  await owner.getByText('₹455.00').waitFor();
  await owner.getByRole('button', { name: 'Count and close' }).click();
  await owner.getByLabel('Number of 200 rupee').fill('2');
  await owner.getByLabel('Number of 50 rupee').fill('1');
  await owner.getByLabel('Cash kept').fill('100');
  await save(owner, 'Close');
  await owner.getByText('short by ₹5.00').waitFor();
  done('cash closing finds the missing ₹5');

  for (const tab of ['Today', 'Returns and notes', 'Stock movements', 'Suppliers', 'Day book', 'Sales', 'Gross profit', 'Roles and permissions', 'Change history']) {
    await go(owner, tab);
    await owner.waitForLoadState('networkidle');
    await picture(owner, `tab-${tab}`);
    assert.equal(await owner.getByRole('alert').count(), 0, tab);
  }
  await go(owner, 'Today');
  await owner.getByText('₹800.00').waitFor(); // 221 + 349 + 138 + 92
  await go(owner, 'GST summary');
  await owner.getByRole('button', { name: 'This month' }).click();
  await owner.getByText('HSN summary').waitFor();
  await picture(owner, 'gst');
  done('every other tab opens without an error');

  // ---- Changing what a role may do ----
  await go(owner, 'Roles and permissions');
  await owner.getByRole('button', { name: 'Cashier' }).click();
  await owner.getByLabel('Items and selling prices: see').uncheck();
  await owner.getByLabel('Stock on hand: see').uncheck();
  await picture(owner, 'roles');
  await save(owner);
  await table(owner).waitFor();
  await till.reload();
  await till.getByLabel('Scan or search items').waitFor();
  const fewer = await till.getByRole('navigation').getByRole('link').allTextContents();
  assert.ok(!fewer.includes('Items') && !fewer.includes('Stock on hand') && fewer.includes('Make bills'));
  assert.equal(await till.evaluate(() => fetch('/api/items').then((answer) => answer.status)), 403);
  done('a tab taken from a role disappears, and the server refuses it too');

  // ---- A second store ----
  await go(owner, 'Stores');
  await owner.getByRole('button', { name: 'Add store' }).click();
  await owner.getByRole('dialog').getByLabel('Store name').fill('Station Road');
  await owner.getByRole('dialog').getByLabel('Address on bills').fill('4 Station Road, Pune');
  await save(owner);
  const nav = owner.getByRole('navigation');
  await nav.getByLabel('Store', { exact: true }).selectOption('Asha Stores');
  await go(owner, 'Transfers');
  await owner.getByRole('button', { name: 'Send stock' }).click();
  await owner.getByLabel('Send to').selectOption('Station Road');
  await owner.getByLabel('Items to send').focus();
  await scan(owner, '8901234567890');
  await scan(owner, '8901234567890');
  await picture(owner, 'transfer-send');
  await save(owner, 'Send');
  await owner.getByText('Transfer T/').waitFor();
  await owner.getByRole('button', { name: 'Print delivery challan' }).click();
  await owner.waitForFunction(() => window.prints > 0 && document.getElementById('print').textContent.includes('Delivery Challan'));
  await paper(owner, 'print-challan', 100);
  await owner.getByRole('button', { name: 'Close', exact: true }).click();
  await nav.getByLabel('Store', { exact: true }).selectOption('Station Road');
  await owner.getByRole('button', { name: /^T\// }).click();
  await owner.getByRole('button', { name: 'Receive' }).click();
  await owner.getByLabel(/^Arrived/).fill('1');
  await owner.getByLabel('What happened to the rest').fill('One was damaged');
  await save(owner, 'Receive');
  await owner.getByText('On arrival').waitFor();
  await picture(owner, 'transfer-received');
  await owner.getByRole('button', { name: 'Close', exact: true }).click();
  await owner.getByText('1 did not arrive').waitFor();
  assert.equal(server.sql("SELECT sum(qty) FROM stock_moves m JOIN stores s ON s.id = m.store_id WHERE s.name = 'Station Road'"), '1000');
  await go(owner, 'Bills');
  await owner.getByText('No bills here.').waitFor();
  await go(owner, 'Make bills');
  await owner.getByText('Set up this counter').waitFor();
  done('a second store gets stock by transfer, and keeps its own bills');

  // ---- Replacement, store credit and corrections ----
  await owner.getByRole('button', { name: 'Start billing' }).click();
  await owner.getByLabel('Scan or search items').waitFor();
  const bill = async (keys) => {
    await owner.keyboard.press('F9');
    await owner.getByRole('status').getByText(keys).waitFor();
    await owner.getByText('All bills sent').waitFor();
    return (await owner.getByRole('status').locator('b').first().textContent()).trim();
  };
  await owner.getByLabel('Scan or search items').focus();
  await scan(owner, '8901234567890');
  const first = await bill('₹46.00');
  const [receipt] = await paper(owner, 'print-bill-code');
  assert.equal(readBarcode(receipt, 0, Math.round(receipt.height / 2), receipt.width, Math.round(receipt.height / 2)), first);
  const replace = async (number, item) => {
    await owner.getByRole('button', { name: 'Replacement' }).click();
    await owner.getByLabel('Number of the old bill').waitFor();
    await scan(owner, number);
    await owner.getByLabel(`Returning ${item}`).fill('1');
    await owner.getByText('Worth').waitFor();
    await save(owner, 'Next: scan the new goods');
  };
  await replace(first, 'Bath soap 100 g');
  await scan(owner, '2000000000022');
  assert.equal(await owner.getByTestId('to-pay').textContent(), '₹303.00');
  await picture(owner, 'replacement');
  const second = await bill('₹349.00');
  await replace(second, 'Steel bottle');
  await scan(owner, '8901234567890');
  await owner.getByLabel('Give the money back').selectOption('As store credit');
  const third = await bill('₹46.00');
  await owner.getByRole('button', { name: 'Print credit note' }).click();
  await owner.waitForFunction(() => document.getElementById('print').textContent.includes('Store credit'));
  await paper(owner, 'print-credit-note');
  const code = await owner.evaluate(() => document.getElementById('print').textContent.match(/\d{12}/)[0]);
  await scan(owner, '2000000000022');
  await owner.getByRole('button', { name: 'Use store credit' }).click();
  await owner.getByLabel('Code').waitFor();
  await scan(owner, code);
  await owner.getByTestId('to-pay').getByText('₹46.00').waitFor();
  await bill('₹349.00');
  assert.equal(server.sql("SELECT sum(amount) FROM voucher_entries"), '0');
  assert.equal(server.sql("SELECT sum(m.amount) FROM money_entries m JOIN stores s ON s.id = m.store_id WHERE s.name = 'Station Road'"), '39500'); // 46 + 303 + 46
  assert.equal(server.sql("SELECT count(*) FROM documents WHERE flags <> '{}'"), '0');

  await go(owner, 'Returns and notes');
  await owner.getByLabel('Bill number').focus();
  await scan(owner, third);
  await owner.getByRole('button', { name: 'Correct the amount' }).click();
  await owner.getByLabel('Change for Bath soap 100 g').fill('6');
  await owner.getByLabel('Reason').fill('Shelf price was lower');
  await picture(owner, 'note');
  await save(owner);
  await owner.getByText('for ₹6.00 is saved').waitFor();
  await owner.getByRole('button', { name: 'Print credit note' }).click();
  await owner.getByRole('button', { name: 'Close', exact: true }).last().click();
  await owner.getByText('Credit note CN/').waitFor();
  await owner.getByRole('button', { name: 'Close', exact: true }).last().click();
  await go(owner, 'Credit and vouchers');
  await owner.getByRole('button', { name: 'Sell gift voucher' }).click();
  await owner.getByLabel('Amount').fill('500');
  await save(owner, 'Save and print');
  await table(owner).getByText('Gift voucher').waitFor();
  await picture(owner, 'vouchers');
  await paper(owner, 'print-voucher');
  done('replacement, store credit, a price correction and a gift voucher');

  await nav.getByLabel('Store', { exact: true }).selectOption('All stores');
  await go(owner, 'Sales');
  await owner.getByLabel('Group by').selectOption('Store');
  await table(owner).getByText('Asha Stores').waitFor();
  await go(owner, 'Staff');
  await table(owner).getByText('All stores').first().waitFor();
  await picture(owner, 'staff-stores');
  done('all stores together');

  await till.setViewportSize({ width: 390, height: 844 });
  await till.getByLabel('Scan or search items').focus();
  await scan(till, '8901234567890');
  await picture(till, 'phone');
  assert.ok(await till.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the phone screen does not scroll sideways');

  assert.deepEqual(errors, []);
  console.log('\nThe whole day worked.');
} catch (error) {
  console.error(`\nFailed after: ${step}`);
  let number = 0;
  for (const context of browser.contexts()) for (const page of context.pages()) await picture(page, `failed-${number++}`).catch(() => {});
  console.error(error, errors);
  process.exitCode = 1;
} finally {
  await browser.close();
  await server.stop();
}
