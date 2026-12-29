/**
 * markdownDocument — a long Markdown document as its blocks, read a part at a time, so that
 * reading 2 MB never holds up the page (docs/design/2026-12-27-canvas-review-in-place.md §9).
 *
 * - It is read from the top in parts of a few thousand characters by the parser the preview
 *   uses. The last block of a part may go on in the next one, so it is read again there; every
 *   block before it is final (CommonMark closes blocks by lines, from the top down). So the
 *   blocks are the ones the whole document has, wherever the parts are cut.
 * - Each entry of a list at the top level is a block of its own: a Brain's document is lists of
 *   thousands of entries, and what is drawn, commented on and edited there is an entry.
 * - What another place of the document decides is put right: the addresses of `[words][name]`
 *   links and the footnotes (`before`), whether a list is a loose one, an entry's number.
 * - A block that is long by itself (a table of thousands of rows, a log without a blank line) is
 *   cut at its own lines into several, which stand together as one. What cannot be cut, a
 *   paragraph in one endless line, is shown as its text: reading it would take seconds.
 * - After an edit only the changed part is read again (*from*): the blocks before and after it
 *   are taken over with their `id`, so what is on the page of them stays.
 *
 * Lines are 1-based. No DOM, no React.
 *
 * @exports MarkdownDocument, LIMITS, documentOf, readDocument, readRest, letGo, linesOfBlocks, CUT, Block
 */
import { frontMatterEnd, parse, type LineRange, type TreeNode } from '../blockEdit/markdownBlocks';
import { blockHtml, resolve } from './blockHtml';

/** Stands between two paragraphs, entries or cells in `shown`; no query matches it. */
export const CUT = '\u0000';

/** One list of the document: its entries share it. */
export interface ListOf { ordered: boolean; loose: boolean; first: number; entries: number }

export interface Block extends LineRange {
  /** Stays while the block does. */
  id: number;
  /** Where its lines are in the text, the last one's own end not included. */
  start: number;
  end: number;
  /** `h1`…`h6`, `p`, `ul`, `ol`, `blockquote`, `pre`, `table`, `hr`, `html`; `notes`: the
   *  footnotes under the document; empty: not drawn in its place (a link's address, a footnote). */
  kind: string;
  /** Its text as the preview shows it. (`plain`: it is what is drawn.) */
  shown: string;
  list?: ListOf;
  /** Which entry of its list it is, from 0. */
  nth?: number;
  /** A blank line stands between its parts: its list is a loose one. */
  spread?: boolean;
  /** It is cut from a longer block that began in the one before. */
  wentOn?: boolean;
  /** Of a table that began before: its heading, which the lines need to be read as a table. */
  head?: string;
  /** How wide the columns of a table are that is cut, em. */
  cols?: number[];
  /** Its source is shown as it is. */
  plain?: boolean;
  /** Drawn, but its lines are not edited in the preview (front matter, `notes`). */
  fixed?: boolean;
  /** Names in square brackets in it, when the document gives any its address or footnote. */
  names?: string[];
  /** The footnotes it calls, in order; of `notes`, those it says. */
  calls?: string[];
  /** The names it gives an address or a footnote, the source that does, and the address. */
  gives?: [name: string, source: string, url?: string][];
  /** What it is on the clipboard (./blockHtml), with marks for what only the document knows. Not
   *  there for what is not read: that is its text. */
  html?: string;
  /** What the view knows of its size (LongMarkdown); it stays with the block. */
  size?: { parts: number[]; lines: number };
}

