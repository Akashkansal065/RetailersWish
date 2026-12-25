// Approvals for what is above a limit, and the list of unusual activity.
//   npm run build && npm run test:approvals
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { run } from './helpers.mjs';

await run('approvals', 8151, async ({ device, go, scan, save, picture, table, done, call }) => {
  const owner = await device('asha');
  await go(owner, 'Business details');
  await owner.getByLabel('Returns and credit notes above ₹').fill('200');
  await owner.getByLabel('Stock taken off, at the selling price, above ₹').fill('300');
  await owner.getByLabel('Selling prices lowered by more than (%)').fill('20');
  await picture(owner, 'limits');
  await save(owner);
  await owner.getByText('Saved. Counters pick this up').waitFor();
  const { id: role } = await call(owner, 'POST', 'roles', { name: 'Senior cashier', permissions: [
    'billing.counter.edit', 'billing.returns.view', 'billing.returns.edit', 'stock.levels.view', 'stock.adjustments.view', 'stock.adjustments.edit', 'items.list.edit'] });
  await call(owner, 'POST', 'users', { username: 'ravi', name: 'Ravi Kumar', role_id: role, password: 'correct horse' });
  const manager = (await call(owner, 'GET', 'roles')).find((one) => one.name === 'Manager').id;
  await call(owner, 'POST', 'users', { username: 'maya', name: 'Maya Shah', role_id: manager, password: 'correct horse' });
  await call(owner, 'POST', 'items', { id: randomUUID(), name: 'Rice 1 kg', barcode: '8901000000017', unit: 'PCS', gst_bp: 0, price: 10000, opening: 20000 });

  const ravi = await device('ravi');
  await go(ravi, 'Shifts');
  await ravi.getByRole('button', { name: 'Start my shift' }).click();
  await ravi.getByLabel('Cash you were given').fill('500');
  await save(ravi, 'Start');
  await ravi.getByRole('dialog').waitFor({ state: 'detached' });
  await go(ravi, 'Make bills');
  await save(ravi, 'Start billing');
  await ravi.getByLabel('Scan or search items').waitFor();
  await scan(ravi, '8901000000017');
  await ravi.getByLabel('Quantity of Rice 1 kg').fill('5');
  await ravi.getByLabel('Discount on the whole bill').fill('20%');
  await ravi.getByText('Your discount limit is 10%.').waitFor();
  await ravi.getByRole('button', { name: 'Ask for an approval' }).click();
  await ravi.getByLabel('Note for the approver').fill('Regular customer');
  await save(ravi, 'Send the request');
  await ravi.getByText('Bill of ₹400; discount ₹100 (20%, the limit is 10%)').waitFor();
  await picture(ravi, 'asking');
  await owner.reload();
  await owner.getByLabel('1 waiting').waitFor();
  await owner.getByRole('link', { name: /^Approvals/ }).click();
  await owner.getByText('“Regular customer”').waitFor();
  await picture(owner, 'approvals');
  await save(owner, 'Approve');
  await ravi.getByRole('dialog').waitFor({ state: 'detached' });
  await ravi.getByText('Approved').waitFor();
  // Another piece makes it a different bill.
  await ravi.getByLabel('Quantity of Rice 1 kg').fill('6');
  await ravi.getByText('Your discount limit is 10%.').waitFor();
  await ravi.getByLabel('Quantity of Rice 1 kg').fill('5');
  await ravi.getByText('Approved').waitFor();
  const sent = ravi.waitForResponse((reply) => reply.url().endsWith('/api/bills'));
  await ravi.keyboard.press('F9');
  await ravi.getByText(/saved, ₹400/).waitFor();
  await sent;
  const [bill] = await call(owner, 'GET', 'bills');
  assert.deepEqual([bill.total, bill.flags], [40000, []]);
  done('a discount above the limit is approved from another device');

  await go(ravi, 'Returns and notes');
  await ravi.getByLabel('Bill number').fill(bill.number);
  await save(ravi, 'Open bill');
  await ravi.getByRole('button', { name: 'Take goods back' }).click();
  await ravi.getByRole('button', { name: 'Everything' }).click();
  await ravi.getByLabel('Give the money back').selectOption('cash');
  await ravi.getByText('Refund', { exact: true }).waitFor();
  await save(ravi, 'Save return');
  await ravi.getByRole('dialog', { name: 'This needs an approval' }).waitFor();
  await ravi.getByRole('button', { name: 'Approve on this device' }).click();
  await ravi.getByLabel('Username of the approver').fill('maya');
  await ravi.getByLabel('Password of the approver').fill('wrong password');
  await save(ravi, 'Approve');
  await ravi.getByText('The username or password is wrong').waitFor();
  await picture(ravi, 'signing');
  await ravi.getByLabel('Password of the approver').fill('correct horse');
  await save(ravi, 'Approve');
  await ravi.getByRole('dialog', { name: 'Saved' }).waitFor();
  await ravi.getByRole('button', { name: 'Close', exact: true }).last().click();
  await ravi.keyboard.press('Escape');
  done('a manager approves a return on the cashier\'s own screen');

  await go(ravi, 'Stock on hand');
  await ravi.getByRole('button', { name: 'Count or correct stock' }).click();
  await ravi.getByRole('combobox', { name: 'Item', exact: true }).fill('Rice');
  await ravi.getByRole('option').first().click();
  await ravi.getByLabel('Quantity (PCS)').fill('10');
  await save(ravi);
  await save(ravi, 'Send the request');
  await owner.getByText(/Take 10 PCS of Rice 1 kg off the stock/).waitFor({ timeout: 15_000 });
  await save(owner, 'Refuse');
  await owner.getByLabel('Message for Ravi Kumar').fill('Count again with Maya');
  await save(owner, 'Refuse');
  await ravi.getByText('Not approved. Count again with Maya').waitFor();
  await picture(ravi, 'refused');
  assert.equal((await call(owner, 'GET', 'stock'))[0].stock, 20000);
  await save(ravi, 'Close');
  await ravi.keyboard.press('Escape');
  done('a refused correction changes nothing and says why');

  await go(ravi, 'Shifts');
  await ravi.getByRole('button', { name: 'End my shift' }).click();
  await ravi.getByLabel('All cash you hand over, with what you were given').fill('450');
  await save(ravi, 'End the shift');
  await ravi.getByRole('dialog').waitFor({ state: 'detached' });

  await go(owner, 'Unusual activity');
  const row = owner.getByRole('row', { name: /Ravi Kumar/ }).first();
  await row.getByText('₹100.00').waitFor();
  await owner.getByRole('cell', { name: 'Shift short' }).waitFor();
  await picture(owner, 'unusual');
  await owner.getByLabel('Show').selectOption('return');
  await owner.getByRole('button', { name: new RegExp(` on ${bill.number}`) }).click();
  await owner.getByRole('dialog', { name: /Customer return/ }).waitFor();
  done('the owner sees who did what, and opens the return behind it');
});
