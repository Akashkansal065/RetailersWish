import { useState } from 'react';
import { post, remove } from '../api';
import { day, rupees } from '../format';
import { readStatement } from '../statement';
import { Amount, Dialog, Field, Finder, Form, Loading, Page, Pick, Problem, Table, Tag, Text, Tile, useAction, useLoad, useMe } from '../ui';
import { AccountPick } from './Accounts';
import type { Party } from './Parties';

interface BankLine { id: string; day: string; text: string; amount: number; state: 'open' | 'matched' | 'ignored'; suggestions: string[]; rule?: Rule | null }
interface Rule { id: string; words: string; money_in: boolean; account: string; note: string }
interface Entry { id: string; day: string; amount: number; source: string; note: string; number: string }
interface Bank {
  accounts: { code: string; name: string }[]; others: { code: string; name: string; group: string }[];
  in_books: number; in_bank: number; waiting: BankLine[]; done: BankLine[]; entries: Entry[]; rules: Rule[];
}
const GROUPS = {
  receivable: { name: 'Money that was to arrive' }, bank: { name: 'Cash and bank' }, expense: { name: 'Expenses' }, income: { name: 'Other income' },
  capital: { name: "Owner's money" }, loan: { name: 'Loans' }, tax: { name: 'GST' }, fixed: { name: 'Equipment and furniture' }, payable: { name: 'Money to pay' },
};
const about = (one: Entry) => [one.note, one.number].filter(Boolean).join(' ') || 'Entry';

export function BankPage() {
  const { can } = useMe();
  const [account, setAccount] = useState('bank');
  const [open, setOpen] = useState<BankLine>();
  const [told, setTold] = useState('');
  const [showDone, setShowDone] = useState(false);
  const { data, error, reload } = useLoad<Bank>(`bank?account=${account}`);
  const { busy, error: problem, run } = useAction();
  const edit = can('money.bank.edit');
  if (!data) return <Page title="Bank matching"><Loading error={error} /></Page>;
  const nameOf = (code: string) => data.others.find((one) => one.code === code)?.name ?? code;
  const act = (work: () => Promise<unknown>) => void run(async () => { await work(); reload(); });

  async function load(file: File) {
    const { lines, skipped } = readStatement(await file.text());
    if (!lines.length) throw new Error('No money in or out was found in this file');
    const { added, known } = await post<{ added: number; known: number }>('bank/lines', { account, lines });
    const { matched, written } = await post<{ matched: number; written: number }>(`bank/match?account=${account}`);
    setTold(`${added} new lines, ${matched} matched at once.${written ? ` ${written} entered by your rules.` : ''}${known ? ` ${known} were here already.` : ''}${skipped ? ` ${skipped} rows without a date or an amount were left out.` : ''}`);
  }
  return (
    <Page title="Bank matching" actions={edit && <label className="button primary">Add bank statement (CSV)
      <input type="file" accept=".csv,.txt,text/csv" hidden aria-label="Bank statement" onChange={(event) => {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (file) act(() => load(file));
      }} /></label>}>
      {data.accounts.length > 1 && <div className="filters"><Pick label="Bank account" value={account} onChange={setAccount} options={data.accounts.map((one) => [one.code, one.name])} /></div>}
      <p className="quiet">Compares the bank's own statement with the books, so nothing is missed or entered twice.</p>
      <div className="tiles">
        <Tile label="Balance in the books">{rupees(data.in_books)}</Tile>
        <Tile label="Balance the statement should show">{rupees(data.in_bank)}</Tile>
        <Tile label="Statement lines to explain">{data.waiting.length}</Tile>
      </div>
      {edit && data.waiting.some((one) => one.rule) && <div className="bar"><span>Your rules know {data.waiting.filter((one) => one.rule).length} of these lines.</span>
        <button disabled={busy} onClick={() => act(async () => { const { written } = await post<{ written: number }>(`bank/match?account=${account}`); setTold(`${written} entered by your rules.`); })}>Enter them</button></div>}
      {told && <div className="done" role="status">{told}</div>}
      <Problem text={problem} />
      <h2>On the statement, not in the books yet</h2>
      <Table rows={data.waiting} rowKey={(row) => row.id} onRow={edit ? setOpen : undefined} empty="Every line is explained." columns={[
        { title: 'Date', get: (row) => row.day, kind: 'day' },
        { title: 'The bank says', get: (row) => row.text },
        { title: 'Amount', get: (row) => row.amount, kind: 'money' },
        { title: 'Looks like', get: () => '', show: (row) => {
          const found = data.entries.find((one) => one.id === row.suggestions[0]);
          if (!found && row.rule) return <Tag>{nameOf(row.rule.account)}</Tag>;
          return found && edit && <button disabled={busy} onClick={(event) => { event.stopPropagation(); act(() => post(`bank/lines/${row.id}/mark`, { kind: 'matched', entries: [found.id] })); }}>
            Match {about(found)}, {day(found.day)}</button>;
        } },
      ]} />
      {data.rules.length > 0 && <details><summary>Your rules ({data.rules.length})</summary>
        <Table rows={data.rules} rowKey={(row) => row.id} columns={[
          { title: 'Words', get: (row) => row.words }, { title: 'Money', get: (row) => (row.money_in ? 'Came in' : 'Went out') }, { title: 'Is for', get: (row) => nameOf(row.account) }, { title: 'Note', get: (row) => row.note },
          { title: ' ', get: () => '', show: (row) => edit && <button className="plain link" onClick={() => act(() => remove(`bank/rules/${row.id}`))}>Remove</button> },
        ]} /></details>}
      <h2>In the books, not on the statement yet</h2>
      <Table rows={data.entries} rowKey={(row) => row.id} name="Not on the statement" empty="Everything in the books has reached the bank." columns={[
        { title: 'Date', get: (row) => row.day, kind: 'day' }, { title: 'About', get: about }, { title: 'Amount', get: (row) => row.amount, kind: 'money' },
      ]} />
      {data.done.length > 0 && <p><button className="plain link" onClick={() => setShowDone(!showDone)}>{showDone ? 'Hide finished lines' : `Show finished lines (${data.done.length})`}</button></p>}
      {showDone && <Table rows={data.done} rowKey={(row) => row.id} columns={[
        { title: 'Date', get: (row) => row.day, kind: 'day' }, { title: 'The bank says', get: (row) => row.text },
        { title: 'Amount', get: (row) => row.amount, kind: 'money' },
        { title: 'State', get: (row) => row.state, show: (row) => <Tag tone={row.state === 'matched' ? 'good' : ''}>{row.state === 'matched' ? 'Matched' : 'Left out'}</Tag> },
        { title: ' ', get: () => '', show: (row) => edit && <button className="plain link" onClick={() => act(() => post(`bank/lines/${row.id}/mark`, { kind: 'open' }))}>Undo</button> },
      ]} />}
      {open && <Explain line={open} data={data} code={account} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} />}
    </Page>
  );
}

