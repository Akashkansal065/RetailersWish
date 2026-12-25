// Shows the screens in another language. The screens are written in English, and a dictionary
// such as hi.ts has the other words. What it does not have stays in English.
//
// Words are swapped in the page itself, in one place, so no screen has to know about it. In a
// table cell only the app's own words are swapped, because the shop's data is there too. Bills
// are always in English.
//
// In the dictionary {} stands for a value, such as an amount. The other language may put the
// values in another order, with {1} for the first one, {2} for the second and so on.

export const LANGUAGES: Record<string, string> = { en: 'English', hi: 'हिन्दी', gu: 'ગુજરાતી', mr: 'मराठी', ta: 'தமிழ்' };
const WORDS_OF: Record<string, () => Promise<{ WORDS: Record<string, string> }>> = {
  hi: () => import('./hi'), gu: () => import('./gu'), mr: () => import('./mr'), ta: () => import('./ta'),
};
const KEY = 'language';
const ATTRIBUTES = ['placeholder', 'aria-label', 'title'];
const LEAVE = '#print, textarea, button[lang], .customer, .item-name';
const CELL = 'td:not(:has(> .tag, > button, > select.words))';

export const language = () => { try { return localStorage.getItem(KEY) ?? 'en'; } catch { return 'en'; } };
export function chooseLanguage(to: string) {
  localStorage.setItem(KEY, to);
  location.reload();
}

type Words = Record<string, string>;
interface Pattern { long: string; test: RegExp; to: string }
const made = new WeakMap<Words, Pattern[]>();
const escaped = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** The entries with values in them, the most exact ones first. */
function patterns(words: Words): Pattern[] {
  let found = made.get(words);
  if (!found) {
    const size = (key: string) => key.replaceAll('{}', '').length;
    found = Object.keys(words).filter((key) => key.includes('{}')).sort((a, b) => size(b) - size(a)).map((key) => {
      const parts = key.split('{}');
      return { long: parts.reduce((a, b) => (b.length > a.length ? b : a)), test: new RegExp(`^${parts.map(escaped).join('([^]+?)')}$`), to: words[key] };
    });
    made.set(words, found);
  }
  return found;
}

/** The same text in the other language with its spaces kept, or null when there is no word for it. */
export function translated(text: string, words: Words): string | null {
  const [, before, inside, after] = /^([\s☰]*)([^]*?)(\s*)$/.exec(text)!;
  if (!/[A-Za-z]/.test(inside)) return null;
  const plain = inside.replace(/\s+/g, ' ');
  if (Object.hasOwn(words, plain)) return before + words[plain] + after;
  for (const { long, test, to } of patterns(words)) {
    const values = plain.includes(long) && test.exec(plain);
    if (!values) continue;
    let next = 0;
    return before + to.replace(/\{(\d*)\}/g, (_, place) => {
      const value = values[place ? Number(place) : ++next];
      return translated(value, words) ?? value; // "Added item Soap" has a sentence inside a sentence.
    }) + after;
  }
  return null;
}

let chosen: Words | undefined;
/** What the screen shows for this English text, for searching in it. */
export const said = (text: string) => (chosen && translated(text, chosen)) ?? text;

export async function startLanguage(): Promise<void> {
  const load = WORDS_OF[language()];
  if (!load) return;
  const [{ WORDS }, { CELLS }] = await Promise.all([load(), import('./cells')]);
  chosen = WORDS;
  // A whole phrase in a cell is the app's own. A single word could be the name of an item.
  const cells = new Set(CELLS);
  const inCells: Words = Object.fromEntries(Object.entries(WORDS).filter(([key]) => cells.has(key) || (key.includes(' ') && !key.includes('{}'))));
  document.documentElement.lang = language();
  // What React wrote, for each text that we changed.
  const written = new WeakMap<Text, string>();
  const text = (node: Text) => {
    const parent = node.parentElement;
    if (!parent || parent.closest(LEAVE)) return;
    const words = parent.closest(CELL) ? inCells : WORDS;
    // React makes "Interest: ", "₹50" and " in all" three texts, which are one sentence.
    const run = [node];
    while (run[0].previousSibling instanceof Text) run.unshift(run[0].previousSibling);
    for (let last = node.nextSibling; last instanceof Text; last = last.nextSibling) run.push(last);
    const from = run.map((one) => written.get(one) ?? one.data);
    const whole = translated(from.join(''), words);
    run.forEach((one, place) => {
      const to = whole === null ? translated(from[place], words) ?? from[place] : place ? '' : whole;
      if (to === from[place]) written.delete(one); else written.set(one, from[place]);
      if (one.data !== to) one.data = to;
    });
  };
  const element = (one: Element) => {
    if (one.closest(LEAVE)) return;
    for (const name of ATTRIBUTES) {
      const value = one.getAttribute(name), next = value && translated(value, WORDS);
      if (next && next !== value) one.setAttribute(name, next);
    }
  };
  const all = (root: Node) => {
    if (root instanceof Text) return text(root);
    if (!(root instanceof Element)) return;
    element(root);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    while (walker.nextNode()) { if (walker.currentNode instanceof Text) text(walker.currentNode); else element(walker.currentNode as Element); }
  };
  const observer = new MutationObserver((changes) => {
    for (const { type, target } of changes) if (type === 'characterData') written.delete(target as Text);
    for (const change of changes) {
      if (change.type === 'characterData') text(change.target as Text);
      else if (change.type === 'attributes') element(change.target as Element);
      else {
        change.addedNodes.forEach(all);
        // A sentence that lost a part reads differently.
        if (change.removedNodes.length) for (const beside of [change.previousSibling, change.nextSibling]) if (beside instanceof Text) text(beside);
      }
    }
    observer.takeRecords(); // Our own changes.
  });
  all(document.body);
  observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRIBUTES });
}
