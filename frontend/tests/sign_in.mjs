// Codes by SMS, Google, a forgotten password and one phone in two shops, on the real screens.
//   npm run build && npm run test:sign-in
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { run } from './helpers.mjs';
import { PASSWORD } from './server.mjs';

const PORT = 8156;
const messages = [];
const google = { email: 'neha.gupta@gmail.com', sub: '1001', name: 'Neha Gupta', cancel: false };

/** Stands in for MSG91, and for Google with its page where people choose an account. */
const outside = createServer(async (request, response) => {
  let body = '';
  for await (const part of request) body += part;
  const url = new URL(request.url, `http://localhost:${PORT + 3}`);
  const reply = (status, data) => response.writeHead(status, { 'Content-Type': 'application/json' }).end(JSON.stringify(data));
  if (url.pathname === '/otp') {
    if (request.headers.authkey !== 'right auth key') return reply(200, { type: 'error', message: 'Invalid authkey' });
    messages.push({ to: url.searchParams.get('mobile'), code: url.searchParams.get('otp') });
    return reply(200, { type: 'success', request_id: 'r1' });
  }
  if (url.pathname === '/google') {
    google.nonce = url.searchParams.get('nonce');
    const back = `${url.searchParams.get('redirect_uri')}?state=${url.searchParams.get('state')}`;
    return response.writeHead(200, { 'Content-Type': 'text/html' }).end(`<a href="${back}&code=c1">${google.email}</a> <a href="${back}&error=access_denied">Cancel</a>`);
  }
  const form = new URLSearchParams(body);
  if (form.get('client_secret') !== 'right google secret') return reply(401, { error: 'invalid_client' });
  if (form.get('code') !== 'c1') return reply(400, { error: 'invalid_grant' });
  const claims = { iss: 'https://accounts.google.com', aud: form.get('client_id'), exp: Date.now() / 1000 + 600, nonce: google.nonce, sub: google.sub, email: google.email, email_verified: true, name: google.name };
  return reply(200, { id_token: `x.${Buffer.from(JSON.stringify(claims)).toString('base64url')}.x` });
});
await new Promise((done) => outside.listen(PORT + 3, done));

