// Shows the screens in another language. The screens are written in English, and a dictionary
// such as hi.ts has the other words. What it does not have stays in English.
//
// Words are swapped in the page itself, in one place, so no screen has to know about it. Table
// cells are left alone, because the shop's own data is in them. Bills are always in English.

export const LANGUAGES: Record<string, string> = { en: 'English', hi: 'हिन्दी' };
const KEY = 'language';
const ATTRIBUTES = ['placeholder', 'aria-label', 'title'];
const LEAVE = '#print, textarea, button[lang], .customer, .item-name, td:not(:has(> .tag, > button))';

export const language = () => { try { return localStorage.getItem(KEY) ?? 'en'; } catch { return 'en'; } };
export function chooseLanguage(to: string) {
  localStorage.setItem(KEY, to);
  location.reload();
}

/** The same text in the other language with its spaces kept, or null when there is no word for it. */
export function translated(text: string, words: Record<string, string>): string | null {
  const [, before, inside, after] = /^(\s*)([\s\S]*?)(\s*)$/.exec(text)!;
  const found = Object.hasOwn(words, inside) ? words[inside] : undefined;
  return found ? before + found + after : null;
}

export async function startLanguage(): Promise<void> {
  if (language() !== 'hi') return;
  const { WORDS } = await import('./hi');
  document.documentElement.lang = 'hi';
  const text = (node: Text) => {
    if (node.parentElement?.closest(LEAVE)) return;
    const next = translated(node.data, WORDS);
    if (next && next !== node.data) node.data = next;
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
  new MutationObserver((changes) => {
    for (const change of changes) {
      if (change.type === 'characterData') text(change.target as Text);
      else if (change.type === 'attributes') element(change.target as Element);
      else change.addedNodes.forEach(all);
    }
  }).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRIBUTES });
  all(document.body);
}
