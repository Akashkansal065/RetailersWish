// Buying in cases: how many cases and what one costs, for an item that is kept in pieces.
import { useState } from 'react';
import { createPortal } from 'react-dom';
import type { Item } from '../api';
import { times } from '../taxes';
import { Amount, Dialog, Form } from '../ui';

/** A price for one piece, and what to take off so that the line comes to exactly the price of the cases. */
export function perPiece(cases: number, casePrice: number, size: number): { qty: number; price: number; discount: number } {
  const qty = cases * size, price = Math.ceil(casePrice / size);
  return { qty, price, discount: times(price, qty) - times(casePrice, cases) };
}

export function InCases({ item, onDone }: { item: Pick<Item, 'name' | 'case_size'>; onDone: (qty: number, price?: number, discount?: number) => void }) {
  const [open, setOpen] = useState(false);
  const [cases, setCases] = useState<number | null>(null);
  const [price, setPrice] = useState<number | null>(null);
  if (!(item.case_size > 1)) return null;
  return <>
    <button type="button" className="plain link" onClick={() => setOpen(true)}>In cases of {item.case_size}</button>
    {/* A form inside the form of the order would send that one and lose it. */}
    {open && createPortal(<Dialog title={item.name} onClose={() => setOpen(false)}><Form label="Use" onCancel={() => setOpen(false)} save={async () => {
      if (price === null) onDone(cases! * item.case_size);
      else { const one = perPiece(cases!, price, item.case_size); onDone(one.qty, one.price, one.discount); }
      setOpen(false);
    }}>
      <Amount label={`Cases of ${item.case_size}`} places={3} value={cases} onChange={setCases} required autoFocus />
      <Amount label="Price of one case, before GST" value={price} onChange={setPrice} hint="Leave empty to keep the rate" />
    </Form></Dialog>, document.body)}
  </>;
}
