import { useState } from 'react';
import { post, remove } from '../api';
import { day, when } from '../format';
import { Confirm, Dialog, Field, Form, Loading, Page, Table, Tag, Text, Tile, useAction, useLoad, useMe, Problem } from '../ui';
import { details, whatChanged, type Change } from './Settings';

/** "Chrome on Windows" from the long text that a browser sends about itself. */
export function deviceName(agent: string): string {
  const browser = /Edg\//.test(agent) ? 'Edge' : /OPR\//.test(agent) ? 'Opera' : /SamsungBrowser/.test(agent) ? 'Samsung Internet' : /Firefox\//.test(agent) ? 'Firefox'
    : /Chrome\//.test(agent) ? 'Chrome' : /Safari\//.test(agent) ? 'Safari' : '';
  const system = /Android/.test(agent) ? 'Android' : /iPhone|iPad/.test(agent) ? 'iPhone or iPad' : /Windows/.test(agent) ? 'Windows' : /Mac OS/.test(agent) ? 'Mac' : /Linux/.test(agent) ? 'Linux' : '';
  return [browser, system].filter(Boolean).join(' on ') || 'Unknown device';
}

// ---- Overview ----

interface Person { id: string; name: string; active: boolean }
interface Device { id: string; name: string; created_at: string; last_seen: string; ip: string; device: string; mine: boolean }
export interface SignIn { id: number; at: string; ok: boolean; ip: string; device: string; name: string; how: string }
interface Question { id: string; number: number; subject: string; state: State; created_at: string; changed_at: string; by: string }
type State = 'open' | 'answered' | 'closed';

export function AdminPage() {
  const { me, can } = useMe();
  const people = useLoad<Person[]>(can('staff.people.view') ? 'users' : null);
  const devices = useLoad<Device[]>(can('staff.signins.view') ? 'sessions' : null);
  const signIns = useLoad<SignIn[]>(can('staff.signins.view') ? 'sign-ins' : null);
  const changes = useLoad<Change[]>(can('history.changes.view') ? 'changes?limit=8' : null);
  const questions = useLoad<Question[]>('help');
  const plan = me.subscription;
  const yesterday = Date.now() - 86_400_000;
  const wrong = signIns.data?.filter((one) => !one.ok && Date.parse(one.at) > yesterday).length;
  const answered = questions.data?.filter((one) => one.state === 'answered').length ?? 0;
  return (
    <Page title="Shop admin">
      <div className="tiles">
        {can('subscription.plan.view') && <Tile label="Plan" href="#/subscription">{plan.plan}<small>{plan.ends_on ? `${plan.trial ? 'Free trial' : 'Paid'} until ${day(plan.ends_on)}` : 'No end'}</small></Tile>}
        {people.data && <Tile label="People who can sign in" href="#/staff">{people.data.filter((one) => one.active).length}</Tile>}
        {devices.data && <Tile label="Devices signed in" href="#/sign-ins">{devices.data.length}</Tile>}
        {wrong !== undefined && <Tile label="Wrong passwords, last 24 hours" href="#/sign-ins">{wrong}</Tile>}
        {answered > 0 && <Tile label="Answers from support" href="#/help">{answered}</Tile>}
      </div>
      <div className="actions">
        {can('staff.people.edit') && <a className="button" href="#/staff">Add or change staff</a>}
        {can('staff.roles.view') && <a className="button" href="#/roles">What each role may do</a>}
        {can('business.details.edit') && <a className="button" href="#/business">GST and bill details</a>}
        <a className="button" href="#/help">Ask support</a>
      </div>
      {changes.data && <><h2>Latest changes</h2>
        <Table rows={changes.data} rowKey={(row) => String(row.id)} columns={[
          { title: 'Time', get: (row) => row.at, kind: 'time' }, { title: 'By', get: (row) => row.by },
          { title: 'What', get: whatChanged }, { title: 'Details', get: details },
        ]} /><p><a href="#/history">See all changes</a></p></>}
    </Page>
  );
}

// ---- Sign-ins ----

export function SignInsPage() {
  const { can } = useMe();
  const devices = useLoad<Device[]>('sessions');
  const latest = useLoad<SignIn[]>('sign-ins');
  const [ending, setEnding] = useState<Device>();
  const edit = can('staff.signins.edit');
  return (
    <Page title="Sign-ins and devices">
      <h2>Signed in now</h2>
      {!devices.data ? <Loading error={devices.error} /> : <Table rows={devices.data} rowKey={(row) => row.id} columns={[
        { title: 'Person', get: (row) => row.name, show: (row) => <>{row.name} {row.mine && <Tag tone="good">This device</Tag>}</> },
        { title: 'Device', get: (row) => deviceName(row.device) },
        { title: 'Internet address', get: (row) => row.ip },
        { title: 'Signed in', get: (row) => row.created_at, kind: 'time' },
        { title: 'Last here', get: (row) => row.last_seen, kind: 'time' },
        ...(edit ? [{ title: '', get: () => '', show: (row: Device) => !row.mine && <button onClick={() => setEnding(row)}>Sign out</button> }] : []),
      ]} />}
      <h2>Latest sign-ins</h2>
      {!latest.data ? <Loading error={latest.error} /> : <SignInTable rows={latest.data} />}
      {ending && <Confirm title={`Sign ${ending.name} out?`} label="Sign out" onClose={() => setEnding(undefined)}
        text="Bills that this device has not sent yet stay on it, and are sent after the next sign-in there."
        action={async () => { await remove(`sessions/${ending.id}`); setEnding(undefined); devices.reload(); }} />}
    </Page>
  );
}

