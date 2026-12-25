// Restocking every store together. The store that was asked sees the request.
//   npm run build && npm run test:restock
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { run } from './helpers.mjs';

await run('restock', 8153, async ({ device, go, save, picture, done, call }) => {
  const owner = await device('asha');
  const [{ id: main }] = (await call(owner, 'GET', 'me')).stores;
  const { id: second } = await call(owner, 'POST', 'stores', { name: 'Station Road' });
  const manager = (await call(owner, 'GET', 'roles')).find((one) => one.name === 'Manager').id;
  await call(owner, 'POST', 'users', { username: 'maya', name: 'Maya Shah', role_id: manager, store_id: main, password: 'correct horse' });
  await call(owner, 'POST', 'users', { username: 'ravi', name: 'Ravi Kumar', role_id: manager, store_id: second, password: 'correct horse' });
  const maya = await device('maya'), ravi = await device('ravi');
  assert.equal(await maya.getByRole('navigation').getByRole('link', { name: 'Restock all stores' }).count(), 0);
  const items = {};
  for (const [name, barcode, stock] of [['Rice 1 kg', '8901000000017', 40000], ['Tea 250 g', '8901000000031', 13000]]) {
    items[name] = randomUUID();
    await call(owner, 'POST', 'items', { id: items[name], name, barcode, unit: 'PCS', gst_bp: 500, price: 10000, cost: 7000, low_stock: 5000 });
    await call(maya, 'POST', 'stock/corrections', { id: randomUUID(), item_id: items[name], change: stock, reason: 'Stock count' });
  }
  await call(owner, 'POST', 'suppliers', { id: randomUUID(), name: 'Gupta Traders', phone: '9811100000' });
  await owner.reload();
  await owner.getByRole('button', { name: 'Sign out' }).waitFor();
  await go(owner, 'Restock all stores');
  assert.equal(await owner.getByLabel('Move how many Rice 1 kg to Station Road').inputValue(), '10');
  assert.equal(await owner.getByLabel('Move how many Tea 250 g to Station Road').inputValue(), '3');
  await owner.getByText('1 item has no supplier yet and will not be ordered.').waitFor();
  await owner.getByLabel('Supplier of Tea 250 g for Station Road').selectOption({ label: 'Gupta Traders' });
  await owner.getByText('2 to move, 1 to order for about ₹490.00 before GST.').waitFor();
  await picture(owner, 'restock');
  await save(owner, 'Make these');
  await owner.getByText(/Purchase order PO\/.*000001/).waitFor();
  await picture(owner, 'made');
  await owner.getByRole('button', { name: 'Done' }).click();
  await owner.getByText('Every store has enough.').waitFor();
  done('goods move from the store with too much, and the rest is ordered');

  await go(maya, 'Requests between stores');
  await maya.getByRole('row', { name: /for you to send/ }).click();
  await maya.getByRole('dialog').getByRole('cell', { name: 'Rice 1 kg' }).waitFor();
  await maya.getByRole('button', { name: 'Send goods' }).click();
  await maya.getByLabel('Quantity of Rice 1 kg').fill('8');
  await save(maya, 'Send');
  await maya.getByText('Partly sent').first().waitFor();
  const stock = Object.fromEntries((await call(maya, 'GET', 'items')).map((one) => [one.name, one.stock]));
  assert.deepEqual(stock, { 'Rice 1 kg': 32000, 'Tea 250 g': 10000 });
  await go(owner, 'Purchase orders');
  await owner.getByRole('cell', { name: 'Gupta Traders' }).waitFor();
  done('the store that was asked sends what it can');

  await owner.setViewportSize({ width: 390, height: 800 });
  await owner.evaluate(() => { location.hash = '#/restock'; });
  await owner.getByRole('main').getByRole('heading', { name: 'Restock all stores' }).waitFor();
  assert.ok(await owner.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'wider than the phone');
  done('it fits on a phone');
});
