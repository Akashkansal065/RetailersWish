// Draws EAN-13 for 13-digit product codes, and Code 128 for anything else.

const L = ['0001101', '0011001', '0010011', '0111101', '0100011', '0110001', '0101111', '0111011', '0110111', '0001011'];
const PARITY = ['LLLLLL', 'LLGLGG', 'LLGGLG', 'LLGGGL', 'LGLLGG', 'LGGLLG', 'LGGGLL', 'LGLGLG', 'LGLGGL', 'LGGLGL'];
const flip = (bits: string) => bits.replace(/./g, (bit) => (bit === '1' ? '0' : '1'));
const mirror = (bits: string) => [...bits].reverse().join('');

export function isEan13(code: string): boolean {
  if (!/^\d{13}$/.test(code)) return false;
  const total = [...code].reduce((all, digit, place) => all + Number(digit) * (place % 2 ? 3 : 1), 0);
  return total % 10 === 0;
}

function ean13(code: string): string {
  const [first, ...rest] = [...code].map(Number);
  const left = rest.slice(0, 6).map((digit, place) =>
    PARITY[first][place] === 'L' ? L[digit] : mirror(flip(L[digit])));
  const right = rest.slice(6).map((digit) => flip(L[digit]));
  return `101${left.join('')}01010${right.join('')}101`;
}

// Bar and space widths of the 107 Code 128 symbols.
const WIDTHS = ('212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 '
  + '112232 122132 122231 113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 '
  + '321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 '
  + '132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 '
  + '213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 '
  + '111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 '
  + '413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 '
  + '214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 '
  + '211412 211214 211232 2331112').split(' ');

function code128(text: string): string {
  const START_B = 104, START_C = 105, TO_C = 99, STOP = 106;
  const letters = (part: string) => [...part].map((letter) => letter.charCodeAt(0) - 32);
  let values: number[];
  if (/^\d{4,}$/.test(text)) { // Set C holds two digits in one symbol, so numbers come out much shorter.
    const odd = text.length % 2;
    const pairs = text.slice(odd).match(/../g)!.map(Number);
    values = odd ? [START_B, ...letters(text[0]), TO_C, ...pairs] : [START_C, ...pairs];
  } else {
    values = [START_B, ...letters(text)];
  }
  const check = values.reduce((all, value, place) => all + value * Math.max(place, 1), 0) % 103;
  return [...values, check, STOP].map((value) =>
    [...WIDTHS[value]].map((width, place) => (place % 2 ? '0' : '1').repeat(Number(width))).join('')).join('');
}

/** One character per module, "1" for a bar. Null when the text cannot be drawn. */
export function bars(code: string): string | null {
  if (isEan13(code)) return ean13(code);
  return /^[\x20-\x7e]{1,40}$/.test(code) ? code128(code) : null;
}
