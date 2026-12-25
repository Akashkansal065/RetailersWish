// The second screen of a counter, turned to the customer. It opens without signing in, because it
// only shows what the counter in the same browser tells it.
import { useEffect, useRef, useState } from 'react';
import { rupees } from '../format';
import { Qr } from '../qr';
import { watch, type Shown } from '../second';

export function CustomerScreen() {
  const [shown, setShown] = useState<Shown>();
  const last = useRef<HTMLLIElement>(null);
  useEffect(() => watch(setShown), []);
  useEffect(() => { last.current?.scrollIntoView({ block: 'nearest' }); }, [shown]);
  document.title = shown?.shop ?? 'For the customer';
  if (!shown) return <main className="second"><p className="quiet">Open “Make bills” in another window of this browser. The bill then shows here.</p></main>;
  const { lines, done } = shown;
  return (
    <main className="second">
      <header><h1 className="item-name">{shown.shop}</h1><button className="plain" onClick={() => void (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen())}>Full screen</button></header>
      {lines.length ? <>
        <ol>{lines.map((line, place) => <li key={place} ref={place === lines.length - 1 ? last : undefined}>
          <span className="item-name">{line.name}</span><span className="item-name">{line.qty}</span><b>{rupees(line.amount)}</b></li>)}</ol>
        <footer>
          <div>{shown.saved > 0 && <p className="good">You save {rupees(shown.saved)}</p>}
            <p>{shown.pay === shown.total ? 'Total' : 'To pay'}</p><strong>{rupees(shown.pay)}</strong></div>
          {shown.upi && <div><Qr text={shown.upi} size="16rem" label="Pay by UPI" /><p>Scan to pay by UPI</p></div>}
        </footer>
      </> : <section>{done ? <><h2>Thank you</h2><strong>{rupees(done.total)}</strong>{done.change > 0 && <p>Your change: {rupees(done.change)}</p>}</> : <h2>Welcome</h2>}</section>}
    </main>
  );
}
