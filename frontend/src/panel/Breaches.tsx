import { useState } from 'react';
import { post } from '../api';
import type { ServiceNotice } from '../notices';
import { BreachesPage, type SavedBreach } from '../pages/Breaches';
import { Dialog, Form, Loading, matches, Tag, useLoad, useMe } from '../ui';
import type { Shop } from './Shops';

interface Ours extends SavedBreach { shops: { id: string; name: string; done: boolean }[] }

export function ServiceBreachesPage() {
  const { can } = useMe();
  const edit = can('privacy.breaches.edit');
  const { data } = useLoad<Pick<ServiceNotice, 'name' | 'privacy_name' | 'privacy_phone' | 'privacy_email'>>('privacy-contact');
  const contact = data ?? { name: 'RetailersWish', privacy_name: '', privacy_phone: '', privacy_email: '' };
  return <BreachesPage name={contact.name} contact={contact} edit={edit}
    columns={[{ title: 'Shops told', get: (row) => (row as Ours).shops.length }]}
    extra={(row, reload) => <Told row={row as Ours} edit={edit} onTold={reload} />} />;
}

function Told({ row, edit, onTold }: { row: Ours; edit: boolean; onTold: () => void }) {
  const [telling, setTelling] = useState(false);
  return <div className="card"><h2>Shops that know</h2>
    <p>The shops decide about their customers’ data, so each affected shop has to know without delay. It then tells its own people. Save your changes below before you tell them.</p>
    {row.shops.length > 0 && <p>{row.shops.map((one) => <span key={one.id}>{one.name} {one.done ? <Tag tone="good">Finished</Tag> : <Tag tone="warn">Open</Tag>} </span>)}</p>}
    {edit && <button onClick={() => setTelling(true)}>Tell shops</button>}
    {telling && <Tell row={row} onClose={() => setTelling(false)} onDone={() => { setTelling(false); onTold(); }} />}
  </div>;
}

function Tell({ row, onClose, onDone }: { row: Ours; onClose: () => void; onDone: () => void }) {
  const { data, error } = useLoad<Shop[]>('shops');
  const [every, setEvery] = useState(false);
  const [chosen, setChosen] = useState<string[]>(() => row.shops.map((one) => one.id));
  const [search, setSearch] = useState('');
  const open = data?.filter((one) => one.state !== 'closed' || chosen.includes(one.id)) ?? [];
  const shown = (search ? matches(open, search) : open).slice(0, 100);
  return <Dialog title="Tell shops" onClose={onClose}>{!data ? <Loading error={error} /> : <Form label="Tell them" onCancel={onClose} save={async () => {
    if (!every && !chosen.length) throw new Error('Choose a shop');
    await post(`breaches/${row.id}/tell`, { shops: every ? null : chosen });
    onDone();
  }}>
    <p>They see it at the top of every page until they have finished it. Telling a shop again brings its text up to date, except for a finished one.</p>
    <label className="check"><input type="checkbox" checked={every} onChange={(event) => setEvery(event.target.checked)} /> Every shop</label>
    {!every && <><input type="search" aria-label="Search shops" placeholder="Search shops" value={search} onChange={(event) => setSearch(event.target.value)} />
      <div className="kinds">{shown.map((one) => <label key={one.id} className="check"><input type="checkbox" checked={chosen.includes(one.id)}
        onChange={(event) => setChosen(event.target.checked ? [...chosen, one.id] : chosen.filter((id) => id !== one.id))} /> {one.name}</label>)}</div></>}
  </Form>}</Dialog>;
}
