import qrcode from 'qrcode-generator';

/** A square code as one crisp drawing, with the empty border that phones need. */
export function Qr({ text, size, label }: { text: string; size: string; label: string }) {
  const code = qrcode(0, text.length > 400 ? 'L' : 'M'); // 0 picks the smallest that fits.
  code.addData(text);
  code.make();
  const count = code.getModuleCount();
  let path = '';
  for (let row = 0; row < count; row++) {
    for (let column = 0; column < count; column++) if (code.isDark(row, column)) path += `M${column + 4} ${row + 4}h1v1h-1z`;
  }
  return (
    <svg className="qr" data-text={text} role="img" aria-label={label} style={{ width: size, height: size }} viewBox={`0 0 ${count + 8} ${count + 8}`} shapeRendering="crispEdges">
      <rect width="100%" height="100%" fill="#fff" /><path d={path} fill="#000" />
    </svg>
  );
}

/** What every UPI app reads: who gets the money, how much, and what for. */
export function upiLink(id: string, name: string, paise: number, note: string): string {
  const rupees = `${Math.floor(paise / 100)}.${String(paise % 100).padStart(2, '0')}`;
  return `upi://pay?pa=${id}&pn=${encodeURIComponent(name)}&am=${rupees}&cu=INR&tn=${encodeURIComponent(note)}`;
}
