// Freight, goods before their bill, kits, recipes, shifts, coupons, goods held for orders, requests
// between stores, equipment and a customer's account from a link.
//   npm run build && npm run test:goods-in
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { run } from './helpers.mjs';

await run('goods_in', 8143, async ({ server, device, visit, go, scan, save, total, picture, table, done, call }) => {
  const owner = await device('asha');
  const today = new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 10);
  const item = async (name, price, more = {}) => { const id = randomUUID(); await call(owner, 'POST', 'items', { id, name, price, ...more }); return id; };
  await item('Tea 250 g', 12000, { barcode: '8901000000017', cost: 8000 });
  await item('Cup', 5000, { barcode: '8901000000024', cost: 2000 });
  await item('Gift hamper', 30000, { barcode: '8901000000031' });
  await item('Barfi', 60000, { unit: 'KGS' });
  await call(owner, 'POST', 'suppliers', { id: randomUUID(), name: 'Gupta Traders' });
  const meena = randomUUID();
  await call(owner, 'POST', 'customers', { id: meena, name: 'Meena Joshi', phone: '9820011111' });
  const stock = (name) => server.sql(`SELECT sum(qty) FROM stock_totals t JOIN items i ON i.id = t.item_id WHERE i.name = '${name}'`);
  const dialog = owner.getByRole('dialog').last();

  // ---- A case barcode, and goods that come with only a challan ----
  await go(owner, 'Items');
  await owner.getByRole('row', { name: /Tea 250 g/ }).getByRole('button', { name: 'Tea 250 g' }).click();
  await owner.getByText('More about this item').click();
  await owner.getByText('More barcodes, such as on a case').click();
  await owner.getByRole('button', { name: 'Add a barcode' }).click();
  await owner.getByLabel('Other barcode').fill('CASE-TEA');
  await owner.getByLabel('One scan is this many').fill('12');
  await save(owner);
  await dialog.waitFor({ state: 'detached' });
  await go(owner, 'Goods without a bill');
  await owner.getByRole('button', { name: 'Goods came' }).click();
  await owner.getByLabel('Supplier', { exact: true }).fill('gupta');
  await owner.keyboard.press('Enter');
  await owner.getByLabel('Number on the delivery challan').fill('C-7');
  await owner.getByLabel('Items that came').focus();
  await scan(owner, 'CASE-TEA');
  assert.equal(await owner.getByLabel('Quantity of Tea 250 g').inputValue(), '12');
  await owner.getByLabel('Items that came').focus();
  await scan(owner, '8901000000024');
  await owner.getByLabel('Quantity of Cup').fill('20');
  await picture(owner, 'receipt');
  await save(owner, 'Take into stock');
  await table(owner).getByText('Waits for the bill').waitFor();
  assert.deepEqual([stock('Tea 250 g'), stock('Cup')], ['12000', '20000']);
  done('a case barcode counts twelve, and goods come in without a bill');

  // ---- The bill for them, with freight in the cost ----
  await owner.getByLabel(/Choose GR/).check();
  await owner.getByRole('button', { name: 'Enter the bill' }).click();
  await owner.getByText('The bill for goods that came earlier').waitFor();
  await owner.getByLabel("Supplier's bill number").fill('GT/1');
  await owner.getByRole('button', { name: 'Add freight or another charge on this bill' }).click();
  await owner.getByLabel('Amount before GST').fill('136');
  await save(owner, 'Add');
  await owner.getByLabel('Charges are part of what the goods cost').waitFor();
  await picture(owner, 'purchase');
  await save(owner, 'Save purchase');
  await table(owner).getByText('GT/1').waitFor();
  assert.deepEqual([stock('Tea 250 g'), stock('Cup')], ['12000', '20000']);
  // ₹136 of freight on goods worth ₹1,360 makes each a tenth dearer.
  assert.equal(server.sql("SELECT string_agg(round(avg_cost)::text, ',' ORDER BY name) FROM items WHERE name IN ('Cup', 'Tea 250 g')"), '2200,8800');
  done('the bill comes, and its freight is part of the cost');

  // ---- A kit, and something made from a recipe ----
  await go(owner, 'Kits and recipes');
  const recipe = async (what, kind, parts) => {
    await owner.getByRole('button', { name: 'Add kit or recipe' }).click();
    await owner.getByRole('combobox', { name: 'What is sold or made' }).fill(what);
    await owner.keyboard.press('Enter');
    await owner.getByLabel('Kind').selectOption(kind);
    for (const [name, qty] of parts) {
      await owner.getByLabel('Add a part').fill(name);
      await owner.keyboard.press('Enter');
      await owner.getByLabel(`How much ${name}`).fill(qty);
    }
    await picture(owner, `recipe-${kind}`);
    await save(owner);
    await dialog.waitFor({ state: 'detached' });
  };
  await recipe('Gift hamper', 'kit', [['Tea 250 g', '1'], ['Cup', '2']]);
  await recipe('Barfi', 'made', [['Cup', '1']]);
  await owner.getByRole('button', { name: 'Make it' }).click();
  await owner.getByLabel('How much was made (KGS)').fill('2');
  assert.equal(await owner.getByLabel('How much Cup').inputValue(), '2');
  await save(owner, 'Make');
  await owner.getByText('Made so far').waitFor();
  assert.deepEqual([stock('Cup'), stock('Barfi')], ['18000', '2000']);
  await picture(owner, 'recipes');
  done('a kit, and something made from a recipe');

  // ---- A shift, a coupon and an order that holds the goods ----
  await go(owner, 'Offers');
  await owner.getByRole('button', { name: 'Add offer' }).click();
  await owner.getByLabel('Name on the bill').fill('Diwali');
  await owner.getByLabel('What it gives').selectOption('bill_percent');
  await owner.getByLabel('Percent off').last().fill('10');
  await owner.getByLabel('On bills from').fill('0');
  await owner.getByLabel('Coupon code').fill('diwali10');
  await save(owner);
  await table(owner).getByText('DIWALI10').waitFor();
  await go(owner, 'Shifts');
  await owner.getByRole('button', { name: 'Start my shift' }).click();
  await owner.getByLabel('Cash you were given').fill('500');
  await save(owner, 'Start');
  await owner.getByText('Your shift is open since').waitFor();
  await go(owner, 'Make bills');
  await save(owner, 'Start billing');
  await owner.getByLabel('Scan or search items').waitFor();
  await scan(owner, '8901000000031');
  await owner.getByText('1 × Tea 250 g, 2 × Cup').waitFor();
  assert.equal(await total(owner), '₹300.00');
  await owner.getByLabel('Coupon code').fill('WRONG');
  await owner.getByText('This code gives nothing on this bill').waitFor();
  await owner.getByLabel('Coupon code').fill('diwali10');
  await owner.getByText('Diwali -₹30.00').waitFor();
  assert.equal(await total(owner), '₹270.00');
  await picture(owner, 'counter');
  await owner.keyboard.press('F9');
  await owner.getByText('All bills sent').waitFor();
  await owner.waitForFunction(() => document.body.textContent.includes('saved'));
  for (let tries = 0; server.sql("SELECT count(*) FROM documents WHERE kind = 'sale'") !== '1'; tries++) { assert.ok(tries < 50); await owner.waitForTimeout(100); }
  assert.equal(server.sql("SELECT flags::text FROM documents WHERE kind = 'sale'"), '{}');
  assert.deepEqual([stock('Tea 250 g'), stock('Cup')], ['11000', '16000']);
  await scan(owner, '8901000000017');
  await owner.getByLabel('Quantity of Tea 250 g').fill('11');
  await owner.getByLabel('Find a customer').fill('meena');
  await owner.keyboard.press('Enter');
  await owner.getByRole('button', { name: 'Quotation or order' }).click();
  await owner.getByLabel(/Keep the goods for this customer/).check();
  await save(owner);
  await owner.getByText(/^Order SO.* saved$/).waitFor();
  await dialog.getByRole('button', { name: 'Close', exact: true }).last().click();
  await owner.getByLabel('Scan or search items').focus();
  await scan(owner, '8901000000017');
  await owner.getByText('11 held for orders').waitFor();
  await picture(owner, 'held');
  await owner.getByRole('button', { name: 'Clear' }).click();
  await go(owner, 'Stock on hand');
  await owner.getByRole('columnheader', { name: 'Held for customers' }).waitFor();
  await go(owner, 'Shifts');
  await owner.getByRole('button', { name: 'End my shift' }).click();
  await owner.getByLabel(/All cash you hand over/).fill('760');
  await save(owner, 'End the shift');
  await owner.getByText('Cash -₹10.00').waitFor();
  await picture(owner, 'shift');
  done('a shift, a coupon, a kit on a bill, and goods held for an order');

  // ---- Equipment and a rule for the bank ----
  await go(owner, 'Equipment');
  await owner.getByRole('button', { name: 'Add equipment' }).click();
  await owner.getByLabel('Name', { exact: true }).fill('Deep freezer');
  await owner.getByLabel('Cost, without GST that you claim').fill('24000');
  await save(owner);
  await table(owner).getByText('Equal amounts for 60 months').waitFor();
  await owner.getByRole('button', { name: 'Sold or thrown away' }).click();
  await owner.getByLabel('Money you got').fill('20000');
  await save(owner);
  await table(owner).getByText('Gone on').waitFor();
  await go(owner, 'Bank matching');
  const file = { name: 'bank.csv', mimeType: 'text/csv', buffer: Buffer.from(`Date,Description,Debit,Credit\n${today},SMS CHARGES Q3,17.70,\n${today},SMS CHARGES Q4,17.70,\n`) };
  await owner.getByLabel('Bank statement').setInputFiles(file);
  await owner.getByText('2 new lines').waitFor();
  await owner.getByText('SMS CHARGES Q3').click();
  await owner.getByLabel('What it was for').selectOption('bank_charges');
  await owner.getByLabel('Do the same for lines with these words').fill('sms charges');
  await save(owner);
  await owner.getByRole('button', { name: 'Enter them' }).click();
  await owner.getByText('1 entered by your rules').waitFor();
  await picture(owner, 'bank');
  assert.equal(server.sql("SELECT sum(amount) FROM postings WHERE account = 'bank_charges'"), '3540');
  done('equipment, and a rule for the bank statement');

  // ---- The customer's account from a link ----
  await call(owner, 'PATCH', 'business', { upi_id: 'asha@upi' });
  await call(owner, 'POST', `customers/${meena}/payments`, { id: randomUUID(), amount: 5000, method: 'cash' });
  const { token } = await call(owner, 'POST', `customers/${meena}/statement-link`);
  const phone = await visit(`${server.url}/#/statement/${token}`);
  await phone.getByText('Account of Meena Joshi').waitFor();
  await phone.getByText('Paid in advance').waitFor();
  await picture(phone, 'statement');
  done('a customer opens the account on a phone');

  // ---- Two stores ----
  await call(owner, 'POST', 'stores', { name: 'Camp' });
  await owner.reload();
  await owner.getByLabel('Store', { exact: true }).selectOption({ label: 'Camp' });
  await go(owner, 'Requests between stores');
  await owner.getByRole('button', { name: 'Ask another store' }).click();
  await owner.getByLabel('Items to ask for').fill('cup');
  await owner.keyboard.press('Enter');
  await owner.getByLabel('Quantity of Cup').fill('4');
  await save(owner, 'Ask');
  await table(owner).getByText('Waiting').waitFor();
  const first = await owner.getByLabel('Store', { exact: true }).locator('option').evaluateAll((all) => all.map((one) => one.textContent).find((name) => !['All stores', 'Camp'].includes(name)));
  await owner.getByLabel('Store', { exact: true }).selectOption({ label: first });
  await table(owner).getByText('for you to send').waitFor();
  await table(owner).getByRole('button', { name: /^SR/ }).click();
  await owner.getByRole('button', { name: 'Send goods' }).click();
  await picture(owner, 'send');
  await save(owner, 'Send');
  await dialog.getByText('Sent', { exact: true }).first().waitFor();
  await owner.getByRole('button', { name: 'Close', exact: true }).last().click();
  await go(owner, 'Profit by store');
  await owner.getByRole('main').getByText('Gross profit').waitFor();
  await picture(owner, 'stores');
  done('a store asks another, and profit by store');
});
