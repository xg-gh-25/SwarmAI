/**
 * pageCompare — two versions of an HTML page compared by what they say
 * (docs/design/2026-12-27-canvas-review-in-place.md §4).
 *
 * A page is untrusted. It is parsed (DOMParser), which runs no script and loads nothing, and
 * then read ONCE into plain objects (`read`), with a limit on its size; everything else works
 * on those. The parsed document is not asked again: a page can name a form's field
 * `parentElement` and make the form answer with it (so `read` uses the prototypes' own
 * accessors), and a selector or a serialized element per part would cost the square of the
 * page's size. A page past the limits is not compared: `unknown`, no changes.
 *
 * - `pageChanges`: the parts of the newer one that are new or say something else, each with a
 *   path and its words so that the page's own script can find it (templates/canvas/page.js), and
 *   the words that are gone.
 * - `comparePages`: for the comments on a page, whether something changed at the place of one,
 *   and where that place is now.
 *
 * What a page's script draws is not in its source, so it is not compared.
 *
 * @exports pageChanges, comparePages, follow and plain (for ../pageEdit/pageText), and the types
 */
import { computeLineDiff } from '../../../utils/lineDiff';
import { cutText } from '../../../utils/wellFormed';

/** A part of a page, for its script: where it is, and what it says to be sure of it. */
export interface PagePart { path: string; text: string }
export interface GonePart {
  text: string;
  /** Which of `parts` stands in its place; null: nothing does. */
  at: number | null;
}
export interface PageChanges { parts: PagePart[]; gone: GonePart[] }

export type Outcome = 'changed' | 'unchanged' | 'unknown';

const INLINE = /^(a|abbr|b|bdi|bdo|br|cite|code|data|dfn|em|font|i|kbd|label|mark|q|s|samp|small|span|strong|sub|sup|time|tt|u|var|wbr)$/;
const SILENT = /^(script|style|noscript|template|head|title)$/;
const MAX_PART = 500;
/** page.js's own limit. */
const MAX_PATH = 2000;
/** As many parts as the page is asked to outline. */
const MAX_PARTS = 300;
const MAX_CHARS = 5_000_000;
const MAX_NODES = 150_000;
const MAX_DEPTH = 1000;

const squeeze = (t: string) => t.replace(/\s+/g, ' ').trim();
/** Its letters only: how the words are broken into lines and spaces says nothing. */
export const plain = (t: string) => t.replace(/\s+/g, '').toLowerCase();

/* ------------------------------ the page as plain objects ------------------------------ */

export interface El {
  tag: string;
  id: string;
  slide: string;
  attributes: [string, string][];
  kids: (El | string)[];
  parent: El | null;
  /** Its place among its parent's elements of this tag, from 1. */
  nth: number;
  html: boolean;
  /** Of all of its source; equal for equal elements. */
  print: string;
}
export interface Page { body: El | null; all: El[]; names?: Map<string, El | null> }

const getter = <T, V>(proto: T, name: keyof T) => {
  const { get } = Object.getOwnPropertyDescriptor(proto, name)!;
  return (of: T) => get!.call(of) as V;
};
const firstChild = getter<Node, Node | null>(Node.prototype, 'firstChild');
const nextSibling = getter<Node, Node | null>(Node.prototype, 'nextSibling');
const nodeType = getter<Node, number>(Node.prototype, 'nodeType');
const nodeValue = getter<Node, string | null>(Node.prototype, 'nodeValue');
const localName = getter<Element, string>(Element.prototype, 'localName');
const namespace = getter<Element, string | null>(Element.prototype, 'namespaceURI');
const attributes = getter<Element, NamedNodeMap>(Element.prototype, 'attributes');

/** Two 32-bit sums of a text, one after another (cyrb53). */
function printOf(text: string): string {
  let a = 0xdeadbeef;
  let b = 0x41c6ce57;
  for (let i = 0; i < text.length; i++) {
    const c = text.charCodeAt(i);
    a = Math.imul(a ^ c, 2654435761);
    b = Math.imul(b ^ c, 1597334677);
  }
  return `${(a >>> 0).toString(36)}.${(b >>> 0).toString(36)}`;
}

