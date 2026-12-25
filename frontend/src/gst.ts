// Typing mistakes in GST numbers and PIN codes. They only warn, because the portal decides.

const DIGITS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ';

/** The last character of a GSTIN follows from the other 14, so most typing mistakes show. */
export function gstinDigit(first14: string): string {
  const total = [...first14].reduce((all, one, place) => {
    const value = DIGITS.indexOf(one) * (place % 2 ? 2 : 1);
    return all + Math.floor(value / 36) + (value % 36);
  }, 0);
  return DIGITS[(36 - (total % 36)) % 36];
}
export function gstinProblem(text: string): string | undefined {
  const gstin = text.trim().toUpperCase();
  if (gstin.length < 15) return undefined;
  if (!/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(gstin) || gstinDigit(gstin.slice(0, 14)) !== gstin[14]) return 'There seems to be a typing mistake in this GSTIN. Compare it with the bill.';
  return undefined;
}

// The first two digits of the PIN codes in each state.
const PINS: Record<string, string> = {
  '01': '18 19', '02': '17', '03': '14 15 16', '04': '14 16', '05': '24 26', '06': '12 13', '07': '11', '08': '30 31 32 33 34', '09': '20 21 22 23 24 25 26 27 28', 10: '80 81 82 84 85',
  11: '73', 12: '79', 13: '79', 14: '79', 15: '79', 16: '79', 17: '79', 18: '78', 19: '70 71 72 73 74', 20: '81 82 83', 21: '75 76 77', 22: '49', 23: '45 46 47 48', 24: '36 37 38 39', 26: '36 39',
  27: '40 41 42 43 44', 29: '56 57 58 59', 30: '40', 31: '67 68', 32: '67 68 69', 33: '60 61 62 63 64', 34: '53 60 67', 35: '74', 36: '50', 37: '50 51 52 53', 38: '19',
};
export function pinProblem(gstin: string, pincode: string): string | undefined {
  const known = PINS[gstin.trim().slice(0, 2)];
  return known && pincode.length === 6 && !known.split(' ').includes(pincode.slice(0, 2)) ? 'This PIN code is in another state than the GSTIN' : undefined;
}
