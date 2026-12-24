// Reads the CSV file of a bank statement. Every bank lays its file out differently.
import { parseDecimal } from './format';

export interface StatementLine { day: string; text: string; amount: number }

export function parseCsv(text: string): string[][] {
  const rows: string[][] = [[]];
  let cell = '', quoted = false;
  const separator = [',', ';', '\t'].map((one) => [text.split(one).length, one] as const).sort((a, b) => b[0] - a[0])[0][1];
  for (let i = text.charCodeAt(0) === 0xfeff ? 1 : 0; i < text.length; i++) {
    const letter = text[i];
    if (quoted) {
      if (letter !== '"') cell += letter;
      else if (text[i + 1] === '"') { cell += '"'; i++; } else quoted = false;
    } else if (letter === '"' && !cell.trim()) { quoted = true; cell = ''; }
    else if (letter === separator || letter === '\n') {
      rows.at(-1)!.push(cell.trim());
      cell = '';
      if (letter === '\n') rows.push([]);
    } else if (letter !== '\r') cell += letter;
  }
  rows.at(-1)!.push(cell.trim());
  return rows.filter((row) => row.some(Boolean));
}

const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
/** Indian banks write the day first: 05/12/2026, 5-Dec-26 or 2026-12-05. */
export function parseDay(text: string): string | null {
  const iso = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})/.exec(text);
  const other = /^(\d{1,2})[-/. ](\d{1,2}|[a-z]{3,9})[-/. ,]+(\d{4}|\d{2})\b/i.exec(text);
  const [year, month, day] = iso ? [iso[1], iso[2], iso[3]] : other ? [other[3], other[2], other[1]] : ['', '', ''];
  const number = /^\d+$/.test(month) ? Number(month) : MONTHS.indexOf(month.slice(0, 3).toLowerCase()) + 1;
  if (!year || number < 1 || number > 12 || Number(day) < 1 || Number(day) > 31) return null;
  return `${year.length === 2 ? `20${year}` : year}-${String(number).padStart(2, '0')}-${day.padStart(2, '0')}`;
}

/** "1,250.00 Cr", "(500.00)" or "-500": paise, and whether the text itself says which way. */
function money(text: string): { paise: number; out: boolean | null } | null {
  const clean = text.replace(/[₹,\s]|INR|Rs\.?/gi, '');
  const found = /^(\(|-|\+)?(\d+(?:\.\d+)?)\)?(cr|dr|c|d)?\.?$/i.exec(clean);
  if (!found) return null;
  const paise = parseDecimal(String(Math.round(Number(found[2]) * 100) / 100), 2);
  if (paise === null) return null;
  return { paise, out: found[3] ? /^d/i.test(found[3]) : found[1] ? found[1] !== '+' : null };
}

export function readStatement(text: string): { lines: StatementLine[]; skipped: number } {
  const rows = parseCsv(text);
  const column = (row: string[], ...words: RegExp[]) => {
    for (const word of words) {
      const place = row.findIndex((cell) => word.test(cell));
      if (place >= 0) return place;
    }
    return -1;
  };
  for (const [top, row] of rows.entries()) {
    const day = column(row, /^(txn|transaction|tran|posting|post)?\.? ?date/i, /date/i);
    const out = column(row, /withdraw|debit|paid out|^dr\b/i);
    const into = column(row, /deposit|credit|paid in|^cr\b/i);
    const amount = column(row, /amount/i);
    const sign = column(row, /^(dr|cr|type|dr ?\/ ?cr|cr ?\/ ?dr|debit ?\/ ?credit)\.?$/i);
    if (day < 0 || (amount < 0 && (out < 0 || into < 0))) continue;
    const words = column(row, /narration|description|particular|remark|detail/i);
    const reference = column(row, /ref|chq|cheque|utr/i);
    const both = out >= 0 && into >= 0 && out !== into;
    const lines: StatementLine[] = [];
    let skipped = 0;
    for (const cells of rows.slice(top + 1)) {
      const date = parseDay(cells[day] ?? '');
      let value = 0;
      if (both) value = (money(cells[into] ?? '')?.paise ?? 0) - (money(cells[out] ?? '')?.paise ?? 0);
      else {
        const found = money(cells[amount] ?? '');
        const isOut = sign >= 0 && cells[sign] ? /^d|withdraw/i.test(cells[sign]) : found?.out;
        value = found ? (isOut ? -found.paise : found.paise) : 0;
      }
      if (!date || !value) { skipped++; continue; }
      const about = [cells[words], words !== reference && cells[reference]].filter((one) => one && one !== '-').join(' ');
      lines.push({ day: date, text: about.replace(/\s+/g, ' ').slice(0, 500), amount: value });
    }
    return { lines, skipped };
  }
  throw new Error('This file has no row of headings with a date and an amount. Download the statement from your bank as CSV.');
}
