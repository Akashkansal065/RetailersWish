// Codes that arrive by email or SMS, for signing in, opening a shop and My account.
import { useEffect, useState, type ReactNode } from 'react';
import { get, post } from './api';
import { Form, Problem, Text, useAction } from './ui';

export interface Ways { email: boolean; phone: boolean; google: boolean }
export interface Someone { id: string; shop: string; shop_code: string; name: string; role: string }
export interface Proof { kind: 'email' | 'phone' | 'google'; address: string; name: string; people: Someone[] }

/** What the server expects for "ravi@example.com" or "98110 22222". */
export const asAddress = (typed: string) => (typed.includes('@') ? { email: typed.trim() } : { phone: typed.trim() });

const WAIT = 30; // The server does not send a second code sooner.

/** Asks for the code that was sent, and calls onProven once it was right. */
export function CodeForm({ sent, to, ask, onProven, onBack, children }: {
  sent: string; to: string; ask: () => Promise<{ id: string }>; onProven: () => Promise<unknown>; onBack: () => void; children?: ReactNode;
}) {
  const [id, setId] = useState(sent);
  const [code, setCode] = useState('');
  const [wait, setWait] = useState(WAIT);
  const again = useAction();
  useEffect(() => {
    const timer = setInterval(() => setWait((left) => Math.max(0, left - 1)), 1000);
    return () => clearInterval(timer);
  }, []);
  return <>
    <Form label="Continue" onCancel={onBack} save={async () => { await post(`codes/${id}`, { code }); await onProven(); }}>
      {children ?? <p>We sent a code with 6 digits to <b>{to}</b>.</p>}
      <Text label="Code" value={code} onChange={setCode} required autoFocus inputMode="numeric" autoComplete="one-time-code" pattern="\s*[0-9]{3} ?[0-9]{3}\s*" title="6 digits" maxLength={9} />
    </Form>
    <p className="join">{wait > 0 ? <span className="quiet">You can ask for another code in {wait} seconds.</span>
      : <button type="button" className="plain link" disabled={again.busy} onClick={() => void again.run(async () => { setId((await ask()).id); setCode(''); setWait(WAIT); })}>Send another code</button>}</p>
    <Problem text={again.error} />
  </>;
}

/** What Google's page left in the address bar when it sent us back: "", or why it did not work. */
export function backFromGoogle(): { problem: string } | null {
  const match = /\?google(?:=(\w+))?$/.exec(location.hash);
  if (!match) return null;
  history.replaceState(null, '', location.hash.slice(0, match.index));
  return { problem: !match[1] ? '' : ({
    cancelled: 'Signing in with Google was cancelled.',
    late: 'That took too long. Please try Google again.',
  }[match[1]] ?? 'Google could not sign you in just now. Try again, or use another way.') };
}

export const loadProof = () => get<Proof>('proof');

export function GoogleLink({ then, children }: { then: 'sign-in' | 'account'; children: ReactNode }) {
  return <a className="button google" href={`/api/google?then=${then}`}>
    <svg viewBox="0 0 48 48" width="18" height="18" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.7 1.2 9.2 3.6l6.9-6.9C35.9 2.4 30.5 0 24 0 14.6 0 6.5 5.4 2.6 13.2l8 6.2C12.4 13.7 17.7 9.5 24 9.5z" />
      <path fill="#4285F4" d="M47 24.6c0-1.6-.2-3.1-.4-4.6H24v9h12.9c-.6 3-2.2 5.5-4.7 7.200l7.700 6C44.400 38 47 31.900 47 24.600z" />
      <path fill="#FBBC05" d="M10.500 28.600a14.500 14.500 0 0 1 0-9.200l-8-6.200a24 24 0 0 0 0 21.600l8-6.200z" />
      <path fill="#34A853" d="M24 48c6.500 0 11.900-2.100 15.900-5.800l-7.700-6c-2.200 1.500-4.900 2.300-8.200 2.300-6.300 0-11.600-4.200-13.500-9.900l-8 6.200C6.500 42.600 14.600 48 24 48z" />
    </svg>{children}</a>;
}
