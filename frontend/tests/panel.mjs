// A new shop signs up, pays, breaks something and gets help, and the team does its part in the panel.
//   npm run build && npm run test:panel
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { createServer } from 'node:http';
import { run } from './helpers.mjs';
import { PASSWORD } from './server.mjs';

const PORT = 8134, NEW_PASSWORD = 'a much better one';

/** What an authenticator app shows (RFC 6238). */
function phoneCode(secret) {
  const bits = [...secret].map((letter) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(letter).toString(2).padStart(5, '0')).join('');
  const key = Buffer.from(bits.match(/.{8}/g).map((byte) => parseInt(byte, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000)));
  const digest = createHmac('sha1', key).update(counter).digest();
  return String((digest.readUInt32BE(digest.at(-1) & 15) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

/** Stands in for Razorpay: its API, and the page where people pay. */
function razorpay(at) {
  const links = new Map();
  const server = createServer(async (request, response) => {
    let body = '';
    for await (const part of request) body += part;
    const reply = (status, data) => response.writeHead(status, { 'Content-Type': 'application/json' }).end(JSON.stringify(data));
    const id = request.url.split('/').at(-1);
    if (request.url.startsWith('/pay/')) {
      const link = links.get(id);
      Object.assign(link, { status: 'paid', amount_paid: link.amount, payments: [{ payment_id: 'pay_test1' }] });
      return response.writeHead(200, { 'Content-Type': 'text/html' }).end(`<a href="${link.callback_url}&razorpay_payment_id=pay_test1">Back to the shop</a>`);
    }
    if (request.headers.authorization !== `Basic ${btoa('rzp_test_abc:right secret')}`) return reply(401, { error: { description: 'Authentication failed' } });
    if (request.method === 'POST') {
      const link = { ...JSON.parse(body), id: `plink_${links.size + 1}`, status: 'created', amount_paid: 0, payments: null };
      link.short_url = `http://localhost:${at}/pay/${link.id}`;
      links.set(link.id, link);
      return reply(200, link);
    }
    if (request.url.startsWith('/payments')) return reply(200, { count: 0, items: [] });
    return links.has(id) ? reply(200, links.get(id)) : reply(400, { error: { description: 'No such link' } });
  });
  return new Promise((done) => server.listen(at, '127.0.0.1', () => done(server)));
}

const gateway = await razorpay(PORT + 2);
await run('panel', PORT, async ({ server, visit, go, save, picture, table, done, call }) => {
  const panelUrl = await server.panel('mayank');
  const dialog = (page) => page.getByRole('dialog');
  const signIn = async (page, username, password = PASSWORD) => {
    await page.getByLabel('Username').fill(username);
    await page.getByLabel('Password').fill(password);
    await page.getByRole('button', { name: 'Sign in' }).click();
  };

  // ---- The team signs in, with a code from the phone from now on ----
  const mayank = await visit(panelUrl);
  await signIn(mayank, 'mayank');
  await go(mayank, 'My account');
  await mayank.getByRole('button', { name: 'Turn on' }).click();
  const secret = (await mayank.getByText('Or type this in the app:').locator('span').textContent()).trim();
  await mayank.getByLabel('Code that the app shows').fill(phoneCode(secret));
  await mayank.getByLabel('Your password').fill(PASSWORD);
  await picture(mayank, 'panel-two-steps');
  await dialog(mayank).getByRole('button', { name: 'Turn on' }).click();
  await mayank.getByText('needs your password and a code').waitFor();
  const again = await visit(panelUrl);
  await signIn(again, 'mayank');
  await again.getByLabel('Code from your authenticator app').fill('000000');
  await again.getByRole('button', { name: 'Sign in' }).click();
  await again.getByText('This code is wrong').waitFor();
  await again.context().close();
  done('the panel asks for a code from the phone');

  // ---- Keys ----
  await go(mayank, 'Keys');
  for (const [label, value] of [['Key ID', 'rzp_test_abc'], ['Key secret', 'wrong secret'], ['Webhook secret', 'webhook secret 1']]) {
    await mayank.getByRole('button', { name: `Add Razorpay ${label}` }).click();
    await dialog(mayank).getByLabel('Value').fill(value);
    await save(mayank, 'Encrypt and save');
    await mayank.getByRole('button', { name: `Replace Razorpay ${label}` }).waitFor();
  }
  await mayank.getByRole('button', { name: 'Check the keys' }).click();
  await mayank.getByText('Razorpay did not accept the keys: Authentication failed').waitFor();
  await mayank.getByRole('button', { name: 'Replace Razorpay Key secret' }).click();
  await dialog(mayank).getByLabel('New value').fill('right secret');
  await save(mayank, 'Encrypt and save');
  await dialog(mayank).waitFor({ state: 'detached' });
  await mayank.getByRole('button', { name: 'Check the keys' }).click();
  await mayank.getByText('The keys work. They are test keys').waitFor();
  assert.ok(!(await mayank.content()).includes('right secret'));
  await picture(mayank, 'panel-keys');
  done('keys are saved, checked with Razorpay and never shown again');

  // ---- Plans and settings ----
  await go(mayank, 'Plans and prices');
  await mayank.getByText('No plan has a price yet').waitFor();
  await mayank.getByRole('button', { name: 'Add plan' }).click();
  await mayank.getByLabel('Name', { exact: true }).fill('Starter');
  await mayank.getByLabel('Price for a month').fill('499');
  await mayank.getByLabel('Price for a year').fill('4,990');
  await mayank.getByLabel('Most people who can sign in').fill('2');
  await mayank.getByLabel('Most stores').fill('1');
  await mayank.getByLabel('Accounts and journal entries').uncheck();
  assert.ok(await mayank.getByLabel('Make bills').isDisabled());
  await picture(mayank, 'panel-plan');
  await save(mayank);
  await table(mayank).getByText('Starter').waitFor();
  await go(mayank, 'Add-ons');
  await mayank.getByText('No add-on has a price yet').waitFor();
  await table(mayank).getByRole('button', { name: 'Extra person' }).click();
  await mayank.getByLabel('Price for a month').fill('100');
  await save(mayank);
  await table(mayank).getByText('₹100.00').waitFor();
  await mayank.getByRole('button', { name: 'New add-on' }).click();
  await mayank.getByLabel('Name', { exact: true }).fill('Accounting');
  await mayank.getByLabel('Price for a month').fill('200');
  await mayank.getByLabel('Price for a year').fill('2,000');
  assert.ok(await dialog(mayank).getByRole('button', { name: 'Save' }).isDisabled());
  await mayank.getByLabel('Accounts and journal entries').check();
  await picture(mayank, 'panel-addon');
  await save(mayank);
  await table(mayank).getByText('Accounting').waitFor();
  await picture(mayank, 'panel-addons');
  await go(mayank, 'Settings');
  await mayank.getByLabel('Support phone').fill('98110 00000');
  await mayank.getByLabel('GSTIN').fill('27abcde1234f1z5');
  await save(mayank);
  await mayank.getByText('Saved.').waitFor();
  done('a plan with a price, limits and a tab left out');

  // ---- A shop signs up ----
  const neha = await visit(server.url);
  await neha.getByRole('button', { name: 'Start a free trial of 14 days' }).click();
  await neha.getByLabel('Shop name').fill('Neha Fashion & Sons');
  assert.equal(await neha.getByLabel('Shop code').inputValue(), 'neha-fashion-sons');
  await neha.getByLabel('Your name').fill('Neha Gupta');
  await neha.getByLabel('Phone').fill('98110 22222');
  await neha.getByLabel('Username').fill('neha');
  await neha.getByLabel('Password').fill(PASSWORD);
  await neha.getByLabel('I am 18 or older').check();
  await picture(neha, 'sign-up');
  await neha.getByRole('button', { name: 'Start free trial' }).click();
  await neha.getByRole('heading', { name: 'Shop admin' }).waitFor();
  await neha.getByText('Free trial until').waitFor();
  await picture(neha, 'shop-admin');
  done('a shop signs up by itself and starts a trial');

  // ---- It pays ----
  server.sql(`UPDATE subscriptions SET ends_on = current_date + 3 WHERE trial`);
  await neha.reload();
  await neha.getByText('The free trial ends on').waitFor();
  await go(neha, 'Subscription');
  await picture(neha, 'subscription');
  await neha.getByRole('button', { name: '₹4,990.00 for a year' }).click();
  await neha.getByText('Your new last day will be').waitFor();
  await dialog(neha).getByLabel('Accounting').check();
  await dialog(neha).getByLabel('Extra person').fill('2');
  await neha.getByRole('button', { name: 'Pay ₹9,390.00' }).waitFor(); // 4,990 + 2,000 + 2 × 12 × 100
  await picture(neha, 'subscription-choose');
  await dialog(neha).getByLabel('Accounting').uncheck();
  await dialog(neha).getByLabel('Extra person').fill('');
  await neha.getByRole('button', { name: 'Pay ₹4,990.00' }).click();
  await neha.getByRole('link', { name: 'Back to the shop' }).click();
  await neha.getByText('Thank you, your payment has arrived.').waitFor();
  await table(neha).getByRole('button', { name: /^RW\// }).click();
  await neha.waitForFunction(() => window.prints === 1);
  const invoice = await neha.locator('#print').textContent();
  assert.match(invoice, /Tax Invoice.*Neha Fashion.*Starter plan, 12 months.*CGST 9%.*₹380\.59.*₹4,990\.00/s);
  await picture(neha, 'subscription-paid');
  assert.equal(await neha.getByRole('navigation').getByRole('link', { name: 'Accounts', exact: true }).count(), 0);
  done('it pays online, gets a GST invoice, and the plan decides its tabs');

  // ---- The owner's own admin area ----
  await go(neha, 'Staff');
  await neha.getByRole('button', { name: 'Add person' }).click();
  await neha.getByLabel('Name', { exact: true }).fill('Ravi');
  await neha.getByLabel('Username').fill('ravi');
  await neha.getByLabel('Role').selectOption({ label: 'Cashier' });
  await neha.getByLabel('Password').fill(PASSWORD);
  await save(neha);
  await table(neha).getByText('Ravi').first().waitFor();
  await neha.getByRole('button', { name: 'Add person' }).click();
  await neha.getByLabel('Name', { exact: true }).fill('Meena');
  await neha.getByLabel('Username').fill('meena');
  await neha.getByLabel('Role').selectOption({ label: 'Cashier' });
  await neha.getByLabel('Password').fill(PASSWORD);
  await save(neha);
  await neha.getByText('Your subscription has room for 2 people').waitFor();
  await dialog(neha).getByRole('button', { name: 'Cancel' }).click();
  await go(neha, 'Subscription');
  await neha.locator('.card', { has: neha.getByRole('heading', { name: 'Extra person' }) }).getByRole('button', { name: 'Add' }).click();
  await dialog(neha).getByLabel('Accounting').check();
  await neha.getByText('You pay only for the days until').waitFor();
  await picture(neha, 'addons-more');
  await neha.getByRole('button', { name: /^Pay ₹/ }).click();
  await neha.getByRole('link', { name: 'Back to the shop' }).click();
  await neha.getByText('Thank you, your payment has arrived.').waitFor();
  await neha.getByText('2 of 3').waitFor();
  await neha.getByRole('navigation').getByRole('link', { name: 'Accounts', exact: true }).waitFor();
  await picture(neha, 'addons-held');
  await go(neha, 'Staff');
  await neha.getByRole('button', { name: 'Add person' }).click();
  await neha.getByLabel('Name', { exact: true }).fill('Meena');
  await neha.getByLabel('Username').fill('meena');
  await neha.getByLabel('Role').selectOption({ label: 'Cashier' });
  await neha.getByLabel('Password').fill(PASSWORD);
  await save(neha);
  await table(neha).getByText('Meena').first().waitFor();
  done('it buys add-ons in the middle of the year, and gets the room and the tab at once');
  const ravi = await visit(server.url);
  await ravi.getByLabel('Shop code').fill('neha-fashion-sons');
  await signIn(ravi, 'ravi');
  await ravi.getByRole('button', { name: 'Sign out' }).waitFor();
  await go(neha, 'Sign-ins and devices');
  await neha.getByRole('row', { name: /^Ravi/ }).getByRole('button', { name: 'Sign out' }).click();
  await picture(neha, 'sign-ins');
  await dialog(neha).getByRole('button', { name: 'Sign out' }).click();
  await dialog(neha).waitFor({ state: 'detached' });
  await ravi.reload();
  await ravi.getByLabel('Shop code').waitFor();
  done('the owner adds staff up to the limit and signs a device out');

  // ---- A question, and an answer ----
  await go(neha, 'Help');
  await neha.getByRole('button', { name: 'Ask support' }).click();
  await neha.getByLabel('What is it about?').fill('Ravi forgot his password');
  await neha.getByLabel('Your question').fill('Can you make a new one?');
  await neha.getByRole('button', { name: 'Send' }).click();
  await table(neha).getByText('Waiting for support').waitFor();
  await call(neha, 'POST', 'screen-problem', { place: '#/labels', message: 'TypeError: x is undefined', details: 'at Labels (Labels.tsx:12)' });

  await go(mayank, 'Overview');
  await mayank.getByText('Questions to answer').waitFor();
  await picture(mayank, 'panel-overview');
  await go(mayank, 'Questions');
  await mayank.getByRole('button', { name: 'Ravi forgot his password' }).click();
  await dialog(mayank).getByLabel('Answer').fill('We call you now.');
  await save(mayank, 'Send answer');
  await mayank.getByText('No questions.').waitFor();
  await go(neha, 'Subscription');
  await go(neha, 'Help');
  await neha.getByRole('button', { name: 'Ravi forgot his password' }).click();
  await neha.getByText('We call you now.').waitFor();
  await picture(neha, 'help');
  await dialog(neha).getByRole('button', { name: 'Close', exact: true }).click();
  done('a question goes to the team and the answer comes back');

  // ---- The team helps one person ----
  await go(mayank, 'Shops');
  await picture(mayank, 'panel-shops');
  await table(mayank).getByRole('button', { name: 'Neha Fashion & Sons' }).click();
  await mayank.getByRole('heading', { name: 'Neha Fashion & Sons' }).waitFor();
  await mayank.getByRole('button', { name: 'Ravi' }).click();
  await mayank.getByRole('button', { name: 'New password' }).click();
  await mayank.getByRole('button', { name: 'Make a new password' }).click();
  const given = await mayank.locator('.secret').textContent();
  await dialog(mayank).getByRole('button', { name: 'Done' }).click();
  await picture(mayank, 'panel-shop');
  await ravi.getByLabel('Shop code').fill('neha-fashion-sons');
  await signIn(ravi, 'ravi', given);
  await ravi.getByLabel('Password you just used').fill(given);
  await ravi.getByLabel('New password').fill(NEW_PASSWORD);
  await save(ravi, 'Save password');
  await ravi.getByRole('button', { name: 'Sign out' }).waitFor();
  done('support makes a password, and Ravi has to choose his own');

  // ---- Blocking, extending, errors ----
  await mayank.getByRole('button', { name: 'Block', exact: true }).click();
  await mayank.getByLabel('Reason').fill('Payment bounced');
  await save(mayank, 'Block shop');
  await mayank.getByText('Blocked: Payment bounced').waitFor();
  await neha.reload();
  await neha.getByLabel('Password').fill(PASSWORD);
  await neha.getByLabel('Username').fill('neha');
  await neha.getByRole('button', { name: 'Sign in' }).click();
  await neha.getByText('Your shop is blocked. Reason: Payment bounced. Contact support: 98110 00000').waitFor();
  await mayank.getByRole('button', { name: 'Unblock' }).click();
  await save(mayank, 'Let them in');
  await mayank.getByRole('button', { name: 'Block', exact: true }).waitFor();
  await mayank.getByRole('button', { name: 'Give add-ons' }).click();
  await dialog(mayank).getByLabel('Extra store').fill('1');
  await picture(mayank, 'panel-give');
  await save(mayank);
  await mayank.getByText('1 × Extra store').waitFor();
  await mayank.getByRole('button', { name: 'Change subscription' }).click();
  await mayank.getByLabel('Last day').fill('2026-01-01');
  await mayank.getByLabel('Why').fill('Trying it');
  await save(mayank);
  await mayank.getByText('Ended', { exact: true }).waitFor();
  await neha.getByRole('button', { name: 'Sign in' }).click();
  await neha.getByText('The subscription ended on 01 Jan 2026.').waitFor();
  assert.equal(await neha.getByRole('navigation').getByRole('link', { name: 'Make bills' }).count(), 0);
  await go(neha, 'Items');
  assert.equal(await neha.getByRole('button', { name: 'Add item' }).count(), 0);
  await picture(neha, 'ended');
  await mayank.getByRole('button', { name: 'Record payment' }).click();
  await dialog(mayank).getByLabel(/^For/).selectOption('1');
  await mayank.getByLabel('Amount with GST').fill('799');
  await picture(mayank, 'panel-payment');
  await mayank.getByLabel('Reference').fill('UTR 42');
  await save(mayank);
  await mayank.getByText('Paid', { exact: true }).first().waitFor();
  await neha.reload();
  await neha.getByRole('navigation').getByRole('link', { name: 'Make bills' }).waitFor();
  await go(mayank, 'Errors');
  await mayank.getByRole('button', { name: 'TypeError: x is undefined' }).click();
  await mayank.getByText('at Labels (Labels.tsx:12)').waitFor();
  await picture(mayank, 'panel-error');
  await mayank.getByRole('button', { name: 'Mark as solved' }).click();
  await mayank.getByText('Nothing went wrong.').waitFor();
  done('a shop is blocked, let in, runs out, pays by hand and goes on');

  // ---- A support person who can look but not change ----
  await go(mayank, 'Roles and permissions');
  await mayank.getByRole('button', { name: 'Viewer' }).click();
  await picture(mayank, 'panel-role');
  await dialog(mayank).getByRole('button', { name: 'Cancel' }).click();
  await go(mayank, 'Our team');
  await mayank.getByRole('button', { name: 'Add person' }).click();
  await mayank.getByLabel('Name', { exact: true }).fill('Kiran');
  await mayank.getByLabel('Username').fill('kiran');
  await mayank.getByLabel('Role').selectOption({ label: 'Viewer' });
  await mayank.getByLabel('Password').fill(PASSWORD);
  await save(mayank);
  await table(mayank).getByText('Kiran').first().waitFor();
  const kiran = await visit(panelUrl);
  await signIn(kiran, 'kiran');
  await go(kiran, 'Shops');
  await table(kiran).getByRole('button', { name: 'Neha Fashion & Sons' }).click();
  await kiran.getByRole('heading', { name: 'Neha Fashion & Sons' }).waitFor();
  for (const name of ['Block', 'Close', 'Edit', 'Record payment', 'Change subscription', 'Give add-ons']) assert.equal(await kiran.getByRole('button', { name, exact: true }).count(), 0, name);
  assert.equal(await kiran.getByRole('link', { name: 'Keys' }).count(), 0);
  await picture(kiran, 'panel-viewer');
  await go(mayank, 'What our team did');
  await table(mayank).getByText('Blocked a shop', { exact: true }).waitFor();
  await picture(mayank, 'panel-log');
  await mayank.setViewportSize({ width: 390, height: 800 });
  await picture(mayank, 'panel-phone');
  done('a viewer sees shops without any buttons to change them, and everything is in the log');
});
gateway.close();