function Explain({ line, data, code, onClose, onSaved }: { line: BankLine; data: Bank; code: string; onClose: () => void; onSaved: () => void }) {
  const { can } = useMe();
  const [id] = useState(() => crypto.randomUUID());
  const [how, setHow] = useState<'new' | 'party' | 'match' | 'ignore'>('new');
  const kind = line.amount > 0 ? 'customer' : 'supplier';
  const parties = useLoad<Party[]>(how === 'party' && can(`${kind}s.list.view`) ? `${kind}s` : null);
  const [party, setParty] = useState<Party>();
  const [account, setAccount] = useState('');
  const [charge, setCharge] = useState<number | null>(null);
  const [note, setNote] = useState('');
  const [always, setAlways] = useState('');
  const [chosen, setChosen] = useState<string[]>(line.suggestions.slice(0, 1));
  const total = data.entries.filter((one) => chosen.includes(one.id)).reduce((all, one) => all + one.amount, 0);
  const same = data.entries.filter((one) => one.amount * line.amount > 0);
  const arriving = line.amount > 0 && ['upi', 'card'].includes(account);
  return (
    <Dialog title={`${rupees(Math.abs(line.amount))} ${line.amount > 0 ? 'came in' : 'went out'}`} onClose={onClose}>
      <p>{day(line.day)}: {line.text || 'The bank gives no details.'}</p>
      <Form onCancel={onClose} label={how === 'ignore' ? 'Leave it out' : 'Save'} save={async () => {
        if (how === 'new') {
          const fee = arriving ? charge ?? 0 : 0;
          await post(`bank/lines/${line.id}/record`, { id, note, lines: [
            { account, amount: -line.amount - fee }, ...(fee ? [{ account: 'bank_charges', amount: fee }] : []),
          ] });
          if (always.trim()) await post('bank/rules', { id: crypto.randomUUID(), words: always, money_in: line.amount > 0, account, note });
        } else if (how === 'party') {
          if (!party) throw new Error(`Choose the ${kind}`);
          await post(`bank/lines/${line.id}/payment`, { id, party_id: party.id, note });
        } else await post(`bank/lines/${line.id}/mark`, how === 'match' ? { kind: 'matched', entries: chosen } : { kind: 'ignored' });
        onSaved();
      }}>
        <Pick label="What is it?" value={how} onChange={(value) => setHow(value as typeof how)} options={[
          ['new', 'Not in the books: enter it now'], ...(code === 'bank' && can(`${kind}s.payments.edit`) ? [['party', kind === 'customer' ? 'A payment from a customer' : 'A payment to a supplier'] as [string, string]] : []), ...(same.length ? [['match', 'Several entries that are in the books'] as [string, string]] : []), ['ignore', 'Leave it out, for example a wrong file']]} />
        {how === 'new' && <>
          <AccountPick label={line.amount > 0 ? 'Where it came from' : 'What it was for'} value={account} onChange={setAccount} accounts={data.others} groups={GROUPS} />
          {arriving && <Amount label="Charges the bank kept" value={charge} onChange={setCharge} hint={`${rupees(line.amount + (charge ?? 0))} of ${account === 'upi' ? 'UPI' : 'card'} payments is settled`} />}
          <Text label="Note" value={note} onChange={setNote} maxLength={300} />
          {!arriving && <Text label="Do the same for lines with these words" value={always} onChange={setAlways} minLength={3} maxLength={100} placeholder="SMS CHARGES" hint="Leave it empty if this is not a rule" />}
        </>}
        {how === 'party' && <>
          {party ? <p><b>{party.name}</b> <button type="button" className="plain link" onClick={() => setParty(undefined)}>Change</button></p>
            : !parties.data ? <Loading error={parties.error} /> : <Finder list={parties.data.filter((one) => one.active)} label={kind === 'customer' ? 'Customer' : 'Supplier'} placeholder="Name or phone" autoFocus onPick={(one) => setParty(one)} />}
          <Text label="Note" value={note} onChange={setNote} maxLength={300} />
        </>}
        {how === 'match' && <>
          <Field label="Choose the entries that make up this amount"><div className="picks">{same.map((one) => (
            <label className="check" key={one.id}><input type="checkbox" checked={chosen.includes(one.id)}
              onChange={(event) => setChosen(event.target.checked ? [...chosen, one.id] : chosen.filter((other) => other !== one.id))} />
              {day(one.day)}, {about(one)}, {rupees(one.amount)}</label>))}</div></Field>
          <p>{rupees(total)} of {rupees(line.amount)}</p>
        </>}
      </Form>
    </Dialog>
  );
}
