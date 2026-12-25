// Shared building blocks for every screen.
import { createContext, useContext, useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { get, type Me, type StoreName } from './api';
import { CameraButton } from './camera';
import { AskApproval, askingFor, type Asking } from './approval';
import { day, downloadCsv, isoDay, METHODS, ofTablets, parseDecimal, percent, plain, quantity, rupees, tablets, when } from './format';

// ---- Who is signed in ----

/** The store that the screens are about, or null for all of them together. */
export const MeContext = createContext<{ me: Me; store: StoreName | null }>(null!);
export function useMe() {
  const { me, store } = useContext(MeContext);
  return { me, store, several: !store, can: (permission: string) => me.permissions.includes(permission) };
}

// ---- Loading and saving ----

export function useLoad<T>(path: string | null) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>();
  const [round, setRound] = useState(0);
  useEffect(() => {
    if (!path) return;
    let current = true;
    get<T>(path).then(
      (data) => current && setState({ path, data }),
      (error) => current && setState({ path, error: error.message }),
    );
    return () => { current = false; };
  }, [path, round]);
  // Never show the answer to an earlier question.
  const fresh = state && state.path === path ? state : undefined;
  return { data: fresh?.data, error: fresh?.error, reload: () => setRound((n) => n + 1) };
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [stopped, setStopped] = useState<{ asking: Asking; again: () => Promise<unknown> }>();
  const running = useRef(false);
  async function run(work: () => Promise<unknown>) {
    if (running.current) return; // A double click must not save twice.
    running.current = true;
    setBusy(true);
    setError('');
    try {
      await work();
    } catch (problem) {
      const asking = askingFor(problem);
      if (asking) setStopped({ asking, again: work });
      setError((problem as Error).message);
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  /** Shown when the work needs a second person's yes. After that it runs again, unchanged. */
  const approval = stopped && <AskApproval asking={stopped.asking} onClose={() => setStopped(undefined)}
    onApproved={() => { setStopped(undefined); return run(stopped.again); }} />;
  return { busy, error, run, approval };
}

export const Problem = ({ text }: { text?: string }) =>
  text ? <p className="problem" role="alert">{text}</p> : null;

export function Loading({ error }: { error?: string }) {
  return error ? <Problem text={error} /> : <p className="quiet">Loading…</p>;
}

// ---- Page and dialog ----

export function Page({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <>
      <header className="page-head"><h1>{title}</h1><div className="actions">{actions}</div></header>
      {children}
    </>
  );
}

export function Dialog({ title, onClose, wide, children }: {
  title: string; onClose: () => void; wide?: boolean; children: ReactNode;
}) {
  const box = useRef<HTMLDialogElement>(null);
  const [ready, setReady] = useState(false);
  useLayoutEffect(() => {
    if (!box.current!.open) box.current!.showModal();
    setReady(true); // Only now can autoFocus inside work. Otherwise the ✕ button has the focus.
  }, []);
  return (
    <dialog ref={box} className={wide ? 'wide' : ''} aria-label={title}
      onCancel={(event) => { if (event.target === box.current) { event.preventDefault(); onClose(); } }}>
      <header><h2>{title}</h2><button type="button" className="plain" onClick={onClose} aria-label="Close">✕</button></header>
      {ready && children}
    </dialog>
  );
}

/** A form that shows its own error and cannot be sent twice. */
export function Form({ save, label = 'Save', children, onCancel, danger, disabled = false }: {
  save: () => Promise<unknown>; label?: string; children: ReactNode; onCancel?: () => void; danger?: boolean; disabled?: boolean;
}) {
  const { busy, error, run, approval } = useAction();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    event.stopPropagation();
    void run(save);
  };
  return (
    <>
      <form onSubmit={submit} className="form">
        {children}
        <Problem text={error} />
        <div className="actions end">
          {onCancel && <button type="button" onClick={onCancel}>Cancel</button>}
          <button className={danger ? 'danger' : 'primary'} disabled={busy || disabled}>{busy ? 'Saving…' : label}</button>
        </div>
      </form>
      {approval}
    </>
  );
}

export function Confirm({ title, text, label, action, onClose }: {
  title: string; text: string; label: string; action: () => Promise<unknown>; onClose: () => void;
}) {
  return (
    <Dialog title={title} onClose={onClose}>
      <Form save={action} label={label} onCancel={onClose} danger><p>{text}</p></Form>
    </Dialog>
  );
}

// ---- Inputs ----

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

export function Text({ label, value, onChange, hint, ...rest }: {
  label: string; value: string; onChange: (value: string) => void; hint?: ReactNode;
} & Omit<React.InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange'>) {
  return (
    <Field label={label} hint={hint}>
      <input {...rest} value={value} onChange={(event) => onChange(event.target.value)} />
    </Field>
  );
}

/** Tells a scan from typing: a scanner sends its keys far faster than fingers do. */
export function useTyping() {
  const state = useRef({ at: 0, byHand: '', length: 0 });
  return {
    changed(text: string) {
      const now = performance.now();
      if (text.length > state.current.length + 1) state.current.byHand = text; // pasted
      else if (now - state.current.at > 50) state.current.byHand = text.slice(0, -1);
      state.current.at = now;
      state.current.length = text.length;
    },
    scanned(text: string): { typed: string; code: string } | null {
      const { byHand } = state.current;
      const code = text.slice(byHand.length).trim();
      if (code.length >= 4) return { typed: byHand, code };
      // A slow scanner. Nobody types a quantity or an amount this long.
      return text.trim().length >= 8 ? { typed: '', code: text.trim() } : null;
    },
  };
}

/**
 * Shows rupees or quantities as people write them, and hands back whole paise or thousandths.
 *
 * With onEnter, a scan that lands in this box while the cursor is still here does not become
 * a huge number: onEnter gets the scanned code instead. It gets nothing for an ordinary Enter.
 */
export function NumberInput({ value, onChange, places, onEnter, ...rest }: {
  value: number | null; onChange: (value: number | null) => void; places: number;
  onEnter?: (scanned?: string) => void;
} & Omit<React.InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange'>) {
  const [text, setText] = useState(plain(value, places));
  const [known, setKnown] = useState(value);
  const before = useRef(value);
  const typing = useTyping();
  if (value !== known) { // Changed from outside, not by typing here.
    setKnown(value);
    setText(plain(value, places));
  }
  return (
    <input {...rest} inputMode="decimal" className={`number ${rest.className ?? ''}`} value={text}
      onFocus={(event) => { before.current = value; if (onEnter) event.target.select(); }}
      onKeyDown={onEnter && ((event) => {
        if (event.key !== 'Enter') return;
        event.preventDefault();
        const scan = typing.scanned(event.currentTarget.value);
        if (scan) {
          const kept = parseDecimal(scan.typed, places) ?? before.current; // "5" typed just before the scan
          event.currentTarget.setCustomValidity('');
          setText(plain(kept, places));
          setKnown(kept);
          onChange(kept);
        }
        onEnter(scan?.code);
      })}
      onChange={(event) => {
        const typed = event.target.value;
        typing.changed(typed);
        const parsed = parseDecimal(typed, places);
        event.target.setCustomValidity(
          typed.trim() && parsed === null ? `Enter a number with up to ${places} decimal places` : '');
        setText(typed);
        setKnown(parsed);
        onChange(parsed);
      }} />
  );
}

/** One box for most goods. Medicines have two: whole strips, and loose tablets. */
export function QtyInput({ pack = 1, value, onChange, label, ...rest }: {
  pack?: number; value: number | null; onChange: (value: number | null) => void; label: string;
  onEnter?: (scanned?: string) => void; autoFocus?: boolean; required?: boolean;
}) {
  if (pack <= 1) return <NumberInput {...rest} places={3} aria-label={label} value={value} onChange={onChange} />;
  const count = tablets(value ?? 0, pack);
  const set = (whole: number | null, loose: number | null) => onChange(ofTablets((whole ?? 0) * pack + (loose ?? 0), pack) || null);
  const whole = Math.floor(count / pack) || null, loose = count % pack || null;
  return (
    <span className="strips">
      <NumberInput {...rest} places={0} aria-label={label} placeholder="Strips" value={whole} required={rest.required && !loose} onChange={(next) => set(next, loose)} />
      <span>+</span>
      <NumberInput places={0} aria-label={`Loose: ${label}`} placeholder="Loose" title={`${pack} in a strip`} value={loose} onEnter={rest.onEnter} onChange={(next) => set(whole, next)} />
    </span>
  );
}

export function Amount({ label, value, onChange, hint, places = 2, ...rest }: {
  label: string; value: number | null; onChange: (value: number | null) => void; hint?: ReactNode; places?: number;
} & Omit<React.InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange'>) {
  return (
    <Field label={label} hint={hint}>
      <NumberInput {...rest} places={places} value={value} onChange={onChange} />
    </Field>
  );
}

export function Pick({ label, value, onChange, options, ...rest }: {
  label: string; value: string; onChange: (value: string) => void; options: [string, string][];
} & Omit<React.SelectHTMLAttributes<HTMLSelectElement>, 'value' | 'onChange'>) {
  return (
    <Field label={label}>
      <select {...rest} value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>
    </Field>
  );
}

export const MethodPick = ({ value, onChange, label = 'Paid by' }: {
  value: string; onChange: (value: string) => void; label?: string;
}) => <Pick label={label} value={value} onChange={onChange} options={MONEY} />;
/** Which bank account, for a shop that has more than one. */
export function BankPick({ method, value, onChange }: { method: string; value: string; onChange: (value: string) => void }) {
  const { me } = useMe();
  if (method === 'cash' || !me.banks?.length) return null;
  return <Pick label="Bank account" value={value} onChange={onChange} options={[['', 'Main bank account'], ...me.banks.map((one): [string, string] => [one.id, one.name])]} />;
}
/** Real money, unlike store credit. */
export const MONEY = Object.entries(METHODS).filter(([method]) => method !== 'credit' && method !== 'points');

export interface Period { start: string; end: string }
export const today = (): Period => ({ start: isoDay(), end: isoDay() });
export const thisMonth = (): Period => ({ start: `${isoDay().slice(0, 7)}-01`, end: isoDay() });
export function lastMonth(): Period {
  const end = new Date(`${thisMonth().start}T00:00:00Z`);
  end.setUTCDate(0);
  const last = end.toISOString().slice(0, 10);
  return { start: `${last.slice(0, 7)}-01`, end: last };
}
export const query = (period: Period) => `start=${period.start}&end=${period.end}`;

export function PeriodPick({ value, onChange }: { value: Period; onChange: (value: Period) => void }) {
  const presets: [string, () => Period][] = [['Today', today], ['This month', thisMonth], ['Last month', lastMonth]];
  const set = (part: Partial<Period>) => {
    const next = { ...value, ...part };
    if (!next.start || !next.end) return;
    if (next.start > next.end) next[part.start ? 'end' : 'start'] = part.start ?? part.end!;
    onChange(next);
  };
  return (
    <div className="period">
      <div className="segments">
        {presets.map(([label, make]) => (
          <button key={label} type="button" aria-pressed={query(make()) === query(value)}
            onClick={() => onChange(make())}>{label}</button>
        ))}
      </div>
      <input type="date" aria-label="From" value={value.start} onChange={(e) => set({ start: e.target.value })} />
      <span>to</span>
      <input type="date" aria-label="To" value={value.end} onChange={(e) => set({ end: e.target.value })} />
    </div>
  );
}

// ---- Search with a scanner ----

interface Findable { id: string; name: string; barcode?: string | null; barcodes?: { code: string; qty: number }[]; phone?: string; price?: number; salt?: string; rack?: string }

/** The item with exactly this barcode, and how many one scan stands for, such as 12 for a case. */
export function byCode<T extends Pick<Findable, 'barcode' | 'barcodes'>>(list: T[], code: string): [T, number] | undefined {
  const first = list.find((one) => one.barcode === code);
  if (first) return [first, 1000];
  for (const one of list) {
    const other = one.barcodes?.find((each) => each.code === code);
    if (other) return [one, other.qty];
  }
}

export function matches<T extends Findable>(list: T[], text: string): T[] {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  return list.filter((one) => {
    const all = `${one.name} ${one.barcode ?? ''} ${one.phone ?? ''} ${one.salt ?? ''}`.toLowerCase();
    return words.every((word) => all.includes(word));
  });
}

/**
 * One box for typing or scanning. A barcode scanner types the code and presses
 * Enter, so Enter first looks for an exact barcode, then takes the marked result.
 */
export function Finder<T extends Findable>({ list, onPick, onUnknown, placeholder, label, inputRef, autoFocus }: {
  list: T[]; onPick: (one: T, qty: number) => void; onUnknown?: (text: string) => boolean | void; placeholder: string;
  label: string; inputRef?: React.RefObject<HTMLInputElement | null>; autoFocus?: boolean;
}) {
  const [text, setText] = useState('');
  const [marked, setMarked] = useState(0);
  const [missing, setMissing] = useState('');
  const listId = useId();
  const found = matches(list, text).slice(0, 8);
  const pick = (one: T, qty = 1000) => { setText(''); setMarked(0); setMissing(''); onPick(one, qty); };
  const enter = (typed: string) => {
    if (!typed) return;
    const exact = byCode(list, typed);
    if (exact) return pick(...exact);
    // A scanned code that is not known must never pick some other item.
    const looksScanned = /^\d{8,}$/.test(typed);
    const one = (looksScanned && !found[marked]?.phone ? undefined : found[marked]);
    if (one) return pick(one);
    setText('');
    if (!onUnknown?.(typed)) setMissing(typed); // True means that it was something else we know.
  };
  return (
    <div className="finder">
      <input ref={inputRef} type="search" autoComplete="off" autoFocus={autoFocus} aria-label={label} role="combobox"
        aria-expanded={found.length > 0} aria-controls={listId} placeholder={placeholder} value={text}
        onChange={(event) => { setText(event.target.value); setMarked(0); setMissing(''); }}
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            event.preventDefault(); // Never submits a form around it.
            enter(event.currentTarget.value.trim());
          } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            const step = event.key === 'ArrowDown' ? 1 : -1;
            setMarked((marked + step + found.length) % (found.length || 1));
          } else if (event.key === 'Escape' && text) {
            event.preventDefault();
            setText('');
          }
        }} />
      {list.some((one) => 'barcode' in one) && <CameraButton onCode={enter} />}
      {found.length > 0 && (
        <ul id={listId} role="listbox">
          {found.map((one, place) => (
            <li key={one.id} role="option" aria-selected={place === marked}
              onMouseDown={(event) => { event.preventDefault(); pick(one); }}>
              <span>{one.name}</span>
              <small>{[one.salt, one.rack && `Rack ${one.rack}`, one.barcode, one.phone, one.price != null ? rupees(one.price) : ''].filter(Boolean).join(' · ')}</small>
            </li>
          ))}
        </ul>
      )}
      {missing && <p className="problem" role="alert">Nothing found for “{missing}”</p>}
    </div>
  );
}

