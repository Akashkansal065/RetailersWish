const rupeeFormat = new Intl.NumberFormat('en-IN', {
  style: 'currency', currency: 'INR', minimumFractionDigits: 2,
});
const numberFormat = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 3 });

/** Whole rupees, for overviews where paise only distract. */
export const wholeRupees = (paise: number) =>
  `${Math.round(paise / 100) < 0 ? '-' : ''}₹${numberFormat.format(Math.abs(Math.round(paise / 100)))}`;
export const rupees = (paise: number | null | undefined) =>
  paise == null ? '' : rupeeFormat.format(paise / 100);
export const quantity = (thousandths: number | null | undefined) =>
  thousandths == null ? '' : numberFormat.format(thousandths / 1000);

// Medicines are counted in strips, and sold down to one tablet. A part of a strip is rounded
// down, so that loose tablets never cost more than their share of the MRP.
export const tablets = (qty: number, pack: number) => Math.round((qty * pack) / 1000);
export const ofTablets = (count: number, pack: number) => Math.floor(count / pack) * 1000 + Math.floor(((count % pack) * 1000) / pack);
/** "2 + 5 loose" for two strips and five tablets, or just the number for other goods. */
export function packs(qty: number | null | undefined, pack = 1, unit = ''): string {
  const named = unit && ` ${unit}`;
  if (qty == null || pack <= 1) return quantity(qty) + (qty == null ? '' : named);
  const count = tablets(Math.abs(qty), pack);
  const whole = Math.floor(count / pack), loose = count % pack;
  return (qty < 0 ? '-' : '') + (loose ? `${whole ? `${numberFormat.format(whole)} + ` : ''}${loose} loose` : numberFormat.format(whole) + named);
}
export const percent = (basisPoints: number) => `${basisPoints / 100}%`;

/** Reads "1,250.50" as 125050 with two places. Gives null when it is not such a number. */
export function parseDecimal(text: string, places: number): number | null {
  const match = /^(\d*)(?:\.(\d*))?$/.exec(text.replace(/[,\s₹]/g, ''));
  if (!match || (!match[1] && !match[2]) || (match[2] ?? '').length > places) return null;
  const value = Number((match[1] || '0') + (match[2] ?? '').padEnd(places, '0'));
  return Number.isSafeInteger(value) ? value : null;
}
export const parseRupees = (text: string) => parseDecimal(text, 2);
export const parseQuantity = (text: string) => parseDecimal(text, 3);
/** The plain text that parseDecimal reads back, for filling in an input. */
export const plain = (value: number | null | undefined, places: number) =>
  value == null ? '' : String(value / 10 ** places);

const zone = { timeZone: 'Asia/Kolkata' } as const;
const dateTime = new Intl.DateTimeFormat('en-IN', {
  ...zone, day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
});
const dateOnly = new Intl.DateTimeFormat('en-IN', { ...zone, day: '2-digit', month: 'short', year: 'numeric' });
export const when = (iso: string) => dateTime.format(new Date(iso));
export const day = (iso: string) => dateOnly.format(new Date(iso));

/** An expiry date as medicine packs print it, such as 03/27. */
export const monthOf = (date: string) => `${date.slice(5, 7)}/${date.slice(2, 4)}`;
/** Reads 03/27, 3-2027 or 0327 as the last day of that month. */
export function monthEnd(text: string): string | null {
  const match = /^(\d{1,2})\s*[/.\- ]?\s*(?:20)?(\d{2})$/.exec(text.trim());
  if (!match || Number(match[1]) < 1 || Number(match[1]) > 12) return null;
  return new Date(Date.UTC(2000 + Number(match[2]), Number(match[1]), 0)).toISOString().slice(0, 10);
}

/** Today in India as YYYY-MM-DD, moved by some days. */
export function isoDay(offset = 0): string {
  return new Date(Date.now() + 330 * 60_000 + offset * 86_400_000).toISOString().slice(0, 10);
}

export function financialYear(date: Date): string {
  const local = new Date(date.getTime() + 330 * 60_000);
  const start = local.getUTCMonth() >= 3 ? local.getUTCFullYear() : local.getUTCFullYear() - 1;
  return [start, start + 1].map((year) => String(year % 100).padStart(2, '0')).join('');
}

export const STATES: Record<string, string> = {
  '01': 'Jammu and Kashmir', '02': 'Himachal Pradesh', '03': 'Punjab', '04': 'Chandigarh',
  '05': 'Uttarakhand', '06': 'Haryana', '07': 'Delhi', '08': 'Rajasthan', '09': 'Uttar Pradesh',
  '10': 'Bihar', '11': 'Sikkim', '12': 'Arunachal Pradesh', '13': 'Nagaland', '14': 'Manipur',
  '15': 'Mizoram', '16': 'Tripura', '17': 'Meghalaya', '18': 'Assam', '19': 'West Bengal',
  '20': 'Jharkhand', '21': 'Odisha', '22': 'Chhattisgarh', '23': 'Madhya Pradesh', '24': 'Gujarat',
  '26': 'Dadra and Nagar Haveli and Daman and Diu', '27': 'Maharashtra', '29': 'Karnataka',
  '30': 'Goa', '31': 'Lakshadweep', '32': 'Kerala', '33': 'Tamil Nadu', '34': 'Puducherry',
  '35': 'Andaman and Nicobar Islands', '36': 'Telangana', '37': 'Andhra Pradesh', '38': 'Ladakh',
};

export const METHODS: Record<string, string> = { cash: 'Cash', upi: 'UPI', card: 'Card', bank: 'Bank', credit: 'Store credit', points: 'Points' };

type Cell = string | number | null | undefined;

/** Saves rows as a CSV file that Excel opens. */
export function downloadCsv(name: string, rows: Cell[][]) {
  download(name, `\ufeff${rows.map((row) => row.map(csvCell).join(',')).join('\r\n')}`, 'text/csv');
}

export function download(name: string, text: string, type: string) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
}

export function csvCell(value: Cell): string {
  if (typeof value === 'number') return String(value);
  let text = value ?? '';
  // Excel runs cells that start like this as formulas, so a customer's name could.
  if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

/** Opens WhatsApp with this text ready to send. The person still presses send there. */
export function whatsapp(phone: string, text: string) {
  const digits = phone.replace(/\D/g, '').replace(/^0+/, '');
  const to = digits.length === 10 ? `91${digits}` : digits;
  window.open(`https://wa.me/${to}?text=${encodeURIComponent(text)}`, '_blank', 'noopener');
}
