// Turns a receipt on the page into the commands that receipt printers understand (ESC/POS). It reads
// the same receipt that the print window would print, so both papers say the same.
import qrcode from 'qrcode-generator';
import { bars } from './barcode';

/** One line of the paper. Text that the printer has no letters for, such as Hindi, is drawn instead. */
export type Part = { left: string; right?: string; centre?: boolean; bold?: boolean; big?: boolean } | { rule: true }
  | { cells: string[] } | { width: number; height: number; dark: (x: number, y: number) => boolean };

const SIGNS: Record<string, string> = { '₹': 'Rs.', '×': 'x', '–': '-', '—': '-', '−': '-', '“': '"', '”': '"', '’': "'", '‘': "'", '…': '...', '·': '-', ' ': ' ' };
export const simple = (text: string) => text.replace(/[₹×–—−“”’‘…· ]/g, (sign) => SIGNS[sign]);
const plain = (text: string) => /^[\x20-\x7e]*$/.test(text);

/** Breaks a text into lines of at most this many letters, between words where it can. */
export function wrap(text: string, most: number): string[] {
  const lines: string[] = [];
  let line = '';
  for (let word of text.split(/\s+/).filter(Boolean)) {
    if (line && line.length + 1 + word.length > most) { lines.push(line); line = ''; }
    while (word.length > most) { lines.push(word.slice(0, most)); word = word.slice(most); }
    line = line ? `${line} ${word}` : word;
  }
  return line || !lines.length ? [...lines, line] : lines;
}

/** Two texts at both ends of a line. The left one takes more lines when it is long. */
export function between(left: string, right: string, most: number): string[] {
  if (!right) return wrap(left, most);
  const room = most - right.length - 1;
  if (room < 8) return [...wrap(left, most), right.padStart(most)];
  const lines = wrap(left, room);
  const last = lines.pop()!;
  return [...lines, last.padEnd(most - right.length) + right];
}

// ---- Reading the receipt ----

function textOf(element: Element): string {
  let text = '';
  for (const node of element.childNodes) {
    if (node instanceof Text) text += node.data;
    else if (node instanceof Element) text += node.tagName === 'BR' ? '\n' : /^(P|DIV)$/.test(node.tagName) ? `\n${textOf(node)}\n` : textOf(node);
  }
  return text;
}
const rowsOf = (element: Element) => textOf(element).split('\n').map((one) => simple(one).replace(/ +/g, ' ').trim()).filter(Boolean);

function square(text: string, dots: number): Part {
  const code = qrcode(0, text.length > 400 ? 'L' : 'M');
  code.addData(text);
  code.make();
  const count = code.getModuleCount(), size = Math.max(2, Math.floor(dots / count));
  return { width: count * size, height: count * size, dark: (x, y) => code.isDark(Math.floor(y / size), Math.floor(x / size)) };
}

export function partsOf(receipt: Element, dots: number): Part[] {
  const parts: Part[] = [];
  const read = (one: Element, centre: boolean) => {
    const tag = one.tagName.toUpperCase();
    if (one.matches('svg.qr')) parts.push(square(one.getAttribute('data-text')!, Math.min(dots * 0.6, 336)));
    else if (one.matches('svg.bars')) {
      const pattern = bars(one.getAttribute('data-text')!)!, size = Math.max(1, Math.min(2, Math.floor(dots / pattern.length)));
      parts.push({ width: pattern.length * size, height: 72, dark: (x) => pattern[Math.floor(x / size)] === '1' });
    } else if (tag === 'H1' || tag === 'H2' || one.matches('.worth')) for (const left of rowsOf(one)) parts.push({ left, centre: true, bold: true, big: tag !== 'H2' });
    else if (tag === 'TABLE') table(one);
    else if (tag === 'DIV' && one.matches('.details')) { parts.push({ rule: true }); for (const child of one.children) read(child, false); parts.push({ rule: true }); }
    else if (tag === 'DIV') for (const child of one.children) read(child, centre);
    else for (const left of rowsOf(one)) parts.push({ left, centre });
  };
  const table = (one: Element) => {
    const rows = [...one.querySelectorAll('tr')].map((row) => ({ row, cells: [...row.children].map((cell) => rowsOf(cell).join(' ')) }));
    if (one.matches('.taxes')) { for (const { cells } of rows) parts.push({ cells }); return; }
    parts.push({ rule: true });
    for (const { row, cells } of rows) {
      if (row.closest('thead')) continue;
      const grand = row.matches('.grand');
      if (cells.length < 3) parts.push({ left: cells[0] ?? '', right: cells[1], bold: grand, big: grand });
      else { parts.push({ left: cells[0] }); parts.push({ left: `  ${cells.slice(1, -1).join('  ')}`, right: cells.at(-1) }); }
    }
    if (one.matches('.lines')) parts.push({ rule: true });
  };
  for (const child of receipt.children) read(child, true);
  return parts;
}

