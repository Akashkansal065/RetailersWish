// Features beyond the ordinary day, through the real screens and server.
//   npm run build && npm run test:more
import assert from 'node:assert/strict';
import { run } from './helpers.mjs';

await run('more', 8124, async ({ server, device, go, scan, save, total, picture, table, paper, done, call }) => {
  const owner = await device('asha');
  const item = async (name, price, more = {}) => {
    const id = crypto.randomUUID();
    await call(owner, 'POST', 'items', { id, name, price, ...more });
    return id;
  };
  await call(owner, 'PATCH', 'business', { gst_scheme: 'regular', gstin: '27ABCDE1234F1Z5' });
  await item('Soap', 4600, { barcode: '8901234567890', cost: 3000, gst_bp: 500, hsn: '3401', low_stock: 10000, opening: 4000 });
  await item('Candle', 2000, { barcode: '8901111111116', cost: 1000, opening: 50000 });
  await call(owner, 'POST', 'suppliers', { id: crypto.randomUUID(), name: 'Gupta Traders', phone: '98110 11111' });

  // ---- Purchase orders ----
  await go(owner, 'Purchase orders');
  await owner.getByRole('button', { name: 'New order' }).click();
  await owner.getByLabel('Supplier', { exact: true }).fill('gupta');
  await owner.keyboard.press('Enter');
  await owner.getByRole('button', { name: 'Add all 1' }).click();
  assert.equal(await owner.getByLabel('Quantity of Soap').inputValue(), '16');
  await owner.getByLabel('Items to order').focus();
  await scan(owner, '8901111111116');
  await picture(owner, 'order');
  await save(owner, 'Save order');
  await owner.getByText('Order PO/').waitFor();
  await owner.getByRole('button', { name: 'Print', exact: true }).click();
  await owner.waitForFunction(() => window.prints === 1);
  await paper(owner, 'print-order', 100);
  await owner.getByRole('button', { name: 'Goods arrived' }).click();
  await owner.getByText('Goods for order').waitFor();
  assert.equal(await owner.getByLabel('Quantity of Soap').inputValue(), '16');
  await owner.getByLabel('Quantity of Soap').fill('10');
  await owner.getByLabel("Supplier's bill number").fill('GT/1');
  await save(owner, 'Save purchase');
  await table(owner).getByText('GT/1').waitFor();
  await go(owner, 'Purchase orders');
  await table(owner).getByText('Partly received').waitFor();
  assert.equal(server.sql("SELECT sum(qty) FROM stock_moves m JOIN items i ON i.id = m.item_id WHERE i.name = 'Soap'"), '14000');
  done('an order from suggestions, printed, then received in part');

  // ---- Sizes and colours ----
  await go(owner, 'Sizes and colours');
  await owner.getByRole('button', { name: 'Add style' }).click();
  await owner.getByLabel('Style name').fill('Polo shirt');
  await owner.getByLabel('Sizes').fill('L, M, S, 10, 9');
  await owner.getByLabel('Colours').fill('Red, Blue');
  await owner.getByLabel('Selling price').fill('599');
  await owner.getByLabel('Stock of Red M').fill('3');
  await picture(owner, 'style-new');
  await save(owner, 'Save 10 items');
  await owner.getByRole('button', { name: 'Change all prices' }).waitFor();
  assert.deepEqual((await owner.getByRole('dialog').getByRole('columnheader').allTextContents()).slice(1), ['9', '10', 'S', 'M', 'L']);
  await picture(owner, 'style');
  assert.equal(server.sql("SELECT count(DISTINCT barcode) FROM items WHERE style = 'Polo shirt'"), '10');
  await owner.getByRole('button', { name: 'Change all prices' }).click();
  await owner.getByLabel('Selling price').fill('549');
  await save(owner);
  await owner.getByText('Selling price ₹549.00.').waitFor();
  done('a style with ten sizes and colours, its barcodes, stock and prices');

  await owner.keyboard.press('Escape');

  // ---- Offers, wholesale prices, points and credit limits ----
  await go(owner, 'Business details');
  await owner.getByLabel('Give customers loyalty points').check();
  await owner.getByLabel('One point for every').fill('100');
  await owner.getByLabel('A point is worth').fill('2');
  await save(owner);
  await owner.getByText('Saved. Counters').waitFor();
  await go(owner, 'Offers');
  await owner.getByRole('button', { name: 'Add offer' }).click();
  await owner.getByLabel('Name on the bill').fill('Polo: 3 for 2');
  await owner.getByLabel('What it gives').selectOption('buy_get');
  await owner.getByLabel('Which items').selectOption('all');
  await save(owner);
  await owner.getByText('Buy 2 get 1 free on everything').waitFor();
  await go(owner, 'Customers');
  await owner.getByRole('button', { name: 'Add customer' }).click();
  await owner.getByLabel('Name').fill('Meena');
  await owner.getByLabel('Credit limit').fill('500');
  await save(owner);
  await owner.getByRole('button', { name: 'Add customer' }).waitFor();
  await go(owner, 'Make bills');
  await owner.getByRole('button', { name: 'Start billing' }).click();
  const meena = async () => { await owner.getByLabel('Find a customer').fill('Meena'); await owner.getByRole('option', { name: 'Meena' }).click(); };
  const polo = server.sql("SELECT barcode FROM items WHERE name = 'Polo shirt Red M'");
  await owner.getByLabel('Scan or search items').focus();
  for (let n = 0; n < 3; n++) await scan(owner, polo);
  assert.equal(await total(owner), '₹1,098.00');
  await meena();
  await picture(owner, 'offer');
  await Promise.all([owner.waitForResponse(/api.bills$/), owner.getByRole('button', { name: /^Save/ }).click()]);
  assert.equal(server.sql('SELECT sum(points) FROM point_entries'), '10');
  assert.equal(server.sql("SELECT flags FROM documents WHERE kind = 'sale'"), '{}');
  await paper(owner, 'print-offer');
  await owner.reload();
  await meena();
  await owner.getByLabel('Scan or search items').focus();
  await scan(owner, polo);
  await owner.getByLabel('Points to use').fill('25');
  assert.equal(await owner.getByTestId('to-pay').textContent(), '₹529.00');
  await owner.getByRole('button', { name: 'Split or credit' }).click();
  await picture(owner, 'points');
  await Promise.all([owner.waitForResponse(/api.bills$/), owner.getByRole('button', { name: /^Save/ }).click()]);
  assert.equal(server.sql('SELECT sum(points) FROM point_entries'), '5');
  assert.equal(server.sql("SELECT sum(amount) FROM party_entries WHERE document_id IS NOT NULL AND party_id = (SELECT id FROM parties WHERE name = 'Meena')"), '52900');
  done('an offer on a bill, points earned and used, and credit');
});
