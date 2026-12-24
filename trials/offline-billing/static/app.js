const $ = (id) => document.getElementById(id);
const rupees = (paise) => '₹' + (paise / 100).toFixed(2);
const cart = new Map();
let db, settings, items = [];

// ---- Storage on the device ----

function openDatabase() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('offline-trial', 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore('settings');
      request.result.createObjectStore('sequences');
      request.result.createObjectStore('bills', { keyPath: 'id' });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

// Runs work(tx) and resolves only once the browser says the data is on disk.
function transact(stores, mode, work) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(stores, mode, { durability: 'strict' });
    let result;
    tx.oncomplete = () => resolve(result);
    tx.onabort = () => reject(tx.error);
    work(tx, (value) => { result = value; });
  });
}

const get = (store, key) =>
  transact(store, 'readonly', (tx, done) => {
    const request = tx.objectStore(store).get(key);
    request.onsuccess = () => done(request.result);
  });

const put = (store, value, key) =>
  transact(store, 'readwrite', (tx) => tx.objectStore(store).put(value, key));

const allBills = () =>
  transact('bills', 'readonly', (tx, done) => {
    const request = tx.objectStore('bills').getAll();
    request.onsuccess = () => done(request.result);
  });

// ---- Billing ----

function financialYear(date) {
  const ist = new Date(date.getTime() + 330 * 60000);
  const start = ist.getUTCMonth() >= 3 ? ist.getUTCFullYear() : ist.getUTCFullYear() - 1;
  return [start, start + 1].map((year) => String(year % 100).padStart(2, '0')).join('');
}

// Takes the next number and stores the bill in one step. Either both happen or
// neither does, even with two tabs open or a power cut in the middle.
function storeBill(lines) {
  const now = new Date();
  const year = financialYear(now);
  return transact(['sequences', 'bills'], 'readwrite', (tx, done) => {
    const sequences = tx.objectStore('sequences');
    const key = `${settings.series}/${year}`;
    const request = sequences.get(key);
    request.onsuccess = () => {
      const seq = (request.result ?? 0) + 1;
      const bill = {
        id: crypto.randomUUID(),
        series: settings.series,
        seq,
        number: `${key}/${String(seq).padStart(6, '0')}`,
        billed_at: now.toISOString(),
        total_paise: lines.reduce((sum, line) => sum + line.quantity * line.price_paise, 0),
        lines,
        state: 'waiting',
      };
      sequences.put(seq, key);
      tx.objectStore('bills').add(bill);
      done(bill);
    };
  });
}

async function saveBill() {
  if (!cart.size) return;
  const lines = [...cart].map(([id, quantity]) => ({
    item_id: id,
    quantity,
    price_paise: items.find((item) => item.id === id).price_paise,
  }));
  $('save').disabled = true;
  try {
    await storeBill(lines);
    cart.clear();
    $('message').textContent = '';
  } catch (error) {
    $('message').textContent = `This bill was NOT saved: ${error?.message ?? error}`;
  }
  await draw();
  sync();
}

// ---- Sending to the server ----

async function post(url, body) {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) throw new Error(`Server answered ${response.status}`);
  return response.json();
}

// A bill stays "waiting" until the server confirms it, so a lost reply only
// means it is sent again. The server ignores repeats of the same bill ID.
async function sync() {
  if (!settings) return;
  await navigator.locks.request('sync', { ifAvailable: true }, async (lock) => {
    if (!lock) return;
    try {
      for (;;) {
        const waiting = (await allBills())
          .filter((bill) => bill.state === 'waiting')
          .sort((a, b) => a.billed_at.localeCompare(b.billed_at))
          .slice(0, 50);
        if (!waiting.length) break;
        const results = await post('/api/bills', waiting.map(({ state, ...bill }) => bill));
        for (const result of results) {
          const bill = waiting.find((one) => one.id === result.id);
          bill.state = result.status === 'rejected' ? 'rejected' : 'sent';
          bill.reason = result.reason;
          await put('bills', bill);
        }
      }
      await refreshItems();
    } catch {
      // No connection, or the server is down. The timer tries again.
    }
  });
  await draw();
}

async function refreshItems() {
  const response = await fetch('/api/items', { signal: AbortSignal.timeout(10000) });
  if (!response.ok) throw new Error(`Server answered ${response.status}`);
  items = await response.json();
  await put('settings', items, 'items');
}

// ---- Screen ----

function row(...cells) {
  const tr = document.createElement('tr');
  for (const cell of cells) tr.insertCell().textContent = cell;
  return tr;
}

async function draw() {
  $('setup').hidden = Boolean(settings);
  $('billing').hidden = !settings;
  if (!settings) {
    $('status').textContent = 'Needs internet once, to set up';
    return;
  }
  $('title').textContent = `Counter: ${settings.counter}`;
  $('items').replaceChildren(...items.map((item) => {
    const button = document.createElement('button');
    const price = document.createElement('small');
    button.textContent = item.name;
    price.textContent = `${rupees(item.price_paise)}, stock ${item.stock}`;
    button.append(price);
    button.onclick = () => addItem(item);
    return button;
  }));
  let total = 0;
  $('cart').replaceChildren(...[...cart].map(([id, quantity]) => {
    const item = items.find((one) => one.id === id);
    total += quantity * item.price_paise;
    return row(item.name, quantity, rupees(quantity * item.price_paise));
  }));
  $('total').textContent = `Total ${rupees(total)}`;
  $('save').disabled = !cart.size;
  const bills = (await allBills()).sort((a, b) => b.billed_at.localeCompare(a.billed_at));
  const waiting = bills.filter((bill) => bill.state === 'waiting').length;
  const rejected = bills.filter((bill) => bill.state === 'rejected').length;
  $('status').textContent =
    (waiting ? `${waiting} waiting to send` : 'All bills sent') +
    (rejected ? `, ${rejected} need attention` : '');
  $('recent').replaceChildren(...bills.slice(0, 10).map((bill) =>
    row(bill.number, rupees(bill.total_paise),
      { sent: 'Yes', waiting: 'Waiting', rejected: `Refused: ${bill.reason}` }[bill.state])));
}

function addItem(item) {
  cart.set(item.id, (cart.get(item.id) ?? 0) + 1);
  draw();
}

$('setup').onsubmit = async (event) => {
  event.preventDefault();
  const counter = $('counter').value.trim();
  try {
    let device = await get('settings', 'device');
    if (!device) {
      device = crypto.randomUUID();
      await put('settings', device, 'device');
    }
    const { series } = await post('/api/claim', { counter, device_id: device });
    await refreshItems();
    await put('settings', { counter, series }, 'counter');
    settings = { counter, series };
    navigator.storage?.persist?.(); // Ask the browser not to clear unsent bills.
    await draw();
  } catch (error) {
    $('status').textContent = `Could not set up: ${error.message}`;
  }
};

$('scan').onsubmit = (event) => {
  event.preventDefault();
  const item = items.find((one) => one.barcode === $('code').value.trim());
  $('message').textContent = item ? '' : 'No item has that barcode';
  if (item) addItem(item);
  $('code').value = '';
};

$('save').onclick = saveBill;
window.addEventListener('online', sync);

(async () => {
  db = await openDatabase();
  settings = await get('settings', 'counter');
  items = (await get('settings', 'items')) ?? [];
  await navigator.serviceWorker.register('/sw.js');
  await draw();
  sync();
  setInterval(sync, 5000);
})();
