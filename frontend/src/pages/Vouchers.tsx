import { useState } from 'react';
import { post } from '../api';
import { voucherCode } from '../cart';
import { rupees } from '../format';
import { printVoucher, usePrinters, type Voucher } from '../printing';
import { Amount, Confirm, Dialog, Form, Loading, MethodPick, Page, Table, Tag, Text, useLoad, useMe } from '../ui';

export function VouchersPage() {
  const { me, can, several } = useMe();
  const [all, setAll] = useState(false);
  const [search, setSearch] = useState('');
  const [selling, setSelling] = useState(false);
  const [cancel, setCancel] = useState<Voucher>();
  const [printers] = usePrinters();
  const { data, error, reload } = useLoad<Voucher[]>(`vouchers?used_up=${all}`);
  const edit = can('billing.vouchers.edit');
  const rows = (data ?? []).filter((row) => `${row.code} ${row.party_name} ${row.number ?? ''}`.toLowerCase().includes(search.trim().toLowerCase()));
  return (
    <Page title="Store credit and gift vouchers" actions={edit && !several && <button className="primary" onClick={() => setSelling(true)}>Sell gift voucher</button>}>
      <p className="quiet">Money the shop still owes to customers who hold these codes. At the counter, choose “Use store credit” and scan the code.</p>
      <div className="filters">
        <input type="search" aria-label="Search" placeholder="Scan a code, or type a name" value={search} onChange={(e) => setSearch(e.target.value)} />
        <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Also used up</label>
      </div>
      {!data ? <Loading error={error} /> : (
        <Table rows={rows} rowKey={(row) => row.id} name="Store credit" total empty="No store credit or vouchers are waiting to be used." columns={[
          { title: 'Code', get: (row) => row.code },
          { title: 'Kind', get: (row) => (row.kind === 'gift' ? 'Gift voucher' : `Credit note ${row.number}`), show: (row) => <>{row.kind === 'gift' ? 'Gift voucher' : `Credit note ${row.number}`} {row.cancelled && <Tag tone="warn">Cancelled</Tag>}</> },
          { title: 'Customer', get: (row) => row.party_name },
          { title: 'Given', get: (row) => row.at, kind: 'day' },
          { title: 'Expires', get: (row) => row.expires, kind: 'day' },
          { title: 'Amount', get: (row) => row.amount, kind: 'money' },
          { title: 'Left', get: (row) => row.balance, kind: 'money' },
          { title: ' ', get: () => '', show: (row) => row.balance > 0 && <>
            <button className="plain link" onClick={() => printVoucher(row, me.business, printers.paper)}>Print</button>
            {edit && row.kind === 'gift' && row.balance === row.amount && <button className="plain link" onClick={() => setCancel(row)}>Cancel</button>}</> },
        ]} />
      )}
      {selling && <Sell onClose={() => setSelling(false)} onSaved={(voucher) => { setSelling(false); reload(); printVoucher(voucher, me.business, printers.paper); }} />}
      {cancel && <Confirm title="Cancel this gift voucher?" text={`Give back ${rupees(cancel.amount)}. The code will stop working.`} label="Cancel voucher"
        onClose={() => setCancel(undefined)} action={async () => { await post(`vouchers/${cancel.code}/cancel`); setCancel(undefined); reload(); }} />}
    </Page>
  );
}

function Sell({ onClose, onSaved }: { onClose: () => void; onSaved: (voucher: Voucher) => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [code] = useState(voucherCode);
  const [amount, setAmount] = useState<number | null>(null);
  const [method, setMethod] = useState('cash');
  const [name, setName] = useState('');
  return (
    <Dialog title="Sell a gift voucher" onClose={onClose}>
      <Form label="Save and print" onCancel={onClose} save={async () => onSaved(await post('vouchers', { id, code, party_name: name, payment: { method, amount } }))}>
        <Amount label="Amount" value={amount} onChange={setAmount} required autoFocus />
        <MethodPick value={method} onChange={setMethod} />
        <Text label="For (optional)" value={name} onChange={setName} maxLength={120} />
        <p className="quiet">No GST is charged on the voucher. It comes on the bill that the voucher pays for.</p>
      </Form>
    </Dialog>
  );
}