// ---- Commands ----

const ESC = 0x1b, GS = 0x1d;
export const DRAWER = [ESC, 0x70, 0, 25, 250];
const ascii = (text: string) => [...text].map((letter) => letter.charCodeAt(0));

/** A drawing, in strips that also a small printer has room for. */
function drawing({ width, height, dark }: { width: number; height: number; dark: (x: number, y: number) => boolean }): number[] {
  const across = Math.ceil(width / 8), out: number[] = [];
  for (let top = 0; top < height; top += 128) {
    const rows = Math.min(128, height - top);
    out.push(GS, 0x76, 0x30, 0, across & 255, across >> 8, rows & 255, rows >> 8);
    for (let y = top; y < top + rows; y++) for (let byte = 0; byte < across; byte++) {
      let bits = 0;
      for (let bit = 0; bit < 8; bit++) if (byte * 8 + bit < width && dark(byte * 8 + bit, y)) bits |= 128 >> bit;
      out.push(bits);
    }
  }
  return out;
}

/** draw makes a picture of a line whose letters the printer does not have. */
export function commands(parts: Part[], letters: number, dots: number, draw: (left: string, right: string, part: { centre?: boolean; bold?: boolean; big?: boolean }, dots: number) => { width: number; height: number; dark: (x: number, y: number) => boolean }): Uint8Array<ArrayBuffer> {
  const out = [ESC, 0x40];
  const line = (text: string) => out.push(...ascii(text), 10);
  for (const part of parts) {
    if ('rule' in part) line('-'.repeat(letters));
    else if ('cells' in part) {
      const size = Math.floor(letters / part.cells.length);
      line(part.cells.map((cell, place) => (place ? cell.padStart(size) : cell.padEnd(size))).join(''));
    } else if ('dark' in part) out.push(ESC, 0x61, 1, ...drawing(part), 10, ESC, 0x61, 0);
    else {
      const right = part.right ?? '';
      if (!plain(part.left + right)) {
        out.push(...drawing(draw(part.left, right, part, dots)));
        continue;
      }
      // Twice as high, and for a title twice as wide as well.
      const wide = Boolean(part.big && part.centre), most = wide ? Math.floor(letters / 2) : letters;
      out.push(ESC, 0x61, part.centre ? 1 : 0, ESC, 0x21, (part.bold ? 8 : 0) | (part.big ? 16 : 0) | (wide ? 32 : 0));
      const indent = /^ */.exec(part.left)![0];
      for (const one of between(part.left.trim(), right, most - indent.length)) line(indent + one);
      out.push(ESC, 0x21, 0, ESC, 0x61, 0);
    }
  }
  return new Uint8Array([...out, ESC, 0x64, 4, GS, 0x56, 66, 0]);
}

/** With the letters of this device, which knows every Indian script. */
export function drawn(left: string, right: string, part: { centre?: boolean; bold?: boolean; big?: boolean }, dots: number) {
  const size = part.big ? 40 : 24, canvas = document.createElement('canvas'), brush = canvas.getContext('2d', { willReadFrequently: true })!;
  const font = `${part.bold ? 'bold ' : ''}${size}px Arial, 'Noto Sans', sans-serif`;
  brush.font = font;
  const room = dots - (right ? brush.measureText(right).width + 12 : 0);
  const lines: string[] = [];
  for (const word of left.trim().split(/\s+/)) {
    const longer = lines.length ? `${lines.at(-1)} ${word}` : word;
    if (lines.length && brush.measureText(longer).width <= room) lines[lines.length - 1] = longer; else lines.push(word);
  }
  const step = Math.round(size * 1.4), height = step * lines.length;
  canvas.width = dots;
  canvas.height = height;
  brush.fillStyle = '#fff';
  brush.fillRect(0, 0, dots, height);
  brush.fillStyle = '#000';
  brush.font = font;
  brush.textBaseline = 'middle';
  lines.forEach((text, place) => {
    brush.fillText(text, part.centre ? Math.max(0, (dots - brush.measureText(text).width) / 2) : 0, step * (place + 0.5));
  });
  if (right) brush.fillText(right, dots - brush.measureText(right).width, step * (lines.length - 0.5));
  const { data } = brush.getImageData(0, 0, dots, height);
  return { width: dots, height, dark: (x: number, y: number) => data[(y * dots + x) * 4] < 140 };
}
