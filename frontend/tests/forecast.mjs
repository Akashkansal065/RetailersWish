// The cash forecast with dues, cheques and planned money.
//   npm run build && npm run test:forecast
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { run } from './helpers.mjs';

const isoDay = (ahead = 0) => new Date(Date.now() + 330 * 60_000 + ahead * 86_400_000).toISOString().slice(0, 10);

await run('forecast', 8152, async ({ device, go, save, picture, done, call }) => {
  const owner = await device('asha');
  const mohan = randomUUID(), gupta = randomUUID();
  await call(owner, 'POST', 'customers', { id: mohan, name: 'Mohan Lal', phone: '9811100001', opening: 9000000, credit_days: 20 });
  await call(owner, 'POST', 'suppliers', { id: gupta, name: 'Gupta Traders', phone: '9811100000', opening: 12000000, credit_days: 10 });
  for (const [category, amount, method] of [['Rent', 1500000, 'bank'], ['Electricity', 320000, 'bank'], ['Tea and snacks', 45000, 'cash']]) {
    await call(owner, 'POST', 'expenses', { id: randomUUID(), category, amount, method });
  }
  await call(owner, 'POST', 'journals', { id: randomUUID(), day: isoDay(), note: 'Put in by the owner', lines: [{ account: 'bank', amount: 8000000 }, { account: 'capital', amount: -8000000 }] });

  for (const [party_id, number, amount, ahead] of [[mohan, '000112', 2500000, 18], [gupta, '700001', 9000000, 5]]) {
    await call(owner, 'POST', 'cheques', { id: randomUUID(), party_id, number, bank: 'SBI', day: isoDay(ahead), amount });
  }

  await go(owner, 'Cash forecast');
  await owner.getByText(/Money may run out in the week of/).waitFor();
  await owner.getByRole('button', { name: 'Add planned money' }).click();
  await owner.getByRole('button', { name: 'Comes in' }).click();
  await owner.getByLabel('What').fill('Loan from the bank');
  await owner.getByRole('textbox', { name: 'Amount' }).fill('90000');
  await save(owner);
  await owner.getByRole('cell', { name: 'Loan from the bank' }).first().waitFor();
  await owner.getByText(/Money may run out/).waitFor({ state: 'detached' });
  await owner.locator('.chart-slot').last().hover();
  await owner.locator('.chart-read b').waitFor();
  await picture(owner, 'forecast');
  await owner.screenshot({ path: new URL('./out/forecast/whole.png', import.meta.url).pathname, fullPage: true });
  done('the forecast warns, and planned money changes it');

  await owner.setViewportSize({ width: 390, height: 800 });
  assert.ok(await owner.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'wider than the phone');
  done('it fits on a phone');
});
