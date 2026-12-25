// GST sums in whole paise. backend/app/taxes.py must give the same answers, and
// shared/tax_cases.json checks both. BigInt keeps the products exact.

export interface Tax { taxable: number; cgst: number; sgst: number; igst: number }

/** Divide two positive whole numbers, rounding half up. */
export function divide(amount: bigint, by: bigint): number {
  return Number((2n * amount + by) / (2n * by));
}

/** Price of one unit times a quantity in thousandths. */
export const times = (price: number, qty: number) => divide(BigInt(price) * BigInt(qty), 1000n);

/** amount x part / whole */
export const share = (amount: number, part: number, whole: number) =>
  whole ? divide(BigInt(amount) * BigInt(part), BigInt(whole)) : 0;

function split(taxable: number, half: number, interstate: boolean): Tax {
  return interstate
    ? { taxable, cgst: 0, sgst: 0, igst: 2 * half }
    : { taxable, cgst: half, sgst: half, igst: 0 };
}

/** The tax contained in a selling price. gstBp is the rate in hundredths of a percent. */
export function inside(amount: number, gstBp: number, interstate: boolean): Tax {
  const half = divide(BigInt(amount) * BigInt(gstBp), 2n * BigInt(10000 + gstBp));
  return split(amount - 2 * half, half, interstate);
}

/** The tax added to a supplier's price before tax. */
export function onTop(amount: number, gstBp: number, interstate: boolean): Tax {
  return split(amount, divide(BigInt(amount) * BigInt(gstBp), 20000n), interstate);
}

/** What to add to reach a whole rupee. */
export const roundOff = (amount: number) => divide(BigInt(amount), 100n) * 100 - amount;

export const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);
export const taxOf = (tax: Tax) => tax.cgst + tax.sgst + tax.igst;
