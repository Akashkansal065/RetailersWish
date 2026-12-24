// Fills in a supplier bill from a photo or a PDF. A person checks everything before it is saved.
import { useRef, useState } from 'react';
import { post, type Item } from '../api';
import { rupees } from '../format';
import { shrink } from '../photo';
import { Dialog, Finder, Loading, Problem, useAction, useLoad } from '../ui';
import { AssistantSwitch, type AssistantState } from './Assistant';

export interface ReadLine { item_id: string | null; name: string; hsn: string; qty: number | null; free: number | null; price: number | null; discount: number | null; gst_bp: number; mrp: number | null; batch: string; expires: string | null }
export interface ReadBill {
  supplier: { id: string; name: string; gstin: string | null } | null; supplier_name: string; supplier_gstin: string; number: string; day: string | null;
  interstate: boolean; total: number | null; lines: ReadLine[]; unsure: string[];
}

export function PhotoButton({ onRead }: { onRead: (bill: ReadBill) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  return <><button type="button" onClick={() => setOpen(true)}>Read from a photo or PDF</button>
    {open && <Dialog title="Read a supplier bill" onClose={() => setOpen(false)}><Reader input={input} onRead={(bill) => { setOpen(false); onRead(bill); }} /></Dialog>}</>;
}

function Reader({ input, onRead }: { input: React.RefObject<HTMLInputElement | null>; onRead: (bill: ReadBill) => void }) {
  const { data, error, reload } = useLoad<AssistantState>('assistant');
  const { busy, error: problem, run } = useAction();
  if (!data) return <Loading error={error} />;
  if (!data.on || !data.ready) return <AssistantSwitch state={data} onChanged={reload} />;
  return <>
    <p>Take the photo from straight above, in good light, with the whole bill in it. Or choose the PDF that the supplier sent.</p>
    <button className="primary" disabled={busy} onClick={() => input.current!.click()}>{busy ? 'Reading…' : 'Choose a photo or PDF'}</button>
    {busy && <p className="quiet" role="status">Reading the bill. This can take a minute for a long one.</p>}
    <input ref={input} type="file" accept="image/*,application/pdf" hidden aria-label="Photo or PDF of the bill" onChange={(event) => {
      const file = event.target.files?.[0];
      event.target.value = '';
      if (file) void run(async () => onRead(await post<ReadBill>('purchases/read', file.type === 'application/pdf' ? file : await shrink(file, 2200, 5_000_000))));
    }} />
    <Problem text={problem} />
    <p className="quiet">This replaces what is in the form now. Nothing is saved until you have checked it and press “Save purchase”.</p>
  </>;
}

/** Lines that fit no item for sure. The person who knows the goods decides. */
export function Unmatched({ lines, items, onPick, onNew, onDrop }: {
  lines: ReadLine[]; items: Item[]; onPick: (line: ReadLine, item: Item) => void; onNew?: (line: ReadLine) => void; onDrop: (line: ReadLine) => void;
}) {
  if (!lines.length) return null;
  return <div className="card"><h2>Which items are these?</h2><p className="quiet">These lines of the bill fit no item for sure. Choose the item for each.</p>
    <ul className="plain-list unmatched">{lines.map((line, place) => <li key={`${line.name}${place}`}>
      <span><b>{line.name}</b><small className="block">{line.qty != null && `${line.qty / 1000} × `}{rupees(line.price)}{line.mrp != null && `, MRP ${rupees(line.mrp)}`}</small></span>
      <Finder list={items} label={`Item for ${line.name}`} placeholder="Scan or type the item" onPick={(item) => onPick(line, item)} />
      {onNew && <button type="button" onClick={() => onNew(line)}>New item</button>}
      <button type="button" className="plain" aria-label={`Leave out ${line.name}`} onClick={() => onDrop(line)}>✕</button></li>)}</ul></div>;
}