/** In characters, but for `cells`. An object, so that a test can make them small. */
export const LIMITS = {
  /** How much is read at once: a few milliseconds' worth, and less for what is waited for. */
  part: 8_000,
  firstPart: 5_000,
  /** A block longer than this is cut, into parts of about `cutTo`: the parser takes 1 to 3 s for a
   *  paragraph or a table of 200,000 characters, and more than twice as long for twice of it. A
   *  table is cut sooner. What cannot be cut is shown as its text, and so is a line that is longer
   *  (a picture as base64, a file on one line). */
  longBlock: 12_000,
  longTable: 8_000,
  cutTo: 4_000,
  /** Code, a comment or a formula that is longer than this is shown as its text, in parts. */
  plainFrom: 30_000,
  /** Of a table so many cells are read at once: the parser takes four times as long for twice of
   *  them. One with more columns than that is shown as its text. */
  cells: 600,
};
/** A footnote is linked back to so many of its calls. */
const CALLS_BACK = 50;
/** A line of a paragraph, or of a quote, that is one also when it comes first. */
const GOES_ON = /^(?:> ?)?[\p{L}\p{Lo}("'“‘*_`]/u;
const FENCE = /^ {0,3}(`{3,}|~{3,})/;
/** A block that ends where its own sign stands, whatever is in it: how it begins, and that sign. */
const UNTIL: [begins: RegExp, sign: RegExp, kind: string][] = [
  [/^ {0,3}\$\$[^$]*$/, /^ {0,3}\$\$+[ \t]*$/gm, 'pre'],
  [/^ {0,3}<!--/, /-->/g, 'html'],
  [/^ {0,3}<(?:script|pre|style|textarea)(?:[\s>]|$)/i, /<\/(?:script|pre|style|textarea)>/gi, 'html'],
  [/^ {0,3}<\?/, /\?>/g, 'html'],
  [/^ {0,3}<!\[CDATA\[/, /\]\]>/g, 'html'],
  [/^ {0,3}<![a-z]/i, />/g, 'html'],
];
/** An entry's sign, or a footnote's: what is under it stands further in. */
const ENTRY = /^ {0,3}(?:(?:[-+*]|\d{1,9}[.)])(?: {1,4}(?=\S)|[ \t]|$)|\[\^[^\]]+\]:)/;

/** (A name has at most 999 characters: without that end, `[` after `[` is read to the end each time.) */
const NAME = /\[((?:[^[\]\\]|\\.){1,999})\]/g;
/** A line that may give a name its address or its footnote, at the top or in a quote or an entry. */
const GIVES = /^[ \t>]*(?:(?:[-+*]|\d{1,9}[.)])[ \t]+)*(\[(?:[^[\]\\\r\n]|\\.){1,999}\]):.*/gm;
/** A line that begins a block whatever stands right above it. */
const BEGINS = /^ {0,3}(?:#{1,6}[ \t]+\S|[-+*][ \t]+[\w*`[]|```|~~~|\$\$|<!--|<(?:pre|script|style)>|<\/?(?:address|article|aside|blockquote|body|center|col|colgroup|dd|details|dialog|div|dl|dt|fieldset|figcaption|figure|footer|form|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|nav|ol|optgroup|option|p|param|section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul)(?:[\s>]|\/>|$))/i;
/** An entry with something in its first line. */
const SAYS = /^[ \t]*(?:[-+*]|\d{1,9}[.)])[ \t]+\S/;
/** Code by its indent, and what may stand after it: an empty entry, or a list that does not begin
 *  with 1. There even a blank line above does not decide. */
const UNSURE = /^(?: {4}| {0,3}\t)|^ {0,3}(?:[-+*]|\d{1,9}[.)])[ \t]*$|^ {0,3}(?!1[.)])\d{1,9}[.)]/;
/** Whether the parser finds the same block at *start* when it begins to read there. Right under
 *  another block it may take a line for something else than it is by itself: a title under an
 *  address, an empty `-` under code. *entry*: of the list that goes on there. */
function beginsAlone(text: string, start: number, entry = false): boolean {
  if (start === 0) return true;
  const eol = text.indexOf('\n', start);
  const line = text.slice(start, Math.min(start + 200, eol < 0 ? text.length : eol)).replace(/\r$/, '');
  if (entry) return SAYS.test(line);
  const above = text.slice(text.lastIndexOf('\n', start - 2) + 1, start);
  return above.trim() ? BEGINS.test(line) : !UNSURE.test(line);
}
/** Whether the entry makes its list a loose one: a blank line in it, or before it in the list. */
const loosens = (b: Block, above: Block | undefined) => !!b.spread || (!!b.nth && b.from > above!.to + 1);
/** Ends what was put before a block: an indented line right under a footnote would be part of it. */
const END = '<!-- -->\n\n';
/** As CommonMark compares names. */
const plainName = (name: string) => name.replace(/[\t\n\r ]+/g, ' ').trim().toLowerCase().toUpperCase();

const KIND: Record<string, string> = {
  paragraph: 'p', blockquote: 'blockquote', code: 'pre', table: 'table', thematicBreak: 'hr', html: 'html', math: 'pre',
};
type Node = TreeNode & { url?: string; rows?: boolean; identifier?: string; label?: string; ordered?: boolean; start?: number | null; spread?: boolean | null };
const kindOf = (n: Node) => (n.type === 'heading' ? `h${n.depth}` : KIND[n.type] ?? '');
/** Nodes that do not go on in the line of text before them. */
const OWN_LINE = new Set(['paragraph', 'heading', 'list', 'listItem', 'blockquote', 'table', 'tableRow', 'tableCell', 'code', 'math', 'html', 'thematicBreak']);

/** A name as the document keeps it: a footnote's begins with ^. As it is written, not as it reads (`a\_b`): so
 *  `namesIn` finds it, and so CommonMark compares it. */
const nameOf = (n: Node) => plainName(`${n.type.startsWith('footnote') ? '^' : ''}${n.identifier ?? n.label}`);
/** The source of something in so many quotes, without the signs at the beginning of its later lines. */
const unquoted = (source: string, quotes: number) => (quotes ? source.replace(new RegExp(`(\\r\\n|\\n|\\r)(?: {0,3}> ?){1,${quotes}}`, 'g'), '$1') : source);

let lastId = 0;

const GIVEN = /[dD]efinition$/;

const cellsOf = (row: string) => row.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/);
/** How wide the columns of a table are, by what stands in its first rows: all its parts have the same. */
function columns(source: string): number[] {
  const rows = source.trim().split('\n').filter((_, i) => i !== 1).map((l) => cellsOf(l)
    .map((cell) => cell.replace(/\]\([^)]*\)|[*_`[\]]/g, '').trim().length));
  return (rows[0] ?? []).map((_, c) => {
    const all = rows.map((x) => x[c] ?? 0);
    return Math.round(Math.max(5, Math.min(28, 3 + 0.6 * Math.max(all[0], all.reduce((sum, x) => sum + x, 0) / all.length))));
  });
}

function namesIn(source: string): string[] | undefined {
  const names = new Set<string>();
  for (const m of source.matchAll(NAME)) names.add(plainName(m[1]));
  return names.size ? [...names] : undefined;
}
/** The parser's own count: a line ends at \n, \r\n or \r. */
function lineEnds(text: string): number {
  if (text.includes('\r')) return text.match(/\r\n|\n|\r/g)?.length ?? 0;
  let n = 0;
  for (let i = text.indexOf('\n'); i >= 0; i = text.indexOf('\n', i + 1)) n += 1;
  return n;
}

interface Old { text: string; blocks: Block[]; head: number; at: number; line: number; done: boolean; open: ListOf | null; went: boolean; table?: string; cols?: number[]; shift: number; lines: number; same: number }

export class MarkdownDocument {
  readonly text: string;
  /** What is read so far, in order. */
  blocks: Block[] = [];
  /** All of it is. */
  done = false;
  /** Up to here it is read; a block begins there. */
  at = 0;
  private line = 1;
  /** The list the next block goes on with. */
  private open: ListOf | null = null;
  private readonly head: number;
  /** The names a line of the text seems to give something, and that line. Whether it does (it
   *  may stand in a code block) is known at the end. */
  private readonly given = new Map<string, string>();
  private readonly gives = new Map<string, string>();
  private readonly urls = new Map<string, string>();
  /** The footnotes that are called, and which is which. */
  private order = new Map<string, number>();
  /** All is read, and what has to be is read once more: blocks that name one of *other*, then the
   *  footnotes. *was*: the numbers until then. */
  private second: { other: Set<string>; i: number; was: Map<string, number>; calls: Map<string, number>; names: string[] } | null = null;
  /** The text it was made of by an edit: what comes after the edit is taken from there. */
  private old: Old | null = null;
  /** How many blocks are from before the edit, and the names they were read with. */
  private kept = 0;
  private knew = new Set<string>();
  /** Names that some of these blocks were read with and others without. */
  private readonly unsure = new Set<string>();

