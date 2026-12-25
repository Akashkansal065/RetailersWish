// What makes the app easier every day: the menu, the first steps, moving in from Tally, the shared product
// list, dearer goods, the cashiers side by side, alerts on the phone, and entries that the assistant prepares.
//   npm run build && npm run test:daily
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { run } from './helpers.mjs';
import { PASSWORD } from './server.mjs';

const TALLY = `<ENVELOPE><BODY><IMPORTDATA><REQUESTDATA>
<TALLYMESSAGE><STOCKITEM NAME="Tata Salt 1 kg"><PARENT>Grocery</PARENT><BASEUNITS>Nos</BASEUNITS><OPENINGBALANCE> 24 Nos</OPENINGBALANCE><OPENINGRATE>20.00/Nos</OPENINGRATE>
  <STANDARDPRICELIST.LIST><DATE>20260401</DATE><RATE>25.00/Nos</RATE></STANDARDPRICELIST.LIST></STOCKITEM></TALLYMESSAGE>
<TALLYMESSAGE><STOCKITEM NAME="Loose sugar"><PARENT>Grocery</PARENT><BASEUNITS>Kg</BASEUNITS></STOCKITEM></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Ramesh Kumar"><PARENT>Sundry Debtors</PARENT><OPENINGBALANCE>-1500.00</OPENINGBALANCE><LEDGERMOBILE>9820012345</LEDGERMOBILE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Laxmi Agency"><PARENT>Sundry Creditors</PARENT><OPENINGBALANCE>2500.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="HDFC Bank"><PARENT>Bank Accounts</PARENT><OPENINGBALANCE>-90000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>`;

