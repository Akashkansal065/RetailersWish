import { useEffect, useState } from 'react';
import { post } from '../api';
import { when } from '../format';
import { Dialog, Form, Loading, Page, Problem, storeColumn, Table, Tag, Text, useAction, useLoad, useMe } from '../ui';

interface Row {
  id: string; kind: string; text: string; note: string; at: string; by: string; own: boolean; store: string;
  state: 'waiting' | 'approved' | 'refused' | 'withdrawn' | 'expired' | 'used'; answered_by: string | null; answered_at: string | null; answer: string;
}
const STATES: Record<Row['state'], [string, 'warn' | 'good' | '']> = {
  waiting: ['Waiting', 'warn'], approved: ['Approved, not used yet', 'good'], used: ['Approved', 'good'], refused: ['Refused', 'warn'],
  withdrawn: ['Taken back', ''], expired: ['Too old', ''],
};

export function ApprovalsPage() {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<Row[]>('approvals');
  const [refusing, setRefusing] = useState<Row>();
  const { busy, error: problem, run } = useAction();
  useEffect(() => {
    const timer = setInterval(() => { if (!document.hidden) reload(); }, 10_000);
    return () => clearInterval(timer);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const waiting = (data ?? []).filter((row) => row.state === 'waiting');
  const answered = (data ?? []).filter((row) => row.state !== 'waiting');
  const answer = async (row: Row, approve: boolean, note = '') => { await post(`approvals/${row.id}/decide`, { approve, note }); reload(); };
  return (
    <Page title="Approvals">
      <p className="quiet">People ask here for what is above a limit. The limits are under “Business details”. A request, and a yes, last 24 hours.</p>
      <Problem text={problem} />
      {!data ? <Loading error={error} /> : <>
        {!waiting.length && <p className="quiet empty">Nobody is waiting for an answer.</p>}
        {waiting.map((row) => (
          <div className="card request" key={row.id}>
            <div><b>{row.text}</b><small className="block">{row.by}, {when(row.at)}{me.stores.length > 1 && row.store && `, ${row.store}`}</small>{row.note && <p>“{row.note}”</p>}</div>
            {can('approvals.requests.edit') && !row.own && <div className="actions">
              <button disabled={busy} onClick={() => setRefusing(row)}>Refuse</button>
              <button className="primary" disabled={busy} onClick={() => void run(() => answer(row, true))}>Approve</button></div>}
          </div>
        ))}
        <h2>Answered</h2>
        <Table rows={answered} rowKey={(row) => row.id} name="Approvals" empty="Nothing yet." columns={[
          { title: 'Asked', get: (row) => row.at, kind: 'time' },
          { title: 'Who', get: (row) => row.by },
          { title: 'What', get: (row) => row.text, show: (row) => <>{row.text}{row.note && <small className="block">{row.note}</small>}</> },
          ...(me.stores.length > 1 ? [storeColumn] : []),
          { title: 'Answer', get: (row) => STATES[row.state][0], show: (row) => <><Tag tone={STATES[row.state][1]}>{STATES[row.state][0]}</Tag>{row.answer && <small className="block">{row.answer}</small>}</> },
          { title: 'By', get: (row) => (row.state === 'withdrawn' ? '' : row.answered_by) },
        ]} />
      </>}
      {refusing && <Dialog title="Refuse this request?" onClose={() => setRefusing(undefined)}><Refuse row={refusing} onClose={() => setRefusing(undefined)}
        onSave={async (note) => { await answer(refusing, false, note); setRefusing(undefined); }} /></Dialog>}
    </Page>
  );
}

function Refuse({ row, onSave, onClose }: { row: Row; onSave: (note: string) => Promise<unknown>; onClose: () => void }) {
  const [note, setNote] = useState('');
  return (
    <Form label="Refuse" danger onCancel={onClose} save={() => onSave(note)}>
      <p>{row.text}</p>
      <Text label={`Message for ${row.by}`} value={note} onChange={setNote} maxLength={300} autoFocus />
    </Form>
  );
}
