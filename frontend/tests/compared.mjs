// What a comparison with ERPNext showed to be missing, through the real screens.
//   npm run build && npm run test:compared
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { run } from './helpers.mjs';

await run('compared', 8147, async ({ server, device, go, scan, save, total, picture, table, done, call }) => {
  const owner = await device('asha');
  const today = new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 10);
  const item = async (name, price, more = {}) => { const id = randomUUID(); await call(owner, 'POST', 'items', { id, name, price, ...more }); return id; };
  await call(owner, 'PATCH', 'business', { gst_scheme: 'regular', gstin: '27ABCDE1234F1Z5', point_spend: 10000, point_value: 100 });
  const soap = await item('Soap', 10000, { barcode: '8901000000017', cost: 6000, opening: 5000 });
  await item('Tomato', 4000, { unit: 'KGS', ask_price: true, mrp: 5000, opening: 50000 });
  const syrup = await item('Syrup', 9000, { tracks_batches: true });
  const meena = randomUUID(), delhi = randomUUID(), mehta = randomUUID();
  await call(owner, 'POST', 'customers', { id: meena, name: 'Meena Joshi', phone: '9820011111' });
  await call(owner, 'POST', 'customers', { id: delhi, name: 'Delhi Hotel', gstin: '07AAAPL1234C1ZX' });
  await call(owner, 'POST', 'suppliers', { id: mehta, name: 'Mehta', gstin: '27AAAPL1234C1ZV' });
  await call(owner, 'POST', 'purchases', { id: randomUUID(), supplier_id: mehta, supplier_ref: '1', supplier_date: today, total: 50000,
    lines: [{ item_id: syrup, qty: 10000, price: 5000, gst_bp: 0, batch: { number: 'B1', expires: '2027-12-31' } }] });
  const dialog = owner.getByRole('dialog').last();

  // ---- Settings, a slab offer and the counter ----
  await go(owner, 'Business details');
  await owner.getByLabel('When a bill has more than is in stock').selectOption('stop');
  await owner.getByLabel('Dues that anyone who takes payments may let go').fill('10');
  await save(owner);
  await owner.getByText('Saved. Counters pick this up').waitFor();
  await go(owner, 'Offers');
  await owner.getByRole('button', { name: 'Add offer' }).click();
  await owner.getByLabel('Name on the bill').fill('Three or more');
  await owner.getByLabel('Percent off').last().fill('10');
  await owner.getByLabel('From this quantity').fill('3');
  await owner.getByLabel('Which items').selectOption('all');
  await save(owner);
  await table(owner).getByText('10% off everything, from 3').waitFor();
  await go(owner, 'Make bills');
  await save(owner, 'Start billing');
  await owner.getByLabel('Scan or search items').waitFor();
  await scan(owner, '8901000000017');
  assert.equal(await total(owner), '₹100.00');
  await owner.getByLabel('Quantity of Soap').fill('3');
  await owner.getByText('Three or more -₹30.00').waitFor();
  await owner.getByLabel('Quantity of Soap').fill('6');
  await owner.getByText('Only 5 in stock').waitFor();
  await picture(owner, 'short');
  await owner.getByLabel('Quantity of Soap').fill('2');
  await owner.getByLabel('Scan or search items').fill('tomato');
  await owner.keyboard.press('Enter');
  await owner.getByLabel('Price of one KGS, GST included').fill('60');
  await save(owner, 'Add');
  await owner.getByText('The MRP is ₹50.00').waitFor();
  await owner.getByLabel('Price of one KGS, GST included').fill('30');
  await save(owner, 'Add');
  await owner.getByLabel('Quantity of Tomato').waitFor();
  assert.equal(await total(owner), '₹230.00');
  await owner.getByLabel('Find a customer').fill('delhi');
  await owner.keyboard.press('Enter');
  await owner.getByLabel('Place of supply').waitFor();
  assert.equal(await owner.getByLabel('Place of supply').inputValue(), '07');
  await picture(owner, 'counter');
  await owner.keyboard.press('F9');
  await owner.getByText('saved, ₹230.00').waitFor();
  for (let tries = 0; server.sql("SELECT count(*) FROM documents WHERE kind = 'sale'") !== '1'; tries++) { assert.ok(tries < 50); await owner.waitForTimeout(100); }
  assert.equal(server.sql("SELECT flags::text || place FROM documents WHERE kind = 'sale'"), '{}07');
  done('a slab, a typed price, too little stock, and the state of a customer');

  // ---- Dues that are let go, and a receipt ----
  await call(owner, 'POST', `customers/${meena}/points`, { id: randomUUID(), points: 1, note: 'Card' });
  server.sql(`INSERT INTO party_entries (business_id, party_id, amount, kind, user_id) SELECT business_id, '${meena}', 10230, 'opening', id FROM users LIMIT 1`);
  await go(owner, 'Customers');
  await owner.getByRole('button', { name: 'Meena Joshi' }).click();
  await owner.getByRole('button', { name: 'Receive payment' }).click();
  await owner.getByLabel('Amount', { exact: true }).fill('100');
  await save(owner);
  await owner.getByText('₹100.00 received. ₹2.30 is left.').waitFor();
  await owner.getByRole('button', { name: 'Send a receipt on WhatsApp' }).waitFor();
  await owner.getByRole('button', { name: 'Let go of dues' }).click();
  await owner.getByLabel('Reason').fill('Small change');
  await picture(owner, 'let-go');
  await save(owner, 'Let go');
  await dialog.getByText('Let go', { exact: false }).first().waitFor();
  await owner.getByText('Nothing is left to pay.').waitFor();
  assert.equal(server.sql("SELECT sum(amount) FROM postings WHERE account = 'let_go'"), '230');
  await dialog.getByRole('button', { name: 'Close' }).first().click();
  done('a payment with a receipt, and the last rupees let go');

  // ---- A batch that is called back, a payment from the bank, equipment with GST ----
  await go(owner, 'Batches and expiry');
  await owner.getByRole('button', { name: 'Syrup' }).click();
  await owner.getByLabel(/Do not sell this batch/).check();
  await save(owner);
  await table(owner).getByText('Not for sale').waitFor();
  await go(owner, 'Bank matching');
  const file = { name: 'bank.csv', mimeType: 'text/csv', buffer: Buffer.from(`Date,Description,Debit,Credit\n${today},NEFT TO MEHTA,200.00,\n`) };
  await owner.getByLabel('Bank statement').setInputFiles(file);
  await owner.getByText('1 new lines').waitFor();
  await owner.getByText('NEFT TO MEHTA').click();
  await owner.getByLabel('What is it?').selectOption('party');
  await owner.getByLabel('Supplier', { exact: true }).fill('mehta');
  await owner.keyboard.press('Enter');
  await picture(owner, 'bank-party');
  await save(owner);
  await owner.getByText('Every line is explained.').waitFor();
  assert.equal(server.sql(`SELECT sum(amount) FROM party_entries WHERE party_id = '${mehta}'`), '30000');
  await go(owner, 'Equipment');
  await owner.getByRole('button', { name: 'Add equipment' }).click();
  await owner.getByLabel('Name', { exact: true }).fill('Fridge');
  await owner.getByLabel('Cost, without GST that you claim').fill('10000');
  await owner.getByLabel(/There is GST on the bill/).check();
  await owner.getByLabel('Supplier', { exact: true }).fill('Cool Ltd');
  await owner.getByLabel("Supplier's GSTIN").fill('27AAAPL1234C1ZV');
  await owner.getByLabel('Bill number').fill('7');
  await owner.getByText('₹11,800.00 leaves the bank').waitFor();
  await picture(owner, 'equipment');
  await save(owner);
  await table(owner).getByText('Fridge').waitFor();
  assert.equal(server.sql("SELECT sum(amount) FROM postings WHERE account = 'in_cgst'"), '90000');
  done('a stopped batch, a supplier paid by the bank statement, and equipment with GST');

  // ---- Staff ----
  const ravi = randomUUID(), store = (await call(owner, 'GET', 'stores'))[0].id, month = '2026-10';
  await call(owner, 'POST', 'employees', { id: ravi, name: 'Ravi Kumar', joined: '2026-10-01', store_id: store });
  await call(owner, 'POST', `employees/${ravi}/pay`, { id: randomUUID(), starts: '2026-10-01', pay_type: 'monthly', amount: 2000000, pay_to: 'ravi@upi' });
  await owner.reload();
  await go(owner, 'Attendance');
  await owner.getByRole('button', { name: 'Holidays' }).click();
  await owner.getByLabel('Date').fill('2026-10-02');
  await owner.getByLabel('Name', { exact: true }).fill('Gandhi Jayanti');
  await save(owner, 'Add');
  await owner.getByText('Gandhi Jayanti').waitFor();
  await owner.getByRole('button', { name: 'Close' }).last().click();
  await go(owner, 'Salaries');
  await owner.getByLabel('Month').first().selectOption(month);
  await owner.getByRole('button', { name: 'Bonus or deduction' }).click();
  await owner.getByLabel('Amount for each').fill('500');
  await owner.getByLabel('For', { exact: true }).fill('Diwali');
  await save(owner);
  await owner.getByRole('button', { name: 'Ravi Kumar' }).click();
  await owner.getByText('Noted during the month, and counted above:').waitFor();
  await owner.getByText('1 shop holidays').waitFor();
  await picture(owner, 'salary');
  await owner.waitForTimeout(800); // The figures are worked out again.
  await save(owner, 'Make payslip');
  await owner.getByRole('button', { name: 'Cancel payslip' }).waitFor();
  assert.equal(server.sql('SELECT net FROM payslips'), '2050000');
  done('a holiday and a bonus on a payslip');

  // ---- Reports ----
  await owner.getByRole('button', { name: 'Close' }).first().click();
  await go(owner, 'Money in and out');
  await owner.getByText('Profit month by month').waitFor();
  await picture(owner, 'cash-flow');
  await go(owner, 'Stock on a day');
  await owner.getByRole('button', { name: 'This month' }).click();
  await table(owner).getByText('Soap').waitFor();
  await picture(owner, 'stock-days');
  await go(owner, 'Gross profit');
  await owner.getByLabel('Group by').selectOption('customer');
  await table(owner).getByText('Delhi Hotel').waitFor();
  assert.ok(soap);
  done('cash flow, stock on a day, and profit by customer');
});
