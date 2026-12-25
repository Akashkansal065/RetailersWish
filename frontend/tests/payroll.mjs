// Attendance, advances and salaries, through the real screens and server.
//   npm run build && npm run test:payroll
import assert from 'node:assert/strict';
import { run } from './helpers.mjs';

await run('payroll', 8127, async ({ server, device, go, save, picture, table, paper, done, call }) => {
  const owner = await device('asha');
  const now = new Date(Date.now() + 330 * 60_000);
  const last = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 0)).toISOString().slice(0, 10);
  const days = Number(last.slice(8));
  const roles = await call(owner, 'GET', 'roles');
  const role = (name) => roles.find((one) => one.name === name).id;
  for (const [username, name, kind] of [['ravi', 'Ravi Kumar', 'Cashier'], ['maya', 'Maya Shah', 'Manager']]) {
    await call(owner, 'POST', 'users', { username, name, role_id: role(kind), password: 'correct horse' });
  }

  await go(owner, 'Employees');
  await owner.getByRole('button', { name: 'Add employee' }).click();
  await owner.getByLabel('Name', { exact: true }).fill('Ravi Kumar');
  await owner.getByLabel('Work', { exact: true }).fill('Cashier');
  await owner.getByLabel('First day of work').fill('2025-06-01');
  await owner.getByLabel('Weekly day off').selectOption('Sunday');
  await owner.getByLabel('Paid leave days in a year').fill('12');
  await save(owner);
  await owner.getByLabel('Salary for a month').fill(String(days * 600)); // 600 rupees a day
  await owner.getByLabel('Overtime for an hour').fill('100');
  await owner.getByLabel('Login that may see these payslips').selectOption({ label: 'Ravi Kumar (ravi)' });
  await owner.getByLabel(/Take off PF/).check();
  await owner.getByLabel(/Take off ESI/).check();
  await owner.getByLabel('Professional tax for a month').fill('200');
  await picture(owner, 'salary-form');
  await save(owner);
  await owner.getByRole('dialog').waitFor({ state: 'detached' });
  await owner.getByRole('button', { name: 'Add employee' }).click();
  await owner.getByLabel('Name', { exact: true }).fill('Sunil');
  await owner.getByLabel('Work', { exact: true }).fill('Helper');
  await owner.getByLabel('First day of work').fill('2025-06-01');
  await save(owner);
  await owner.getByRole('combobox', { name: 'Paid', exact: true }).selectOption('By the day');
  await owner.getByLabel('Wage for a day').fill('450');
  await save(owner);
  await owner.getByRole('dialog').waitFor({ state: 'detached' });
  await table(owner).getByText('Sunil').waitFor();
  done('two employees, one paid by the month and one by the day');

  // A manager marks attendance and gives advances, and never meets a salary.
  const manager = await device('maya');
  assert.equal(await manager.getByRole('link', { name: 'Salaries' }).count(), 0);
  await go(manager, 'Employees');
  assert.equal(await manager.getByRole('button', { name: 'Salary', exact: true }).count(), 0);
  await go(manager, 'Attendance');
  await manager.getByLabel('Day', { exact: true }).fill(last);
  await manager.getByRole('group', { name: 'Ravi Kumar' }).getByRole('button', { name: 'Absent' }).click();
  await manager.getByRole('group', { name: 'Ravi Kumar' }).locator('[aria-pressed=true]', { hasText: 'Absent' }).waitFor();
  await manager.getByRole('button', { name: 'Mark the other 1 present' }).click();
  await manager.getByRole('group', { name: 'Sunil' }).locator('[aria-pressed=true]', { hasText: 'Present' }).waitFor();
  await manager.getByRole('button', { name: 'Day before' }).click();
  await manager.getByRole('group', { name: 'Ravi Kumar' }).getByRole('button', { name: 'Present' }).click();
  await manager.getByRole('button', { name: 'Add', exact: true }).click();
  await manager.getByLabel('Hours').fill('2.5');
  await save(manager);
  await table(manager).getByText('2.5 h').waitFor();
  await picture(manager, 'attendance');
  await go(manager, 'Advances');
  await manager.getByRole('button', { name: 'Give advance' }).click();
  await manager.getByLabel('Employee').selectOption('Ravi Kumar');
  await manager.getByLabel('Amount').fill('3000');
  await manager.getByLabel('Take back from each salary').fill('1000');
  await save(manager);
  await table(manager).getByText('Ravi Kumar').waitFor();
  await manager.getByRole('row', { name: /Ravi Kumar/ }).getByText('₹3,000.00').waitFor();
  done('a manager marks attendance and gives an advance without seeing salaries');

  await go(owner, 'Salaries');
  await owner.getByLabel('Month').selectOption(last.slice(0, 7));
  await table(owner).getByText('Ravi Kumar').click();
  const salary = (days - 1) * 600;
  // PF and ESI are on the salary only: overtime and the bonus are not wages while they are the smaller part.
  const net = (bonus) => salary + 250 + bonus - Math.round(salary * 0.12) - Math.ceil(salary * 0.0075) - 200 - 1000;
  const shown = async (amount) => owner.getByTestId('net').getByText(`₹${amount.toLocaleString('en-IN')}.00`).waitFor();
  await shown(net(0));
  await owner.getByLabel('Bonus').fill('500');
  await shown(net(500));
  await picture(owner, 'payslip');
  await save(owner, 'Make payslip');
  await owner.getByRole('dialog').getByRole('button', { name: 'Print' }).click();
  await owner.waitForFunction(() => window.prints === 1);
  await paper(owner, 'print-payslip', 100);
  await owner.getByRole('dialog').getByRole('button', { name: 'Pay', exact: true }).click();
  await save(owner, 'Record as paid');
  await owner.getByRole('dialog').getByRole('row', { name: /Paid Bank/ }).waitFor();
  await owner.getByRole('button', { name: 'Close' }).click();
  await owner.getByRole('button', { name: 'Make payslips (1)' }).click();
  await owner.getByText(`Sunil (${days - 1})`).waitFor();
  await save(owner, 'Make payslips');
  await owner.getByRole('button', { name: 'Pay everyone (1)' }).click();
  await owner.getByLabel('Paid by').selectOption('Cash');
  await save(owner, 'Record as paid');
  await owner.getByText('Still to pay, all months').locator('..').getByText('₹0.00').waitFor();
  assert.equal(await table(owner).getByText('Paid', { exact: true }).count(), 2);
  await picture(owner, 'salaries');
  done('payslips worked out, made, printed and paid');

  await go(owner, 'Advances');
  await owner.getByRole('row', { name: /Ravi Kumar/ }).getByText('₹2,000.00').waitFor();
  await table(owner).getByText('Ravi Kumar').click();
  await owner.getByRole('dialog').getByText('Taken from salary').waitFor();
  await picture(owner, 'advance');
  await owner.getByRole('button', { name: 'Close' }).click();
  await go(owner, 'Cash closing');
  await owner.getByText('Advances to staff').waitFor();
  await go(owner, 'Accounts');
  await owner.getByText('PF to deposit').first().waitFor();
  assert.equal(server.sql('SELECT count(*) FROM (SELECT FROM postings GROUP BY voucher HAVING sum(amount) <> 0) x'), '0');
  await go(owner, 'Change history');
  await table(owner).getByText('Added employee Sunil').waitFor();
  done('the advance, the drawer and the accounts agree');

  const ravi = await device('ravi');
  assert.equal(await ravi.getByRole('link', { name: 'Attendance' }).count(), 0);
  await go(ravi, 'My pay');
  await ravi.getByText('Absent').waitFor();
  assert.equal(await ravi.getByRole('button', { name: 'Print' }).count(), 1);
  await picture(ravi, 'my-pay');
  assert.equal(await owner.getByRole('link', { name: 'My pay' }).count(), 0);
  done('a cashier sees only their own pay');
});