const HOW: Record<string, string> = { password: 'Password', email: 'Code by email', phone: 'Code by SMS', google: 'Google' };

export function SignInTable<T extends SignIn>({ rows, shop }: { rows: T[]; shop?: (row: T) => string }) {
  return <Table rows={rows} rowKey={(row) => String(row.id)} name="Sign-ins" columns={[
    { title: 'Time', get: (row) => row.at, kind: 'time' },
    ...(shop ? [{ title: 'Shop', get: shop }] : []),
    { title: 'Person', get: (row) => row.name },
    { title: 'Result', get: (row) => (row.ok ? 'Signed in' : 'Refused'), show: (row) => (row.ok ? 'Signed in' : <Tag tone="warn">Refused</Tag>) },
    { title: 'With', get: (row) => HOW[row.how] },
    { title: 'Device', get: (row) => deviceName(row.device) },
    { title: 'Internet address', get: (row) => row.ip },
  ]} />;
}

// ---- Help ----

export const QUESTION_STATES: Record<State, string> = { open: 'Waiting for support', answered: 'Answered', closed: 'Closed' };
export interface Message { id: number; at: string; text: string; by: string | null; ours?: boolean }
interface WholeQuestion extends Question { messages: Message[] }

export function HelpPage() {
  const { me } = useMe();
  const { data, error, reload } = useLoad<Question[]>('help');
  const [open, setOpen] = useState<string | 'new'>();
  const { support_phone, support_email } = me.subscription;
  const close = () => { setOpen(undefined); reload(); };
  return (
    <Page title="Help" actions={<button className="primary" onClick={() => setOpen('new')}>Ask support</button>}>
      {(support_phone || support_email) && <p>You can also reach us here: {[support_phone, support_email].filter(Boolean).join(' or ')}</p>}
      {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={(row) => setOpen(row.id)} empty="No questions yet." columns={[
        { title: 'Question', get: (row) => row.subject },
        { title: 'By', get: (row) => row.by },
        { title: 'State', get: (row) => QUESTION_STATES[row.state], show: (row) => <Tag tone={row.state === 'answered' ? 'good' : row.state === 'open' ? 'warn' : ''}>{QUESTION_STATES[row.state]}</Tag> },
        { title: 'Last message', get: (row) => row.changed_at, kind: 'time' },
      ]} />}
      {open === 'new' && <Ask onClose={close} />}
      {open && open !== 'new' && <Answer id={open} onClose={close} />}
    </Page>
  );
}

function Ask({ onClose }: { onClose: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [subject, setSubject] = useState('');
  const [text, setText] = useState('');
  const [privacy, setPrivacy] = useState(false);
  return (
    <Dialog title="Ask support" onClose={onClose}>
      <Form label="Send" onCancel={onClose} save={async () => { await post('help', { id, subject, text, privacy }); onClose(); }}>
        <Text label="What is it about?" value={subject} onChange={setSubject} required maxLength={120} autoFocus />
        <Field label="Your question" hint="If the screen showed a reference such as 3F9A1C, please add it"><textarea rows={6} value={text} maxLength={4000} required onChange={(event) => setText(event.target.value)} /></Field>
        <label className="check"><input type="checkbox" checked={privacy} onChange={(event) => setPrivacy(event.target.checked)} /> This is about my personal data</label>
      </Form>
    </Dialog>
  );
}

export function Messages({ messages, team }: { messages: Message[]; team?: boolean }) {
  return <ul className="messages">{messages.map((one) => {
    const support = team ? one.ours : one.by === null;
    return <li key={one.id} className={support === Boolean(team) ? 'mine' : ''}><small>{one.by ?? 'RetailersWish support'}, {when(one.at)}</small>{one.text}</li>;
  })}</ul>;
}

function Answer({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, error, reload } = useLoad<WholeQuestion>(`help/${id}`);
  const [text, setText] = useState('');
  const closing = useAction();
  return (
    <Dialog title={data?.subject ?? 'Question'} onClose={onClose}>
      {!data ? <Loading error={error} /> : <>
        <Messages messages={data.messages} />
        <Form label="Send" save={async () => { await post(`help/${id}`, { text }); setText(''); reload(); }}>
          <Field label="Add a message"><textarea rows={3} value={text} maxLength={4000} required onChange={(event) => setText(event.target.value)} /></Field>
        </Form>
        <Problem text={closing.error} />
        {data.state !== 'closed' && <button className="plain link" disabled={closing.busy} onClick={() => void closing.run(async () => { await post(`help/${id}/close`); onClose(); })}>This is solved, close it</button>}
      </>}
    </Dialog>
  );
}

