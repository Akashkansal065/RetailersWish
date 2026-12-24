import { useState, type ReactNode } from 'react';
import { request } from './api';
import { downloadCsv } from './format';
import { Dialog, Problem, useAction } from './ui';

interface Checked { new: number; changed: number; errors: { row: number; problem: string }[]; saved: boolean }

/** Checks an Excel or CSV file on the server, shows what it would do, and then saves it. */
export function ImportDialog<T extends Checked>({ what, path, columns, required, found, onClose, onSaved }: {
  what: string; path: string; columns: string[]; required: string; found: (result: T) => ReactNode; onClose: () => void; onSaved: () => void;
}) {
  const [file, setFile] = useState<File>();
  const [result, setResult] = useState<T>();
  const { busy, error, run } = useAction();
  const upload = (save: boolean) => run(async () => {
    const answer = await request<T>('POST', `${path}?save=${save}`, file);
    if (answer.saved) onSaved();
    else setResult(answer);
  });
  return (
    <Dialog title={`Import ${what}`} onClose={onClose}>
      <p>Use an Excel (.xlsx) or CSV file whose first row has these columns. {required}</p>
      <p className="quiet">{columns.join(', ')}</p>
      <button className="plain link" onClick={() => downloadCsv(`${what[0].toUpperCase()}${what.slice(1)} to import.csv`, [columns])}>Save an empty file to fill in</button>
      <input type="file" accept=".xlsx,.csv" aria-label="File" onChange={(event) => { setFile(event.target.files?.[0]); setResult(undefined); }} />
      <Problem text={error} />
      {result && (result.errors.length ? (
        <>
          <Problem text="Nothing was saved. Fix these rows and choose the file again." />
          <ul className="errors">{result.errors.map((one, place) => <li key={place}>Row {one.row}: {one.problem}</li>)}</ul>
        </>
      ) : <p role="status">{result.new} new {what}, and {result.changed} existing {what} to update. {found(result)}</p>)}
      <div className="actions end">
        <button onClick={onClose}>Cancel</button>
        {result && !result.errors.length
          ? <button className="primary" disabled={busy} onClick={() => void upload(true)}>Import {result.new + result.changed} {what}</button>
          : <button className="primary" disabled={busy || !file} onClick={() => void upload(false)}>Check the file</button>}
      </div>
    </Dialog>
  );
}