/** Null: too large to be compared. */
function read(source: string): Page | null {
  if (source.length > MAX_CHARS) return null;
  const doc = new DOMParser().parseFromString(source, 'text/html');
  const page: Page = { body: null, all: [] };
  const walk = (node: Element, parent: El | null, nth: number, depth: number): El | null => {
    if (depth > MAX_DEPTH || page.all.length >= MAX_NODES) return null;
    const list = Array.from(attributes(node), (at): [string, string] => [at.name, at.value]);
    const attribute = (name: string) => list.find(([n]) => n === name)?.[1] ?? '';
    const el: El = {
      tag: localName(node), id: attribute('id'), slide: attribute('data-slide-id'), attributes: list, kids: [], parent, nth,
      html: namespace(node) === 'http://www.w3.org/1999/xhtml', print: '',
    };
    page.all.push(el);
    if (!page.body && el.tag === 'body' && el.html) page.body = el;
    const seen = new Map<string, number>();
    const prints: string[] = [];
    for (let kid = firstChild(node); kid; kid = nextSibling(kid)) {
      const type = nodeType(kid);
      if (type === 3) {
        const text = nodeValue(kid) ?? '';
        el.kids.push(text);
        prints.push(squeeze(text));
      } else if (type === 1) {
        const tag = localName(kid as Element);
        const n = (seen.get(tag) ?? 0) + 1;
        seen.set(tag, n);
        const child = walk(kid as Element, el, n, depth + 1);
        if (!child) return null;
        el.kids.push(child);
        prints.push(`<${child.print}>`);
      }
    }
    el.print = printOf(`${el.tag}\n${list.map(([n, v]) => `${n}=${squeeze(v)}`).join('\n')}\n\n${prints.filter(Boolean).join('\n')}`);
    return el;
  };
  // the document itself may be asked for by a name of its page's too
  for (let top = firstChild(doc); top; top = nextSibling(top)) {
    if (nodeType(top) === 1) return walk(top as Element, null, 1, 0) ? page : null;
  }
  return page;
}

const textOf = (el: El): string => el.kids.map((k) => (typeof k === 'string' ? k : SILENT.test(k.tag) ? '' : textOf(k))).join('');

/* ------------------------------ paths, as page.js writes them ------------------------------ */

const slideSelector = (el: El) => `[data-slide-id="${CSS.escape(el.slide)}"]`;
const idSelector = (el: El) => `#${CSS.escape(el.id)}`;
const step = (el: El) => `${CSS.escape(el.tag)}:nth-of-type(${el.nth})`;

/** What a selector of one id or slide finds; null: several, so it names none. */
function named(page: Page): Map<string, El | null> {
  if (page.names) return page.names;
  const out = page.names = new Map<string, El | null>();
  const add = (selector: string, el: El) => out.set(selector, out.has(selector) ? null : el);
  for (const el of page.all) {
    if (el.slide && el.slide.length <= MAX_PATH) add(slideSelector(el), el);
    if (el.id && el.id.length <= MAX_PATH) add(idSelector(el), el);
  }
  return out;
}

/** The page script's `pathOf`: they must name an element alike. '': too long to name it. */
function pathOf(el: El, { body }: Page, names: Map<string, El | null>): string {
  const parts: string[] = [];
  let at: El | null = el;
  let length = 0;
  for (; at && at !== body && at.parent; at = at.parent) {
    // not even read when it is too long: hundreds of parts may be in one such element
    if (Math.max(at.slide.length, at.id.length, at.tag.length) > MAX_PATH || (length += at.tag.length) > MAX_PATH) return '';
    const own: string = at.slide ? slideSelector(at) : at.id ? idSelector(at) : '';
    if (own && names.get(own) === at) { parts.unshift(own); at = null; break; }
    parts.unshift(step(at));
  }
  if (at) parts.unshift('body');
  const path = parts.join(' > ');
  return path.length <= MAX_PATH ? path : '';
}

/** The element a path of that form leads to. Any other selector leads nowhere: the path of a
 *  comment came from a page. */
export function follow(page: Page, path: string): El | null {
  const [head, ...rest] = path.split(' > ');
  let at: El | null = head === 'body' ? page.body : named(page).get(head) ?? null;
  for (const part of rest) at = at?.kids.find((k): k is El => typeof k !== 'string' && step(k) === part) ?? null;
  return at;
}

/* ------------------------------ what changed ------------------------------ */

/** The parts of a page that say something, in order: each element with words of its own (those
 *  of the inline elements in it too), and each picture. */
function partsOf(page: Page): { el: El; key: string; text: string }[] {
  const said = new Map<El, string[]>();
  const add = (el: El, words: string) => { const list = said.get(el); if (list) list.push(words); else said.set(el, [words]); };
  const walk = (node: El, block: El) => {
    for (const kid of node.kids) {
      if (typeof kid === 'string') { if (kid.trim() || said.has(block)) add(block, kid); continue; }
      if (SILENT.test(kid.tag)) continue;
      if (kid.tag === 'img') add(kid, kid.attributes.find(([n]) => n === 'alt')?.[1] ?? '');
      else if (kid.tag === 'br') add(block, ' ');
      else walk(kid, INLINE.test(kid.tag) || !kid.html ? block : kid);
    }
  };
  if (page.body) walk(page.body, page.body);
  return [...said].map(([el, words]) => {
    const text = squeeze(words.join(''));
    const src = el.tag === 'img' ? ` ${squeeze(el.attributes.find(([n]) => n === 'src')?.[1] ?? '')}` : '';
    return { el, text, key: `${el.tag}${src} ${text}` };
  }).filter((p) => p.text || p.el.tag === 'img');
}