  constructor(text: string, from?: MarkdownDocument | null) {
    this.text = text;
    this.head = frontMatterEnd(text);
    if (text.includes(']:')) {
      for (const m of text.matchAll(GIVES)) {
        const name = plainName(m[1].slice(1, -1));
        if (!this.given.has(name)) this.given.set(name, m[0].slice(m[0].indexOf(m[1])));
      }
    }
    if (from?.blocks.length) this.old = this.takeOver(from);
  }

  /** Read on: a part of about *size* characters. */
  step(size = this.blocks.length ? LIMITS.part : LIMITS.firstPart): void {
    if (this.done) return;
    if (this.second) { this.readAgain(size); return; }
    const had = this.blocks.length;
    if (!this.went) this.skipBlank();
    if (this.at < this.text.length) this.readOn(size);
    if (!this.went) this.skipBlank();
    if (this.old) this.joinOld(had);
    if (!this.done && !this.second && this.at >= this.text.length) this.finish(size);
  }
  /** Read up to *to*, where something else begins; but for code or HTML at the end of it, which may
   *  go on there: that is looked at next. */
  private closed(to: number) {
    const had = this.blocks.length;
    this.read(to, true);
    const b = this.blocks[this.blocks.length - 1];
    if (this.blocks.length < had + 2 || (b.kind !== 'pre' && b.kind !== 'html')) return;
    this.blocks.pop();
    this.at = b.start;
    this.line = b.from;
  }
  /** How much the next step reads, when the block here was longer than the last one did. */
  private want = 0;

  private readOn(size: number): void {
    const { text } = this;
    if (!this.want && this.at !== this.noTable && (!this.went || this.head_) && this.table(size)) return;
    const want = this.want || (this.went ? Math.min(size, this.old ? 1.5 * LIMITS.cutTo : LIMITS.cutTo) : size); // (to where it was cut before)
    this.want = 0;
    let end = Math.min(text.length, this.at + want);
    if (end < text.length) {
      const eol = text.indexOf('\n', end);
      const next = eol < 0 ? text.length : eol + 1;
      const line = text.lastIndexOf('\n', end - 1) + 1;
      if (next - line > LIMITS.longBlock) {
        // a line that long is not read: what is before it is, then what it is in, or it by itself
        if ((line > this.at && this.read(line, false)) || (!this.went && this.unread())) return;
        // an entry with such a line in it is not read further than to its end
        if (!this.went && ENTRY.test(text.slice(this.at, this.at + 200))) {
          const to = this.endOfBlock();
          if (to < line) this.closed(to + 1); else this.plain(to, 'p');
          return;
        }
        if (line > this.at) { this.closed(line); return; }
        const above = this.blocks[this.blocks.length - 1];
        this.plain(next, 'p');
        // a row of a table: the next ones are rows too
        if (above?.kind === 'table' && above.to + 1 === this.line - 1 && this.at < text.length && !this.blankAt(this.at)) {
          this.went = true;
          this.head_ = above.head ?? text.slice(above.start, text.indexOf('\n', text.indexOf('\n', above.start) + 1) + 1);
          this.cols = above.cols;
        }
        return;
      }
      end = next;
    }
    if (this.read(end, end === text.length)) return;
    if ((this.went || want >= LIMITS.longBlock) && this.cutBlock(end)) return;
    this.want = want * 2;
  }

  /** Blank lines are no block's: what comes next is looked at from its own first line. */
  private skipBlank() {
    const blank = /[ \t]*(?:\r\n|\n|\r)/y;
    for (blank.lastIndex = this.at; blank.test(this.text); blank.lastIndex = this.at) { this.at = blank.lastIndex; this.line += 1; }
  }

  /** Read on for about *ms*. */
  run(ms: number): void {
    const until = performance.now() + ms;
    do this.step(); while (!this.done && performance.now() < until);
  }

  /** Read until that line is, or all of it. */
  readTo(line = Infinity): this {
    while (!this.done && this.line <= line) this.step(LIMITS.part * 4);
    return this;
  }

  /** What stands elsewhere in the document and the block needs to be drawn, as lines to be put
   *  before it: the addresses of its links, and its footnotes. Not drawn itself. */
  before(b: Block): string {
    return b.names && this.given.size ? this.linesFor(b.names, 'links') : '';
  }

  /** The number of a footnote: they count as they are called. */
  noteNumber(name: string): number { return (this.second?.was ?? this.order).get(name) ?? 0; }