await run('daily', 8240, async ({ server, device, go, save, picture, table, done, call }) => {
  const asha = await device('asha');
  const button = (name) => asha.getByRole('button', { name, exact: true }).last();
  const closed = () => asha.getByRole('dialog').waitFor({ state: 'detached' });
  const nav = asha.getByRole('navigation'), find = nav.getByRole('searchbox');

  // ---- The menu and the first steps ----
  const steps = asha.getByRole('region', { name: 'First steps' });
  await steps.getByText(/0 of 8 done|1 of 8 done/).waitFor();
  await picture(asha, 'steps');
  await asha.keyboard.press('Control+k');
  await asha.keyboard.type('tally');
  await nav.getByRole('link', { name: 'Move from other software', exact: true }).waitFor();
  await find.fill('bank mat');
  await picture(asha, 'menu');
  await asha.keyboard.press('Enter');
  await asha.waitForFunction(() => document.title.startsWith('Bank matching'));
  await nav.getByText('Reports', { exact: true }).click();
  await nav.locator('.row', { hasText: 'Gross profit' }).getByRole('button', { name: 'Pin to the top' }).click();
  await asha.reload();
  await nav.getByText('Pinned').waitFor();
  await nav.getByRole('link', { name: 'Gross profit', exact: true }).first().click(); // The groups are closed again.
  await asha.waitForFunction(() => document.title.startsWith('Gross profit'));
  await find.fill('zzzz');
  await nav.getByText('No page has this name.').waitFor();
  done('a page is found by its name or by what it is for, and pinned');

  // ---- From Tally ----
  await go(asha, 'Move from other software');
  await asha.getByLabel('File', { exact: true }).setInputFiles({ name: 'Master.xml', mimeType: 'text/xml', buffer: Buffer.from(`\ufeff${TALLY}`, 'utf16le') });
  const part = (name) => asha.getByRole('region', { name, exact: true });
  for (const [name, says] of [['Items', '2 new, and 0'], ['Customers', 'Dues of ₹1,500.00'], ['Suppliers', 'Dues of ₹2,500.00']]) {
    await part(name).getByRole('button', { name: 'Read the file' }).click();
    await part(name).getByRole('status').getByText(says).waitFor();
    if (name === 'Items') { await part(name).getByText('1 have no selling price.').waitFor(); await picture(asha, 'tally'); }
    await part(name).getByRole('button', { name: /^Save \d/ }).click();
    await part(name).getByText('Saved', { exact: true }).waitFor();
  }
  const other = part('Other balances');
  await other.getByRole('button', { name: 'Read the file' }).click();
  assert.equal(await other.getByLabel('Account for HDFC Bank').inputValue(), 'bank');
  await picture(asha, 'balances');
  await other.getByRole('button', { name: 'Save 1' }).click();
  await other.getByText('Saved', { exact: true }).waitFor();
  const items = await call(asha, 'GET', 'items');
  assert.deepEqual(items.map((one) => [one.name, one.price, one.stock, one.ask_price]).sort(), [['Loose sugar', 0, 0, true], ['Tata Salt 1 kg', 2500, 24000, false]]);
  assert.equal((await call(asha, 'GET', 'suppliers'))[0].balance, 250000);
  done('items, stock, dues and the bank come over from one Tally file');

  await asha.getByLabel('You used until now').selectOption('vyapar');
  await asha.getByLabel('File', { exact: true }).setInputFiles({ name: 'items.csv', mimeType: 'text/csv', buffer: Buffer.from('Item name,Rate X,Tax Rate,Current stock\nRin bar,20,GST@18%,-4\nVim bar,abc,GST@18%,3\n') });
  await part('Items').getByRole('button', { name: 'Read the file' }).click();
  await part('Items').getByText('2 have no selling price.').waitFor();
  await part('Items').getByLabel('What Rate X is').selectOption('price');
  await part('Items').getByText('1 have no selling price.').waitFor();
  await part('Items').getByLabel('The selling prices have no GST in them yet').check();
  await picture(asha, 'columns');
  await part('Items').getByRole('button', { name: 'Save 2' }).click();
  await part('Items').getByText('Saved', { exact: true }).waitFor();
  assert.equal((await call(asha, 'GET', 'items')).find((one) => one.name === 'Rin bar').price, 2360);
  done('a list with other titles, where the person says what a column is');

  // ---- The shared product list ----
  server.sql("INSERT INTO products (barcode, name, brand, hsn, gst_bp, mrp, source) VALUES ('8901030865275', 'Lux Soap 100 g', 'Lux', '3401', 1800, 4000, 'team')");
  await go(asha, 'Items');
  await button('Add item').click();
  await asha.getByRole('dialog').getByLabel('Barcode', { exact: true }).fill('8901030865275');
  await asha.getByText('Filled in from the shared product list.').waitFor();
  assert.equal(await asha.getByRole('dialog').getByLabel('Name', { exact: true }).inputValue(), 'Lux Soap 100 g');
  await picture(asha, 'known');
  await asha.getByRole('dialog').getByLabel(/^Selling price/).fill('38');
  await save(asha);
  await closed();
  const lux = (await call(asha, 'GET', 'items')).find((one) => one.barcode === '8901030865275');
  assert.deepEqual([lux.hsn, lux.gst_bp, lux.mrp, lux.price], ['3401', 1800, 4000, 3800]);
  done('scanning a new item fills in what is printed on the pack');

  // ---- Goods that cost more ----
  await call(asha, 'PATCH', `items/${lux.id}`, { cost: 2500 });
  await go(asha, 'Purchases');
  await asha.getByRole('link', { name: 'Add supplier bill' }).click();
  await asha.getByPlaceholder('Supplier name or phone').fill('Laxmi');
  await asha.getByRole('option', { name: /Laxmi Agency/ }).click();
  await asha.getByPlaceholder('Scan each item, or type its name').fill('Lux');
  await asha.getByRole('option', { name: /Lux Soap/ }).click();
  await asha.getByLabel('Quantity of Lux Soap 100 g').fill('10');
  await asha.getByLabel('Rate of Lux Soap 100 g').fill('30');
  await asha.getByText(/Was ₹25.00, now ₹35.40/).first().waitFor();
  await picture(asha, 'dearer');
  done('a supplier bill says which goods cost more and what is still earned');

  // ---- Cashiers ----
  await go(asha, 'Compare cashiers');
  await asha.getByRole('main').getByText('No bills in this period.').waitFor();
  const role = (await call(asha, 'GET', 'roles')).find((one) => one.name === 'Cashier').id;
  await call(asha, 'POST', 'users', { id: randomUUID(), username: 'ravi', name: 'Ravi Shinde', password: PASSWORD, role_id: role });
  const ravi = await device('ravi');
  const now = new Date(Date.now() + 330 * 60_000), from = now.getUTCFullYear() - (now.getUTCMonth() < 3 ? 1 : 0), year = `${from % 100}${(from + 1) % 100}`;
  for (const [page, discount] of [[asha, 0], [ravi, 800]]) {
    const { code } = await call(page, 'POST', 'counters', { name: `Counter ${discount}`, device_id: randomUUID() });
    const me = (await call(page, 'GET', 'me')).id, total = 3800 - discount;
    await call(page, 'POST', 'bills', Array.from({ length: 6 }, (_, at) => ({
      id: randomUUID(), counter: code, seq: at + 1, number: `${code}/${year}/${String(at + 1).padStart(6, '0')}`, at: new Date().toISOString(), user_id: me, party_id: null, gst_scheme: 'unregistered', place: '27',
      lines: [{ item_id: lux.id, name: lux.name, hsn: '3401', unit: 'PCS', gst_bp: 0, qty: 1000, price: 3800, discount }], round_off: 0, total, payments: [{ method: 'cash', amount: total }] })));
  }
  await go(asha, 'Sales');
  await go(asha, 'Compare cashiers');
  const his = table(asha).locator('tr', { hasText: 'Ravi Shinde' });
  await his.locator('.tag', { hasText: '₹48.00' }).waitFor(); // Marked, because it is far more than hers.
  await picture(asha, 'cashiers');
  await his.click();
  await asha.getByRole('dialog').getByText('₹8.00').nth(5).waitFor();
  assert.equal(await asha.getByRole('dialog').locator('tbody tr').count(), 6);
  await picture(asha, 'his-bills');
  await asha.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).first().click();
  done('the cashiers side by side, with what is out of line marked');

  // ---- Alerts, with a push service that is only pretended ----
  await asha.addInitScript(() => {
    let held = null;
    const bytes = (n, first) => { const all = new Uint8Array(n).map((_, at) => at * 7 + 1); if (first) all[0] = first; return all.buffer; };
    window.Notification = class { static permission = 'granted'; static requestPermission() { return Promise.resolve('granted'); } };
    PushManager.prototype.getSubscription = () => Promise.resolve(held);
    PushManager.prototype.subscribe = async (options) => {
      const pair = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
      const point = await crypto.subtle.exportKey('raw', pair.publicKey);
      held = { endpoint: 'https://fcm.googleapis.com/fcm/send/pretend', options, getKey: (name) => (name === 'auth' ? bytes(16) : point), unsubscribe: async () => { held = null; return true; } };
      return held;
    };
  });
  await asha.reload();
  await go(asha, 'My account');
  await asha.getByLabel('A bill has more discount than the limit').click();
  await button('Send a test').waitFor();
  assert.equal(server.sql('SELECT kinds FROM push_devices'), '{discount}');
  await picture(asha, 'alerts');
  await asha.getByLabel('A bill has more discount than the limit').click();
  await button('Send a test').waitFor({ state: 'detached' });
  assert.equal(server.sql('SELECT count(*) FROM push_devices'), '0');
  done('alerts are turned on and off on this device');

  // ---- The assistant prepares, the person saves ----
  const ramesh = (await call(asha, 'GET', 'customers')).find((one) => one.name === 'Ramesh Kumar');
  await asha.route('**/api/assistant', (route) => route.fulfill({ json: route.request().method() === 'GET' ? { on: true, ready: true } : {
    answer: 'I prepared the payment. Press Save.', looked_at: [],
    prepared: [{ id: randomUUID(), kind: 'customer', party_id: ramesh.id, name: 'Ramesh Kumar', amount: 50000, method: 'cash', day: new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 10), note: '' }] } }));
  await go(asha, 'Ask about your shop');
  await asha.getByLabel('Your question').fill('Ramesh paid 500 in cash');
  await button('Ask').click();
  const entry = asha.getByRole('group', { name: 'Payment from a customer' });
  await entry.getByText('₹500.00').waitFor();
  assert.equal((await call(asha, 'GET', `customers/${ramesh.id}`)).balance, 150000);
  await picture(asha, 'prepared');
  await entry.getByRole('button', { name: 'Save' }).click();
  await entry.getByText('Saved', { exact: true }).waitFor();
  assert.equal((await call(asha, 'GET', `customers/${ramesh.id}`)).balance, 100000);
  done('a payment that the assistant prepared is saved by the person');
});
