import { useEffect, useState } from 'react';
import { get, patch, post } from '../api';
import { Qr } from '../qr';
import { Dialog, Form, Loading, Page, Pick, Table, Tag, Text, useLoad, useMe } from '../ui';
import type { Member } from './main';

interface Person { id: string; username: string; name: string; role_id: string; role: string; active: boolean; two_steps: boolean; last_seen: string | null }
interface Role { id: string; name: string; permissions: string[] }

export function TeamPage() {
  const { me, can } = useMe();
  const edit = can('team.people.edit');
  const { data, error, reload } = useLoad<Person[]>('people');
  const roles = useLoad<Role[]>(edit ? 'roles' : null);
  const [open, setOpen] = useState<Person | 'new'>();
  const choices = (roles.data ?? []).filter((role) => role.permissions.every((one) => me.permissions.includes(one)));
  return <Page title="Our team" actions={edit && <button className="primary" onClick={() => setOpen('new')}>Add person</button>}>
    <p className="quiet">People who can sign in to this panel. Their role decides what they see and what they may change.</p>
    {!data ? <Loading error={error} /> : <Table rows={data} rowKey={(row) => row.id} onRow={edit && roles.data ? setOpen : undefined} columns={[
      { title: 'Name', get: (row) => row.name }, { title: 'Username', get: (row) => row.username }, { title: 'Role', get: (row) => row.role },
      { title: 'Can sign in', get: (row) => (row.active ? 'Yes' : 'No'), show: (row) => (row.active ? 'Yes' : <Tag tone="warn">No</Tag>) },
      { title: 'Code from phone', get: (row) => (row.two_steps ? 'On' : 'Off'), show: (row) => <Tag tone={row.two_steps ? 'good' : 'warn'}>{row.two_steps ? 'On' : 'Off'}</Tag> },
      { title: 'Last here', get: (row) => row.last_seen, kind: 'time' },
    ]} />}
    {open && <PersonDialog person={open === 'new' ? undefined : open} roles={choices} onClose={() => setOpen(undefined)} onSaved={() => { setOpen(undefined); reload(); }} />}
  </Page>;
}

function PersonDialog({ person, roles, onClose, onSaved }: { person?: Person; roles: Role[]; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(person?.name ?? '');
  const [username, setUsername] = useState('');
  const [role, setRole] = useState(person?.role_id ?? '');
  const [password, setPassword] = useState('');
  const [active, setActive] = useState(person?.active ?? true);
  const options = roles.map((one): [string, string] => [one.id, one.name]);
  if (person && !roles.some((one) => one.id === person.role_id)) options.unshift([person.role_id, person.role]);
  return <Dialog title={person?.name ?? 'Add person'} onClose={onClose}><Form onCancel={onClose} save={async () => {
    if (!person) await post('people', { name, username, role_id: role, password });
    else {
      if (name !== person.name || role !== person.role_id || active !== person.active) await patch(`people/${person.id}`, { name, role_id: role, active });
      if (password) await post(`people/${person.id}/password`, { password });
    }
    onSaved();
  }}>
    <Text label="Name" value={name} onChange={setName} required maxLength={120} autoFocus />
    {!person && <Text label="Username" value={username} onChange={setUsername} required autoComplete="off" pattern="\s*[A-Za-z0-9._\-]{2,40}\s*" title="Letters, digits, dots, dashes" />}
    <Pick label="Role" value={role} onChange={setRole} required options={[...(person ? [] : [['', 'Choose'] as [string, string]]), ...options]} />
    <Text label={person ? 'New password' : 'Password'} type="password" value={password} onChange={setPassword} required={!person} minLength={8} autoComplete="new-password"
      hint={person ? 'Leave empty to keep the old one. A new one also turns off the code from the phone, for when it is lost.' : 'At least 8 characters'} />
    {person && <label className="check"><input type="checkbox" checked={active} onChange={(event) => setActive(event.target.checked)} /> Can sign in</label>}
  </Form></Dialog>;
}

// ---- My account ----

export function AccountPage() {
  const { data, error, reload } = useLoad<Member>('me');
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [saved, setSaved] = useState(false);
  const [open, setOpen] = useState(false);
  if (!data) return <Page title="My account"><Loading error={error} /></Page>;
  return <Page title="My account">
    <div className="card narrow"><h2>Code from your phone</h2>
      <p>{data.two_steps ? 'On. Signing in needs your password and a code from your authenticator app.' : 'Off. This panel reaches every shop, so please turn it on. You need an app such as Google Authenticator.'}</p>
      <button className={data.two_steps ? '' : 'primary'} onClick={() => setOpen(true)}>{data.two_steps ? 'Turn off' : 'Turn on'}</button></div>
    <div className="card narrow"><h2>Password</h2>
      <Form label="Change password" save={async () => { await post('me/password', { current, new: next }); setCurrent(''); setNext(''); setSaved(true); }}>
        <Text label="Current password" type="password" value={current} onChange={setCurrent} required autoComplete="current-password" />
        <Text label="New password" type="password" value={next} onChange={setNext} required minLength={8} autoComplete="new-password" hint="At least 8 characters. Your other devices are signed out." />
        {saved && <p className="good" role="status">Password changed.</p>}
      </Form></div>
    {open && <TwoSteps me={data} onClose={() => setOpen(false)} onSaved={() => { setOpen(false); reload(); }} />}
  </Page>;
}

function TwoSteps({ me, onClose, onSaved }: { me: Member; onClose: () => void; onSaved: () => void }) {
  const [secret, setSecret] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  useEffect(() => { if (!me.two_steps) void get<{ secret: string }>('me/two-steps').then((reply) => setSecret(reply.secret)); }, [me.two_steps]);
  if (me.two_steps) return <Dialog title="Turn off the code?" onClose={onClose}><Form label="Turn off" danger onCancel={onClose} save={async () => { await post('me/two-steps', { password }); onSaved(); }}>
    <p>Then your password alone opens this panel.</p><Text label="Your password" type="password" value={password} onChange={setPassword} required autoComplete="current-password" /></Form></Dialog>;
  if (!secret) return null;
  const link = `otpauth://totp/${encodeURIComponent(`RetailersWish:${me.username}`)}?secret=${secret}&issuer=RetailersWish`;
  return <Dialog title="Turn on the code from your phone" onClose={onClose}><Form label="Turn on" onCancel={onClose} save={async () => { await post('me/two-steps', { password, secret, code }); onSaved(); }}>
    <p>Scan this with your authenticator app.</p><Qr text={link} size="11rem" label="Code for the authenticator app" />
    <p className="quiet">Or type this in the app: <span style={{ overflowWrap: 'anywhere' }}>{secret}</span></p>
    <Text label="Code that the app shows" value={code} onChange={setCode} required inputMode="numeric" pattern="[0-9 ]{6,7}" autoComplete="one-time-code" />
    <Text label="Your password" type="password" value={password} onChange={setPassword} required autoComplete="current-password" />
  </Form></Dialog>;
}
