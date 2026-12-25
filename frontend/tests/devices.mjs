// A receipt printer, a cash drawer and a scale that the browser talks to, and the customer's screen.
// The devices are stand-ins that keep what they are sent.
//   npm run build && npm run test:devices
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { run } from './helpers.mjs';

function standIns() {
  window.sent = [];
  const endpoint = { direction: 'out', type: 'bulk', endpointNumber: 2 };
  const setup = { configurationValue: 1, interfaces: [{ interfaceNumber: 0, alternate: { interfaceClass: 7, endpoints: [endpoint] } }] };
  const printer = {
    vendorId: 1208, productId: 514, opened: false, configuration: null, configurations: [setup],
    async open() { this.opened = true; }, async selectConfiguration() { this.configuration = setup; }, async claimInterface() {},
    async transferOut(_, data) { if (window.printerOff) throw new Error('off'); window.sent.push([...new Uint8Array(data.buffer ?? data)]); },
  };
  Object.defineProperty(navigator, 'usb', { value: { requestDevice: async () => printer, getDevices: async () => [printer] } });
  let pour;
  const scale = {
    getInfo: () => ({ usbVendorId: 6790, usbProductId: 29987 }), readable: null, writable: null,
    async open() { this.readable = new ReadableStream({ start: (into) => { pour = into; } }); }, async close() { this.readable = null; },
  };
  window.weigh = (line) => pour?.enqueue(new TextEncoder().encode(line));
  Object.defineProperty(navigator, 'serial', { value: { requestPort: async () => scale, getPorts: async () => [scale] } });
}
/** What stands on the paper, without the commands and the drawings. */
function paperOf(bytes) {
  let text = '', drawings = 0;
  for (let i = 0; i < bytes.length; i++) {
    const [a, b] = [bytes[i], bytes[i + 1]];
    if (a === 0x1b) i += { 0x40: 1, 0x61: 2, 0x21: 2, 0x64: 2, 0x70: 4 }[b];
    else if (a === 0x1d && b === 0x56) i += 3;
    else if (a === 0x1d && b === 0x76) { drawings++; i += 7 + (bytes[i + 4] + bytes[i + 5] * 256) * (bytes[i + 6] + bytes[i + 7] * 256); }
    else text += String.fromCharCode(a);
  }
  return { text, drawings };
}

