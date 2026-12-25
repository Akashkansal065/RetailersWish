// Correct books: average cost, locked months, imports, levels per store, and the GST portal's list.
//   npm run build && npm run test:books
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { run } from './helpers.mjs';

const GSTIN = '27ABCDE1234F1Z5', GUPTA = '27AAAPL1234C1ZV';

await run('books', 8133, async ({ server, device, go, scan, save, picture, table, done, call }) => {
  const owner = await device('asha');
  const today = new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 10);
  const [year, month] = today.split('-').map(Number);
  const monthEnd = (back) => new Date(Date.UTC(year, month - 1 - back, 0)).toISOString().slice(0, 10);
  const upload = (page, name, text) => page.getByLabel('File', { exact: true }).setInputFiles({ name, mimeType: 'text/plain', buffer: Buffer.from(text) });
  await call(owner, 'PATCH', 'business', { gst_scheme: 'regular', gstin: GSTIN, state_code: '27' });
  const role = (await call(owner, 'GET', 'roles')).find((one) => one.name === 'Cashier').id;
  await call(owner, 'POST', 'users', { username: 'ravi', name: 'Ravi Kumar', role_id: role, password: 'correct horse' });
  const rice = randomUUID();
  await call(owner, 'POST', 'items', { id: rice, name: 'Rice 1 kg', barcode: '8901000000017', unit: 'PCS', gst_bp: 500, price: 12600, low_stock: 5000 });

  await go(owner, 'Suppliers');
  await owner.getByRole('button', { name: 'Import from Excel' }).click();
  await upload(owner, 'suppliers.csv', 'Name,Phone,GSTIN,Opening due\nGupta Traders,9820000001,27AAAPL1234C1Z,2500\n');
  await save(owner, 'Check the file');
  await owner.getByText(/Row 2:/).waitFor();
  await upload(owner, 'suppliers.csv', `Name,Phone,GSTIN,Opening due\nGupta Traders,9820000001,${GUPTA},2500\nMehta and Sons,9820000002,,-100\n`);
  await save(owner, 'Check the file');
  await owner.getByText('2 new suppliers').waitFor();
  await picture(owner, 'import-suppliers');
  await save(owner, 'Import 2 suppliers');
  await owner.getByRole('dialog').waitFor({ state: 'detached' });
  await owner.getByRole('row', { name: /Gupta Traders/ }).getByText('₹2,500.00').waitFor();
  await go(owner, 'Customers');
  await owner.getByRole('button', { name: 'Import from Excel' }).click();
  await upload(owner, 'customers.csv', 'Name,Phone,Opening due,Credit limit\nMeena Joshi,9820011111,450.50,2000\n');
  await save(owner, 'Check the file');
  await save(owner, 'Import 1 customers');
  await owner.getByRole('row', { name: /Meena Joshi/ }).getByText('₹450.50').waitFor();
  done('suppliers and customers come in from a file with their dues');

  // 100 pieces at 100 rupees and 100 at 120 cost 110 each.
  const gupta = (await call(owner, 'GET', 'suppliers')).find((one) => one.name === 'Gupta Traders').id;
  const buy = (ref, price, qty, date = today) => call(owner, 'POST', 'purchases', {
    id: randomUUID(), supplier_id: gupta, supplier_ref: ref, supplier_date: date, interstate: false, total: price * qty * 1.05, payments: [],
    lines: [{ item_id: rice, qty: qty * 1000, price, discount: 0, gst_bp: 500 }], note: '',
  });
  const last = monthEnd(0);
  await buy('GT/001', 10000, 100, last);
  await buy('GT/002', 12000, 100, last);
  await go(owner, 'Items');
  await owner.getByRole('row', { name: /Rice 1 kg/ }).getByText('₹110.00').waitFor();
  await go(owner, 'Make bills');
  await save(owner, 'Start billing');
  await owner.getByLabel('Scan or search items').waitFor();
  await scan(owner, '8901000000017');
  await owner.getByLabel('Quantity of Rice 1 kg').waitFor();
  assert.equal(await owner.getByText(/Below cost/).count(), 0);
  await owner.getByLabel('Discount on Rice 1 kg').fill('15');
  await owner.getByText('Below cost ₹110.00').waitFor();
  await picture(owner, 'below-cost');
  await owner.keyboard.press('F9');
  // "All bills sent" is there before this bill is saved as well, so ask the server.
  for (let tries = 0; server.sql("SELECT count(*) FROM documents WHERE kind = 'sale'") === '0'; tries++) { assert.ok(tries < 80); await owner.waitForTimeout(100); }
  await go(owner, 'Bills');
  await table(owner).getByText('Sold below cost').waitFor();
  const cashier = await device('ravi');
  await go(cashier, 'Make bills');
  await save(cashier, 'Start billing');
  await cashier.getByLabel('Scan or search items').waitFor();
  await scan(cashier, '8901000000017');
  await cashier.getByLabel('Discount on Rice 1 kg').fill('15');
  await cashier.waitForTimeout(300);
  assert.equal(await cashier.getByText(/Below cost/).count(), 0);
  done('a sale below the average cost is marked, and only for people who may know the cost');

  await go(owner, 'Match with GST portal');
  await owner.getByText('Sign in at gst.gov.in').waitFor();
  await picture(owner, 'gst-empty');
  const [y, m, d] = last.split('-');
  const bill = (inum, txval, more = {}) => ({ inum, typ: 'R', dt: `${d}-${m}-${y}`, val: txval * 1.05, rev: 'N', itcavl: 'Y', txval, igst: 0, cgst: txval * 0.025, sgst: txval * 0.025, cess: 0, ...more });
  const file = JSON.stringify({ data: { gstin: GSTIN, rtnprd: `${m}${y}`, gendt: '14-12-2026', docdata: { b2b: [
    { ctin: GUPTA, trdnm: 'GUPTA TRADERS', inv: [bill('GT-1', 10000), bill('GT/002', 11000)] },
    { ctin: '27AAACR5055K1Z7', trdnm: 'CITY INTERNET', inv: [bill('CI/77', 1000), bill('CI/78', 500, { itcavl: 'N', rsn: 'P' })] },
  ] } } });
  await buy('GT/003', 11000, 10, last);
  await owner.getByRole('button', { name: "Add the portal's file" }).click();
  await upload(owner, 'wrong.json', '{}');
  await save(owner, 'Compare');
  await owner.getByText('This is not a GSTR-2B file').waitFor();
  await upload(owner, 'gstr2b.json', file);
  await save(owner, 'Compare');
  await owner.getByRole('button', { name: 'To check (2)' }).waitFor();
  await owner.getByRole('button', { name: 'Can be claimed (1)' }).waitFor();
  await owner.getByRole('button', { name: 'Cannot be claimed (1)' }).waitFor();
  await picture(owner, 'gst-check');
  await owner.getByRole('button', { name: 'Not on the portal (1)' }).click();
  await table(owner).getByText('GT/003').waitFor();
  await picture(owner, 'gst-missing');
  await owner.getByRole('button', { name: 'To check (2)' }).click();
  await owner.getByRole('button', { name: 'GUPTA TRADERS' }).click();
  await owner.getByRole('dialog').getByText('Differs').first().waitFor();
  await owner.getByRole('button', { name: 'Wait, ask the supplier' }).click();
  await owner.getByLabel('Note').fill('Called them');
  await picture(owner, 'gst-compare');
  await save(owner);
  await owner.getByRole('button', { name: 'Waiting or rejected (1)' }).waitFor();
  await owner.getByRole('button', { name: 'CITY INTERNET' }).click();
  await owner.getByText(/There is no bill left/).waitFor();
  await owner.getByRole('button', { name: 'Accept' }).click();
  await save(owner);
  await owner.getByRole('button', { name: 'Can be claimed (2)' }).waitFor();
  await owner.locator('.tile', { hasText: 'can be claimed' }).getByText('₹550.00').waitFor();
  done("supplier bills are compared with the portal's list");

  await go(owner, 'Profit and balance');
  await owner.getByRole('button', { name: 'Lock finished months' }).click();
  await owner.getByLabel('Locked up to').selectOption(last);
  await picture(owner, 'lock');
  await save(owner);
  await owner.getByText('The books are locked up to').waitFor();
  await picture(owner, 'books');
  await go(owner, 'Purchases');
  await owner.getByRole('link', { name: 'Add supplier bill' }).click();
  await owner.getByLabel('Date on the bill').fill(last);
  await owner.getByText('the GST of this bill counts from today').waitFor();
  done('a finished month is locked');

  await call(owner, 'POST', 'stores', { id: randomUUID(), name: 'Station Road', state_code: '27' });
  await owner.reload();
  await owner.getByLabel('Store', { exact: true }).selectOption('Station Road');
  await go(owner, 'Stock on hand');
  await owner.getByRole('button', { name: 'Change when Rice 1 kg counts as low' }).click();
  await owner.getByLabel(/Warn Station Road/).fill('20');
  await picture(owner, 'level');
  await save(owner);
  await owner.getByText('This store').waitFor();
  await owner.getByLabel('Store', { exact: true }).selectOption('');
  await go(owner, 'Stock on hand');
  await table(owner).getByText('Low in Station Road').waitFor();
  await picture(owner, 'stock');
  done('each store has its own low level');
});
