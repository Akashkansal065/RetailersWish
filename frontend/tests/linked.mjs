// A supplier and a shop that both use the app, orders from an account link, supplier bills from a
// file, a code from the phone at sign-in, and the worksheet for the year.
//   npm run build && npm run test:linked
import assert from 'node:assert/strict';
import { createHmac, randomUUID } from 'node:crypto';
import { run } from './helpers.mjs';
import { PASSWORD } from './server.mjs';

function codeNow(secret, later = 0) {
  const bits = [...secret].map((letter) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(letter).toString(2).padStart(5, '0')).join('');
  const step = Buffer.alloc(8);
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + later));
  const digest = createHmac('sha1', Buffer.from(bits.match(/.{8}/g).map((one) => parseInt(one, 2)))).update(step).digest(), start = digest.at(-1) & 15;
  return String((digest.readUInt32BE(start) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

await run('linked', 8160, async ({ server, device, visit, go, save, total, picture, table, done, call }) => {
  const OURS = '27ABCDE1234F1Z5', THEIRS = '27PQRSX1234K1Z5', day = new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 10);
  const closed = (page) => page.getByRole('dialog').waitFor({ state: 'detached' });
  const button = (page, name) => page.getByRole('button', { name, exact: true }).last();
  server.shop('raju-kirana', 'Raju Kirana', 'Raju', 'raju');
  const seller = await device('asha'), buyer = await device('raju', 'raju-kirana');
  await call(seller, 'PATCH', 'business', { gst_scheme: 'regular', gstin: OURS, distributor: true });
  await call(buyer, 'PATCH', 'business', { gst_scheme: 'regular', gstin: THEIRS });
  const soap = randomUUID(), tea = randomUUID(), raju = randomUUID(), mine = randomUUID(), myTea = randomUUID(), supplier = randomUUID();
  await call(seller, 'POST', 'items', { id: soap, name: 'Lux Soap 100 g', price: 3540, gst_bp: 1800, wholesale_price: 2950, scheme_buy: 10, scheme_free: 1, mrp: 4000, barcode: '8901030000010' });
  await call(seller, 'POST', 'items', { id: tea, name: 'Tata Tea 250 g', price: 10500, gst_bp: 500 });
  await call(seller, 'POST', 'customers', { id: raju, name: 'Raju Kirana', phone: '9876543210', gstin: THEIRS, wholesale: true });
  await call(buyer, 'POST', 'items', { id: mine, name: 'Lux sabun', price: 4000, gst_bp: 1800, cost: 2400, barcode: '8901030000010' });
  await call(buyer, 'POST', 'items', { id: myTea, name: 'Chai patti', price: 11000, gst_bp: 500 });
  await call(buyer, 'POST', 'suppliers', { id: supplier, name: 'Asha Agencies', phone: '9811100000', gstin: OURS });

  // ---- The customer's account link takes orders ----
  await go(seller, 'Online orders');
  await seller.getByText('Change the online page').click();
  await seller.getByLabel(/Known customers can order from their account link/).check();
  await save(seller);
  await seller.waitForResponse((one) => one.url().includes('/api/business') && one.request().method() === 'GET');
  const { token } = await call(seller, 'POST', `customers/${raju}/statement-link`);
  const visitor = await visit(`${server.url}/#/statement/${token}`);
  await button(visitor, 'Order goods').click();
  await visitor.getByText('10 + 1 free').waitFor();
  assert.match(await visitor.locator('.goods li', { hasText: 'Lux Soap' }).textContent(), /₹29.50/);
  await visitor.getByLabel('Quantity of Lux Soap 100 g').fill('20');
  await button(visitor, 'Order').click();
  await visitor.getByLabel('Note').fill('Before noon');
  await picture(visitor, 'order');
  await button(visitor, 'Send order').click();
  await visitor.getByText('Your order for ₹590.00 is with the shop.').waitFor();
  await button(seller, 'Refresh').click();
  await table(seller).getByText('Raju Kirana').click();
  await seller.getByRole('dialog').getByText('Before noon').waitFor();
  await button(seller, 'Take it: bill it later').click();
  await closed(seller);
  await go(seller, 'Quotations and orders');
  await table(seller).getByText('Raju Kirana').waitFor();
  done('a customer orders from the account link, and it becomes a customer order');

  // ---- Two shops are connected ----
  await go(buyer, 'Suppliers');
  await table(buyer).getByText('Asha Agencies').click();
  await button(buyer, 'Their shop in this app').click();
  await buyer.getByLabel('Link that the supplier sent').fill(`${server.url}/#/statement/${token}`);
  await button(buyer, 'Connect').click();
  await buyer.getByText('Connected with Asha Stores').waitFor();
  const order = randomUUID();
  await call(buyer, 'POST', 'orders', { id: order, supplier_id: supplier, lines: [{ item_id: mine, qty: 10_000 }, { item_id: myTea, qty: 2000 }] });
  while (await buyer.getByRole('dialog').count()) await buyer.getByRole('dialog').last().getByRole('button', { name: 'Close', exact: true }).first().click();
  await go(buyer, 'Purchase orders');
  await table(buyer).getByText('Asha Agencies').click();
  await button(buyer, "Send to the supplier's shop").click();
  await buyer.getByText('only named in the note: Chai patti').waitFor();
  await buyer.getByRole('dialog').getByText('They have it').waitFor();
  await picture(buyer, 'sent');
  await go(seller, 'Online orders');
  await table(seller).locator('tbody tr').first().click();
  await seller.getByRole('dialog').getByText(/Also wanted: Chai patti × 2 PCS/).waitFor();
  await seller.getByRole('dialog').getByText(/^PO\//).waitFor();
  await button(seller, 'Take it: make the bill').click();
  await seller.getByRole('button', { name: 'Start billing' }).click();
  await seller.locator('.cart').waitFor();
  assert.equal(await total(seller), '₹295.00');
  await seller.getByText('Raju Kirana').first().waitFor();
  await seller.getByRole('button', { name: 'Split or credit' }).click();
  await seller.getByRole('button', { name: /^Save/ }).click();
  await seller.getByText('saved, ₹295.00').waitFor();
  await seller.getByText('All bills sent').waitFor();
  done('a purchase order goes to the shop of the supplier, and is billed there');

  // ---- The bill comes back without typing ----
  await buyer.getByRole('dialog').last().getByRole('button', { name: 'Close', exact: true }).first().click();
  await go(buyer, 'Suppliers');
  await table(buyer).getByText('Asha Agencies').click();
  await button(buyer, 'Their shop in this app').click();
  await button(buyer, 'Enter it').click();
  await buyer.getByText("This came from the supplier's shop.").waitFor();
  assert.equal(await buyer.getByLabel('Quantity of Lux sabun').inputValue(), '10');
  assert.equal(await buyer.getByLabel('Rate of Lux sabun').inputValue(), '25');
  assert.equal(await buyer.getByLabel('Free of Lux sabun').inputValue(), '1');
  await picture(buyer, 'came');
  await button(buyer, 'Save purchase').click();
  await buyer.waitForFunction(() => document.title.startsWith('Purchases'));
  await table(buyer).getByText('₹295.00').first().waitFor();
  const stock = await call(buyer, 'GET', 'stock');
  assert.equal(stock.find((one) => one.name === 'Lux sabun').stock, 11_000); // With the free one.
  done('the bill of the supplier fills in the purchase');

  // ---- Goods go back, and a credit note comes ----
  await table(buyer).getByText('₹295.00').first().click();
  await button(buyer, 'Send goods back').click();
  await buyer.getByLabel('Returning Lux sabun').fill('2');
  await buyer.getByLabel('Reason').fill('Wet');
  await save(buyer);
  await buyer.getByRole('dialog').getByText(/returned/).first().waitFor();
  await buyer.getByRole('dialog').last().getByRole('button', { name: 'Close', exact: true }).first().click();
  await closed(buyer);
  await table(buyer).getByText('₹59.00').first().click();
  await button(buyer, "Send to the supplier's shop").click();
  await buyer.getByText('It waits in their shop').waitFor();
  await picture(buyer, 'sent-back');
  await go(seller, 'Returns and notes');
  const coming = seller.getByRole('region', { name: 'Coming back' });
  await coming.getByText('Raju Kirana').waitFor();
  await picture(seller, 'coming-back');
  await coming.getByRole('button', { name: 'Take goods back' }).click();
  assert.equal(await seller.getByLabel('Returning Lux Soap 100 g').inputValue(), '2');
  await seller.getByRole('dialog').getByText('₹59.00').waitFor();
  await save(seller, 'Save return');
  await seller.getByText("It came off the customer's dues.").waitFor();
  await seller.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).last().click();
  await coming.waitFor({ state: 'detached' });
  const billed = (await call(seller, 'GET', `bills?start=${day}&end=${day}`))[0];
  await call(seller, 'POST', 'bill-notes', { id: randomUUID(), original_id: billed.id, change: 'less', note: 'Rate', lines: [{ line: 1, amount: 1180 }] });
  await buyer.getByRole('dialog').last().getByRole('button', { name: 'Close', exact: true }).first().click();
  await go(buyer, 'Suppliers');
  await table(buyer).getByText('Asha Agencies').click();
  await button(buyer, 'Their shop in this app').click();
  await buyer.getByText('Their credit and debit notes').waitFor();
  await picture(buyer, 'their-notes');
  await button(buyer, 'Enter it').click();
  assert.equal(await buyer.getByLabel('Change for Lux sabun').inputValue(), '10');
  await save(buyer);
  await buyer.getByRole('dialog', { name: 'Correct the amount' }).waitFor({ state: 'detached' });
  assert.equal((await call(buyer, 'GET', `suppliers/${supplier}`)).balance, 29500 - 5900 - 1180);
  assert.equal((await call(seller, 'GET', `customers/${raju}`)).balance, 29500 - 5900 - 1180);
  while (await buyer.getByRole('dialog').count()) await buyer.getByRole('dialog').last().getByRole('button', { name: 'Close', exact: true }).first().click();
  done('goods that go back reach the supplier, and the supplier\'s note comes to the shop');

  // ---- A bill from a file ----
  await go(buyer, 'Purchases');
  await buyer.getByRole('link', { name: 'Add supplier bill' }).click();
  await button(buyer, 'Read from Excel or CSV').click();
  await buyer.getByLabel('File of the bill').setInputFiles({ name: 'bill.csv', mimeType: 'text/csv', buffer: Buffer.from(
    `Invoice No,Invoice Date,Supplier GSTIN,Item Name,Qty,Rate,GST%\nAA/9,${day.split('-').reverse().join('-')},${OURS},Tata Tea 250 g,3,100,5\n`) });
  await buyer.getByText('This was read from a file.').waitFor();
  await buyer.getByLabel('Item for Tata Tea 250 g').fill('Chai');
  await buyer.getByRole('option', { name: /Chai patti/ }).click();
  await button(buyer, 'Save purchase').click();
  await buyer.waitForFunction(() => document.title.startsWith('Purchases'));
  await table(buyer).getByText('₹315.00').first().waitFor();
  const again = await buyer.evaluate(async (text) => (await fetch('/api/purchases/file', { method: 'POST', body: text })).json(), 'Item,Qty,Rate,Supplier\nTata Tea 250 g,1,100,Asha Agencies\n');
  assert.equal(again.lines[0].item_id, myTea); // It learned the name.
  done('a supplier bill from a file, which remembers what the supplier calls an item');

  // ---- A code from the phone ----
  await go(buyer, 'My account');
  await button(buyer, 'Turn it on').click();
  const dialog = buyer.getByRole('dialog');
  const secret = /[A-Z2-7]{32}/.exec(await dialog.textContent())[0];
  await dialog.getByLabel('Code that the app shows').fill(codeNow(secret));
  await dialog.getByLabel('Your password').fill(PASSWORD);
  await picture(buyer, 'two-steps');
  await dialog.getByRole('button', { name: 'Turn it on' }).click();
  await buyer.getByText('Write these down and keep them safe.').waitFor();
  const spare = (await dialog.locator('code').allTextContents())[0];
  await button(buyer, 'I wrote them down').click();
  await buyer.getByText('You have 8 spare codes left.').waitFor();
  const signIn = async (code) => {
    const page = await visit(server.url);
    await page.getByLabel('Shop code').fill('raju-kirana');
    await page.getByLabel('Username').fill('raju');
    await page.getByLabel('Password').fill(PASSWORD);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await page.getByLabel('Code from your authenticator app').fill(code);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await page.getByRole('button', { name: 'Sign out' }).waitFor();
  };
  await signIn(codeNow(secret, 1));
  await signIn(spare);
  done('a code from the phone at sign-in, and a spare one');

  // ---- The year ----
  await go(seller, 'GST returns');
  await button(seller, 'Whole year: GSTR-9').click();
  const now = Number(day.slice(0, 4)) - (Number(day.slice(5, 7)) < 4 ? 1 : 0);
  await seller.getByLabel('Year').selectOption(String(now));
  await table(seller).getByRole('row', { name: /4B Sales to customers with GSTIN/ }).getByText('₹250.00').waitFor();
  await seller.getByRole('heading', { name: 'Table 17: sales by HSN code' }).waitFor();
  await picture(seller, 'gstr9');
  done('the worksheet for the year');
});