interface Part { el: El; key: string; text: string }
/** What stands where: a part of the old page and the one it is now, or what took its place.
 *  `same`: it says the same. */
interface Row { old: Part | null; now: Part | null; same: boolean }

function align(was: Page, is: Page): Row[] {
  const [old, parts] = [partsOf(was), partsOf(is)];
  return computeLineDiff(old.map((p) => p.key).join('\n'), parts.map((p) => p.key).join('\n')).map((l) => ({
    old: l.type === 'added' ? null : old[l.oldLineNumber! - 1] ?? null, now: l.type === 'removed' ? null : parts[l.newLineNumber! - 1] ?? null, same: l.type === 'unchanged' }));
}
/** The rows between two parts that stayed. */
function runs(rows: Row[]): { gone: Part[]; came: Part[] }[] {
  const out = [{ gone: [] as Part[], came: [] as Part[] }];
  for (const r of rows) {
    const run = out[out.length - 1];
    if (r.same) out.push({ gone: [], came: [] });
    else if (r.now) run.came.push(r.now);
    else if (r.old) run.gone.push(r.old);
  }
  return out;
}

export function pageChanges(before: string, now: string): PageChanges {
  const out: PageChanges = { parts: [], gone: [] };
  const [was, is] = [read(before), read(now)];
  if (!was || !is) return out;
  const names = named(is);
  for (const { gone, came } of runs(align(was, is))) {
    const first = out.parts.length;
    for (const p of came.slice(0, MAX_PARTS - first)) out.parts.push({ path: pathOf(p.el, is, names), text: cutText(p.text, MAX_PART) });
    const last = out.parts.length - 1;
    for (const [i, p] of gone.entries()) {
      if (p.text && out.gone.length < MAX_PARTS) out.gone.push({ text: cutText(p.text, MAX_PART), at: last < first ? null : Math.min(first + i, last) });
    }
  }
  return out;
}

/** What decides the looks of a page from outside its elements. */
const look = (page: Page) => page.all.filter((e) => e.tag === 'style' || e.tag === 'script' || e.tag === 'link').map((e) => e.print).join();
const inside = (el: El, box: El) => { for (let at: El | null = el; at; at = at.parent) if (at === box) return true; return false; };

export interface ComparedPages {
  /** Did the element a comment is about change?
   *  `unknown`: the place cannot be told in them (a script drew it, or it went somewhere else),
   *  or it is as it was while the page's styles or scripts are not: they may have changed its
   *  looks. */
  outcome: (path: string, quote: string) => Outcome;
  /** Where it is now, or what took its place. Null: nothing did. Undefined: it cannot be told. */
  place: (path: string) => string | null | undefined;
}

/** Two versions of a page, each read once however many comments are on it. */
export function comparePages(before: string, now: string): ComparedPages {
  const [was, is] = before === now ? [null, null] : [read(before), read(now)];
  if (!was || !is) return { outcome: () => (before === now ? 'unchanged' : 'unknown'), place: () => undefined };
  const unchanged = (): Outcome => (look(was) === look(is) ? 'unchanged' : 'unknown');
  const [wordsWas, wordsIs] = [was, is].map((p) => { let words: string | undefined; return () => (words ??= p.body ? plain(textOf(p.body)) : ''); });
  return {
    outcome(path, quote) {
      const words = plain(quote.replace(/…$/, ''));
      const old = follow(was, path);
      // the path was read in the page as it ran: here it may lead elsewhere
      if (old && (!words || plain(textOf(old)).includes(words) || old.attributes.some(([, v]) => plain(v) === words))) {
        const el = follow(is, path);
        if (el?.print === old.print) return unchanged();
        // something put before it moves it on: it is as it was, one place further
        const alike = (page: Page) => page.all.filter((e) => e.print === old.print).length;
        if (alike(is) >= alike(was)) return unchanged();
        if (el?.tag === old.tag) return 'changed';
      }
      return words && wordsWas().includes(words) && !wordsIs().includes(words) ? 'changed' : 'unknown';
    },
    place(path) {
      const old = follow(was, path);
      if (!old) return undefined;
      const rows = align(was, is);
      const now = new Map<El, El | null>();
      for (const r of rows) if (r.same && r.old && r.now) now.set(r.old.el, r.now.el);
      for (const { gone, came } of runs(rows)) gone.forEach((p, i) => now.set(p.el, came[Math.min(i, came.length - 1)]?.el ?? null));
      const mine = [...now].filter(([el]) => inside(el, old) || inside(old, el));
      if (!mine.length) return undefined;
      const el = mine.find(([, n]) => n)?.[1];
      if (!el) return null;
      // all of what the comment was on, when that is still round it
      const box = follow(is, path);
      return box && box.tag === old.tag && inside(el, box) ? path : pathOf(el, is, named(is)) || undefined;
    },
  };
}
