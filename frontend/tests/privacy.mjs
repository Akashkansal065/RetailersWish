// What the Digital Personal Data Protection Act asks for, through the real screens and server.
//   npm run build && npm run test:privacy
import assert from 'node:assert/strict';
import { run } from './helpers.mjs';
import { PASSWORD } from './server.mjs';

await run('privacy', 8145, async ({ server, device, visit, go, scan, save, picture, table, paper, done, call }) => {
  const owner = await device('asha');
  const main = owner.getByRole('main');
  const dialog = (page) => page.getByRole('dialog').last();
  const printed = async (page, press) => {
    const before = await page.evaluate(() => window.prints);
    await press();
    await page.waitForFunction((n) => window.prints > n, before);
  };

  // ---- The owner gets ready ----
  await owner.getByText('Please read and accept the terms').waitFor();
  await go(owner, 'Privacy');
  await owner.getByLabel('I am 18 or older').check();
  await save(owner, 'Accept');
  await owner.getByText('Accepted by').waitFor();
  assert.equal(await owner.getByText('Please read and accept the terms').count(), 0);
  await owner.getByLabel('Who answers questions about personal data').fill('Asha Patil, owner');
  await owner.getByLabel('Phone').fill('98110 00001');
  await save(owner);
  await owner.getByText('Saved.').waitFor();
  await picture(owner, 'privacy');
  await printed(owner, () => owner.getByRole('button', { name: 'Print notice for the counter' }).click());
  await paper(owner, 'poster', 110);
  done('the owner accepts the terms, names a contact and prints a notice');

  // ---- A customer agrees to offers, and buys something ----
  await call(owner, 'POST', 'items', { id: crypto.randomUUID(), name: 'Tea 250 g', price: 14000, gst_bp: 0, barcode: '8900000000011', online: true });
  await call(owner, 'PATCH', 'business', { online: 'all' });
  await go(owner, 'Customers');
  await owner.getByRole('button', { name: 'Add customer' }).click();
  await owner.getByLabel('Name').fill('Meena Joshi');
  await owner.getByLabel('Phone').fill('98110 22222');
  await save(owner);
  await owner.getByRole('button', { name: 'Meena Joshi' }).click();
  await owner.getByRole('button', { name: 'Offers' }).click();
  await owner.getByLabel('They are 18 or older').check();
  await picture(owner, 'consent');
  await save(owner, 'They agree');
  await owner.getByText('Agreed to offers').waitFor();
  await owner.keyboard.press('Escape');
  await owner.keyboard.press('Escape');
  await table(owner).getByRole('columnheader', { name: 'Agreed to offers' }).waitFor();
  await go(owner, 'Make bills');
  await owner.getByRole('button', { name: 'Start billing' }).click();
  await owner.getByLabel('Scan or search items').focus();
  await scan(owner, '8900000000011');
  await printed(owner, async () => { await owner.getByRole('button', { name: /^Save/ }).click(); });
  assert.match(await owner.locator('#print').textContent(), /Your personal data: localhost:8145\/#\/privacy\/asha-stores/);
  done('consent with its proof, and the notice on the bill');

  // ---- The customer reads the notice on a phone and asks ----
  const phone = await visit(`${server.url}/#/shop/asha-stores`);
  await phone.setViewportSize({ width: 390, height: 844 });
  await phone.getByRole('link', { name: 'Privacy notice' }).click();
  await phone.getByRole('heading', { name: 'Privacy notice of Asha Stores' }).waitFor();
  await picture(phone, 'notice-phone');
  await phone.getByRole('button', { name: 'हिन्दी' }).click();
  await phone.getByRole('heading', { name: 'Asha Stores की निजता सूचना' }).waitFor();
  await picture(phone, 'notice-hindi');
  assert.ok(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'The notice is wider than the phone');
  await phone.getByRole('button', { name: 'English' }).click();
  await phone.getByLabel('What would you like?').selectOption('erase');
  await phone.getByLabel('Your name').fill('Meena Joshi');
  await phone.getByLabel('Phone').fill('+91 98110 22222');
  await phone.getByRole('button', { name: 'Send' }).scrollIntoViewIfNeeded();
  await picture(phone, 'request-phone');
  await phone.getByRole('button', { name: 'Send' }).click();
  await phone.getByText('Your request is number').waitFor();
  await phone.goto(`${server.url}/#/privacy`);
  await phone.getByRole('heading', { name: 'Privacy notice of RetailersWish' }).waitFor();
  await phone.getByRole('link', { name: 'Terms' }).click();
  await phone.getByRole('heading', { name: 'Terms of RetailersWish' }).waitFor();
  done('the notice in English and Hindi on a phone, and a request from there');

  // ---- The shop answers ----
  await go(owner, 'People’s requests');
  await picture(owner, 'requests');
  await owner.getByRole('button', { name: 'Meena Joshi' }).click();
  await owner.getByRole('button', { name: 'What we hold for this phone' }).click();
  await dialog(owner).getByText('Customer and supplier record').waitFor();
  await picture(owner, 'person');
  await printed(owner, () => owner.getByRole('button', { name: 'Print for them' }).click());
  await paper(owner, 'person-print', 110);
  await owner.getByRole('button', { name: 'Stop offers and reminders' }).click();
  await owner.getByText('Offers and refill reminders are stopped.').waitFor();
  await owner.getByRole('button', { name: 'Erase customer Meena Joshi' }).click();
  await picture(owner, 'erase');
  await dialog(owner).getByRole('button', { name: 'Erase', exact: true }).click();
  await owner.getByText('is out of use now').waitFor();
  await owner.getByRole('dialog', { name: /What we hold/ }).getByRole('button', { name: 'Close' }).click();
  await owner.getByLabel('What you did or answered').fill('Called back, and set the day');
  await save(owner);
  await owner.getByText('Nobody is waiting for an answer.').waitFor();
  assert.equal(server.sql("SELECT active, erase_on > current_date + 360 FROM parties WHERE name = 'Meena Joshi'"), 'f|t');
  done('everything about one person, printed, and erased a year after the last bill');

  // ---- A breach ----
  await go(owner, 'Data breaches');
  await owner.getByRole('button', { name: 'Write down a breach' }).click();
  await owner.getByLabel('Short name').fill('Stolen phone');
  await owner.getByLabel('What happened, and which data').fill('A phone with the customer list was stolen');
  await owner.getByLabel('How many people and records').fill('1 customer');
  await owner.getByRole('button', { name: 'First message to the Board' }).click();
  const text = await owner.getByRole('textbox', { name: 'Text' }).inputValue();
  assert.match(text, /A phone with the customer list was stolen/);
  assert.match(text, /Asha Patil, owner, 98110 00001/);
  await picture(owner, 'breach-text');
  await dialog(owner).getByRole('button', { name: 'Close' }).click();
  await save(owner);
  await owner.getByText('71 hours left').waitFor();
  await picture(owner, 'breaches');
  done('a breach with its 72 hours and the text for the Board');

  // ---- Who looked, and my own data ----
  await go(owner, 'Who opened data');
  await table(owner).getByText('Everything about one person').waitFor();
  await picture(owner, 'opened');
  await go(owner, 'My account');
  await owner.getByRole('button', { name: 'What we hold about you' }).click();
  await dialog(owner).getByText('Your sign-ins').waitFor();
  await picture(owner, 'my-data');
  await owner.keyboard.press('Escape');
  await main.waitFor();
  const kept = () => owner.evaluate(() => new Promise((found) => {
    const request = indexedDB.open('retailerswish', 1);
    request.onsuccess = () => {
      const keys = request.result.transaction('settings').objectStore('settings').getAllKeys();
      keys.onsuccess = () => { request.result.close(); found(keys.result.filter((key) => /^(data|me|field)/.test(key))); };
    };
  }));
  assert.equal((await kept()).length, 2);
  await owner.getByRole('button', { name: 'Sign out' }).click();
  await dialog(owner).getByRole('button', { name: 'Sign out' }).click();
  await owner.getByLabel('Shop code').waitFor();
  await owner.waitForTimeout(200);
  assert.deepEqual(await kept(), []);
  done('who opened data, my own data, and no customer list after signing out');

  // ---- The service tells its shops ----
  const panel = await visit(await server.panel('mayank'));
  await panel.getByLabel('Username').fill('mayank');
  await panel.getByLabel('Password').fill(PASSWORD);
  await panel.getByRole('button', { name: 'Sign in' }).click();
  await go(panel, 'Data breaches');
  await panel.getByRole('button', { name: 'Write down a breach' }).click();
  await panel.getByLabel('Short name').fill('Backup copied');
  await panel.getByLabel('What happened, and which data').fill('Someone copied a backup');
  await save(panel);
  await panel.getByRole('button', { name: 'Backup copied' }).click();
  await panel.getByRole('button', { name: 'Tell shops' }).click();
  await panel.getByLabel('Every shop').check();
  await save(panel, 'Tell them');
  await dialog(panel).getByText('Asha Stores').waitFor();
  await picture(panel, 'panel-breach');
  await owner.getByLabel('Username').fill('asha');
  await owner.getByLabel('Password').fill(PASSWORD);
  await owner.getByRole('button', { name: 'Sign in' }).click();
  await owner.getByText('2 data breaches are open.').waitFor();
  await picture(owner, 'told');
  done('the service tells the shops about its own breach');
});
