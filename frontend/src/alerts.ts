// Alerts on this device, also while the app is closed. See app/push.py on the server.
import { get, post } from './api';

export type AlertKind = 'order' | 'discount' | 'stock';
export interface AlertChoice { key: string | null; kinds: AlertKind[] }

const KEY = 'alerts'; // What this person chose here: {person: kinds}
/** A preview server and old browsers have no worker, and an iPhone has this only once the app is on its home screen. */
export const canAlert = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

export function chosenAlerts(person: string): AlertKind[] {
  try { return (JSON.parse(localStorage.getItem(KEY) ?? '{}') as Record<string, AlertKind[]>)[person] ?? []; } catch { return []; }
}
function keep(person: string, kinds: AlertKind[]) {
  try { localStorage.setItem(KEY, JSON.stringify({ [person]: kinds })); } catch { /* They still work until the next sign-in. */ }
}

const bytes = (text: string) => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), (one) => one.charCodeAt(0));
const text = (data: ArrayBuffer | null) => btoa(String.fromCharCode(...new Uint8Array(data!))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

async function current() {
  const worker = await Promise.race([navigator.serviceWorker.ready, new Promise<null>((done) => setTimeout(() => done(null), 5000))]);
  return worker && { worker, held: await worker.pushManager.getSubscription() };
}

export async function chooseAlerts(person: string, kinds: AlertKind[]): Promise<void> {
  if (!kinds.length) return stopAlerts();
  if (await Notification.requestPermission() !== 'granted') throw new Error('This browser does not allow alerts from the app. Allow notifications for this page in its settings.');
  await agree(kinds);
  keep(person, kinds);
}

async function agree(kinds: AlertKind[]) {
  const { key } = await get<AlertChoice>('me/alerts');
  if (!key) throw new Error('The service has no key for alerts yet');
  const found = await current();
  if (!found) throw new Error('The app is not ready for alerts yet. Reload the page.');
  let { held } = found;
  // After a new key on the server the browser has to agree once more.
  if (held && text(held.options.applicationServerKey) !== key) { await held.unsubscribe(); held = null; }
  held ??= await found.worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
  await post('me/alerts', { endpoint: held.endpoint, p256dh: text(held.getKey('p256dh')), auth: text(held.getKey('auth')), server_key: key, kinds });
}

/** After signing in again the server has forgotten this device. */
export async function renewAlerts(person: string): Promise<void> {
  const kinds = chosenAlerts(person);
  if (kinds.length && canAlert() && Notification.permission === 'granted') await agree(kinds);
}

export async function stopAlerts(): Promise<void> {
  const held = canAlert() ? (await current())?.held : null;
  if (held) { await post('me/alerts/off', { endpoint: held.endpoint }); await held.unsubscribe(); }
  try { localStorage.removeItem(KEY); } catch { /* Nothing was kept. */ }
}

export async function tryAlerts(): Promise<void> {
  const held = (await current())?.held;
  if (!held) throw new Error('Turn alerts on first');
  await post('me/alerts/test', { endpoint: held.endpoint });
}
