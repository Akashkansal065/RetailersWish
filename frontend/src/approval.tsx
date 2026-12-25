// Asking a second person for a yes, when something is above a limit that the owner set.
import { useEffect, useRef, useState } from 'react';
import { ApiError, get, Offline, post } from './api';
import { Dialog, Form, Problem, Text } from './ui';

/** What the server wants approved, and the request that it stopped. */
export interface Asking { kind: string; target: string | null; text?: string; body: unknown }
type State = 'waiting' | 'approved' | 'refused' | 'withdrawn' | 'expired' | 'used';

/** The approval that a failed request can ask for, if that is why it failed. */
export const askingFor = (reason: unknown): Asking | undefined =>
  (reason instanceof ApiError && reason.approval ? { ...reason.approval, body: reason.body } : undefined);

export function AskApproval({ asking, onApproved, onClose }: {
  asking: Asking; onApproved: (id: string) => Promise<unknown> | void; onClose: () => void;
}) {
  const [id] = useState(() => crypto.randomUUID());
  const [asked, setAsked] = useState<{ id: string; text: string }>();
  const [signing, setSigning] = useState(false);
  const [note, setNote] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [codeAsked, setCodeAsked] = useState(false);
  const [code, setCode] = useState('');
  const [answer, setAnswer] = useState('');
  const [error, setError] = useState('');
  const finished = useRef(false);
  const approved = async (which: string) => {
    if (finished.current) return; // The answer can come in twice, by looking and by signing.
    finished.current = true;
    await onApproved(which);
  };
  const ask = async () => {
    if (asked) return asked.id;
    const { kind, target, body } = asking;
    const reply = await post<{ id: string; state: State; text: string }>('approvals', { id, kind, target, body, note });
    setAsked(reply);
    return reply.id;
  };

  useEffect(() => {
    if (!asked) return;
    const look = async () => {
      try {
        const now = await get<{ state: State; answer: string | null }>(`approvals/${asked.id}`);
        setError('');
        if (now.state === 'approved') await approved(asked.id);
        else if (now.state !== 'waiting') setAnswer(now.state === 'refused' ? `Not approved.${now.answer ? ` ${now.answer}` : ''}` : 'This request is closed. Ask again.');
      } catch (reason) {
        setError(reason instanceof Offline ? 'No internet. Still trying to get the answer.' : (reason as Error).message);
      }
    };
    void look();
    const timer = setInterval(() => void look(), 4000);
    return () => clearInterval(timer);
  }, [asked]); // eslint-disable-line react-hooks/exhaustive-deps

  const close = () => {
    if (asked && !answer && !finished.current) void post(`approvals/${asked.id}/withdraw`).catch(() => {});
    onClose();
  };
  return (
    <Dialog title="This needs an approval" onClose={close}>
      {(asked?.text ?? asking.text) && <p><b>{asked?.text ?? asking.text}</b></p>}
      {answer ? <><Problem text={answer} /><div className="actions end"><button className="primary" onClick={close}>Close</button></div></>
        : signing ? (
          <Form label="Approve" onCancel={() => setSigning(false)} save={async () => {
            const which = await ask();
            await post(`approvals/${which}/sign`, { username, password, code }).catch((reason) => {
              if (reason instanceof ApiError && reason.status === 428) setCodeAsked(true);
              throw reason;
            });
            await approved(which);
          }}>
            <p>Someone who may approve signs here with their own login. You stay signed in.</p>
            <Text label="Username of the approver" value={username} onChange={setUsername} required autoFocus autoComplete="off" autoCapitalize="none" />
            <Text label="Password of the approver" type="password" value={password} onChange={setPassword} required autoComplete="off" />
            {codeAsked && <Text label="Code from your authenticator app" value={code} onChange={setCode} required autoFocus autoComplete="off" maxLength={20} hint="If your phone is lost, type one of your spare codes" />}
          </Form>
        ) : asked ? <>
          <p role="status">Waiting for an answer. It was sent to everyone who may approve, on their Approvals screen.</p>
          <Problem text={error} />
          <div className="actions end"><button onClick={close}>Take the request back</button><button onClick={() => setSigning(true)}>Approve on this device</button></div>
        </> : (
          <Form label="Send the request" onCancel={close} save={ask}>
            <Text label="Note for the approver" value={note} onChange={setNote} maxLength={300} autoFocus />
            <button type="button" onClick={() => setSigning(true)}>Approve on this device</button>
          </Form>
        )}
    </Dialog>
  );
}
