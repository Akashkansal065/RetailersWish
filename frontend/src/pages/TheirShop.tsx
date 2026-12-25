// A supplier who uses this app as well: their bills come over by themselves, and orders go there.
import { useState } from 'react';
import { get, post, remove, type Document } from '../api';
import { read, write } from '../device';
import { Confirm, Dialog, Form, Loading, Problem, Table, Tag, Text, useAction, useLoad, useMe } from '../ui';
import { NoteForm, ReturnForm, type Asked } from './Bills';
import type { ReadBill } from './BillPhoto';
import { blank, type Draft } from './Purchases';

interface Note { id: string; kind: 'goods' | 'less' | 'more'; number: string; bill: string; at: string; total: number; entered: boolean }
const KINDS = { goods: 'Goods taken back', less: 'You owe less', more: 'You owe more' };

interface Bill { id: string; number: string; at: string; total: number; entered: boolean }

export function TheirShop({ id, onClose }: { id: string; onClose: () => void }) {
  const { me, can } = useMe();
  const { data, error, reload } = useLoad<{ linked: boolean; name: string; bills: Bill[] }>(can('purchases.bills.edit') ? `suppliers/${id}/bills` : null);
  const notes = useLoad<Note[]>(data?.linked ? `suppliers/${id}/notes` : null);
  const [entering, setEntering] = useState<{ asked: Asked & { kind: Note['kind'] }; doc: Document }>();
  const [link, setLink] = useState('');
  const [again, setAgain] = useState(false); // Connect anew, such as after the old link stopped.
  const [replacing, setReplacing] = useState<Bill>();
  const { error: problem, run } = useAction();
  const key = `purchase:${me.business_id}`;
  async function take(bill: Bill, sure = false) {
    if (!sure && (await read<Draft>(key))?.lines.length) return setReplacing(bill);
    await write(key, { ...blank(), bill: await get<ReadBill>(`suppliers/${id}/bills/${bill.id}`) } satisfies Draft);
    location.hash = '#/new-purchase';
  }
  async function enter(note: Note) {
    const asked = await get<Asked & { kind: Note['kind']; purchase_id: string }>(`suppliers/${id}/notes/${note.id}`);
    setEntering({ asked, doc: await get<Document>(`purchases/${asked.purchase_id}`) });
  }
  const entered = { onClose: () => setEntering(undefined), onSaved: () => { setEntering(undefined); notes.reload(); } };
  const connecting = can('suppliers.list.edit') && (again || !can('purchases.bills.edit') || (data ? !data.linked : Boolean(error)));
  return <Dialog title="Their shop in this app" onClose={onClose} wide>
    {!data && can('purchases.bills.edit') && <Loading error={error} />}
    {data?.linked && <>
      <p>Connected with <b>{data.name}</b>. Their bills of the last 120 days:</p>
      <Table rows={data.bills} rowKey={(row) => row.id} empty="No bills yet." columns={[
        { title: 'Bill', get: (row) => row.number }, { title: 'Date', get: (row) => row.at, kind: 'day' }, { title: 'Total', get: (row) => row.total, kind: 'money' },
        { title: ' ', get: () => '', show: (row) => (row.entered ? <Tag tone="good">Entered</Tag> : <button className="plain link" onClick={() => void run(() => take(row))}>Enter it</button>) },
      ]} />
      {Boolean(notes.data?.length) && <><h3>Their credit and debit notes</h3><Table rows={notes.data!} rowKey={(row) => row.id} columns={[
        { title: 'Note', get: (row) => row.number }, { title: 'Bill', get: (row) => row.bill }, { title: 'Kind', get: (row) => KINDS[row.kind] }, { title: 'Date', get: (row) => row.at, kind: 'day' },
        { title: 'Total', get: (row) => row.total, kind: 'money' },
        { title: ' ', get: () => '', show: (row) => (row.entered ? <Tag tone="good">Entered</Tag> : <button className="plain link" onClick={() => void run(() => enter(row))}>Enter it</button>) },
      ]} /></>}
      {can('suppliers.list.edit') && !again && <div className="actions"><button onClick={() => setAgain(true)}>Use another link</button>
        <button onClick={() => void run(async () => { await remove(`suppliers/${id}/link`); reload(); })}>Disconnect</button></div>}
    </>}
    <Problem text={problem} />
    {connecting && <Form label="Connect" save={async () => { await post(`suppliers/${id}/link`, { link }); setLink(''); setAgain(false); reload(); }}>
      <p>If this supplier uses RetailersWish too, ask them to open your account under “Customers” and press “Send account on WhatsApp”. Paste the link here. Then you can enter their bills without typing and send them your purchase orders.</p>
      <Text label="Link that the supplier sent" value={link} onChange={setLink} required maxLength={300} />
    </Form>}
    {entering && (entering.asked.kind === 'goods' ? <ReturnForm {...entering} {...entered} /> : <NoteForm {...entering} {...entered} />)}
    {replacing && <Confirm title="Replace the unfinished supplier bill?" text="A supplier bill was started on this device and not saved. It will be cleared." label="Replace it"
      onClose={() => setReplacing(undefined)} action={() => take(replacing, true)} />}
  </Dialog>;
}
