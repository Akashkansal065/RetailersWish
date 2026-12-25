import { useEffect, useState } from 'react';
import { post } from '../api';
import { canAlert, chooseAlerts, chosenAlerts, tryAlerts, type AlertChoice, type AlertKind } from '../alerts';
import { asAddress, backFromGoogle, CodeForm, GoogleLink, loadProof, type Proof, type Ways } from '../codes';
import { chooseLanguage, language, LANGUAGES } from '../language';
import { Dialog, Form, Loading, Page, Pick, Problem, Tag, Text, useAction, useLoad, useMe } from '../ui';
import { Qr } from '../qr';
import { MyDataDialog } from './Privacy';

interface Login {
  email: string | null; email_proven: boolean; phone: string | null; phone_proven: boolean; google_email: string | null; daily_summary: boolean;
  has_password: boolean; fresh: boolean; ways: Ways; // fresh: signed in with a code or Google a moment ago
}
type Kind = 'email' | 'phone' | 'google';
const LABELS = { email: 'Email', phone: 'Mobile number', google: 'Google' };

export function AccountPage() {
  const { me, can } = useMe();
  const summary = useAction();
  const { data, error, reload } = useLoad<Login>('me/login');
  const [adding, setAdding] = useState<'email' | 'phone'>();
  const [removing, setRemoving] = useState<Kind>();
  const [proof, setProof] = useState<Proof>();
  const google = useAction();
  const [trouble, setTrouble] = useState('');
  const [mine, setMine] = useState(false);
  useEffect(() => {
    const back = backFromGoogle();
    if (back?.problem) setTrouble(back.problem);
    else if (back) void google.run(async () => setProof(await loadProof()));
  }, []);
  const close = () => { setAdding(undefined); setRemoving(undefined); setProof(undefined); };
  const saved = () => { close(); reload(); };
  return (
    <Page title="My account">
      <div className="card narrow">
        <p>{me.name}, {me.role}. Username <b>{me.username}</b>, shop code <b>{me.shop_code}</b>.</p>
        <h2>Other ways to sign in</h2>
        <Problem text={trouble || google.error} />
        {!data ? <Loading error={error} /> : <>
          {(['email', 'phone'] as const).map((kind) => (data[kind] || data.ways[kind]) && <div key={kind} className="key-row"><b>{LABELS[kind]}</b>
            <span>{data[kind] ? <>{data[kind]} {!data[`${kind}_proven`] && <Tag tone="warn">Not confirmed</Tag>}</> : <span className="quiet">Not set</span>}</span>
            <span className="actions">{data[kind] && <button aria-label={`Remove ${LABELS[kind]}`} onClick={() => setRemoving(kind)}>Remove</button>}
              {data.ways[kind] && <button aria-label={`${data[kind] ? 'Change' : 'Add'} ${LABELS[kind]}`} onClick={() => setAdding(kind)}>{data[kind] ? 'Change' : 'Add'}</button>}</span></div>)}
          {(data.google_email || data.ways.google) && <div className="key-row"><b>Google</b>
            <span>{data.google_email ?? <span className="quiet">Not connected</span>}</span>
            <span className="actions">{data.google_email ? <button onClick={() => setRemoving('google')}>Disconnect</button> : <GoogleLink then="account">Connect</GoogleLink>}</span></div>}
          {!data.email && !data.phone && !Object.values(data.ways).some(Boolean) && <p className="quiet">You sign in with your username and password.</p>}
          {can('reports.sales.view') && !me.store_id && <><h2>The day's figures by email</h2>
            {data.email_proven && data.ways.email ? <label className="check"><input type="checkbox" checked={data.daily_summary} disabled={summary.busy}
              onChange={(event) => { const on = event.target.checked; void summary.run(async () => { await post('me/summary', { on }); reload(); }); }} /> Every evening after 9, to {data.email}</label>
              : <p className="quiet">{data.ways.email ? 'Add and confirm your email address above first.' : 'This needs email to be set up by the service.'}</p>}<Problem text={summary.error} /></>}
          <h2>Password</h2>
          <ChangePassword login={data} onSaved={reload} />
        </>}
      </div>
      {data && <TwoSteps login={data} />}
      <Alerts />
      <div className="card narrow"><h2>Language</h2>
        <Pick label="Language of this device" value={language()} onChange={chooseLanguage} options={Object.entries(LANGUAGES)} />
        <p className="quiet">The menu and the everyday screens. Longer explanations and printed bills stay in English.</p></div>
      <div className="card narrow"><h2>Your personal data</h2><p>See what is kept about you.</p><button onClick={() => setMine(true)}>What we hold about you</button></div>
      {mine && <MyDataDialog onClose={() => setMine(false)} />}
      {data && adding && <AddAddress kind={adding} login={data} onClose={close} onSaved={saved} />}
      {data && proof && <Dialog title="Connect Google" onClose={close}><Sure login={data} label="Connect" onClose={close}
        action={async (password) => { await post('me/addresses', { password }); saved(); }}><p>You can then sign in as <b>{me.name}</b> with the Google account <b>{proof.address}</b>.</p></Sure></Dialog>}
      {data && removing && <Dialog title={removing === 'google' ? 'Disconnect Google?' : `Remove ${data[removing]}?`} onClose={close}>
        <Sure login={data} label={removing === 'google' ? 'Disconnect' : 'Remove'} onClose={close} action={async (password) => { await post('me/addresses/remove', { kind: removing, password }); saved(); }}>
          <p>You can no longer sign in with it.{removing === 'google' && data.email === data.google_email && ' To keep this Google account out for good, remove your email address too.'}</p></Sure></Dialog>}
    </Page>
  );
}