await run('sign-in', PORT, async ({ server, device, visit, go, save, picture, table, done }) => {
  const panelUrl = await server.panel('mayank');
  const dialog = (page) => page.getByRole('dialog');
  const button = (page, name) => page.getByRole('button', { name, exact: true });
  const inside = (page) => button(page, 'Sign out').waitFor();
  const out = async (page) => { await button(page, 'Sign out').click(); await dialog(page).getByRole('button', { name: 'Sign out' }).click(); await button(page, 'Shop code').waitFor(); };
  /** The server wants 30 seconds between two codes. */
  const later = () => server.sql(`UPDATE proofs SET at = at - interval '31 seconds'`);

  // ---- Nothing is set up yet: only the shop code and a password ----
  const asha = await device('asha');
  await go(asha, 'My account');
  await asha.getByText('You sign in with your username and password.').waitFor();
  await asha.getByLabel('Current password').waitFor();
  done('without keys everything works as before');

  // ---- The keys ----
  const mayank = await visit(panelUrl);
  await mayank.getByLabel('Username').fill('mayank');
  await mayank.getByLabel('Password').fill(PASSWORD);
  await button(mayank, 'Sign in').click();
  await go(mayank, 'Keys');
  assert.ok(await button(mayank, 'Send test SMS').isDisabled());
  const key = async (name, value) => {
    const set = await mayank.getByRole('button', { name: `Replace ${name}`, exact: true }).count();
    await button(mayank, `${set ? 'Replace' : 'Add'} ${name}`).click();
    await dialog(mayank).getByLabel(set ? 'New value' : 'Value').fill(value);
    await save(mayank, 'Encrypt and save');
    await dialog(mayank).waitFor({ state: 'detached' });
    await button(mayank, `Replace ${name}`).waitFor();
  };
  await key('SMS (MSG91) Auth key', 'wrong auth key');
  await key('SMS (MSG91) OTP template ID', 'template-1');
  await mayank.getByLabel('Send a test SMS to').fill('98110 00000');
  await button(mayank, 'Send test SMS').click();
  await mayank.getByText('It was not sent: MSG91 says: Invalid authkey').waitFor();
  await key('SMS (MSG91) Auth key', 'right auth key');
  await mayank.getByLabel('Send a test SMS to').fill('98110 00000');
  await button(mayank, 'Send test SMS').click();
  await mayank.getByText('MSG91 took the message.').waitFor();
  assert.deepEqual(messages.pop(), { to: '919811000000', code: '123456' });
  await key('Google sign-in Client ID', 'client.apps.example.com');
  await mayank.getByText('client.apps.example.com').waitFor(); // Not a secret, so it stays readable.
  await key('Google sign-in Client secret', 'wrong secret');
  await button(mayank, 'Check the Google keys').click();
  await mayank.getByText('Google did not accept the keys: invalid_client').waitFor();
  await key('Google sign-in Client secret', 'right google secret');
  await button(mayank, 'Check the Google keys').click();
  await mayank.getByText('Google knows these keys.').waitFor();
  await mayank.screenshot({ path: new URL('./out/sign-in/panel-keys.png', import.meta.url).pathname, fullPage: true });
  done('the SMS and Google keys are saved and tried out in the panel');

  // ---- A new shop, with a code to the phone ----
  const neha = await visit(server.url);
  await neha.getByLabel('Email or phone number').waitFor(); // A new device, so no shop code is asked first.
  await picture(neha, 'sign-in');
  await button(neha, 'Start a free trial of 14 days').click();
  await neha.getByLabel('Shop name').fill('Neha Fashion');
  await neha.getByLabel('Your name').fill('Neha Gupta');
  await neha.getByLabel('Phone').fill('98110 22222');
  await neha.getByLabel('Username').fill('neha');
  await neha.getByLabel('Password').fill(PASSWORD);
  await neha.getByLabel('I am 18 or older').check();
  await picture(neha, 'sign-up');
  await button(neha, 'Start free trial').click();
  await neha.getByRole('heading', { name: 'Is this you?' }).waitFor();
  await neha.getByLabel('Code').fill(messages[0].code === '000000' ? '111111' : '000000');
  await button(neha, 'Continue').click();
  await neha.getByText('This code is wrong').waitFor();
  await picture(neha, 'sign-up-code');
  await neha.getByLabel('Code').fill(messages.pop().code);
  await button(neha, 'Continue').click();
  await neha.getByRole('heading', { name: 'Shop admin' }).waitFor();
  done('a new shop confirms its phone with a code');

  // ---- She connects Google, and needs her password for it ----
  await go(neha, 'My account');
  await neha.getByText('+919811022222').waitFor();
  assert.equal(await neha.getByText('Not confirmed').count(), 0);
  await neha.getByRole('link', { name: 'Connect', exact: true }).click();
  await neha.getByRole('link', { name: 'Cancel' }).click();
  await neha.getByText('Signing in with Google was cancelled.').waitFor();
  await neha.getByRole('link', { name: 'Connect', exact: true }).click();
  await neha.getByRole('link', { name: google.email }).click();
  await dialog(neha).getByLabel('Your password').fill('not her password');
  await button(neha, 'Connect').click();
  await neha.getByText('Your current password is wrong').waitFor();
  await dialog(neha).getByLabel('Your password').fill(PASSWORD);
  await button(neha, 'Connect').click();
  await dialog(neha).waitFor({ state: 'detached' });
  await neha.getByText(google.email).waitFor();
  await picture(neha, 'my-account');
  await out(neha);
  await neha.getByRole('link', { name: 'Continue with Google' }).click();
  await neha.getByRole('link', { name: google.email }).click();
  await inside(neha);
  done('Google is connected and signs her in');

  // ---- Staff without a password, and one phone in two shops ----
  await go(neha, 'Staff');
  await button(neha, 'Add person').click();
  await dialog(neha).getByLabel('Name', { exact: true }).fill('Ravi');
  await dialog(neha).getByLabel('Username').fill('ravi');
  await dialog(neha).getByLabel('Role').selectOption({ label: 'Cashier' });
  await dialog(neha).getByLabel('Mobile number').fill('098110-33333');
  await dialog(neha).getByText('Leave it empty if they only use codes or Google').waitFor();
  await picture(neha, 'staff');
  await save(neha);
  await table(neha).getByText('+919811033333').waitFor();
  const ravi = await visit(server.url);
  await ravi.setViewportSize({ width: 390, height: 780 });
  await ravi.getByLabel('Email or phone number').fill('98110 33333');
  await button(ravi, 'Send me a code').click();
  await ravi.getByLabel('Code').waitFor();
  await picture(ravi, 'code-on-a-phone');
  const typed = async (page) => {
    for (let tries = 0; !messages.length && tries < 50; tries++) await page.waitForTimeout(50);
    await page.getByLabel('Code').fill(messages.pop().code);
    await button(page, 'Continue').click();
  };
  await typed(ravi);
  await ravi.getByRole('button', { name: /^☰/ }).click();
  await inside(ravi);
  await out(ravi);

  await go(asha, 'Staff');
  await button(asha, 'Add person').click();
  await dialog(asha).getByLabel('Name', { exact: true }).fill('Ravi K');
  await dialog(asha).getByLabel('Username').fill('ravi');
  await dialog(asha).getByLabel('Role').selectOption({ label: 'Cashier' });
  await dialog(asha).getByLabel('Mobile number').fill('9811033333');
  await dialog(asha).getByLabel('Password').fill(PASSWORD);
  await save(asha);
  await table(asha).getByText('+919811033333').waitFor();
  later();
  await ravi.reload();
  await ravi.getByLabel('Email or phone number').fill('98110 33333');
  await button(ravi, 'Send me a code').click();
  await typed(ravi);
  await ravi.getByRole('heading', { name: 'Which shop?' }).waitFor();
  await picture(ravi, 'which-shop');
  await ravi.getByRole('button', { name: /^Asha Stores/ }).click();
  await ravi.getByRole('button', { name: /^☰/ }).click();
  await ravi.getByText('Asha Stores').first().waitFor();
  await out(ravi);
  await button(ravi, 'Use a password instead').click();
  await ravi.getByLabel('Email or phone number').fill('98110 33333');
  await ravi.getByLabel('Password').fill(PASSWORD);
  await button(ravi, 'Sign in').click();
  await ravi.getByRole('button', { name: /^☰/ }).click();
  await ravi.getByText('Asha Stores').first().waitFor(); // Only there does he have a password.
  done('a cashier signs in with only a phone, and chooses between two shops');

  // ---- A forgotten password ----
  await out(neha);
  await button(neha, 'Shop code').click();
  await button(neha, 'Forgot your password?').click();
  await neha.getByLabel('Email or phone number').fill('98110 22222');
  later();
  await button(neha, 'Send me a code').click();
  await typed(neha);
  await go(neha, 'My account');
  await neha.getByText('your old password is not needed').waitFor();
  await neha.getByLabel('New password').fill('a much better one');
  await button(neha, 'Change password').click();
  await neha.getByText('Password changed.').waitFor();
  await go(neha, 'Sign-ins and devices');
  await neha.getByText('Code by SMS').first().waitFor();
  await neha.getByText('Google', { exact: true }).first().waitFor();
  await picture(neha, 'sign-ins');
  done('a code replaces a forgotten password');

  // ---- Google opens a shop ----
  Object.assign(google, { email: 'imran.khan@gmail.com', sub: '1002', name: 'Imran Khan' });
  const imran = await visit(server.url);
  await imran.getByRole('link', { name: 'Continue with Google' }).click();
  await imran.getByRole('link', { name: google.email }).click();
  await imran.getByText('No shop uses').waitFor();
  await picture(imran, 'google-unknown');
  await button(imran, 'Open a new shop').click();
  assert.equal(await imran.getByLabel('Your name').inputValue(), 'Imran Khan');
  assert.equal(await imran.getByLabel('Email').inputValue(), google.email);
  await imran.getByLabel('Shop name').fill('Khan Medicals');
  await imran.getByLabel('Phone').fill('98110 44444');
  await imran.getByLabel('Password').fill(PASSWORD);
  await imran.getByLabel('I am 18 or older').check();
  await button(imran, 'Start free trial').click();
  await imran.getByRole('heading', { name: 'Shop admin' }).waitFor();
  assert.equal(messages.length, 0); // Google's word was enough.
  await out(imran);
  await imran.getByRole('link', { name: 'Continue with Google' }).click();
  await imran.getByRole('link', { name: google.email }).click();
  await inside(imran);
  done('a new shop starts with a Google account');
}).finally(() => outside.close());
