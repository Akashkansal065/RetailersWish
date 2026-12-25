// What the browser tests share: a server, browsers that are signed in, a scanner and a printer.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHmac } from 'node:crypto';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import zxing from '@zxing/library';
import { PNG } from 'pngjs';
import { PASSWORD, startServer } from './server.mjs';

/** What an authenticator app shows (RFC 6238). */
export function codeNow(secret, later = 0) {
  const bits = [...secret].map((letter) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(letter).toString(2).padStart(5, '0')).join('');
  const step = Buffer.alloc(8);
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + later));
  const digest = createHmac('sha1', Buffer.from(bits.match(/.{8}/g).map((one) => parseInt(one, 2)))).update(step).digest(), start = digest.at(-1) & 15;
  return String((digest.readUInt32BE(start) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

const { chromium } = createRequire(import.meta.url)('playwright');

/** Runs one test on its own server and database. Pictures and prints go to tests/out/<name>. */
export async function run(name, port, test) {
  const out = new URL(`./out/${name}/`, import.meta.url).pathname;
  rmSync(out, { recursive: true, force: true });
  mkdirSync(out, { recursive: true });

  const server = await startServer(port);
  const browser = await chromium.launch();
  const errors = [];
  let step = 'start';
  const done = (text) => { step = text; console.log(`ok  ${name}: ${text}`); };

  async function visit(url) {
    const context = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: Number(process.env.SCALE ?? 1), locale: 'en-IN', timezoneId: 'Asia/Kolkata' });
    const page = await context.newPage();
    page.setDefaultTimeout(8000);
    page.on('pageerror', (error) => errors.push(`${step}: ${error}`));
    page.on('console', (message) => { if (message.type() === 'error' && !/Failed to load resource/.test(message.text())) errors.push(`${step}: ${message.text()}`); });
    await page.addInitScript(() => { window.prints = 0; window.print = () => { window.prints += 1; }; });
    await page.goto(url);
    return page;
  }
  async function device(username, shop = 'asha-stores') {
    const page = await visit(server.url);
    await page.getByLabel('Shop code').fill(shop);
    await page.getByLabel('Username').fill(username);
    await page.getByLabel('Password').fill(PASSWORD);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await page.getByRole('button', { name: 'Sign out' }).waitFor();
    return page;
  }
  const go = async (page, tab) => {
    await page.getByRole('navigation').getByRole('link', { name: tab, exact: true }).click();
    await page.waitForFunction((label) => document.title.startsWith(label), tab);
    await page.waitForFunction(() => !document.getElementById('root').textContent.includes('Loading…'));
  };
  /** What a barcode scanner does: very fast keys, then Enter, into whatever has the cursor. */
  const scan = async (page, code) => { await page.waitForTimeout(100); await page.keyboard.type(code); await page.keyboard.press('Enter'); };
  const save = (page, name = 'Save') => page.getByRole('button', { name, exact: true }).last().click();
  const total = (page) => page.getByTestId('total').textContent();
  const picture = (page, name) => page.screenshot({ path: `${out}${name}.png` });
  const table = (page) => page.getByRole('main').getByRole('table').first();

  /** The printed pages as pictures, at the dots per inch of a real printer. */
  async function paper(page, name, dpi = 203) {
    writeFileSync(`${out}${name}.pdf`, await page.pdf({ preferCSSPageSize: true }));
    execFileSync('pdftoppm', ['-r', String(dpi), '-png', `${out}${name}.pdf`, `${out}${name}`]);
    const files = execFileSync('sh', ['-c', `ls "${out}" | grep '^${name}-.*png$'`], { encoding: 'utf8' }).trim().split('\n');
    return files.map((file) => PNG.sync.read(readFileSync(out + file)));
  }
  function readBarcode(png, left, top, width, height) {
    const grey = new Uint8ClampedArray(width * height);
    for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) grey[y * width + x] = png.data[((top + y) * png.width + left + x) * 4 + 1] ?? 255;
    const reader = new zxing.MultiFormatReader();
    reader.setHints(new Map([[zxing.DecodeHintType.TRY_HARDER, true]]));
    return reader.decode(new zxing.BinaryBitmap(new zxing.HybridBinarizer(new zxing.RGBLuminanceSource(grey, width, height)))).getText();
  }

  /** Calls the server as the person signed in on this page, for what a test needs but does not check. */
  const call = (page, method, path, body) => page.evaluate(async ([method, path, body]) => {
    const answer = await fetch(`/api/${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
    if (!answer.ok) throw new Error(`${method} ${path}: ${answer.status} ${await answer.text()}`);
    return answer.status === 204 ? null : answer.json();
  }, [method, path, body]);

  try {
    await test({ server, device, visit, go, scan, save, total, picture, table, paper, readBarcode, done, call });
    assert.deepEqual(errors, []);
    console.log(`\n${name}: everything worked.`);
  } catch (error) {
    console.error(`\n${name} failed after: ${step}`);
    let number = 0;
    for (const context of browser.contexts()) for (const page of context.pages()) await picture(page, `failed-${number++}`).catch(() => {});
    console.error(error, errors);
    process.exitCode = 1;
  } finally {
    await browser.close();
    await server.stop();
  }
}