const ALERTS: [AlertKind, string][] = [['order', 'A customer orders online, or sends goods back'], ['discount', 'A bill has more discount than the limit'], ['stock', 'An item falls to its warning level']];

/** Tells this device what happens in the shop, also while the app is closed. */
function Alerts() {
  const { me } = useMe();
  const { data } = useLoad<AlertChoice>('me/alerts');
  const [on, setOn] = useState(() => chosenAlerts(me.id));
  const [tried, setTried] = useState(false);
  const { busy, error, run } = useAction();
  if (!data?.kinds.length) return null;
  const change = (kind: AlertKind, want: boolean) => void run(async () => {
    const next = want ? [...on, kind] : on.filter((one) => one !== kind);
    setTried(false);
    await chooseAlerts(me.id, next);
    setOn(next);
  });
  return (
    <div className="card narrow"><h2>Alerts on this device</h2>
      {!canAlert() ? <p className="quiet">This browser cannot show alerts. On an iPhone, add the app to the home screen first, and open it from there.</p>
        : !data.key ? <p className="quiet">The service has not set this up yet.</p> : <>
          <p>They come at once, also while the app is closed, until you sign out here.</p>
          {ALERTS.filter(([kind]) => data.kinds.includes(kind)).map(([kind, label]) => <label key={kind} className="check"><input type="checkbox" checked={on.includes(kind)} disabled={busy}
            onChange={(event) => change(kind, event.target.checked)} /> {label}</label>)}
          {on.length > 0 && <p><button disabled={busy} onClick={() => void run(async () => { await tryAlerts(); setTried(true); })}>Send a test</button></p>}
          {tried && <p className="good" role="status">Sent. It should show in a moment.</p>}</>}
      <Problem text={error} /></div>
  );
}

