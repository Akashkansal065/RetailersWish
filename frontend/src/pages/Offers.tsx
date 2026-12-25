import { useMemo, useState } from 'react';
import { patch, post, type Item } from '../api';
import { day, isoDay, percent, quantity, rupees } from '../format';
import type { Offer, OfferKind } from '../offers';
import { Amount, Dialog, Field, Finder, Form, Loading, NumberInput, Page, Pick, Table, Tag, Text, useLoad, useMe } from '../ui';
import { Field2 } from './Items';
import { LevelsDialog, type Level } from './Members';
import { RebatesDialog } from './SellingMore';

interface Listed extends Offer { given: number; bills: number }

const KINDS: [OfferKind, string][] = [
  ['percent', 'Percent off items'], ['price', 'Special price for items'], ['buy_get', 'Buy some, get some free'],
  ['combo', 'Combo: several items for one price'], ['bill_percent', 'Percent off a large bill'], ['bill_amount', 'Amount off a large bill'], ['other_free', 'Another item free'],
];

function terms(offer: Offer): string {
  const on = offer.scope === 'all' ? 'everything' : offer.scope === 'items' ? `${offer.items.length} item${offer.items.length === 1 ? '' : 's'}` : offer.scope_name;
  const from = offer.least ? `, from ${quantity(offer.least)}` : '';
  switch (offer.kind) {
    case 'percent': return `${percent(offer.value)} off ${on}${from}`;
    case 'price': return `${rupees(offer.value)} each for ${on}${from}`;
    case 'buy_get': return `Buy ${offer.buy} get ${offer.get} ${offer.value === 10000 ? 'free' : `at ${percent(offer.value)} off`} on ${on}`;
    case 'other_free': return `${offer.get} of another item ${offer.value === 10000 ? 'free' : `at ${percent(offer.value)} off`} ${offer.spend ? `on bills from ${rupees(offer.spend)}` : `with every ${offer.buy} of ${on}`}`;
    case 'combo': return `${offer.items.reduce((all, one) => all + one.qty, 0) / 1000} pieces for ${rupees(offer.value)}`;
    case 'bill_percent': return `${percent(offer.value)} off bills from ${rupees(offer.spend)}`;
    case 'bill_amount': return `${rupees(offer.value)} off bills from ${rupees(offer.spend)}`;
  }
}
function state(offer: Offer): [string, 'good' | 'warn' | ''] {
  if (!offer.active) return ['Stopped', ''];
  if (offer.starts > isoDay()) return ['Not started', 'warn'];
  return offer.ends && offer.ends < isoDay() ? ['Ended', ''] : ['Running', 'good'];
}

export function OffersPage() {
  const { can } = useMe();
  const { data, error, reload } = useLoad<Listed[]>('offers');
  const items = useLoad<Item[]>(can('items.list.view') ? 'items?active_only=true' : null);
  const [open, setOpen] = useState<Listed | 'new'>();
  const [levels, setLevels] = useState(false);
  const [rebates, setRebates] = useState(false);
  const members = useLoad<Level[]>('member-levels');
  const done = () => { setOpen(undefined); reload(); };
  return (
    <Page title="Offers" actions={<>
      <button onClick={() => setRebates(true)}>Turnover discounts</button>
      <button onClick={() => setLevels(true)}>Member levels</button>
      {can('billing.offers.edit') && <button className="primary" onClick={() => setOpen('new')} disabled={!items.data}>Add offer</button>}</>}>
      {rebates && <RebatesDialog onClose={() => setRebates(false)} />}
      {levels && <LevelsDialog items={items.data ?? []} onClose={() => { setLevels(false); members.reload(); }} />}
      <p className="quiet">Counters apply the best offer by themselves. An item gets one offer, and wholesale prices get none.</p>
      {!data ? <Loading error={error} /> : (
        <Table rows={data} rowKey={(row) => row.id} onRow={setOpen} name="Offers" empty="No offers yet." columns={[
          { title: 'Offer', get: (row) => row.name, show: (row) => <>{row.name} <Tag tone={state(row)[1]}>{state(row)[0]}</Tag></> },
          { title: 'Gives', get: terms },
          ...(data.some((row) => row.level_id) ? [{ title: 'Only for', get: (row: Listed) => members.data?.find((one) => one.id === row.level_id)?.name ?? '' }] : []),
          ...(data.some((row) => row.code) ? [{ title: 'Code', get: (row: Listed) => row.code && `${row.code}${row.max_uses ? `, ${row.bills} of ${row.max_uses} used` : ''}` }] : []),
          { title: 'First day', get: (row) => row.starts, show: (row) => day(row.starts) },
          { title: 'Last day', get: (row) => row.ends, show: (row) => (row.ends ? day(row.ends) : 'No end') },
          { title: 'Bills', get: (row) => row.bills },
          { title: 'Given so far', get: (row) => row.given, kind: 'money' },
        ]} />
      )}
      {open === 'new' && <Dialog title="Add offer" onClose={() => setOpen(undefined)} wide><OfferForm levels={(members.data ?? []).filter((one) => one.active)} items={items.data ?? []} onClose={() => setOpen(undefined)} onSaved={done} /></Dialog>}
      {open && open !== 'new' && <OfferDialog offer={open} items={items.data ?? []} onClose={() => setOpen(undefined)} onSaved={done} />}
    </Page>
  );
}

