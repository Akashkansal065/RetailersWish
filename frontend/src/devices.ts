// The receipt printer and the weighing scale that are plugged into this device. Chrome and Edge can
// talk to them directly. A person chooses each one once, and the browser remembers that.
import { useSyncExternalStore } from 'react';
import { read } from './device';
import { commands, DRAWER, drawn, partsOf } from './escpos';
import { readWeight, type Weight } from './scale';

interface Port {
  getInfo(): object; open(options: { baudRate: number }): Promise<void>; close(): Promise<void>;
  readable: ReadableStream<Uint8Array> | null; writable: WritableStream<Uint8Array> | null;
}
interface Usb {
  vendorId: number; productId: number; opened: boolean; configuration: UsbSetup | null; configurations: UsbSetup[];
  open(): Promise<void>; selectConfiguration(value: number): Promise<void>; claimInterface(number: number): Promise<void>; transferOut(endpoint: number, data: BufferSource): Promise<unknown>;
}
interface UsbSetup { configurationValue: number; interfaces: { interfaceNumber: number; alternate: { interfaceClass: number; endpoints: { direction: string; type: string; endpointNumber: number }[] } }[] }
interface Finder<T> { requestPort?(): Promise<T>; getPorts?(): Promise<T[]>; requestDevice?(options: object): Promise<T>; getDevices?(): Promise<T[]> }
const serial = () => (navigator as { serial?: Finder<Port> }).serial;
const usb = () => (navigator as { usb?: Finder<Usb> }).usb;
export const canUse = { serial: () => Boolean(serial()), usb: () => Boolean(usb()) };

/** Which one it is, as far as the browser tells. */
type Known = string;
export interface Devices {
  direct: 'no' | 'usb' | 'serial'; printer?: Known; printer_speed: number; drawer: boolean; // Opens the cash drawer when cash is taken.
  scale?: Known; scale_speed: number;
}
export const NO_DEVICES: Devices = { direct: 'no', printer_speed: 9600, drawer: false, scale_speed: 9600 };
export const SPEEDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200];

let now = NO_DEVICES;
/** Called whenever this device's settings are read or changed. */
export function useThese(settings: Devices) {
  const other = settings.scale !== now.scale || settings.scale_speed !== now.scale_speed;
  now = settings;
  if (other) void restart();
}
void read<Devices>('printers').then((saved) => saved && useThese({ ...NO_DEVICES, ...saved }), () => {});

const nameOf = (port: Port) => JSON.stringify(port.getInfo());
// shortcut: two serial devices of the very same kind cannot be told apart, until a shop has such a pair.
const portFor = async (known: Known | undefined) => (await serial()?.getPorts?.() ?? []).find((one) => nameOf(one) === known);
const nameOfUsb = (one: Usb) => `${one.vendorId}:${one.productId}`;

export async function choose(kind: 'usb' | 'serial'): Promise<Known> {
  try {
    if (kind === 'usb') return nameOfUsb(await usb()!.requestDevice!({ filters: [{ classCode: 7 }] }));
    return nameOf(await serial()!.requestPort!());
  } catch (problem) {
    if ((problem as Error).name === 'NotFoundError') throw new Error('No device was chosen');
    throw problem;
  }
}

// ---- The printer ----

export const printsDirect = () => now.direct !== 'no' && Boolean(now.printer);
let queue: Promise<unknown> = Promise.resolve();

/** One after the other, because two receipts at once would mix. */
function send(data: BufferSource): Promise<void> {
  const next = queue.then(() => (now.direct === 'usb' ? toUsb(data) : toSerial(data)));
  queue = next.catch(() => {});
  return next;
}
async function toSerial(data: BufferSource) {
  const port = await portFor(now.printer);
  if (!port) throw new Error('The receipt printer is not connected');
  if (!port.writable) await port.open({ baudRate: now.printer_speed });
  const writer = port.writable!.getWriter();
  try { await writer.write(data as Uint8Array); } finally { writer.releaseLock(); }
}
async function toUsb(data: BufferSource) {
  const device = (await usb()?.getDevices?.() ?? []).find((one) => nameOfUsb(one) === now.printer);
  if (!device) throw new Error('The receipt printer is not connected');
  if (!device.opened) await device.open();
  if (!device.configuration) await device.selectConfiguration(device.configurations[0].configurationValue);
  const part = device.configuration!.interfaces.find((one) => one.alternate.interfaceClass === 7);
  const out = part?.alternate.endpoints.find((one) => one.direction === 'out' && one.type === 'bulk');
  if (!part || !out) throw new Error('This device is not a receipt printer');
  await device.claimInterface(part.interfaceNumber);
  await device.transferOut(out.endpointNumber, data);
}

/** The receipt on the page, on paper of this width in millimetres. */
export function printReceipt(receipt: Element, width: number): Promise<void> {
  const [letters, dots] = width >= 80 ? [48, 576] : [32, 384];
  return send(commands(partsOf(receipt, dots), letters, dots, drawn));
}
export const openDrawer = () => send(new Uint8Array(DRAWER));
/** After cash was taken, when the shop wants that. */
export const cashTaken = () => { if (now.drawer && printsDirect()) void openDrawer().catch(() => {}); };

// ---- The scale ----

export interface OnScale { on: boolean; weight: Weight | null }
const OFF: OnScale = { on: false, weight: null };
let state = OFF, run = 0, quiet: ReturnType<typeof setTimeout> | undefined;
const watching = new Set<() => void>();
function tell(next: OnScale) {
  if (next.on === state.on && next.weight?.grams === state.weight?.grams && next.weight?.steady === state.weight?.steady) return;
  state = next;
  watching.forEach((one) => one());
}
export const useScale = () => useSyncExternalStore((one) => { watching.add(one); return () => watching.delete(one); }, () => state);

let held: { port: Port; stop: () => Promise<void> } | undefined;
async function restart() {
  const mine = ++run;
  await held?.stop().catch(() => {});
  held = undefined;
  tell(OFF);
  while (mine === run && now.scale && serial()) {
    try { await listen(mine); } catch { /* It was pulled out, or another window uses it. */ }
    tell(OFF);
    await new Promise((done) => setTimeout(done, 3000));
  }
}

/** Scales send the weight several times a second, one line each time. */
async function listen(mine: number) {
  const port = await portFor(now.scale);
  if (!port) return;
  await port.open({ baudRate: now.scale_speed });
  const reader = port.readable!.getReader();
  held = { port, stop: async () => { await reader.cancel(); } };
  let text = '';
  try {
    while (mine === run) {
      const { value, done } = await reader.read();
      if (done) break;
      text += String.fromCharCode(...value);
      const lines = text.split(/[\r\n\x02\x03]+/);
      text = lines.pop()!.slice(-80);
      const weight = lines.map(readWeight).findLast(Boolean);
      if (!weight) continue;
      tell({ on: true, weight });
      clearTimeout(quiet); // An old weight must not end up on a bill.
      quiet = setTimeout(() => tell({ on: true, weight: null }), 3000);
    }
  } finally {
    clearTimeout(quiet);
    reader.releaseLock();
    await port.close().catch(() => {});
  }
}
