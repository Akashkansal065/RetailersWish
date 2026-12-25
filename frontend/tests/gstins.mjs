// Several GSTINs in one business, starting clean, costs that stores share, entries that repeat, and
// the fingerprint device, through the real screens.
//   npm run build && npm run test:gstins
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { run } from './helpers.mjs';

await run('gstins', 8152, async ({ server, device, go, scan, save, total, picture, table, done, call }) => {
  const HOME = '27ABCDE1234F1Z5', AWAY = '24ABCDE1234F1ZB';
  const owner = await device('asha');
  const day = (more = 0) => new Date(Date.now() + 330 * 60_000 + more * 86_400_000).toISOString().slice(0, 10);
  const dialog = owner.getByRole('dialog').last();
  const button = (name) => owner.getByRole('button', { name, exact: true }).last();
  const close = async () => { while (await owner.getByRole('dialog').count()) await dialog.getByRole('button', { name: 'Close', exact: true }).first().click(); };
  const saved = async (click) => { const [file] = await Promise.all([owner.waitForEvent('download'), click()]); return JSON.parse(readFileSync(await file.path(), 'utf8')); };
  const store = async (name) => { await owner.getByLabel('Store', { exact: true }).first().selectOption({ label: name }); };

  // ---- A store in another state, with its own GSTIN ----
  await call(owner, 'PATCH', 'business', { gst_scheme: 'regular', gstin: HOME });
  const first = (await call(owner, 'GET', 'stores'))[0];
  await call(owner, 'PATCH', `stores/${first.id}`, { address: '1 MG Road', city: 'Pune', pincode: '411001' });
  await go(owner, 'Stores');
  await button('Add store').click();
  await dialog.getByLabel('Store name').fill('Surat');
  await dialog.getByLabel('Address on bills').fill('2 Ring Road');
  await dialog.getByLabel('Town').fill('Surat');
  await dialog.getByLabel('PIN code').fill('395002');
  await dialog.getByLabel('GSTIN of this store').fill(AWAY.slice(0, 14) + 'A');
  await dialog.getByText('There seems to be a typing mistake').waitFor();
  await dialog.getByLabel('GSTIN of this store').fill(AWAY.toLowerCase());
  await picture(owner, 'store');
  await save(owner);
  await owner.getByRole('dialog').waitFor({ state: 'detached' });
  const surat = (await call(owner, 'GET', 'stores')).find((one) => one.name === 'Surat');
  assert.equal(surat.gstin, AWAY);
  const soap = randomUUID();
  await call(owner, 'POST', 'items', { id: soap, name: 'Soap', price: 11800, gst_bp: 1800, hsn: '3401', cost: 8000, barcode: '8901000000017' });
  done('a store with a GSTIN of its own');

  // ---- Goods for it are an invoice with GST ----
  await owner.reload();
  await store(first.name);
  await owner.evaluate(([id, at]) => fetch('/api/stock/corrections', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Store': at },
    body: JSON.stringify({ id: crypto.randomUUID(), item_id: id, change: 10000, reason: 'Stock count' }) }), [soap, first.id]);
  await go(owner, 'Transfers');
  await button('Send stock').click();
  await owner.getByLabel('Send to').selectOption({ label: 'Surat' });
  await dialog.getByText('That store has another GSTIN').waitFor();
  await dialog.getByLabel('Items to send').click();
  for (let count = 0; count < 4; count++) await scan(owner, '8901000000017');
  await picture(owner, 'send');
  await save(owner, 'Send');
  await dialog.getByText(`From GSTIN ${HOME} to ${AWAY}, ₹320.00 and GST of ₹57.60`).waitFor();
  await picture(owner, 'transfer');
  const prints = await owner.evaluate(() => window.prints);
  await button('Print invoice').click();
  await owner.waitForFunction((before) => window.prints > before, prints);
  await close();
  await store('Surat');
  await go(owner, 'Transfers');
  await table(owner).getByText('TI/').click();
  await button('Receive').click();
  await save(owner, 'Receive');
  await dialog.getByText('received', { exact: false }).first().waitFor();
  await close();
  done('goods for the other GSTIN go with a tax invoice');

  // ---- The counter there bills under its own GSTIN and state ----
  await go(owner, 'Make bills');
  await owner.getByLabel('Counter name').fill('Front');
  await button('Start billing').click();
  await owner.getByPlaceholder(/Scan a barcode/).waitFor();
  await scan(owner, '8901000000017');
  assert.equal(await total(owner), '₹118.00');
  await owner.keyboard.press('F9');
  await owner.getByText('All bills sent').waitFor();
  for (let tries = 0; server.sql("SELECT count(*) FROM documents WHERE kind = 'sale'") !== '1' && tries < 50; tries++) await owner.waitForTimeout(100);
  assert.equal(server.sql("SELECT d.cgst || ',' || d.igst || ',' || t.gstin FROM documents d JOIN store_tax t ON t.id = d.store_id WHERE d.kind = 'sale'"), `900,0,${AWAY}`);
  await store('All stores');
  await go(owner, 'GST returns');
  const month = async () => { await owner.getByLabel('From', { exact: true }).fill(`${day().slice(0, 7)}-01`); await owner.getByLabel('To', { exact: true }).fill(day()); };
  await month();
  const row = (text) => table(owner).getByRole('row', { name: text });
  await row('Sales with GST').getByText('₹57.60').waitFor();
  await owner.getByRole('combobox', { name: /^GSTIN/ }).selectOption(AWAY);
  await row('All other credit').getByText('₹57.60').waitFor();
  await picture(owner, 'gstr3b');
  await go(owner, 'GST summary');
  await month();
  await owner.getByRole('combobox', { name: /^GSTIN/ }).selectOption(HOME);
  await owner.getByText('Goods for our other GSTINs').waitFor();
  const file = await saved(() => button('Save GSTR-1 file').click());
  assert.deepEqual([file.gstin, file.b2b[0].ctin, file.b2b[0].inv[0].val], [HOME, AWAY, 377.6]);
  await go(owner, 'E-invoices');
  await month();
  const paper = await saved(() => button('Save file for 1 document').click());
  assert.equal(paper[0].BuyerDtls.Gstin, AWAY);
  done('each GSTIN has its own returns');

  // ---- A cost that both stores share, and an entry that repeats ----
  await store(first.name);
  await go(owner, 'Expenses');
  await button('Add expense').click();
  await dialog.getByLabel('Amount').fill('1000');
  await dialog.getByLabel(/^For/).fill('Rent');
  await dialog.getByLabel('Several stores share this cost').check();
  assert.equal(await dialog.getByLabel('Surat').inputValue(), '500');
  await dialog.getByLabel('Surat').fill('300');
  await dialog.getByText('₹200.00 is not shared out yet.').waitFor();
  await dialog.getByLabel(first.name).fill('700');
  await picture(owner, 'shared');
  await save(owner);
  await table(owner).getByText(/Shared:.*Surat ₹300.00/).waitFor();
  await go(owner, 'Journal entries');
  await button('Journal entry').click();
  await dialog.getByLabel('Account 1').selectOption('loans');
  await dialog.getByLabel('Debit 1').fill('500');
  await dialog.getByLabel('Account 2').selectOption('bank');
  await dialog.getByLabel('Credit 2').fill('500');
  await dialog.getByLabel('Note').fill('Loan of the van');
  await dialog.getByLabel('Repeat every month on this day').check();
  await save(owner);
  await owner.getByRole('dialog').waitFor({ state: 'detached' });
  await button('Every month').click();
  await dialog.getByText('Loan of the van').waitFor();
  await picture(owner, 'repeating');
  await close();
  assert.equal(server.sql(`SELECT next_on > '${day()}' FROM repeating_journals`), 't');
  done('shared costs, and entries that repeat');

  // ---- The fingerprint device, and points by level ----
  await go(owner, 'Employees');
  await call(owner, 'POST', 'employees', { id: randomUUID(), name: 'Ravi Kumar', store_id: first.id, joined: '2026-01-01', device_number: '7' });
  await go(owner, 'Attendance');
  await button('Fingerprint device').click();
  await dialog.getByLabel('File').setInputFiles({ name: 'attlog.dat', mimeType: 'text/plain', buffer: Buffer.from(`7\t${day(-1)} 09:02:00\t1\t0\n7\t${day(-1)} 18:30:00\t1\t0\n9\t${day(-1)} 09:00:00\t1\t0\n`) });
  await button('Add the times').click();
  await dialog.getByText('These numbers belong to nobody here: 9').waitFor();
  await picture(owner, 'device');
  await close();
  assert.equal(server.sql('SELECT status FROM attendance'), 'present');
  await call(owner, 'PATCH', 'business', { point_spend: 10000, point_value: 100 });
  await go(owner, 'Offers');
  await owner.getByRole('button', { name: 'Member levels' }).click();
  await button('Add level').click();
  await dialog.getByLabel('Name', { exact: true }).fill('Gold');
  await dialog.getByLabel('Loyalty points, times the usual').fill('2');
  await save(owner);
  await dialog.getByText('2 ×').waitFor();
  await close();
  assert.equal(server.sql('SELECT points_percent FROM member_levels'), '200');
  done('attendance from the device, and points by level');

  // ---- Starting clean ----
  await go(owner, 'Business details');
  await button('Start clean…').click();
  await dialog.getByLabel('Type your shop code to confirm').fill('wrong');
  await save(owner, 'Start clean tonight');
  await dialog.getByText('This is not the code of your shop').waitFor();
  await dialog.getByLabel('Type your shop code to confirm').fill('asha-stores');
  await picture(owner, 'clean');
  await save(owner, 'Start clean tonight');
  await owner.getByText('Everything entered until then goes tonight').waitFor();
  server.forget();
  await owner.reload();
  await owner.getByText('The practice bills were taken away on').waitFor();
  await picture(owner, 'cleaned');
  assert.equal(server.sql('SELECT (SELECT count(*) FROM documents) + (SELECT count(*) FROM money_entries) + (SELECT count(*) FROM transfers)'), '0');
  await store('Surat');
  await go(owner, 'Make bills');
  await owner.waitForTimeout(1000);
  await owner.getByPlaceholder(/Scan a barcode/).click();
  await scan(owner, '8901000000017');
  await owner.keyboard.press('F9');
  for (let tries = 0; server.sql('SELECT count(*) FROM documents') !== '1' && tries < 50; tries++) await owner.waitForTimeout(100);
  assert.equal(server.sql("SELECT split_part(number, '/', 3) FROM documents"), '000001');
  done('practice goes at night, and real bills start at 1');
});