function OfferDialog({ offer, items, onClose, onSaved }: { offer: Listed; items: Item[]; onClose: () => void; onSaved: () => void }) {
  const { can } = useMe();
  const [name, setName] = useState(offer.name);
  const [ends, setEnds] = useState(offer.ends ?? '');
  const [active, setActive] = useState(offer.active);
  const names = new Map(items.map((item) => [item.id, item.name]));
  return (
    <Dialog title={offer.name} onClose={onClose}>
      <p><b>{terms(offer)}</b>, from {day(offer.starts)}</p>
      {offer.gift_id && <p>The other item: {names.get(offer.gift_id) ?? 'An item no longer on sale'}</p>}
      {offer.items.length > 0 && <ul>{offer.items.slice(0, 50).map((one) => <li key={one.item_id}>{offer.kind === 'combo' && `${quantity(one.qty)} × `}{names.get(one.item_id) ?? 'An item no longer on sale'}</li>)}</ul>}
      {offer.items.length > 50 && <p>and {offer.items.length - 50} more</p>}
      {can('billing.offers.edit') && (
        <Form onCancel={onClose} save={async () => { await patch(`offers/${offer.id}`, { name, ends: ends || null, active }); onSaved(); }}>
          <Text label="Name on the bill" value={name} onChange={setName} required maxLength={120} />
          <Field label="Last day" hint="Empty means no end"><input type="date" value={ends} min={offer.starts} onChange={(e) => setEnds(e.target.value)} /></Field>
          <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Running</label>
          <p className="quiet">What an offer gives cannot be changed, so that old bills stay clear. Stop this one and add another. Counters notice within 5 minutes.</p>
        </Form>
      )}
    </Dialog>
  );
}

