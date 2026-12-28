/**
 * pageText — the words of an HTML page and their place in the file
 * (docs/design/2026-12-27-canvas-review-in-place.md §5, direct edits of a page).
 *
 * `findText`: which text node of the file's source the page's claim (`PageNode`) is about, or
 * why that is not certain. `withText`: the source with other words in exactly that place.
 *
 * - The claim only points. What is shown in the box and what is replaced is the file's own
 *   source, never a text the page sent; that is only compared.
 * - The source is parsed as a browser parses it (parse5), with positions. A script may have
 *   moved things since, so a path alone is not certain: the words there must be the ones the
 *   page shows, and unless both have them only once, the text around them must be the source's
 *   too, and say which of the places it is.
 * - Only the characters that change are written: words, entities and line breaks that stay as
 *   they are in the box keep their own source.
 *
 * It brings the parser with it, so it is imported when an edit begins, never before.
 *
 * @exports findText, withText, and the types
 */
import { parse, parseFragment, type DefaultTreeAdapterTypes } from 'parse5';
import { wellFormed } from '../../../utils/wellFormed';
import { AROUND, MAX_NODE, type PageNode } from '../htmlPage';
import { follow, plain, type El, type Page } from '../review/pageCompare';

/** Why no box opens: `drawn`: the source does not say this there, so a script made it;
 *  `unsure`: it does, or may, but the place is not certain; `tooLarge`. */
export type WhyNot = 'drawn' | 'unsure' | 'tooLarge';

/** A piece of the text: its source, and what it shows. */
interface Piece { raw: string; shows: string }

/** One text node of the source, without the white space at its ends. */
export interface FoundText {
  base: string;
  from: number;
  to: number;
  /** What the box shows. */
  shown: string;
  pieces: Piece[];
  /** Line breaks are shown as they are (a `<pre>`). */
  lines: boolean;
  /** The file is not sure to be read as the UTF-8 it is written in: it names another encoding,
   *  or none and has only characters every encoding has. */
  ascii: boolean;
  /** The line end a new line gets. */
  eol: string;
}

const MAX_CHARS = 5_000_000;
const MAX_NODES = 300_000;
const MAX_DEPTH = 1000;
/** So many places with the same words (a table of zeros) are not told apart. */
const MAX_SAME = 2000;
/** Text in these is no text of the page (templates/canvas/page.js has the same list). */
const SILENT = /^(script|style|noscript|template|head|title|textarea|iframe|noembed|noframes|xmp|plaintext)$/;
/** White space as HTML has it: a no-break space is none. */
const SPACES = /[ \t\n\f\r]+/g;
const squeeze = (t: string) => t.replace(SPACES, ' ').replace(/^ | $/g, '');
/** Where a text begins and ends without the white space around it. Step by step: a pattern for
 *  the end tries every run of spaces in it, and a page may hold a very long one. */
function bounds(t: string): [number, number] {
  let from = 0;
  let to = t.length;
  while (from < to && ' \t\n\f\r'.includes(t[from])) from++;
  while (to > from && ' \t\n\f\r'.includes(t[to - 1])) to--;
  return [from, to];
}

interface Text { value: string; from: number; to: number }
interface Source { page: Page; texts: Text[]; of: Map<El, Text[]> }

/** Null: too large. */
function read(source: string): Source | null {
  const out: Source = { page: { body: null, all: [] }, texts: [], of: new Map() };
  let nodes = 0;
  const walk = (node: DefaultTreeAdapterTypes.Element, parent: El | null, nth: number, silent: boolean, depth: number): El | null => {
    if (depth > MAX_DEPTH) return null;
    const value = (name: string) => node.attrs.find((a) => a.name === name)?.value ?? '';
    const el: El = {
      tag: node.tagName, id: value('id'), slide: value('data-slide-id'), attributes: node.attrs.map((a) => [a.name, a.value]), kids: [], parent, nth,
      html: node.namespaceURI === 'http://www.w3.org/1999/xhtml', print: '',
    };
    out.page.all.push(el);
    if (!out.page.body && el.tag === 'body' && el.html) out.page.body = el;
    const quiet = silent || SILENT.test(el.tag.toLowerCase());
    const mine: Text[] = [];
    if (!quiet) out.of.set(el, mine);
    const seen = new Map<string, number>();
    for (const kid of node.childNodes) {
      if (++nodes > MAX_NODES) return null;
      if ('tagName' in kid) {
        const n = (seen.get(kid.tagName) ?? 0) + 1;
        seen.set(kid.tagName, n);
        const child = walk(kid, el, n, quiet, depth + 1);
        if (!child) return null;
        el.kids.push(child);
      } else if (kid.nodeName === '#text' && !quiet) {
        const { value: text, sourceCodeLocation: at } = kid as DefaultTreeAdapterTypes.TextNode;
        const entry = { value: text, from: at?.startOffset ?? 0, to: at?.endOffset ?? 0 };
        mine.push(entry);
        out.texts.push(entry);
      }
    }
    return el;
  };
  for (const top of parse(source, { sourceCodeLocationInfo: true }).childNodes) {
    if ('tagName' in top) return walk(top, null, 1, false, 0) ? out : null;
  }
  return out;
}

/** What a piece of source says as text; null when it is not text alone. */
function decode(raw: string): string | null {
  if (!raw) return '';
  const kids = parseFragment(raw).childNodes;
  return kids.length === 1 && kids[0].nodeName === '#text' ? (kids[0] as DefaultTreeAdapterTypes.TextNode).value : null;
}

/** The letters of all texts in one row, and where those of each begin. Each is read once,
 *  whatever a page puts between the places that are compared. */
function lettersOf(texts: Text[]): { all: string; at: number[] } {
  const each = texts.map((t) => plain(t.value));
  const at = [0];
  for (const e of each) at.push(at[at.length - 1] + e.length);
  return { all: each.join(''), at };
}

