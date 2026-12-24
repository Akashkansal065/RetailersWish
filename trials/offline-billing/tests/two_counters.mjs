// Two counters bill without internet, then reconnect. Needs Node 22+, Playwright
// and an EMPTY database named in DATABASE_URL. Run: node tests/two_counters.mjs
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const { chromium } = createRequire(import.meta.url)('playwright');
const PORT = 8123;
const URL = `http://localhost:${PORT}`;
const DATABASE = process.env.DATABASE_URL ?? 'postgresql:///offline_trial_test';
const PYTHON = process.env.PYTHON ?? 'python3';
const root = join(import.meta.dirname, '..');
const profiles = mkdtempSync(join(tmpdir(), 'counters-'));

const sql = (query) =>
  execFileSync('psql', [DATABASE, '-Atc', query], { encoding: 'utf8' }).trim();
const waitFor = async (what, check, seconds = 20) => {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) {
    if (await check().catch(() => false)) return;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`Timed out waiting: ${what}`);
};

let server;
async function startServer() {
  server = spawn(PYTHON, ['-m', 'uvicorn', 'server:app', '--port', PORT, '--log-level', 'warning'], {
    cwd: root, env: { ...process.env, DATABASE_URL: DATABASE }, stdio: 'inherit',
  });
  await waitFor('server start', async () => (await fetch(`${URL}/api/items`)).ok);
}
async function stopServer() {
  const ended = new Promise((resolve) => server.once('exit', resolve));
  server.kill('SIGKILL');
  await ended;
}

async function openCounter(name) {
  const context = await chromium.launchPersistentContext(join(profiles, name), {});
  const page = context.pages()[0];
  return { name, context, page };
}
async function setUp(counter) {
  await counter.page.goto(URL);
  await counter.page.fill('#counter', counter.name);
  await counter.page.click('#setup button');
  await counter.page.waitForSelector('#billing:not([hidden])');
  await counter.page.evaluate(() => navigator.serviceWorker.ready);
}
async function bill(page, item, times = 1) {
  const before = await count(page);
  for (let i = 0; i < times; i++) await page.click(`#items button:has-text("${item}")`);
  await page.click('#save');
  await waitFor('bill stored', async () => (await count(page)) === before + 1);
}
const stored = (page) => page.evaluate(() => allBills());
const count = async (page) => (await stored(page)).length;
const allSent = (page) => waitFor('bills sent', async () => (await stored(page)).every((b) => b.state === 'sent'));

const step = (text) => console.log(`ok - ${text}`);
let front, back;
try {
  await startServer();
  assert.equal(sql('SELECT count(*) FROM bills'), '0', 'the test database must be empty');
  front = await openCounter('Front');
  back = await openCounter('Back');
  await setUp(front);
  await setUp(back);
  await bill(front.page, 'Bath soap');
  await allSent(front.page);
  step('a bill made online reaches the server');

  await front.context.setOffline(true);
  await back.context.setOffline(true);
  for (let i = 0; i < 25; i++) {
    await bill(front.page, 'Basmati rice');
    await bill(back.page, 'Toor dal', 2);
  }
  await bill(front.page, 'Steel bottle');
  await bill(back.page, 'Steel bottle');
  assert.equal(sql('SELECT count(*) FROM bills'), '1');
  step('two counters made 52 bills with the internet off');

  await front.context.close();
  await stopServer();
  front = await openCounter('Front');
  await front.page.goto(URL);
  await front.page.waitForSelector('#billing:not([hidden])');
  assert.equal(await count(front.page), 27);
  await bill(front.page, 'Bath soap');
  step('the browser was closed, reopened with no server, kept its bills and billed again');

  const second = await front.context.newPage();
  await second.goto(URL);
  await second.waitForSelector('#billing:not([hidden])');
  await Promise.all([front.page, second].map((page) => page.evaluate(async () => {
    for (let i = 0; i < 20; i++) await storeBill([{ item_id: 3, quantity: 1, price_paise: 4200 }]);
  })));
  await second.close();
  const numbers = (await stored(front.page)).map((b) => b.seq).sort((a, b) => a - b);
  assert.deepEqual(numbers, Array.from({ length: 68 }, (_, i) => i + 1));
  step('two tabs of one counter billed at once: numbers run 1 to 68 with no gap or repeat');

  let lost = 0;
  await back.page.route('**/api/bills', async (route) => {
    if (lost) return route.continue();
    await route.fetch();
    lost++;
    await route.abort();
  });
  await startServer();
  await back.context.setOffline(false);
  await Promise.all([allSent(front.page), allSent(back.page)]);
  assert.equal(lost, 1);
  step('both counters reconnected, and one reply was lost after the server had saved');

  const local = [...(await stored(front.page)), ...(await stored(back.page))];
  const saved = sql('SELECT id, number, total_paise FROM bills ORDER BY id').split('\n');
  assert.deepEqual(saved, local.map((b) => `${b.id}|${b.number}|${b.total_paise}`).sort());
  assert.equal(saved.length, 94);
  assert.equal(sql('SELECT count(DISTINCT number) FROM bills'), '94');
  step('all 94 bills are on the server exactly once, each with its own number');

  const items = await (await fetch(`${URL}/api/items`)).json();
  assert.deepEqual(items.map((item) => item.stock), [20 - 25, 20 - 50, 50 - 42, 1 - 2]);
  step('stock matches the bills, and the twice-sold last piece shows as -1');

  const { state, ...again } = local[0];
  const send = async (body) => (await (await fetch(`${URL}/api/bills`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })).json()).map((r) => r.status);
  const fresh = { ...again, id: crypto.randomUUID(), seq: 900, number: again.number.slice(0, -6) + '000900' };
  const results = (await Promise.all(Array.from({ length: 20 }, () => send([fresh])))).flat();
  assert.equal(results.filter((status) => status === 'saved').length, 1);
  assert.equal(results.filter((status) => status === 'already_saved').length, 19);
  step('one bill sent 20 times at the same moment is saved once');

  const next = { ...fresh, id: crypto.randomUUID(), seq: 901, number: again.number.slice(0, -6) + '000901' };
  assert.deepEqual(await send([
    { ...fresh, id: crypto.randomUUID() }, { ...fresh, total_paise: 1 }, { id: 'broken' }, next,
  ]), ['rejected', 'rejected', 'rejected', 'saved']);
  step('a reused number, a changed bill and a broken bill are refused without blocking the next one');

  const replacement = await openCounter('Replacement');
  replacement.name = 'Front';
  await setUp(replacement);
  await bill(replacement.page, 'Bath soap');
  await allSent(replacement.page);
  const [first] = await stored(replacement.page);
  assert.equal(first.seq, 1);
  assert.notEqual(first.series, again.series);
  await replacement.context.close();
  step('a new computer at the Front counter gets a new series, so no number repeats');

  if (process.env.SCREENSHOT) {
    await front.page.screenshot({ path: process.env.SCREENSHOT, fullPage: true });
  }
  console.log('All checks passed');
} finally {
  await front?.context.close().catch(() => {});
  await back?.context.close().catch(() => {});
  if (server?.exitCode === null) server.kill();
  rmSync(profiles, { recursive: true, force: true });
}