function OfferForm({ items, levels, onClose, onSaved }: { items: Item[]; levels: Level[]; onClose: () => void; onSaved: () => void }) {
  const [id] = useState(() => crypto.randomUUID());
  const [name, setName] = useState('');
  const [kind, setKind] = useState<OfferKind>('percent');
  const [scope, setScope] = useState('items');
  const [group, setGroup] = useState('');
  const [value, setValue] = useState<number | null>(null);
  const [buy, setBuy] = useState<number | null>(2);
  const [free, setFree] = useState<number | null>(1);
  const [spend, setSpend] = useState<number | null>(null);
  const [starts, setStarts] = useState(isoDay());
  const [ends, setEnds] = useState('');
  const [chosen, setChosen] = useState<{ item: Item; qty: number | null }[]>([]);
  const [level, setLevel] = useState('');
  const [code, setCode] = useState('');
  const [least, setLeast] = useState<number | null>(null);
  const [most, setMost] = useState<number | null>(null);
  const [gift, setGift] = useState<Item>();
  const [large, setLarge] = useState(false);
  const other = kind === 'other_free';
  const onBill = kind.startsWith('bill'), combo = kind === 'combo';
  const from = combo ? 'items' : scope;
  const groups = useMemo(() => (from === 'category' || from === 'brand'
    ? [...new Set(items.map((item) => item[from]).filter(Boolean))].sort() : []), [items, from]);
  const add = (item: Item) => setChosen((old) => (old.some((one) => one.item.id === item.id) ? old : [...old, { item, qty: 1000 }]));
  const label = { percent: 'Percent off', price: 'Price of each (GST included)', buy_get: 'Percent off the free ones (100 is free)', combo: 'Price of the combo (GST included)', bill_percent: 'Percent off', bill_amount: 'Amount off', other_free: 'Percent off the other item (100 is free)' }[kind];
  return (
    <Form onCancel={onClose} save={async () => {
      if (other && !gift) throw new Error('Choose the other item');
      if (from === 'items' && !onBill && !(other && large) && !chosen.length) throw new Error('Choose at least one item');
      await post('offers', {
        id, name, kind, scope: onBill || (other && large) ? 'all' : from, scope_name: group, value, buy: kind === 'buy_get' || (other && !large) ? buy : 0, get: kind === 'buy_get' || other ? free : 0, gift_id: other ? gift!.id : null,
        spend: onBill || (other && large) ? spend ?? 0 : 0, least: kind === 'percent' || kind === 'price' ? least ?? 0 : 0, starts, ends: ends || null, level_id: level || null, code: code.trim(), max_uses: code.trim() ? most || null : null,
        items: onBill || (other && large) || from !== 'items' ? [] : chosen.map((one) => ({ item_id: one.item.id, qty: combo ? one.qty ?? 0 : 1000 })),
      });
      onSaved();
    }}>
      <Text label="Name on the bill" value={name} onChange={setName} required maxLength={120} autoFocus placeholder="Diwali offer" />
      <Pick label="What it gives" value={kind} onChange={(next) => { setKind(next as OfferKind); setValue(next === 'buy_get' || next === 'other_free' ? 10000 : null); }} options={KINDS} />
      {other && <>
        <Field label="The other item">{gift ? <span className="chosen">{gift.name} <button type="button" className="plain" onClick={() => setGift(undefined)}>Change</button></span>
          : <Finder list={items} onPick={setGift} label="The other item" placeholder="Scan or type an item" />}</Field>
        <Pick label="The customer gets it" value={large ? 'bill' : 'items'} onChange={(next) => setLarge(next === 'bill')} options={[['items', 'With so many of some items'], ['bill', 'On a large bill']]} />
        <Field2>{large ? <Amount label="On bills from" value={spend} onChange={setSpend} required /> : <Amount label="With every" places={0} value={buy} onChange={setBuy} required />}
          <Amount label="How many of the other item" places={0} value={free} onChange={setFree} required /></Field2>
        <p className="quiet">The counter tells the cashier to add the other item. Its price then comes off the bill.</p></>}
      {kind === 'buy_get' && <Field2>
        <Amount label="Buy" places={0} value={buy} onChange={setBuy} required /><Amount label="Get" places={0} value={free} onChange={setFree} required /></Field2>}
      <Field2>
        <Amount label={label} value={value} onChange={setValue} required />
        {(kind === 'percent' || kind === 'price') && <Amount label="From this quantity" places={3} value={least} onChange={setLeast} hint="Of all these items together. For slabs, add an offer for each. The best one counts." />}
        {onBill && <Amount label="On bills from" value={spend} onChange={setSpend} required />}
      </Field2>
      {!onBill && !combo && !(other && large) && <Pick label="Which items" value={scope} onChange={(next) => { setScope(next); setGroup(''); }}
        options={[['items', 'Chosen items'], ['category', 'A category'], ['brand', 'A brand'], ['all', 'Everything']]} />}
      {!onBill && (from === 'category' || from === 'brand') && <Pick label={from === 'brand' ? 'Brand' : 'Category'} value={group} onChange={setGroup} required
        options={[['', groups.length ? 'Choose' : `No item has a ${from} yet`], ...groups.map((one): [string, string] => [one, one])]} />}
      {!onBill && !(other && large) && from === 'items' && <>
        <Finder list={items} onPick={add} label="Add an item" placeholder="Scan or type an item" />
        <ul className="plain-list">{chosen.map((one) => (
          <li key={one.item.id}><span>{one.item.name}, {rupees(one.item.price)}</span>
            {combo && <NumberInput places={3} aria-label={`How many ${one.item.name}`} value={one.qty} required
              onChange={(qty) => setChosen((old) => old.map((other) => (other === one ? { ...other, qty } : other)))} />}
            <button type="button" className="plain" aria-label={`Remove ${one.item.name}`} onClick={() => setChosen((old) => old.filter((other) => other !== one))}>✕</button></li>
        ))}</ul>
      </>}
      <Field2>
        <Text label="Coupon code" value={code} onChange={setCode} pattern="[A-Za-z0-9\-]{3,20}" title="3 to 20 letters, digits or -" hint="Empty gives the offer to everyone" />
        {code.trim() && <Amount label="On this many bills at most" places={0} value={most} onChange={setMost} hint="Empty means no limit" />}
      </Field2>
      {levels.length > 0 && <Pick label="Who gets it" value={level} onChange={setLevel} options={[['', 'Everyone'], ...levels.map((one): [string, string] => [one.id, `Only ${one.name} members`])]} />}
      <Field2>
        <Field label="First day"><input type="date" value={starts} required onChange={(e) => setStarts(e.target.value)} /></Field>
        <Field label="Last day" hint="Empty means no end"><input type="date" value={ends} min={starts} onChange={(e) => setEnds(e.target.value)} /></Field>
      </Field2>
    </Form>
  );
}