/** *core* cut into pieces that show *shown* one after the other; one piece when they do not. */
function piecesOf(core: string, shown: string, lines: boolean): Piece[] {
  const known = new Map<string, string | null>();
  const pieces = (core.match(/[ \t\n\f\r]+|&(?:#x[0-9a-f]+|#[0-9]+|[a-z][a-z0-9]*);|[^]/gi) ?? []).flatMap((raw): Piece[] => {
    if (raw[0] === '&' && raw.length > 1) {
      if (!known.has(raw)) known.set(raw, decode(raw));
      return [{ raw, shows: known.get(raw) ?? raw }];
    }
    if (!/[ \t\n\f\r]/.test(raw[0])) return [{ raw, shows: raw }];
    return lines ? (raw.match(/\r\n|[^]/g) ?? []).map((c) => ({ raw: c, shows: c[0] === '\r' ? '\n' : c })) : [{ raw, shows: ' ' }];
  });
  return pieces.map((p) => p.shows).join('') === shown ? pieces : [{ raw: core, shows: shown }];
}

/** The encodings the page says it is in. */
const encodingsOf = ({ all }: Page) => all.flatMap((el) => {
  if (el.tag !== 'meta') return [];
  const of = (name: string) => el.attributes.find(([n]) => n === name)?.[1] ?? '';
  const says = of('charset') || (/^content-type$/i.test(of('http-equiv').trim()) && /charset\s*=\s*["']?([^\s"';]+)/i.exec(of('content'))?.[1]) || '';
  return says ? [says.trim()] : [];
});
function needsAscii(page: Page, base: string): boolean {
  const says = encodingsOf(page);
  return says.length ? says.some((e) => !/^utf-?8$/i.test(e)) : /^[\0-\x7f]*$/.test(base);
}

/** The place in *base*, the file's text, of what the page points at; or why there is none. */
export function findText(base: string, node: PageNode): FoundText | WhyNot {
  if (base.length > MAX_CHARS) return 'tooLarge';
  // the mark at the start of a file is no text of it: a browser takes it away first
  const start = base.startsWith('\ufeff') ? 1 : 0;
  const source = read(base.slice(start));
  if (!source) return 'tooLarge';
  const el = follow(source.page, node.path);
  const text = el && source.of.get(el)?.[node.nth];
  if (text && text.value.length > MAX_NODE) return 'unsure';
  if (!text || !squeeze(text.value) || squeeze(text.value) !== squeeze(node.text)) return 'drawn';

  const { all, at } = lettersOf(source.texts);
  const mine = plain(text.value);
  const same = source.texts.flatMap((_t, i) => (at[i + 1] - at[i] === mine.length && all.startsWith(mine, at[i]) ? [i] : []));
  if (same.length > MAX_SAME) return 'unsure';
  if (same.length > 1 || !node.alone) {
    // the letters right before and right after each, as page.js reads them off the page
    const here = same.filter((i) => all.slice(Math.max(0, at[i] - AROUND), at[i]) === node.before && all.slice(at[i + 1], at[i + 1] + AROUND) === node.after);
    if (here.length !== 1 || source.texts[here[0]] !== text) return 'unsure';
  }

  const whole = base.slice(start + text.from, start + text.to);
  // a stray end tag, or text that was taken out of a table: the node is not one piece of source
  if (/<[a-z/!?]/i.test(whole)) return 'unsure';
  const said = decode(whole);
  if (said === null || squeeze(said) !== squeeze(text.value)) return 'unsure';
  const [lead, end] = bounds(whole);
  const core = whole.slice(lead, end);
  const shown = node.lines ? text.value.slice(...bounds(text.value)) : squeeze(text.value);
  const from = start + text.from + lead;
  return {
    base, from, to: from + core.length, shown, pieces: piecesOf(core, shown, node.lines), lines: node.lines,
    ascii: needsAscii(source.page, base), eol: (/\r\n?|\n/.exec(core) ?? /\r\n?|\n/.exec(base))?.[0] ?? '\n',
  };
}

function escape(text: string, { ascii, eol }: FoundText): string {
  const t = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\u00a0/g, '&nbsp;').replace(/\n/g, eol);
  return ascii ? t.replace(/[^\0-\x7f]/gu, (c) => `&#x${c.codePointAt(0)!.toString(16)};`) : t;
}

/** The file with *typed* where the text was. It is text there, whatever was typed. */
export function withText(found: FoundText, typed: string): string {
  const { base, from, to, pieces, lines } = found;
  // eslint-disable-next-line no-control-regex -- characters HTML has no place for
  const clean = wellFormed(typed).replace(/\r\n?/g, '\n').replace(/[\0-\x08\x0b\x0e-\x1f\x7f]/g, '');
  const words = lines ? clean : clean.replace(/[\t\n\f]+/g, ' ');
  let head = 0;
  let at = 0;
  while (head < pieces.length && words.startsWith(pieces[head].shows, at)) at += pieces[head++].shows.length;
  let tail = pieces.length;
  let end = words.length;
  while (tail > head && end - pieces[tail - 1].shows.length >= at && words.endsWith(pieces[tail - 1].shows, end)) end -= pieces[--tail].shows.length;
  const raw = (some: Piece[]) => some.map((p) => p.raw).join('');
  const joined = raw(pieces.slice(0, head)) + escape(words.slice(at, end), found) + raw(pieces.slice(tail));
  // what stays may join with what was typed: "R&" and "copy;", "a <" and "b"
  const says = decode(joined);
  const alike = lines ? says === words : says !== null && squeeze(says) === squeeze(words);
  return base.slice(0, from) + (alike ? joined : escape(words, found)) + base.slice(to);
}
