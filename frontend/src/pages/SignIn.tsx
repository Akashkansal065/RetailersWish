import { chooseLanguage, language, LANGUAGES } from '../language';
import { useEffect, useRef, useState } from 'react';
import { ApiError, get, post, request } from '../api';
import { asAddress, backFromGoogle, CodeForm, GoogleLink, loadProof, type Proof, type Someone } from '../codes';
import { read, write } from '../device';
import { Form, Text, useAction, Problem } from '../ui';
import { SignUp, type Terms } from './SignUp';

const here = () => location.hash.replace(/^#\/?/, '').split('?')[0];

export function SignIn({ onDone, problem }: { onDone: () => void; problem: string }) {
  const [by, setBy] = useState<'address' | 'shop'>('shop');
  const [shop, setShop] = useState('');
  const [username, setUsername] = useState('');
  const [address, setAddress] = useState('');
  const [password, setPassword] = useState('');
  const [withCode, setWithCode] = useState(true);
  const [forgot, setForgot] = useState(false);
  const [sent, setSent] = useState<string>();
  const [people, setPeople] = useState<{ list: Someone[]; enter: (one: Someone) => Promise<unknown> }>();
  const [proof, setProof] = useState<Proof>(); // of an address that no shop knows yet
  const [joining, setJoining] = useState(() => here() === 'sign-up');
  const [terms, setTerms] = useState<Terms>();
  const google = useAction();
  // The code from an authenticator app. It is only asked of people who turned that on.
  const [asked, setAsked] = useState(false);
  const [appCode, setAppCode] = useState('');
  const typed = useRef('');
  typed.current = appCode;
  const withApp = async <T,>(work: (code: { code?: string }) => Promise<T>): Promise<T> => {
    try { return await work(typed.current ? { code: typed.current } : {}); } catch (problem) {
      if (problem instanceof ApiError && problem.status === 428) setAsked(true);
      throw problem;
    }
  };
  const appBox = asked && <Text label="Code from your authenticator app" value={appCode} onChange={setAppCode} required autoFocus autoComplete="one-time-code" maxLength={20} hint="If your phone is lost, type one of your spare codes" />;
  const [trouble, setTrouble] = useState('');
  useEffect(() => {
    void Promise.all([get<Terms>('sign-up').catch(() => undefined), read<string>('shop'), read<'address' | 'shop'>('sign-in-by')]).then(([found, saved, last]) => {
      setTerms(found);
      if (saved) setShop((typed) => typed || saved);
      // Someone who never signed in here has an email address or a phone at hand, but maybe no shop code.
      const codes = found && Object.values(found.ways).some(Boolean);
      setBy(last ?? (codes && !saved ? 'address' : 'shop'));
    });
    const back = backFromGoogle();
    if (back?.problem) setTrouble(back.problem);
    else if (back) void google.run(proven);
  }, []);
  const open = terms && terms.sign_up !== 'closed';
  const codes = terms && (terms.ways.email || terms.ways.phone);
  const byCode = Boolean(codes && withCode);

  async function finish(how: 'address' | 'shop') {
    await write('sign-in-by', how);
    onDone();
  }
  async function proven() {
    const found = await loadProof();
    const enter = async (one: Someone) => { await withApp((code) => post('login/proof', { id: one.id, ...code })); await finish('address'); };
    if (found.people.length === 1) {
      try { return await enter(found.people[0]); } catch (problem) {
        if (!(problem instanceof ApiError && problem.status === 428)) throw problem;
      }
    }
    setSent(undefined);
    if (found.people.length) setPeople({ list: found.people, enter }); else setProof(found);
  }
  const ask = () => post<{ id: string }>('codes', asAddress(address));
  const restart = () => { setPeople(undefined); setProof(undefined); setSent(undefined); setJoining(false); setAsked(false); setAppCode(''); };

  if (joining && open) return <SignUp terms={terms} proof={proof} onBack={restart} onDone={onDone} />;
  return (
    <main className="sign-in">
      <div className="card">
        <h1><img src="/icon.svg" alt="" /> RetailersWish</h1>
        {people ? <Choose people={people.list} enter={people.enter} onBack={restart}>{appBox}</Choose> : proof ? <>
          <p>No shop uses <b>{proof.address}</b> yet.</p>
          {open && <button className="primary big" onClick={() => setJoining(true)}>Open a new shop</button>}
          <p className="quiet">Do you already have a login? Sign in another way, and connect Google under “My account”.</p>
          <button onClick={restart}>Back to sign in</button>
        </> : sent ? (
          <CodeForm sent={sent} to={address} ask={ask} onProven={proven} onBack={() => setSent(undefined)}>
            <p>If a login uses <b>{address.trim()}</b>, a code with 6 digits is on its way there. If none comes, ask the shop's owner to add your address under “Staff”.</p>
          </CodeForm>
        ) : <>
          {terms?.ways.google && <><GoogleLink then="sign-in">Continue with Google</GoogleLink><p className="or"><span>or</span></p></>}
          <Problem text={trouble || google.error} />
          <div className="segments wide">
            <button type="button" aria-pressed={by === 'address'} onClick={() => setBy('address')}>Email or phone</button>
            <button type="button" aria-pressed={by === 'shop'} onClick={() => { setBy('shop'); setForgot(false); }}>Shop code</button>
          </div>
          {by === 'shop' ? <Form key="shop" label="Sign in" save={async () => {
            await withApp((code) => post('login', { shop_code: shop, username, password, ...code }));
            await write('shop', shop.trim().toLowerCase());
            await finish('shop');
          }}>
            <Text label="Shop code" value={shop} onChange={setShop} required autoComplete="organization" autoCapitalize="none" />
            <Text label="Username" value={username} onChange={setUsername} required autoComplete="username" autoCapitalize="none" />
            <Text label="Password" type="password" value={password} onChange={setPassword} required autoComplete="current-password" />
            {appBox}
            {problem && <p className="problem">{problem}</p>}
          </Form> : <Form key="address" label={byCode ? 'Send me a code' : 'Sign in'} save={async () => {
            if (byCode) return setSent((await ask()).id);
            const login = (one?: Someone) => withApp((code) => request<{ people: Someone[] } | undefined>('POST', 'login', { ...asAddress(address), password, ...code, ...(one && { shop_code: one.shop_code }) }));
            const several = await login();
            if (several) return setPeople({ list: several.people, enter: async (one) => { await login(one); await finish('address'); } });
            await finish('address');
          }}>
            {forgot && <p>Sign in with a code. After that you can choose a new password under “My account”.</p>}
            <Text label="Email or phone number" value={address} onChange={setAddress} required autoComplete="username" autoCapitalize="none" maxLength={200} />
            {!byCode && <Text label="Password" type="password" value={password} onChange={setPassword} required autoComplete="current-password" />}
            {!byCode && appBox}
            {problem && <p className="problem">{problem}</p>}
          </Form>}
          {codes && (by === 'shop' ? <p className="join"><button type="button" className="plain link" onClick={() => { setForgot(true); setWithCode(true); setBy('address'); }}>Forgot your password?</button></p>
            : <p className="join"><button type="button" className="plain link" onClick={() => setWithCode(!withCode)}>{withCode ? 'Use a password instead' : 'Use a code instead'}</button></p>)}
          <p className="join">{Object.entries(LANGUAGES).filter(([key]) => key !== language()).map(([key, name]) => <button key={key} type="button" lang={key} className="plain link" onClick={() => chooseLanguage(key)}>{name}</button>)}</p>
          {open && <p className="join">New here? <button type="button" className="plain link" onClick={() => setJoining(true)}>Start a free trial of {terms.trial_days} days</button></p>}
        </>}
      </div>
    </main>
  );
}

function Choose({ people, enter, onBack, children }: { people: Someone[]; enter: (one: Someone) => Promise<unknown>; onBack: () => void; children?: React.ReactNode }) {
  const { busy, error, run } = useAction();
  return <>
    {children ? <>{children}<h2>Then open your shop</h2></> : <h2>Which shop?</h2>}
    <div className="choices">{people.map((one) => <button key={one.id} disabled={busy} onClick={() => void run(() => enter(one))}>
      <b>{one.shop}</b><small>{one.name}, {one.role}. Shop code {one.shop_code}</small></button>)}</div>
    <Problem text={error} />
    <button className="plain link" onClick={onBack}>Back to sign in</button>
  </>;
}