/** A code from the phone, asked after the password. */
function TwoSteps({ login }: { login: Login }) {
  const { me } = useMe();
  const { data, error, reload } = useLoad<{ on: boolean; spare: number; secret: string | null }>('me/two-steps');
  const [open, setOpen] = useState(false);
  const [code, setCode] = useState('');
  const [spare, setSpare] = useState<string[]>();
  const close = () => { setOpen(false); setSpare(undefined); setCode(''); reload(); };
  if (!data) return <div className="card narrow"><h2>Code from your phone</h2><Loading error={error} /></div>;
  const link = `otpauth://totp/${encodeURIComponent(`RetailersWish:${me.shop_code} ${me.username}`)}?secret=${data.secret}&issuer=RetailersWish`;
  return <div className="card narrow"><h2>Code from your phone</h2>
    <p>{data.on ? <><Tag tone="good">On</Tag> After your password you also enter a code from your authenticator app. You have {data.spare} spare codes left.</>
      : 'With an authenticator app on your phone, a stolen password alone does not open your shop. Owners should turn this on.'}</p>
    <button onClick={() => setOpen(true)}>{data.on ? 'Turn it off' : 'Turn it on'}</button>
    {open && (spare ? <Dialog title="Your spare codes" onClose={close}>
      <p>Write these down and keep them safe. If you lose your phone, each of them lets you in once. They are not shown again.</p>
      <ul className="spare-codes">{spare.map((one) => <li key={one}><code>{one}</code></li>)}</ul>
      <div className="actions end"><button className="primary" onClick={close}>I wrote them down</button></div></Dialog>
      : <Dialog title={data.on ? 'Turn off the code?' : 'Turn on the code from your phone'} onClose={close}>
        <Sure login={login} label={data.on ? 'Turn it off' : 'Turn it on'} onClose={close} action={async (password) => {
          if (data.on) { await post('me/two-steps/off', { password }); return close(); }
          setSpare((await post<{ spare: string[] }>('me/two-steps', { password, secret: data.secret, code })).spare);
        }}>{data.on ? <p>Then your password alone opens your shop.</p> : <>
          <p>Scan this with an authenticator app, such as Google Authenticator.</p><Qr text={link} size="11rem" label="Code for the authenticator app" />
          <p className="quiet">Or type this in the app: <span style={{ overflowWrap: 'anywhere' }}>{data.secret}</span></p>
          <Text label="Code that the app shows" value={code} onChange={setCode} required inputMode="numeric" pattern="[0-9 ]{6,7}" autoComplete="one-time-code" /></>}</Sure></Dialog>)}
  </div>;
}

/** Someone who finds this screen open must not be able to change how its owner signs in. */
function Sure({ login, label, action, onClose, children }: {
  login: Login; label: string; action: (password: string) => Promise<unknown>; onClose: () => void; children: React.ReactNode;
}) {
  const [password, setPassword] = useState('');
  return <Form label={label} onCancel={onClose} save={() => action(password)}>
    {children}
    {!login.fresh && login.has_password && <Text label="Your password" type="password" value={password} onChange={setPassword} required autoFocus autoComplete="current-password" />}
  </Form>;
}

function AddAddress({ kind, login, onClose, onSaved }: { kind: 'email' | 'phone'; login: Login; onClose: () => void; onSaved: () => void }) {
  const [address, setAddress] = useState('');
  const [sent, setSent] = useState<string>();
  const [proven, setProven] = useState(false);
  const ask = () => post<{ id: string }>('me/codes', kind === 'phone' ? { phone: address } : asAddress(address));
  const add = async (password: string) => { await post('me/addresses', { password }); onSaved(); };
  return <Dialog title={login[kind] ? `Change ${LABELS[kind].toLowerCase()}` : `Add ${LABELS[kind].toLowerCase()}`} onClose={onClose}>
    {proven ? <Sure login={login} label="Save" action={add} onClose={onClose}><p>The code was right. One last step for <b>{address}</b>.</p></Sure>
      : sent ? <CodeForm sent={sent} to={address} ask={ask} onBack={() => setSent(undefined)} onProven={async () => { if (login.fresh) await add(''); else setProven(true); }} />
        : <Form label="Send me a code" onCancel={onClose} save={async () => setSent((await ask()).id)}>
          <Text label={kind === 'email' ? 'Email address' : 'Mobile number'} type={kind === 'email' ? 'email' : 'tel'} value={address} onChange={setAddress} required autoFocus maxLength={200} autoComplete={kind === 'email' ? 'email' : 'tel'} />
        </Form>}
  </Dialog>;
}

function ChangePassword({ login, onSaved }: { login: Login; onSaved: () => void }) {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [saved, setSaved] = useState(false);
  if (!login.has_password && !login.fresh) return <p>You have no password. To set one, sign out, sign in again with a code or Google, and come back here within 15 minutes.</p>;
  return <Form label={login.has_password ? 'Change password' : 'Set password'} save={async () => {
    await post('me/password', { current, new: next });
    setCurrent('');
    setNext('');
    setSaved(true);
    onSaved();
  }}>
    {login.fresh ? <p className="quiet">You just signed in with a code or Google, so your old password is not needed.</p>
      : <Text label="Current password" type="password" value={current} onChange={setCurrent} required autoComplete="current-password" />}
    <Text label="New password" type="password" value={next} onChange={setNext} required minLength={8} autoComplete="new-password" hint="At least 8 characters. Your other devices are signed out." />
    {saved && <p className="good" role="status">Password changed.</p>}
  </Form>;
}