  /** The lines that give these names what they have, *full*: of `all`; of its `links`; else only
   *  that they have it, which is all that is needed to read what calls them. */
  private linesFor(names: Iterable<string>, full?: 'all' | 'links'): string {
    let out = '';
    for (const n of names) {
      const l = this.gives.get(n) ?? this.given.get(n);
      if (l) out += `${full !== 'all' && (!full || n.startsWith('^')) ? `${l.slice(0, l.indexOf(']:'))}]: x` : l}\n\n`;
    }
    return out && out + END;
  }

  /** The block here is one whose end is looked for and whose inside is not read: code, a formula, a
   *  comment. One that is long is shown as its text. */
  private unread(): boolean {
    const { text, at } = this;
    const eol = text.indexOf('\n', at);
    const first = eol < 0 ? text.length : eol;
    const line = text.slice(at, Math.min(first, at + 200)).replace(/\r$/, '');
    const fence = FENCE.exec(line);
    // (a ` after the sign: it is code in a line of text)
    if (fence && (fence[1][0] === '~' || !text.slice(at + fence[0].length, first).includes('`'))) {
      const closes = new RegExp(`^ {0,3}${fence[1][0]}{${fence[1].length},}[ \\t]*\\r?$`, 'gm');
      closes.lastIndex = first + 1;
      const m = first < text.length ? closes.exec(text) : null;
      const inside: [number, number] = [Math.min(first + 1, text.length), m ? Math.max(first + 1, m.index - 1) : text.length];
      this.whole(m ? m.index + m[0].trimEnd().length : text.length, 'pre', inside);
      return true;
    }
    for (const [begins, sign, kind] of UNTIL) {
      if (!begins.test(line)) continue;
      sign.lastIndex = kind === 'pre' ? first + 1 : at + 2;
      const m = sign.exec(text);
      const to = m ? text.indexOf('\n', m.index) : -1;
      this.whole(to < 0 ? text.length : to, kind);
      return true;
    }
    return false;
  }

  /** The block that begins here goes on past *end*: take a part of it, or all of it unread. */
  private cutBlock(end: number): boolean {
    if (!this.went && this.unread()) return true;
    const { text, at } = this;
    const nodes = this.tried;
    const n = nodes[0];
    if (nodes.length === 1 && (n.type === 'paragraph' || n.type === 'blockquote')) {
      // after an edit: where it was cut before, so what follows is what it was
      const before = this.oldCut(at + LIMITS.cutTo / 4);
      if (before && before.start + this.old!.shift < Math.min(end, at + 1.5 * LIMITS.cutTo)) { this.part(before.start + this.old!.shift); return true; }
      const good = (cut: number) => GOES_ON.test(text.slice(cut + 1, cut + 12));
      const near = Math.min(end - 2, at + LIMITS.cutTo);
      let cut = text.lastIndexOf('\n', near);
      while (cut > at && !good(cut)) cut = text.lastIndexOf('\n', cut - 1);
      if (cut <= at) { cut = text.indexOf('\n', near); while (cut > 0 && cut < end - 1 && !good(cut)) cut = text.indexOf('\n', cut + 1); }
      if (cut > at && cut < end - 1) { this.part(cut + 1); return true; }
      if (end - at < LIMITS.longBlock) return false;
    }
    if (nodes.length === 1 && n.type === 'code') { this.whole(this.endOfIndent(), 'pre'); return true; }
    if (this.sure > at) {
      const list = nodes.length === 1;
      this.closed(this.sure);
      if (list) this.open = this.blocks[this.blocks.length - 1].list ?? null;
      return true;
    }
    this.plain(this.endOfBlock(n?.type === 'paragraph'), 'p');
    return true;
  }
  /** The first block after *least* that was cut there before the edit; that is a line's beginning still. */
  private oldCut(least: number): Block | undefined {
    const { old, text } = this;
    return old?.blocks.find((b) => b.wentOn && !b.plain && b.start + old.shift >= old.same && b.start + old.shift > least && text[b.start + old.shift - 1] === '\n');
  }
  /** Where the last thing began that the last reading found, when it found several and none that
   *  could be read by itself: what is above it is over. */
  private sure = 0;

  /** The block here is a table that is long: read a part of it, by its rows. */
  private table(size: number): boolean {
    const { text, at } = this;
    let { head_: head } = this;
    if (!head) {
      const first = text.indexOf('\n', at);
      const second = first < 0 ? -1 : text.indexOf('\n', first + 1);
      if (second < 0 || !/^ {0,3}\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t:|-]*)?\r?$/.test(text.slice(first + 1, second))
        || cellsOf(text.slice(at, first)).length !== cellsOf(text.slice(first + 1, second)).length) return false;
      head = text.slice(at, second + 1);
    }
    const wide = Math.max(1, (head.slice(head.indexOf('\n') + 1).match(/\|/g)?.length ?? 0));
    // to the next blank line, or as far as it says that the table is a long one
    const most = Math.max(1, Math.floor(LIMITS.cells / wide));
    let rows = 0;
    let end = at;
    let cut = 0;
    while (end < text.length && end - at <= LIMITS.longTable && rows <= 2 * most) {
      const eol = text.indexOf('\n', end);
      const next = eol < 0 ? text.length : eol + 1;
      if (!text.slice(end, next).trim()) break;
      if (next - end > LIMITS.longBlock) {
        // the rows before a line that is not read
        return rows > (this.head_ ? 0 : 2) && this.rows(end, head);
      }
      if (cut && (next - at > LIMITS.cutTo || rows + 1 > most)) { /* enough for this part */ } else cut = next;
      rows += 1;
      end = next;
    }
    if (wide > LIMITS.cells) { this.plain(this.endOfBlock(), 'p'); return true; }
    if (this.head_ && end - at <= 1.5 * LIMITS.cutTo && rows <= 1.5 * most) return this.rows(end, head);
    if (!this.head_ && ((end - at <= LIMITS.longTable && rows <= 2 * most) || rows < 4)) {
      if (end - at > size) this.want = end - at + 200; // all of it, and where the next block begins
      return false;
    }
    const least = at + (this.head_ ? 0 : head.length);
    // after an edit: where it was cut before, so what follows is what it was
    const before = this.oldCut(least + (cut - least) / 4);
    this.cols ??= before?.head === head && before.cols ? before.cols : columns(text.slice(at, cut));
    if (cut <= least) cut = text.indexOf('\n', least) + 1 || text.length;
    const as = before ? before.start + this.old!.shift : 0;
    return this.rows(as && as < Math.min(end, at + 1.5 * (cut - at)) ? as : cut, head);
  }
  /** Read the lines up to *to* as rows of a table. Something else may begin among them, and is read
   *  by itself then. False: there is no table. */
  private rows(to: number, head: string): boolean {
    const { at, line, went, cols } = this;
    const had = this.blocks.length;
    this.read(to, true);
    const [b, next] = this.blocks.slice(had);
    if (b?.kind !== 'table') {
      this.blocks.length = had;
      this.over();
      this.at = at;
      this.line = line;
      this.noTable = at;
      return false;
    }
    if (went) b.wentOn = true;
    b.cols = cols;
    this.over();
    if (next) {
      this.blocks.length = had + 1;
      this.at = next.start;
      this.line = next.from;
    } else if (this.at < this.text.length && !this.blankAt(this.at)) {
      this.went = true;
      this.head_ = head;
      this.cols = cols;
    }
    return true;
  }
  /** What looks like a table there is none. */
  private noTable = -1;
  /** Where code ends that is code by its indent: above the next line that stands further out. */
  private endOfIndent(): number {
    const out = /^(?! {4}| {0,3}\t)[ \t]*[^ \t\r\n]/gm;
    out.lastIndex = this.at;
    return this.at + this.text.slice(this.at, out.exec(this.text)?.index).trimEnd().length;
  }
  /** Where the block ends that begins here: an entry with what stands further in under it, anything
   *  else at the next blank line; *words*: also where something begins that is no text. */
  private endOfBlock(words = false): number {
    const { text, at } = this;
    const eol = text.indexOf('\n', at);
    if (eol < 0) return text.length;
    const sign = ENTRY.exec(text.slice(at, Math.min(eol, at + 200)));
    const inset = sign ? Math.min(4, sign[0].length) : 0;
    let end = eol;                                            // of the last line that is one of it
    let blank = false;
    for (let from = eol + 1; from < text.length;) {
      const to = text.indexOf('\n', from) < 0 ? text.length : text.indexOf('\n', from);
      const line = text.slice(from, Math.min(to, from + 200));
      if (!line.trim()) { if (!sign) break; blank = true; } else {
        const inside = line.length - line.trimStart().length >= inset || line[0] === '\t';
        if (sign ? !inside && (blank || SAYS.test(line) || BEGINS.test(line)) : words && BEGINS.test(line)) break;
        blank = false;
        end = to;
      }
      from = to + 1;
    }
    return end;
  }
  /** What the last reading found, when nothing of it was certain. */
  private tried: Node[] = [];

  /** The lines up to *to* are not read: they are shown as they are, in parts, cut at a line's end.
   *  A line that is too long is cut inside: that part is edited in Edit. *inside*: what of it is
   *  shown (code without its fences). */
  private plain(to: number, kind: string, inside: [number, number] = [this.at, to]) {
    const { text } = this;
    const last = Math.min(inside[1], to);
    if (text[to - 1] === '\n') to -= 1;
    let { line } = this;
    let went = this.went;
    let within = false;
    let counted = this.at;
    for (let from = inside[0]; ;) {
      let end = Math.min(last, from + LIMITS.cutTo);
      let cutLine = false;
      if (end < last) {
        const eol = text.lastIndexOf('\n', end);
        const next = text.indexOf('\n', end);
        if (eol > from) end = eol;
        else if (next >= 0 && next <= last && next - from <= LIMITS.longBlock) end = next;
        else { cutLine = true; const space = text.lastIndexOf(' ', end); if (space > from + LIMITS.cutTo / 2) end = space + 1; }
      }
      const more = cutLine || end + 1 < last;
      const start = counted === this.at && !went ? this.at : from;
      line += lineEnds(text.slice(counted, start));
      const stop = more ? end : to;
      const own = stop > start && text[stop - 1] === '\r' ? stop - 1 : stop; // (its \n is not in the block)
      const upTo = line + lineEnds(text.slice(start, own));
      this.blocks.push({
        id: ++lastId, from: line, to: upTo, start, end: own, kind, plain: true, shown: text.slice(from, Math.max(from, end)).replace(/\r$/, ''),
        ...((cutLine || within) && { fixed: true }), ...(went && { wentOn: true }),
      });
      if (!more) { line = upTo; break; }
      went = true;
      within = cutLine;
      counted = start;
      from = cutLine ? end : end + 1;
    }
    const next = text.indexOf('\n', to);
    this.at = next < 0 ? text.length : next + 1;
    this.line = next < 0 ? line : line + 1;
    this.over();
  }
  /** The block before is over: what comes next goes on with nothing. */
  private over() {
    this.open = null;
    this.went = false;
    this.head_ = undefined;
    this.cols = undefined;
  }
  /** The heading of the table that goes on here. */
  private head_: string | undefined;
  /** And its columns. */
  private cols: number[] | undefined;

  /** The lines up to *to* as a block by themselves, of a longer one that goes on there. */
  private part(to: number) {
    const { went } = this;
    this.read(to, true);
    if (went) this.blocks[this.blocks.length - 1].wentOn = true;
    this.went = true;
  }
  private blankAt(at: number): boolean {
    const eol = this.text.indexOf('\n', at);
    return !this.text.slice(at, eol < 0 ? undefined : eol).trim();
  }
  /** What is read next goes on with the block before it. */
  private went = false;

  /** All up to *to* is one block whose source is not read; as its text when it is a long one. */
  private whole(to: number, kind: string, inside?: [number, number]) {
    const { text, at } = this;
    if (to - at > LIMITS.plainFrom) { this.plain(to, kind, inside); return; }
    const end = text[to - 1] === '\r' ? to - 1 : to;
    const source = text.slice(at, end);
    this.blocks.push({ id: ++lastId, from: this.line, to: this.line + lineEnds(source), start: at, end, kind, shown: inside ? text.slice(...inside) : source });
    const next = text.indexOf('\n', to);
    this.at = next < 0 ? text.length : next + 1;
    this.line += lineEnds(text.slice(at, this.at));
    this.over();
  }

  private read(end: number, last: boolean): boolean {
    const from = this.at === 0 && this.text.charCodeAt(0) === 0xFEFF ? 1 : this.at; // a byte order mark is no text
    const { text } = this;
    const source = text.slice(from, end);
    // the lines of a table that began before are read under its heading
    const head = this.head_ ?? '';
    const put = this.given.size ? this.linesFor(namesIn(source) ?? []) : '';
    const down = put ? lineEnds(put) : 0;
    const nodes = ((parse(put + head + source).children ?? []) as Node[]).filter((n) => n.position!.start.line > down);
    const offset = from - put.length - head.length;
    if (head && nodes[0]) {
      const start = { line: down + 1 + lineEnds(head), column: 1, offset: put.length + head.length };
      nodes[0].position = { ...nodes[0].position!, start };
      nodes[0].children = nodes[0].children?.slice(1);
      // no row of it is left: something else begins right here
      if (nodes[0].type === 'table' && !nodes[0].children?.length) {
        nodes.shift();
        this.went = false;
        this.head_ = undefined;
      } else nodes[0].rows = true;
    }
    const lineStart = (n: Node) => offset + n.position!.start.offset! - (n.position!.start.column - 1);
    const lineOf = (n: Node) => this.line + n.position!.start.line - 1 - down - lineEnds(head);
    const go = (n: Node) => { this.line = lineOf(n); this.at = lineStart(n); };

    this.tried = nodes;
    let keep = nodes.length;
    let cut: Node | null = null;
    if (!last && nodes.length) {
      keep -= 1;
      const tail = nodes[keep];
      if (tail.type === 'list' && tail.children!.length > 1 && beginsAlone(text, lineStart(tail.children![tail.children!.length - 1] as Node), true)) cut = tail;
      else {
        // (the parser says of a heading under an address that it begins with that address)
        while (keep > 0 && (lineOf(nodes[keep]) <= lineOf(nodes[keep - 1]) || !beginsAlone(text, lineStart(nodes[keep])))) keep -= 1;
        // addresses one under the other, by the thousand
        if (keep === 0 && source.length >= LIMITS.longBlock) {
          keep = nodes.length - 1;
          while (keep > 0 && !(GIVEN.test(nodes[keep].type) && GIVEN.test(nodes[keep - 1].type) && lineOf(nodes[keep]) > lineOf(nodes[keep - 1]))) keep -= 1;
        }
        if (keep === 0) {
          const list = nodes.length === 1 && nodes[0].type === 'list' ? nodes[0].children as Node[] : nodes;
          this.sure = list.length > 1 ? lineStart(list[list.length - 1]) : 0;
          return false;
        }
      }
    }
    const entry = (list: Node, entries: Node[], first: boolean) => {
      const of = (first ? this.open : null) ?? { ordered: !!list.ordered, loose: false, first: list.start ?? 1, entries: 0 };
      const all = list.children as Node[];
      for (const [i, e] of entries.entries()) {
        const b = this.put(e, of.ordered ? 'ol' : 'ul', lineStart(e), lineOf(e), offset);
        // (HTML in an entry: the parser says of it that it ends in the next one)
        const next = all[i + 1];
        if (next && b.to >= lineOf(next)) { b.to = lineOf(next) - 1; b.end = lineStart(next) - (text[lineStart(next) - 2] === '\r' ? 2 : 1); }
        b.list = of;
        b.nth = of.entries;
        if (e.spread) b.spread = true;
        of.loose ||= loosens(b, this.blocks[this.blocks.length - 2]);
        of.entries += 1;
      }
      this.open = of;
    };
    for (let i = 0; i < keep; i++) {
      const n = nodes[i];
      if (n.type === 'list') entry(n, n.children as Node[], i === 0);
      else {
        this.open = null;
        const b = this.put(n, kindOf(n), lineStart(n), lineOf(n), offset);
        if (i === 0 && this.went) { b.wentOn = true; if (head) { b.head = head; b.cols = this.cols; } }
      }
    }
    if (nodes.length) { this.went = false; this.head_ = undefined; this.cols = undefined; }
    if (cut) {
      const entries = cut.children as Node[];
      entry(cut, entries.slice(0, -1), keep === 0);
      go(entries[entries.length - 1]);
      return true;
    }
    if (nodes.length) this.open = null;
    if (keep < nodes.length) go(nodes[keep]);
    else { this.line += lineEnds(source); this.at = end; }
    return true;
  }

  private put(n: Node, kind: string, start: number, from: number, offset: number): Block {
    const p = n.position!;
    const { text } = this;
    // an end at column 1 is the start of a line the block has nothing on
    const less = p.end.column === 1 && p.end.line > p.start.line;
    let end = offset + p.end.offset!;
    if (less) end -= text[end - 1] === '\n' && text[end - 2] === '\r' ? 2 : 1;
    else while (end < text.length && text[end] !== '\n' && text[end] !== '\r') end += 1;
    const source = text.slice(start, end);
    const b: Block = { id: ++lastId, from, to: from + p.end.line - p.start.line - (less ? 1 : 0), start, end, kind, shown: '' };
    if (from <= this.head) b.fixed = true;
    this.tell(b, n, offset);
    if (this.given.size && kind !== 'pre') b.names = namesIn(source);
    this.blocks.push(b);
    return b;
  }

  /** What the block says, calls and gives, off its tree. */
  private tell(b: Block, node: Node, offset: number) {
    let out = '';
    let quiet = 0;
    let quotes = 0;
    const cut = () => { if (!quiet && out && !out.endsWith(CUT)) out += CUT; };
    const walk = (n: Node, top: boolean) => {
      const own = OWN_LINE.has(n.type) && (n.type !== 'html' || top);
      const gives = n.type === 'definition' || n.type === 'footnoteDefinition';
      if (gives) {
        const name = nameOf(n);
        (b.gives ??= []).push([name, unquoted(this.text.slice(offset + n.position!.start.offset!, offset + n.position!.end.offset!), quotes), n.url]);
        quiet += 1;
      }
      if (own) cut();
      if (n.type === 'blockquote') quotes += 1;
      if (n.type === 'footnoteReference' && !quiet) {
        const name = nameOf(n);
        (b.calls ??= []).push(name);
        out += this.called(name);
      } else if (n.children) (n.children as Node[]).forEach((c) => walk(c, own && n.type !== 'paragraph' && n.type !== 'heading' && n.type !== 'tableCell'));
      else if (quiet) { /* drawn elsewhere */ } else if (n.type === 'break') out += '\n';
      else if (n.value !== undefined) out += n.value;
      if (own) cut();
      if (n.type === 'blockquote') quotes -= 1;
      if (gives) quiet -= 1;
    };
    walk(node, true);
    b.shown = b.kind ? out.replace(/\0$/, '') : '';
    if (b.kind) b.html = blockHtml(node, nameOf);
    this.take(b);
  }
  /** *html*, made of blocks, with the addresses and the numbers that are known now. */
  known(html: string): string {
    return resolve(html, (name) => this.urls.get(name), (name) => this.noteNumber(name));
  }

  private called(name: string): number {
    let n = this.order.get(name);
    if (!n) this.order.set(name, n = this.order.size + 1);
    return n;
  }

  private take(b: Block) {
    for (const [name, source, url] of b.gives ?? []) {
      if (this.gives.has(name)) continue;
      this.gives.set(name, source);
      if (url !== undefined) this.urls.set(name, url);
    }
  }

  private finish(size: number) {
    this.open = null;
    if (this.old) this.nameAsBefore(this.old.blocks.length);
    this.old = null;
    // a line in a code block gave nothing, or a name over two lines was not seen: what was
    // read with it, now or before an edit, is read again
    const other = new Set([...this.unsure, ...[...this.given.keys(), ...this.knew].filter((n) => !this.gives.has(n))]);
    for (const n of this.gives.keys()) if (!this.given.has(n) || (this.kept && !this.knew.has(n))) other.add(n);
    this.second = { other, i: 0, was: this.order, calls: new Map(), names: [] };
    if (other.size) {
      this.given.clear();
      for (const [name, source] of this.gives) this.given.set(name, source);
      this.order = new Map();
    }
    this.readAgain(size);
  }

  /** What `finish` found to be read again, about *size* characters of it; then the footnotes. */
  private readAgain(size: number) {
    const s = this.second!;
    let left = size;
    for (; s.i < this.blocks.length && s.i >= 0; s.i++) {
      if (left <= 0) return;
      let b = this.blocks[s.i];
      if (s.other.size && b.kind && b.kind !== 'pre' && !b.plain) {
        const names = b.names ?? namesIn(this.text.slice(b.start, b.end));
        if (names?.some((n) => s.other.has(n))) { left -= 200 + b.end - b.start; b = this.blocks[s.i] = this.again({ ...b, names }, s.i); }
      }
      left -= 0.1;
      for (const c of b.calls ?? []) { this.called(c); s.calls.set(c, (s.calls.get(c) ?? 0) + 1); }
    }
    if (s.i >= 0) { s.i = -1; s.names = [...this.order.keys()]; this.calls = s.calls; }
    while (s.names.length) {
      if (left <= 0) return;
      left -= this.notes(s.names);
    }
    this.second = null;
    this.done = true;
  }
  /** How often each footnote is called. */
  private calls = new Map<string, number>();

  /** The block read once more, now that every name is known. */
  private again(b: Block, i: number): Block {
    const put = this.linesFor(b.names ?? []);
    // by itself it may be something else, or two blocks: then with what stands above it
    for (const from of [b.start, this.blocks[i - 1]?.start, this.blocks[i - 4]?.start ?? 0]) {
      if (from === undefined) continue;
      const nodes = (parse(put + this.text.slice(from, b.end)).children ?? []) as Node[];
      let n = nodes[nodes.length - 1] as Node | undefined;
      if (n?.type === 'list' ? !b.list : !n || kindOf(n) !== b.kind) continue;
      if (n!.type === 'list') n = (n!.children as Node[])[n!.children!.length - 1];
      if (from - put.length + n!.position!.start.offset! - n!.position!.start.column + 1 !== b.start) continue;
      const next: Block = { ...b, calls: undefined, gives: undefined, size: undefined };
      this.tell(next, n!, from - put.length);
      return next;
    }
    return b;
  }

  /** The next of the footnotes, under the document: a block of about LIMITS.cutTo. How much it read. */
  private notes(names: string[]): number {
    const before = this.blocks[this.blocks.length - 1];
    const went = before?.kind === 'notes';
    const b: Block = {
      id: ++lastId, from: Infinity, to: Infinity, start: this.text.length, end: this.text.length, kind: 'notes', shown: '', fixed: true,
      calls: [], nth: went ? before.nth! + before.calls!.length : 0, ...(went && { wentOn: true }),
    };
    let read = 0;
    let items = '';
    while (names.length && read < LIMITS.cutTo) {
      const name = names.shift()!;
      const source = this.gives.get(name) ?? '';
      const say: Block = { ...b, kind: 'p', shown: '', calls: undefined };
      const n = ((parse(this.linesFor(namesIn(source)?.filter((x) => x !== name) ?? []) + source).children ?? []) as Node[])
        .find((x) => x.type === 'footnoteDefinition' && nameOf(x) === name);
      let html = '';
      for (const c of (n?.children ?? []) as Node[]) { this.tell(say, c, 0); b.shown += `${b.shown && CUT}${say.shown}`; html += say.html; }
      // (and where it is called from, as the preview shows it)
      const back = Array.from({ length: Math.min(CALLS_BACK, this.calls.get(name) ?? 1) }, (_, i) => ` \u21a9${i ? `<sup>${i + 1}</sup>` : ''}`).join('');
      items += `<li>${html.endsWith('</p>') ? `${html.slice(0, -4)}${back}</p>` : html + back}</li>`;
      b.calls!.push(name);
      read += source.length + 100;
    }
    b.html = `<div><h2>Footnotes</h2><ol>${items}</ol></div>`;
    this.blocks.push(b);
    return read;
  }

  /** The source that draws these footnotes: each called as often as in the document, up to a limit. */
  notesSource(b: Block): string {
    return this.linesFor(b.calls!, 'all') + b.calls!.map((c) => `[${c}]`.repeat(Math.min(CALLS_BACK, this.calls.get(c) ?? 1))).join(' ');
  }

  /* ---- after an edit ---- */

  /** Begin with the blocks before the first difference, and remember those after the last one. */
  private takeOver(from: MarkdownDocument): Old {
    const a = from.text;
    const b = this.text;
    const blocks = from.blocks.filter((x) => x.kind !== 'notes');
    const most = Math.min(a.length, b.length);
    let same = 0;
    while (same < most && a.charCodeAt(same) === b.charCodeAt(same)) same += 1;
    let tail = 0;
    while (tail < most - same && a.charCodeAt(a.length - 1 - tail) === b.charCodeAt(b.length - 1 - tail)) tail += 1;
    // A block is certain when the one after it begins as before: whole lines, and one block less.
    same = same ? b.lastIndexOf('\n', same - 1) + 1 : 0;
    let keep = 0;
    // (another front matter: what is edited and what is not is decided from the top)
    while (from.head === this.head && keep < blocks.length && blocks[keep].end < same) keep += 1;
    keep = Math.max(0, keep - 1);
    while (keep > 0 && blocks[keep].wentOn ? blocks[keep].plain : keep > 0 && (blocks[keep].from <= blocks[keep - 1].from || !beginsAlone(a, blocks[keep].start, !!blocks[keep].nth))) keep -= 1;
    const next = blocks[keep];
    this.blocks = blocks.slice(0, keep);
    if (keep > 0) {
      this.at = next.start;
      this.line = next.from;
      this.went = !!next.wentOn;
      this.head_ = next.head;
      this.cols = next.cols;
      // the list that is cut there goes on, as loose as its entries so far make it
      if (next.list && next.nth) {
        const list: ListOf = { ...next.list, entries: next.nth, loose: false };
        for (let i = keep - next.nth; i < keep; i++) {
          this.blocks[i] = { ...this.blocks[i], list };
          list.loose ||= loosens(this.blocks[i], this.blocks[i - 1]);
        }
        this.open = list;
      }
    }
    for (const x of this.blocks) this.keepOf(x);
    this.kept = keep;
    this.knew = new Set(from.given.keys());
    // it was not read to its end: its blocks from before the last edit know what was known then
    if (!from.done) {
      for (const n of [...from.unsure, ...(from.second?.other ?? [])]) this.unsure.add(n);
      for (const n of [...from.given.keys(), ...from.knew]) if (from.kept && from.given.has(n) !== from.knew.has(n)) this.unsure.add(n);
    }
    return {
      text: a, blocks, head: from.head, at: from.at, line: from.line, done: from.done, open: from.open, went: from.went, table: from.head_, cols: from.cols, shift: b.length - a.length,
      lines: lineEnds(b) - lineEnds(a), same: b.length - tail,
    };
  }

  private keepOf(b: Block) {
    this.take(b);
    for (const c of b.calls ?? []) this.called(c);
  }

  /** The first block after the edit that also began one before it: from there all is as it was. */
  private joinOld(had: number) {
    const old = this.old!;
    for (let i = had; i <= this.blocks.length; i++) {
      const b = this.blocks[i] as Block | undefined;
      const at = b ? b.start : this.at;
      if (at < old.same) continue;
      const open = b ? (b.nth ? b.list! : null) : this.open;
      const from = this.oldAt(at - old.shift);
      const first = old.blocks[from];
      if (!first || !!first.nth !== !!open || (b?.from ?? this.line) <= this.head || first.from <= old.head) continue;
      // in the middle of a block that is cut, or not, both times
      if (!!first.wentOn !== (b ? !!b.wentOn : this.went) || (first.head ?? '') !== ((b ? b.head : this.head_) ?? '')) continue;
      // in the middle of what is not read: only its beginning says where it ends
      if (first.wentOn ? first.plain || b?.plain
        : !beginsAlone(this.text, at, !!open) || !beginsAlone(old.text, first.start, !!first.nth)) continue;
      this.blocks.length = i;
      this.adopt(from, open, b ? b.nth! : open?.entries ?? 0);
      return;
    }
  }

  /** What was read again has the `id` of what it was: the same text first, then, when as many
   *  blocks were written as went, each that of the one in its place. *to*: old blocks up to there. */
  private nameAsBefore(to: number) {
    const left = this.old!.blocks.slice(this.kept, to);
    const made = this.blocks.slice(this.kept);
    const by = new Map<string, { all: Block[]; next: number }>();
    for (const x of left) { const k = `${x.kind} ${x.shown}`; const l = by.get(k); if (l) l.all.push(x); else by.set(k, { all: [x], next: 0 }); }
    const same = new Set<Block>();
    const rest = made.filter((b) => {
      const l = by.get(`${b.kind} ${b.shown}`);
      const x = l?.all[l.next++];
      if (x) { b.id = x.id; same.add(x); }
      return !x;
    });
    const gone = left.filter((x) => !same.has(x));
    if (gone.length === rest.length) rest.forEach((b, i) => { if (b.kind === gone[i].kind) b.id = gone[i].id; });
  }

  private oldAt(start: number): number {
    const { blocks } = this.old!;
    let low = 0;
    let high = blocks.length;
    while (low < high) { const mid = (low + high) >> 1; if (blocks[mid].start < start) low = mid + 1; else high = mid; }
    return blocks[low]?.start === start ? low : -1;
  }

  private adopt(from: number, open: ListOf | null, entries: number) {
    const old = this.old!;
    this.nameAsBefore(from);
    const lists = new Map<ListOf, ListOf>();
    const first = old.blocks[from];
    const more = open ? entries - first.nth! : 0;
    if (open) {
      open.entries = first.list!.entries + more;
      lists.set(first.list!, open);
    }
    for (let i = from; i < old.blocks.length; i++) {
      const x = old.blocks[i];
      const b: Block = { ...x, from: x.from + old.lines, to: x.to + old.lines, start: x.start + old.shift, end: x.end + old.shift };
      if (x.list) {
        let list = lists.get(x.list);
        if (!list) lists.set(x.list, list = { ...x.list });
        b.list = list;
        if (list === open) { b.nth = x.nth! + more; list.loose ||= loosens(b, this.blocks[this.blocks.length - 1]); }
      }
      this.blocks.push(b);
      this.keepOf(b);
    }
    this.at = old.at + old.shift;
    this.line = old.line + old.lines;
    this.went = old.went;
    this.head_ = old.table;
    this.cols = old.cols;
    this.open = old.open ? lists.get(old.open) ?? { ...old.open } : null;
    this.kept = this.blocks.length;
    this.old = null;
    if (old.done) this.finish(LIMITS.part);
  }
}

