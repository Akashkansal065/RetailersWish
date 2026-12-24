// Features beyond the ordinary day, through the real screens and server.
//   npm run build && npm run test:more
import assert from 'node:assert/strict';
import { run } from './helpers.mjs';

await run('more', 8124, async ({ server, device, go, scan, save, picture, table, paper, done, call }) => {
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
});
