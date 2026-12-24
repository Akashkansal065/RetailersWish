import { useState } from 'react';
import { post, type Me } from '../api';
import { write } from '../device';
import { Form, Text } from '../ui';

export interface Terms { sign_up: 'open' | 'approval' | 'closed'; trial_days: number; plan: string; support_phone: string; support_email: string }

/** "Sharma Kirana & Sons" becomes "sharma-kirana-sons". */
const codeFrom = (name: string) => name.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40);

export function SignUp({ terms, onBack, onDone }: { terms: Terms; onBack: () => void; onDone: () => void }) {
  const [shop, setShop] = useState('');
  const [code, setCode] = useState('');
  const [chosen, setChosen] = useState(false);
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('owner');
  const [password, setPassword] = useState('');
  const [agreed, setAgreed] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const contact = [terms.support_phone, terms.support_email].filter(Boolean).join(' or ');
  if (waiting) return (
    <main className="sign-in"><div className="card">
      <h1><img src="/icon.svg" alt="" /> Thank you</h1>
      <p>We look at every new shop. You can sign in with shop code <b>{code}</b> and username <b>{username}</b> once yours is approved.</p>
      {contact && <p>Questions? {contact}</p>}
      <button onClick={onBack}>Back to sign in</button>
    </div></main>
  );
  return (
    <main className="sign-in">
      <div className="card">
        <h1><img src="/icon.svg" alt="" /> Open your shop</h1>
        <p className="quiet">Free for {terms.trial_days} days. No payment details needed.</p>
        <Form label="Start free trial" onCancel={onBack} save={async () => {
          const reply = await post<{ waiting: boolean }>('sign-up', { shop, code, name, phone, email, username, password, agreed });
          const saved = code.trim().toLowerCase();
          setCode(saved);
          await write('shop', saved);
          if (reply.waiting) return setWaiting(true);
          await post('login', { shop_code: saved, username, password });
          location.hash = '#/admin';
          onDone();
        }}>
          <Text label="Shop name" value={shop} onChange={(value) => { setShop(value); if (!chosen) setCode(codeFrom(value)); }} required maxLength={120} autoFocus autoComplete="organization" />
          <Text label="Shop code" value={code} onChange={(value) => { setCode(value); setChosen(true); }} required pattern="\s*[A-Za-z0-9\-]{3,40}\s*" title="3 to 40 letters, digits and dashes"
            autoCapitalize="none" autoComplete="off" hint="Everyone in your shop types this to sign in" />
          <Text label="Your name" value={name} onChange={setName} required maxLength={120} autoComplete="name" />
          <Text label="Phone" value={phone} onChange={setPhone} required type="tel" pattern="[0-9+ \-]{10,20}" autoComplete="tel" />
          <Text label="Email" value={email} onChange={setEmail} type="email" maxLength={200} autoComplete="email" hint="You can leave this empty" />
          <Text label="Username" value={username} onChange={setUsername} required pattern="\s*[A-Za-z0-9._\-]{2,40}\s*" title="Letters, digits, dots, dashes" autoCapitalize="none" autoComplete="username" />
          <Text label="Password" type="password" value={password} onChange={setPassword} required minLength={8} autoComplete="new-password" hint="At least 8 characters" />
          <label className="check"><input type="checkbox" required checked={agreed} onChange={(event) => setAgreed(event.target.checked)} />
            <span>I am 18 or older and accept the <a href="#/terms" target="_blank" rel="noopener">terms</a> and the <a href="#/privacy" target="_blank" rel="noopener">privacy notice</a></span></label>
        </Form>
      </div>
    </main>
  );
}

/** After support has set a password, the person has to choose one that only they know. */
export function NewPasswordPage({ me, onDone }: { me: Me; onDone: () => void }) {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  return (
    <main className="sign-in"><div className="card">
      <h1><img src="/icon.svg" alt="" /> Choose a password</h1>
      <p>Welcome, {me.name}. Someone else made your password, so please choose a new one that only you know.</p>
      <Form label="Save password" save={async () => { await post('me/password', { current, new: next }); onDone(); }}>
        <Text label="Password you just used" type="password" value={current} onChange={setCurrent} required autoComplete="current-password" autoFocus />
        <Text label="New password" type="password" value={next} onChange={setNext} required minLength={8} autoComplete="new-password" hint="At least 8 characters" />
      </Form>
    </div></main>
  );
}
