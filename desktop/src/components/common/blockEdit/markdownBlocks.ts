/**
 * markdownBlocks — which source lines each top-level block of a Markdown document is
 * (docs/design/2026-12-27-canvas-review-in-place.md §5), from the parser's own positions.
 *
 * - The preview marks every block with its lines (`rehypeSourceBlocks`); blank lines, the
 *   front matter and what has no place in the source (a footnote list) are no block.
 * - An edit replaces exactly those lines (`replaceLines`).
 * - When the document changed since the block was read, `locate` says where the block is
 *   now, or null when it is not certainly there unchanged. It never picks one of several.
 * - `mapSelection` / `plainCut` map text selected in the preview onto the source, and only
 *   where the source says exactly what is shown.
 *
 * Lines are 1-based and both ends belong to the range. A line ends at \n, \r\n or \r, as
 * the parser counts them. Pure: no DOM, no React.
 */
import { unified, type Processor } from 'unified';
import remarkParse from 'remark-parse';
import { remarkPlugins } from '../MarkdownRenderer';
import { computeLineDiff } from '../../../utils/lineDiff';

export interface LineRange { from: number; to: number }
/** Offsets in a text, the end not included. */
export type Span = [start: number, end: number];

interface Point { line: number; column: number; offset?: number }
export interface TreeNode {
  type: string;
  tagName?: string;
  value?: string;
  depth?: number;
  properties?: Record<string, unknown>;
  children?: TreeNode[];
  position?: { start: Point; end: Point };
}

/* ------------------------------ lines ------------------------------ */

const EOL = /\r\n|\n|\r/g;

/** Where each line of the text is, its own end not included. */
export function lineSpans(text: string): Span[] {
  const out: Span[] = [];
  let at = 0;
  for (const m of text.matchAll(EOL)) {
    out.push([at, m.index]);
    at = m.index + m[0].length;
  }
  out.push([at, text.length]);
  return out;
}

/** Where the lines are in the text, the last line's own end not included. */
export function rangeSpan(text: string, r: LineRange): Span {
  const lines = lineSpans(text);
  return [lines[r.from - 1][0], lines[r.to - 1][1]];
}

/** The lines as a text box holds them: with \n between them. */
export function linesOf(text: string, r: LineRange): string {
  return text.slice(...rangeSpan(text, r)).replace(EOL, '\n');
}

/** *text* with exactly those lines replaced by *source*; every other character stays. */
export function replaceLines(text: string, r: LineRange, source: string): string {
  const [start, end] = rangeSpan(text, r);
  const own = text.includes('\r\n') ? source.replace(/\r?\n/g, '\r\n') : source;
  return text.slice(0, start) + own + text.slice(end);
}

/** The last line of the front matter, 0 when there is none: `---` on the first line, metadata
 *  (`key: …`, comments before it) right under it, and a closing `---`. Without metadata the
 *  first line is a rule, and what follows is the document. */
