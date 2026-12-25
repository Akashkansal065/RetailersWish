// A medical store, through the real screens and server.
//   npm run build && npm run test:medical
import assert from 'node:assert/strict';
import { run } from './helpers.mjs';

await run('medical', 8125, async ({ server, device, go, scan, save, total, picture, table, paper, done, call }) => {
  const owner = await device('asha');
  const main = owner.getByRole('main');
  const saveBill = () => Promise.all([owner.waitForResponse(/api.bills$/), owner.getByRole('button', { name: /^Save/ }).click()]);
  const year = new Date().getFullYear() % 100;

  // ---- What the shop is ----
  assert.equal(await owner.locator('nav a[href="#/refills"]').count(), 0);
  await go(owner, 'Business details');
  await owner.getByLabel('Medical store: ').check();
  await owner.getByLabel('GST scheme').selectOption('regular');
  await owner.getByLabel('GSTIN').fill('27ABCDE1234F1Z5');
  await picture(owner, 'business');
  await save(owner);
  await owner.getByRole('navigation').getByRole('link', { name: 'Refill reminders' }).waitFor();
  await go(owner, 'Stores');
  await owner.getByLabel('Address on bills').fill('4 Hospital Road\nPune 411001');
  await owner.getByLabel('Drug licence numbers').fill('20-MH-PZ1-12345, 21-MH-PZ1-12346');
  await owner.getByLabel('Registered pharmacist').fill('S. Rao, Reg. 45678');
  await save(owner);
  await owner.getByText('Saved.').waitFor();
  done('a medical store with its licence, and its own tabs');

  // ---- Medicines ----
  await go(owner, 'Items');
  const medicine = async (name, salt, company, price, barcode, { schedule = '', pack } = {}) => {
    await owner.getByRole('button', { name: 'Add item' }).click();
    await owner.getByLabel('Barcode', { exact: true }).fill(barcode);
    await owner.getByLabel('Name', { exact: true }).fill(name);
    await owner.getByLabel('Selling price').fill(price);
    await owner.getByLabel('MRP').fill(price);
    await owner.getByLabel('Salt and strength').fill(salt);
    await owner.getByLabel('Company').fill(company);
    await owner.getByLabel('Schedule').selectOption(schedule);
    if (pack) await owner.getByLabel('Tablets in a strip').fill(pack);
    await owner.getByLabel('GST %').fill('5');
    await owner.getByLabel('HSN code').fill('3004');
    if (name === 'Zifi 200') await picture(owner, 'item');
    await save(owner);
    await table(owner).getByText(name).waitFor();
  };
  await medicine('Zifi 200', 'Cefixime 200 mg', 'FDC', '110.50', '8900000000011', { schedule: 'H1', pack: '10' });
  await medicine('Taxim-O 200', 'Cefixime 200 mg', 'Alkem', '99', '8900000000028', { schedule: 'H1', pack: '10' });
  await medicine('Dolo 650', 'Paracetamol 650 mg', 'Micro Labs', '33.60', '8900000000035', { pack: '15' });
  await picture(owner, 'items');
  await call(owner, 'POST', 'suppliers', { id: crypto.randomUUID(), name: 'Om Pharma', drug_licence: '20B-1', gstin: '27AAAPL1234C1ZV' });

  await go(owner, 'Purchases');
  await owner.getByRole('link', { name: 'Add supplier bill' }).click();
  await owner.getByLabel('Supplier', { exact: true }).fill('Om');
  await owner.getByRole('option', { name: /Om Pharma/ }).click();
  await owner.getByLabel("Supplier's bill number").fill('OM-1');
  const buy = async (code, name, lots) => {
    await owner.getByLabel('Scan or search items').focus();
    await scan(owner, code);
    for (const [place, [batch, expiry, qty, free, rate]] of lots.entries()) {
      if (place) await owner.getByRole('row', { name: new RegExp(name) }).last().getByRole('button', { name: 'Another batch' }).click();
      await owner.getByLabel(`Batch of ${name}`).nth(place).fill(batch);
      await owner.getByLabel(`Expiry of ${name}`).nth(place).fill(expiry);
      await owner.getByLabel(`Quantity of ${name}`).nth(place).fill(qty);
      if (free) await owner.getByLabel(`Free of ${name}`).nth(place).fill(free);
      await owner.getByLabel(`Rate of ${name}`).nth(place).fill(rate);
    }
  };
  await buy('8900000000011', 'Zifi 200', [['ZF01', `06/${year + 1}`, '2', '', '80'], ['ZF02', `12/${year + 2}`, '10', '', '80']]);
  await buy('8900000000028', 'Taxim-O 200', [['TX9', `03/${year + 2}`, '5', '', '70']]);
  await buy('8900000000035', 'Dolo 650', [['DL7', `09/${year + 1}`, '20', '2', '22']]);
  await picture(owner, 'purchase');
  await save(owner, 'Save purchase');
  await owner.getByText('OM-1').waitFor();
  assert.equal(server.sql("SELECT expires FROM batches WHERE number = 'ZF01'"), `20${year + 1}-06-30`);
  assert.equal(server.sql("SELECT cost FROM items WHERE name = 'Dolo 650'"), '2000');
  done('medicines with salts and schedules, bought in batches with MM/YY expiry and free strips');

  // ---- A prescription ----
  await go(owner, 'Make bills');
  await owner.getByRole('button', { name: 'Start billing' }).click();
  const find = owner.getByLabel('Scan or search items');
  await find.fill('cefixime');
  assert.equal(await owner.getByRole('listbox').getByRole('option').count(), 2);
  await picture(owner, 'salt-search');
  await owner.getByRole('option', { name: /Zifi/ }).click();
  await owner.getByText('Batch ZF01').waitFor();
  await owner.getByLabel('Loose: Quantity of Zifi 200').fill('5');
  assert.equal(await total(owner), '₹166.00'); // 110.50 and half of it, to the rupee
  await owner.getByLabel('Quantity of Zifi 200', { exact: true }).fill('2');
  await owner.getByText('Only 2 in this batch').waitFor();
  await owner.getByRole('button', { name: 'Take the rest from batch ZF02' }).click();
  await owner.getByText('Batch ZF02').waitFor();
  assert.equal(await owner.getByLabel('Loose: Quantity of Zifi 200').nth(1).inputValue(), '5');
  await find.focus();
  await scan(owner, '8900000000035');
  await owner.getByLabel('Quantity of Dolo 650', { exact: true }).fill('');
  await owner.getByLabel('Loose: Quantity of Dolo 650').fill('4');
  await owner.getByText('Enter the doctor and patient for').waitFor();
  await owner.getByRole('button', { name: 'Doctor and patient' }).click();
  await owner.getByLabel('Patient', { exact: true }).fill('Ravi Kumar');
  await owner.getByLabel("Patient's phone").fill('98110 22222');
  await owner.getByLabel("Patient's address").fill('Kothrud, Pune');
  await owner.getByLabel('Doctor', { exact: true }).fill('Dr A Mehta');
  await owner.getByLabel("Doctor's registration number").fill('MMC-2211');
  await owner.getByLabel("Doctor's address").fill('Sahyadri Clinic');
  await owner.getByLabel('Medicine lasts').fill('5');
  await owner.getByLabel('agrees to a refill reminder').check();
  await picture(owner, 'prescription');
  await save(owner, 'Add to the bill');
  await owner.getByText('For Ravi Kumar').waitFor();
  await picture(owner, 'counter');
  await saveBill();
  await paper(owner, 'print-receipt');
  assert.equal(server.sql("SELECT flags FROM documents WHERE kind = 'sale'"), '{}');
  assert.equal(server.sql("SELECT string_agg(b.number || ' ' || q.qty, ', ' ORDER BY b.number) FROM (SELECT batch_id, sum(qty) AS qty FROM stock_moves GROUP BY 1) q JOIN batches b ON b.id = q.batch_id"),
    'DL7 21733, TX9 5000, ZF01 0, ZF02 9500');
  done('a bill with loose tablets, two batches, a doctor and a patient');

  await go(owner, 'Printing');
  await owner.getByLabel('Bill paper').selectOption('A4');
  await go(owner, 'Bills');
  await table(owner).getByRole('row').nth(1).click();
  await owner.getByRole('dialog').getByText('Dr A Mehta').waitFor();
  await picture(owner, 'bill');
  await owner.getByRole('button', { name: 'Print', exact: true }).click();
  await owner.waitForFunction(() => window.prints > 0);
  await paper(owner, 'print-a4', 110);
  await owner.getByRole('button', { name: 'Take goods back' }).click();
  await owner.getByLabel('Loose: Returning Dolo 650').fill('4');
  await owner.getByRole('dialog').getByText('Refund', { exact: true }).waitFor();
  await picture(owner, 'return');
  await save(owner, 'Save return');
  await owner.getByText('is saved.').waitFor();
  await owner.getByRole('button', { name: 'Close', exact: true }).last().click();
  await owner.keyboard.press('Escape');
  assert.equal(server.sql("SELECT sum(qty) FROM stock_moves m JOIN batches b ON b.id = m.batch_id WHERE b.number = 'DL7'"), '22000');
  done('an A4 bill, and loose tablets coming back');

  // ---- Another brand, and a chemist ----
  await call(owner, 'POST', 'customers', { id: crypto.randomUUID(), name: 'City Medical', phone: '98220 33333', wholesale: true, drug_licence: '20-77', address: 'Camp, Pune' });
  await go(owner, 'Make bills');
  await owner.reload();
  await find.focus();
  await scan(owner, '8900000000011');
  await owner.getByRole('button', { name: 'Same salt' }).click();
  await owner.getByText('Alkem').waitFor();
  await picture(owner, 'same-salt');
  await owner.getByRole('button', { name: /Taxim-O/ }).click();
  await owner.getByText('Batch TX9').waitFor();
  assert.equal(await owner.getByText('Batch ZF02').count(), 0);
  await owner.getByText('Enter the doctor and patient for').waitFor();
  await owner.getByLabel('Find a customer').fill('City');
  await owner.getByRole('option', { name: /City Medical/ }).click();
  await owner.getByText('Enter the doctor and patient for').waitFor({ state: 'detached' });
  await saveBill();
  assert.equal(server.sql("SELECT count(*) FROM documents WHERE flags <> '{}'"), '0');
  done('another brand of the same salt, sold to a chemist on a licence');

  // ---- The register and the refill ----
  await go(owner, 'Medicine register');
  await main.getByText('Ravi Kumar').first().waitFor();
  assert.equal(await table(owner).getByRole('row').count(), 4);
  await picture(owner, 'register');
  const before = await owner.evaluate(() => window.prints);
  await owner.getByRole('button', { name: 'Print', exact: true }).click();
  await owner.waitForFunction((n) => window.prints > n, before);
  await paper(owner, 'print-register', 110);
  await go(owner, 'Refill reminders');
  await main.getByText('Ravi Kumar').waitFor();
  await picture(owner, 'refills');
  await owner.getByRole('button', { name: 'Done' }).click();
  await owner.getByText('Nobody to remind now.').waitFor();
  await go(owner, 'Batches and expiry');
  await owner.getByText('Om Pharma').first().waitFor();
  await picture(owner, 'batches');
  await go(owner, 'Stock counts');
  await owner.getByRole('button', { name: 'Start a count' }).click();
  await owner.getByLabel('What are you counting?').fill('Rack 1');
  await save(owner, 'Start');
  await owner.getByLabel('Scan items to count').waitFor();
  await scan(owner, '8900000000011');
  await owner.getByLabel('Counted Zifi 200', { exact: true }).fill('9');
  await owner.getByLabel('Loose: Counted Zifi 200').fill('4');
  await owner.keyboard.press('Tab');
  await table(owner).getByText('-1 loose').waitFor();
  await picture(owner, 'count');
  await go(owner, 'Stock on hand');
  await table(owner).getByRole('cell', { name: '9 + 5 loose' }).waitFor();
  done('the Schedule H1 register, a refill reminder, batches with their supplier, and a count to the tablet');
});