/* ------------------------------ the documents read last ------------------------------ */

const KEPT = 3;
const FIRST_MS = 60;
let kept: MarkdownDocument[] = [];

/** The document of *text* when it was read, or begun, lately. */
export const documentOf = (text: string): MarkdownDocument | null => kept.find((d) => d.text === text) ?? null;

/** The document of *text*, begun when it was not yet. *from*: the one it was made of by an edit. */
export function readDocument(text: string, from: MarkdownDocument | null = kept[0] ?? null): MarkdownDocument {
  const known = documentOf(text);
  const doc = known ?? new MarkdownDocument(text, from);
  // something of it is drawn at once: more than one step only when it begins with a very long block
  const until = performance.now() + FIRST_MS;
  if (!known) do doc.step(); while (!doc.done && !doc.blocks.some((b) => b.kind) && performance.now() < until);
  kept = [doc, ...kept.filter((d) => d !== doc)].slice(0, KEPT);
  return doc;
}

/** They are forgotten: no long document is on show any more. */
export function letGo(): void { kept = []; }

/** Somebody waits for the document: read what is left, with room for a key in between. False when
 *  it is not *wanted* any more. */
export async function readRest(doc: MarkdownDocument, wanted: () => boolean = () => true): Promise<boolean> {
  while (!doc.done) {
    await new Promise((r) => { setTimeout(r, 0); });
    if (!wanted()) return false;
    doc.run(WAITED_MS);
  }
  return true;
}
const WAITED_MS = 24;

/** The lines of every block of a long text that can be edited; it is read to its end if it is not
 *  yet, or to a line. */
export const linesOfBlocks = (text: string, upTo?: number): LineRange[] =>
  readDocument(text).readTo(upTo && upTo + 1).blocks.flatMap((b) => (b.fixed ? [] : [{ from: b.from, to: b.to }]));