// ---- Tables ----

export interface Column<T> {
  title: string;
  /** The raw value, which is also what the CSV file gets. */
  get: (row: T) => string | number | null | undefined;
  kind?: 'money' | 'qty' | 'rate' | 'count' | 'time' | 'day';
  show?: (row: T) => ReactNode;
}

/** For lists that show all stores together. */
export const storeColumn = { title: 'Store', get: (row: { store: string }) => row.store };

const FORMATS: Record<string, (value: never) => string> = {
  money: rupees, qty: quantity, rate: percent, count: (n: number) => n.toLocaleString('en-IN'), time: when, day,
};
const DIVIDE: Record<string, number> = { money: 100, qty: 1000, rate: 100 };
const isNumber = (kind?: string) => kind && !['time', 'day'].includes(kind);

export function exportTable<T>(name: string, columns: Column<T>[], rows: T[]) {
  downloadCsv(`${name}.csv`, [columns.map((column) => column.title), ...rows.map((row) => columns.map((column) => {
    const value = column.get(row);
    if (column.kind === 'time' && typeof value === 'string') return when(value);
    return typeof value === 'number' ? value / (DIVIDE[column.kind ?? ''] ?? 1) : value;
  }))]);
}

export function Table<T>({ columns, rows, rowKey, onRow, name, empty = 'Nothing here yet.', total }: {
  columns: Column<T>[]; rows: T[]; rowKey: (row: T, place: number) => string; onRow?: (row: T) => void;
  /** Gives the table a "Save as CSV" button with this file name. */
  name?: string; empty?: string;
  /** Adds up the money columns in a last row. */
  total?: boolean;
}) {
  const LIMIT = 300; // Drawing thousands of rows makes a small shop computer crawl.
  if (!rows.length) return <p className="quiet empty">{empty}</p>;
  const cell = (row: T, column: Column<T>) => {
    if (column.show) return column.show(row);
    const value = column.get(row);
    if (value == null || value === '') return '';
    return column.kind ? FORMATS[column.kind](value as never) : value;
  };
  return (
    <>
      {name && <div className="table-tools"><button type="button" onClick={() => exportTable(name, columns, rows)}>Save as CSV</button></div>}
      <div className="table-box">
        <table>
          <thead><tr>{columns.map((c) => <th key={c.title} className={isNumber(c.kind) ? 'number' : ''}>{c.title}</th>)}</tr></thead>
          <tbody>
            {rows.slice(0, LIMIT).map((row, place) => (
              <tr key={rowKey(row, place)} className={onRow ? 'link' : ''} onClick={onRow && (() => onRow(row))}>
                {columns.map((column, index) => (
                  <td key={column.title} className={isNumber(column.kind) ? 'number' : column.kind ? 'when' : ''}>
                    {onRow && index === 0
                      ? <button type="button" className="plain link" onClick={(e) => { e.stopPropagation(); onRow(row); }}>{cell(row, column)}</button>
                      : cell(row, column)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {total && (
            <tfoot><tr>{columns.map((column, index) => (
              <td key={column.title} className={isNumber(column.kind) ? 'number' : ''}>
                {index === 0 ? 'Total' : column.kind === 'money'
                  ? rupees(rows.reduce((all, row) => all + Number(column.get(row) ?? 0), 0)) : ''}
              </td>
            ))}</tr></tfoot>
          )}
        </table>
      </div>
      {rows.length > LIMIT && <p className="quiet">Showing {LIMIT} of {rows.length.toLocaleString('en-IN')}. Search to find the rest.</p>}
    </>
  );
}

export const Tile = ({ label, children, href }: { label: string; children: ReactNode; href?: string }) => {
  const inside = <><span>{label}</span><strong>{children}</strong></>;
  return href ? <a className="tile" href={href}>{inside}</a> : <div className="tile">{inside}</div>;
};

export const Tag = ({ children, tone = '' }: { children: ReactNode; tone?: 'warn' | 'good' | '' }) =>
  <span className={`tag ${tone}`}>{children}</span>;
