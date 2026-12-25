import { useEffect, useState } from 'react';
import { read } from '../device';
import { useLoad, useMe } from '../ui';

interface Done { details: boolean; address: boolean; items: boolean; stock: boolean; customers: boolean; bill: boolean; staff: boolean }
const STEPS: [keyof Done | 'printer', string, string, string][] = [
  ['details', 'business', 'Fill in your business', 'The GSTIN, phone and state go on every bill.'],
  ['address', 'store', 'Write the address of your store', 'It is printed at the top of a bill.'],
  ['items', 'move-in', 'Add your items', 'Bring the list from Tally, Marg, Vyapar or Excel, or scan them in under Items.'],
  ['stock', 'items', 'Enter the stock you have now', 'With each item, in the Excel file, or with a stock count.'],
  ['customers', 'move-in', 'Bring your customers and what they owe', 'One by one, or from a file.'],
  ['printer', 'printing', 'Choose the paper and print a test bill', 'On each device that makes bills.'],
  ['bill', 'counter', 'Make your first bill', 'Practice bills can be taken away again, under Business details.'],
  ['staff', 'staff', 'Give everyone a login of their own', 'Then you see who did what, and each role opens only its pages.'],
];

/** What a new shop still has to do, until everything is done or the owner hides it. */
export function FirstSteps() {
  const { me } = useMe();
  const key = `steps-hidden:${me.business_id}`;
  const { data } = useLoad<Done>('first-steps');
  const [printer, setPrinter] = useState<boolean>();
  const [hidden, setHidden] = useState(() => { try { return localStorage.getItem(key) === '1'; } catch { return false; } });
  useEffect(() => { void read('printers').then((saved) => setPrinter(saved !== undefined), () => setPrinter(true)); }, []);
  if (hidden || !data || printer === undefined) return null;
  const done = { ...data, printer };
  const count = STEPS.filter(([step]) => done[step]).length;
  if (count === STEPS.length) return null;
  const next = STEPS.find(([step]) => !done[step]);
  return (
    <section className="card steps" aria-label="First steps">
      <div className="page-head"><h2>First steps</h2><span className="actions"><span className="quiet">{count} of {STEPS.length} done</span>
        <button className="plain link" onClick={() => { try { localStorage.setItem(key, '1'); } catch { /* It comes back next time. */ } setHidden(true); }}>Hide this list</button></span></div>
      <ol>{STEPS.map((one) => { const [step, page, title, why] = one; return (
        <li key={step} className={done[step] ? 'ready' : ''}>
          {done[step] ? <><span role="img" aria-label="Done">✓</span><span>{title}</span></>
            : <><span aria-hidden="true">○</span><span><a href={`#/${page}`}>{title}</a>{one === next && <small>{why}</small>}</span></>}</li>
      ); })}</ol>
    </section>
  );
}
