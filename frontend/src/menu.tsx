// The list of pages: a search, the pages that this person pinned, and all others in closed groups.
import { useEffect, useRef, useState } from 'react';
import { said } from './language';

export interface MenuTab { path: string; label: string; group: string; hidden?: boolean; words?: string }

/** So few pages that a cashier sees them all at once. */
const FEW = 16;
/** What most shops open every day, until somebody pins their own. */
const USUAL = ['counter', 'bills', 'refills', 'field', 'items', 'stock', 'purchases', 'customers', 'suppliers', 'expenses', 'closing'];

function savedPins(key: string): string[] {
  try { return JSON.parse(localStorage.getItem(key) ?? 'null') ?? USUAL; } catch { return USUAL; }
}

export function Menu({ tabs, path, person }: { tabs: MenuTab[]; path: string; person: string }) {
  const key = `pinned:${person}`;
  const [pins, setPins] = useState(() => savedPins(key));
  const [find, setFind] = useState('');
  const box = useRef<HTMLInputElement>(null);
  const shown = tabs.filter((one) => !one.hidden);
  const few = shown.length <= FEW;
  useEffect(() => {
    if (few) return;
    const press = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== 'k' || !(event.ctrlKey || event.metaKey)) return;
      event.preventDefault();
      box.current?.focus();
    };
    window.addEventListener('keydown', press);
    return () => window.removeEventListener('keydown', press);
  }, [few]);

  const toggle = (one: string) => {
    const next = pins.includes(one) ? pins.filter((other) => other !== one) : [...pins, one];
    setPins(next);
    try { localStorage.setItem(key, JSON.stringify(next)); } catch { /* A private window forgets it. */ }
  };
  const link = (one: MenuTab, id?: string) => (
    <a key={one.path} id={id} href={`#/${one.path}`} aria-current={one.path === path ? 'page' : undefined} onClick={() => setFind('')}>{one.label}</a>
  );
  const groups = [...new Set(shown.map((one) => one.group))].filter(Boolean);
  const top = shown.filter((one) => !one.group);
  if (few) {
    return <><div className="group">{top.map((one) => link(one))}</div>{groups.map((group) => (
      <div key={group} className="group"><h2>{group}</h2>{shown.filter((one) => one.group === group).map((one) => link(one))}</div>
    ))}</>;
  }
  const words = find.trim().toLowerCase().split(/\s+/);
  const found = !find.trim() ? null : shown.filter((one) => {
    const text = `${one.label} ${said(one.label)} ${one.group} ${said(one.group)} ${one.words ?? ''}`.toLowerCase();
    return words.every((word) => text.includes(word));
  }).sort((a, b) => Number(!starts(a, find)) - Number(!starts(b, find)));
  return <>
    <input ref={box} type="search" className="find" aria-label="Find a page" placeholder="Find a page (Ctrl K)" value={find} onChange={(event) => setFind(event.target.value)}
      onKeyDown={(event) => {
        if (event.key === 'Escape') setFind('');
        if (event.key !== 'Enter' || !found?.length) return;
        location.hash = `#/${found[0].path}`;
        setFind('');
      }} />
    {found ? <div className="group">{found.map((one) => link(one))}{!found.length && <p className="quiet">No page has this name.</p>}</div> : <>
      <div className="group">{top.map((one) => link(one))}</div>
      <div className="group"><h2>Pinned</h2>{shown.filter((one) => one.group && pins.includes(one.path)).map((one) => link(one))}</div>
      {groups.map((group) => {
        const inside = shown.filter((one) => one.group === group);
        return (
          <details key={group} className="group" open={inside.some((one) => one.path === path && !pins.includes(path))}>
            <summary>{group}</summary>
            {inside.map((one) => {
              const pinned = pins.includes(one.path), what = pinned ? 'Take off the pinned pages' : 'Pin to the top';
              return <div key={one.path} className="row">{link(one, `menu-${one.path}`)}
                <button className="pin" aria-pressed={pinned} title={what} aria-label={what} aria-describedby={`menu-${one.path}`} onClick={() => toggle(one.path)}>{pinned ? '★' : '☆'}</button></div>;
            })}
          </details>
        );
      })}
    </>}
  </>;
}

const starts = (one: MenuTab, text: string) => [one.label, said(one.label)].some((label) => label.toLowerCase().startsWith(text.trim().toLowerCase()));