export function frontMatterEnd(text: string): number {
  if (!/^\uFEFF?---[ \t]*(?:\r\n|\n|\r)/.test(text)) return 0;
  // line by line: a long document is not cut up for the few lines at its top
  let line = 0;
  let at = 0;
  let first: string | null = null;
  for (const m of text.matchAll(EOL)) {
    line += 1;
    const l = text.slice(at, m.index);
    at = m.index + m[0].length;
    if (line === 1) continue;
    if (line === 2 && !l.trim()) return 0;
    if (first === null && l.trim() && !l.startsWith('#')) {
      if (!METADATA.test(l)) return 0;
      first = l;
    } else if (first !== null && RULE.test(l)) return line;
  }
  return first !== null && RULE.test(text.slice(at)) ? line + 1 : 0;
}
const METADATA = /^(?:\{|["']?[^\s"'#:-][^:]*:(?:\s|$))/;
const RULE = /^---[ \t]*$/;

/** A node's lines; null when it has none or starts in the front matter. */
function linesOfNode(node: TreeNode, frontMatter: number): LineRange | null {
  const p = node.position;
  if (!p || p.start.line <= frontMatter) return null;
  // an end at column 1 is the start of a line the block has nothing on
  const to = p.end.column === 1 && p.end.line > p.start.line ? p.end.line - 1 : p.end.line;
  return { from: p.start.line, to };
}

/* ------------------------------ the preview ------------------------------ */

/** The element round each block. One name per kind of block: React then keeps a block that
 *  only moved (a diagram is not drawn again because a paragraph was added above it). */
const TAG = 'md-block-';
const KINDS = ['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'ul', 'ol', 'blockquote', 'pre', 'table', 'hr', 'html', 'other'];
export const BLOCK_TAGS = KINDS.map((k) => TAG + k);
export const FROM = 'data-md-from';
export const TO = 'data-md-to';
export const KIND = 'data-md-kind';

const kindOf = (node: TreeNode) => {
  const name = node.type === 'raw' ? 'html' : node.tagName ?? '';
  return KINDS.includes(name) ? name : 'other';
};
/** The name of the element round a block that is this node. */
export const kindOfElement = (node: TreeNode) => TAG + kindOf(node);

/** The document drawn last, and where its blocks are. */
let drawn: { text: string; blocks: LineRange[] } | null = null;
/** The blocks a preview draws of *text*: known when it was drawn last, else parsed again. */
export const drawnBlocks = (text: string): LineRange[] => (drawn?.text === text ? drawn.blocks : blockLines(text));

/** rehype step: each top-level block in an element carrying its source lines. */
export function rehypeSourceBlocks() {
  return (tree: TreeNode, file: { value: unknown }) => {
    const text = String(file.value);
    const frontMatter = frontMatterEnd(text);
    const blocks: LineRange[] = [];
    tree.children = tree.children?.map((node) => {
      // `raw` is an HTML block: the renderer shows its source as text
      const lines = node.type === 'element' || node.type === 'raw' ? linesOfNode(node, frontMatter) : null;
      if (!lines) return node;
      blocks.push(lines);
      const kind = kindOf(node);
      return {
        type: 'element', tagName: TAG + kind, children: [node], position: node.position,
        properties: { [FROM]: lines.from, [TO]: lines.to, [KIND]: kind },
      };
    });
    drawn = { text, blocks };
  };
}

/* ------------------------------ the document again ------------------------------ */

let parser: Processor | null = null;
/** The document as the preview reads it (its syntax, without what it does to the tree). */
export function parse(text: string): TreeNode {
  parser ??= unified().use(remarkParse).use(remarkPlugins).freeze() as unknown as Processor;
  return parser.parse(text) as TreeNode;
}

/** Every top-level block's lines, in order (definitions too, which the preview does not draw). */
export function blockLines(text: string): LineRange[] {
  const frontMatter = frontMatterEnd(text);
  return (parse(text).children ?? []).flatMap((n) => linesOfNode(n, frontMatter) ?? []);
}

/** Where *r*'s lines are in *b*, by the lines both texts start or end with, else by their
 *  diff; null when one of them changed, they are not together any more, or the same lines
 *  stand elsewhere too and nothing says which are which. */
function movedLines(a: string[], b: string[], r: LineRange): LineRange | null {
  const most = Math.min(a.length, b.length);
  let head = 0;
  while (head < most && a[head] === b[head]) head += 1;
  let tail = 0;
  while (tail < most && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail += 1;
  const shift = b.length - a.length;
  const place = r.to <= head ? r
    : r.from > a.length - tail ? { from: r.from + shift, to: r.to + shift } : null;
  // The two ends can both claim the same lines (one of two like blocks was removed or
  // added): the place is certain only where one end alone claims it.
  if (place && (place === r ? r.to <= most - tail : Math.min(r.from, place.from) > head)) return place;
  const block = a.slice(r.from - 1, r.to);
  const times = (lines: string[]) => lines.reduce(
    (n, _, i) => n + (block.every((l, k) => lines[i + k] === l) ? 1 : 0), 0);
  if (times(a) !== 1 || times(b) !== 1) return null;
  const at = new Map(computeLineDiff(a.join('\n'), b.join('\n'))
    .flatMap((l) => (l.type === 'unchanged' ? [[l.oldLineNumber!, l.newLineNumber!] as const] : [])));
  const from = at.get(r.from);
  if (from === undefined) return null;
  for (let i = r.from; i <= r.to; i++) if (at.get(i) !== from + i - r.from) return null;
  return { from, to: from + r.to - r.from };
}

/** Where the lines read in *base* are in *now*, unchanged and still whole blocks of their
 *  own (a line added right under a paragraph is part of it); null when that is not certain.
 *  *blocks*: what a block is there (the entries of a list, in a long document). */
export function locate(base: string, r: LineRange, now: string, blocks: (text: string, upTo: number) => LineRange[] = blockLines): LineRange | null {
  if (base === now) return r;
  const place = movedLines(base.split(EOL), now.split(EOL), r);
  if (!place) return null;
  const cut = blocks(now, place.to).some((b) => b.from <= place.to && b.to >= place.from
    && (b.from < place.from || b.to > place.to));
  return cut || place.from <= frontMatterEnd(now) ? null : place;
}

/* ------------------------------ a selection ------------------------------ */

/** A block's shown text without white space, and where each of its characters is in the
 *  source (-1: the source says it in another way: an entity, code, markup shown as text). */
interface Shown { chars: string; at: number[]; types: string; emptied: number }

const SPACE = /\s/;
const INLINE = new Set(['emphasis', 'strong', 'delete', 'link', 'linkReference', 'inlineCode']);

function shownText(source: string): Shown {
  const out: Shown = { chars: '', at: [], types: '', emptied: 0 };
  const put = (value: string, offset: number) => {
    for (let i = 0; i < value.length; i++) {
      if (SPACE.test(value[i])) continue;
      out.chars += value[i];
      out.at.push(offset < 0 ? -1 : offset + i);
    }
  };
  const walk = (node: TreeNode) => {
    const start = node.position?.start.offset;
    const end = node.position?.end.offset;
    const before = out.chars.length;
    if (node.type === 'text' && start !== undefined && end !== undefined) {
      // line by line: the source has a list's indent or a quote's `>` before a later line
      const said = source.slice(start, end).split('\n');
      const lines = (node.value ?? '').split('\n');
      let at = start;
      lines.forEach((line, i) => {
        const full = said.length === lines.length ? said[i] : '';
        const own = (full.endsWith(line) ? full : full.trimEnd()).length - line.length;
        const plain = full.startsWith(line, own) && (i ? /^[\s>]*$/ : /^$/).test(full.slice(0, Math.max(own, 0)));
        put(line, own >= 0 && plain ? at + own : -1);
        at += full.length + 1;
      });
    } else if (node.children) node.children.forEach(walk);
    else if (node.value !== undefined) put(node.value, -1);
    if (INLINE.has(node.type) && out.chars.length === before) out.emptied += 1;
  };
  const top = parse(source).children ?? [];
  out.types = top.map((n) => `${n.type}${n.depth ?? ''}`).join();
  top.forEach(walk);
  return out;
}

const letters = (s: string) => s.replace(/\s+/g, '');

/** Where the text selected in a block is in the block's source.
 *  *drawn*: all the text the block shows; *before*: what it shows up to the selection. */
export function mapSelection(source: string, drawn: string, before: string, selected: string): Span | null {
  const n = letters(selected).length;
  const shown = shownText(source);
  if (!n || shown.chars !== letters(drawn)) return null;
  const first = letters(before).length;
  const at = shown.at.slice(first, first + n);
  if (at.length !== n || at.includes(-1)) return null;
  return [at[0], at[n - 1] + 1];
}

/** The part of the block's source that deleting the selection takes away: only when the
 *  source says there exactly what is selected, and what is left reads as the block without
 *  it (no markup in between, none left empty, no new meaning such as a `#` now first). */
export function plainCut(source: string, drawn: string, before: string, selected: string): Span | null {
  const span = mapSelection(source, drawn, before, selected);
  const text = selected.replace(/^\s*\n|\n\s*$/g, '');
  if (!span || source.slice(...span) !== text.trim()) return null;
  // the spaces selected with it, where the source has them too
  const lead = text.length - text.trimStart().length;
  const trail = text.length - text.trimEnd().length;
  if (source.slice(span[0] - lead, span[0]) === text.slice(0, lead)) span[0] -= lead;
  if (source.slice(span[1], span[1] + trail) === text.slice(text.length - trail)) span[1] += trail;
  const was = shownText(source);
  const left = shownText(source.slice(0, span[0]) + source.slice(span[1]));
  const gone = letters(selected);
  const first = letters(before).length;
  if (left.chars !== was.chars.slice(0, first) + was.chars.slice(first + gone.length)) return null;
  if (left.emptied > was.emptied || (left.chars && left.types !== was.types)) return null;
  return span;
}

/** Where the caret goes for a word that does not map: the source's n-th time of the word the
 *  block shows for the n-th time, else the end. Only a place to start typing from. */
export function wordNear(source: string, before: string, word: string): Span {
  let at = -1;
  if (word) for (let n = before.split(word).length; n > 0; n--) {
    const next = source.indexOf(word, at + 1);
    if (next < 0) break;
    at = next;
  }
  return at < 0 ? [source.length, source.length] : [at, at + word.length];
}