await run('devices', 8164, async ({ device, go, scan, total, picture, done, call }) => {
  const page = await device('asha');
  await page.addInitScript(standIns);
  await call(page, 'PATCH', 'business', { gst_scheme: 'regular', gstin: '27ABCDE1234F1Z5', upi_id: 'asha@okbank' });
  await call(page, 'POST', 'items', { id: randomUUID(), name: 'Rice Kolam', price: 6000, unit: 'KG', barcode: '8901000000017' });
  await call(page, 'POST', 'items', { id: randomUUID(), name: 'साबुन', price: 5000, gst_bp: 1800, barcode: '8901000000024' });
  await page.reload();

  await go(page, 'Printing');
  await page.getByLabel('Print receipts').selectOption({ label: 'Straight to a USB printer' });
  await page.getByRole('button', { name: 'Choose the printer' }).click();
  await page.getByRole('button', { name: 'Print a test' }).click();
  await page.getByText('Sent to the printer.').waitFor();
  await page.getByLabel('Open the cash drawer when cash is taken').check();
  await page.getByRole('button', { name: 'Choose the scale' }).click();
  const weigh = (line) => page.evaluate((text) => { clearInterval(window.weighing); window.weighing = setInterval(() => window.weigh(text), 200); }, line);
  await weigh('ST,GS,+  1.234kg\r\n');
  await page.getByText('On the scale: 1.234 kg').waitFor();
  await picture(page, 'settings');
  const tested = paperOf(await page.evaluate(() => window.sent.at(-1)));
  assert.match(tested.text, /RetailersWish/);
  assert.ok(tested.drawings >= 1); // The Hindi line is drawn.
  done('the printer and the scale are chosen');

  await go(page, 'Make bills');
  await page.getByRole('button', { name: 'Start billing' }).click();
  const [screen] = await Promise.all([page.context().waitForEvent('page'), page.getByRole('button', { name: "Customer's screen" }).click()]);
  await screen.getByText('Welcome').waitFor();
  await page.getByText('Scale 1.234 kg').waitFor();
  await scan(page, '8901000000017');
  assert.equal(await page.getByLabel('Quantity of Rice Kolam').inputValue(), '1.234');
  await weigh('US,GS,+  2.000kg\r\n');
  await page.waitForFunction(() => document.body.textContent.includes('Scale 2 kg'));
  await scan(page, '8901000000017');
  await page.getByText('The scale is still moving.').waitFor();
  await weigh('ST,GS,+  2.500kg\r\n');
  await page.getByText('Scale 2.5 kg').waitFor();
  await page.getByRole('button', { name: 'Weigh', exact: true }).click();
  assert.equal(await page.getByLabel('Quantity of Rice Kolam').inputValue(), '2.5');
  await scan(page, '8901000000024');
  assert.equal(await total(page), '₹200.00');
  await screen.getByText('2.5 KG').waitFor();
  await screen.getByText('₹200.00').waitFor();
  await page.getByRole('button', { name: 'UPI', exact: true }).click();
  await screen.getByText('Scan to pay by UPI').waitFor();
  await picture(screen, 'customer');
  await page.getByRole('button', { name: 'Cash', exact: true }).click();
  await page.getByLabel(/Cash received/).fill('500');
  await page.getByRole('button', { name: /^Save/ }).click();
  await screen.getByText('Your change: ₹300.00').waitFor();
  await page.waitForFunction(() => window.sent.length === 3);
  const [, drawer, receipt] = await page.evaluate(() => window.sent);
  assert.deepEqual(drawer, [0x1b, 0x70, 0, 25, 250]);
  const { text, drawings } = paperOf(receipt);
  assert.match(text, /Asha Stores/);
  assert.match(text, /GSTIN 27ABCDE1234F1Z5/);
  assert.match(text, /Rice Kolam\n {2}2\.5 x 60\.00 +150\.00\n/);
  assert.match(text, /Total +Rs\.200\.00\n/);
  assert.ok(text.split('\n').every((line) => line.length <= 48), text);
  assert.ok(drawings >= 1);
  assert.equal(await page.evaluate(() => window.prints), 0);
  done('the bill is weighed, shown to the customer, and printed without the print window');

  await page.evaluate(() => { window.printerOff = true; });
  await page.getByRole('button', { name: 'Print again' }).click();
  await page.waitForFunction(() => window.prints === 1);
  done('the print window opens when the printer does not answer');

  for (const [code, stock, printer] of [['gu', 'સ્ટોક', 'રસીદ પ્રિન્ટર'], ['mr', 'स्टॉक', 'पावती प्रिंटर'], ['ta', 'ஸ்டாக்', 'ரசீது பிரிண்டர்']]) {
    await page.evaluate((to) => localStorage.setItem('language', to), code);
    await page.goto(`${new URL(page.url()).origin}/#/printing`);
    await page.reload();
    await page.getByRole('heading', { name: printer, exact: true }).waitFor();
    assert.match(await page.getByRole('navigation').textContent(), new RegExp(stock));
    await picture(page, code);
  }
  done('Gujarati, Marathi and Tamil');

  // Only the language in use is kept for the days without internet.
  await page.reload();
  await page.getByRole('heading', { name: 'ரசீது பிரிண்டர்', exact: true }).waitFor();
  await page.context().setOffline(true);
  await page.reload();
  await page.getByRole('heading', { name: 'ரசீது பிரிண்டர்', exact: true }).waitFor();
  const kept = await page.evaluate(async () => (await (await caches.open((await caches.keys())[0])).keys()).map((one) => new URL(one.url).pathname));
  assert.ok(kept.some((name) => name.startsWith('/assets/ta-')) && kept.some((name) => name.startsWith('/assets/index-')), kept.join());
  await page.context().setOffline(false);
  done('a language without internet');
});
