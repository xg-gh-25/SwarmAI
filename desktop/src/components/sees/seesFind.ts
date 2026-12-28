/**
 * seesFind — a part's text as it is laid out from its Markdown, for the reader to show and to
 * search. "Find in all of it" counts and marks the same thing, the words as they are read:
 * `**file tree** and` is found by "file tree and", also over a line break in the source.
 *
 * The text comes from anywhere, so nothing in it acts: HTML stays the characters it is, a link
 * is its words with the address beside them, a picture is its description.
 *
 * @exports rehypeSees, REMARK, asWritten, blocksOf, placesOf
 */
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

export interface Node {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: Node[];
  position?: { start: { line: number }; end: { line: number } };
}

export const REMARK = [remarkGfm];
/** An address is only shown: keep it as it was written. */
export const asWritten = (url: string) => url;

/** Words end at these: a phrase is not found across two of them. */
const BLOCK = new Set(['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'table', 'thead', 'tbody', 'tr', 'td', 'th', 'pre', 'blockquote', 'hr', 'br', 'section']);

const text = (value: string): Node => ({ type: 'text', value });
const element = (tagName: string, children: Node[], properties: Record<string, unknown> = {}): Node => ({ type: 'element', tagName, properties, children });
const wordsOf = (n: Node): string => n.value ?? (n.children ?? []).map(wordsOf).join('');
const said = (v: unknown) => (typeof v === 'string' ? v : '');

/** HTML as characters, a link and a picture as words. */
function inert(node: Node, top: boolean) {
  node.children = (node.children ?? []).map((child) => {
    if (child.type === 'raw') return top ? { ...element('p', [text(child.value ?? '')], { className: ['sw-raw'] }), position: child.position } : text(child.value ?? '');
    if (child.tagName === 'img') return element('span', [text(said(child.properties?.alt) || said(child.properties?.src))], { className: ['sw-address'] });
    inert(child, false);
    if (child.tagName !== 'a') return child;
    const href = said(child.properties?.href);
    const beside = href && href.replace(/^mailto:/, '') !== wordsOf(child) ? [element('span', [text(` (${href})`)], { className: ['sw-address'] })] : [];
    return element('span', [...(child.children ?? []), ...beside]);
  });
}

/** The texts of each block, in order. */
function blocks(tree: Node): Node[][] {
  const out: Node[][] = [[]];
  const walk = (node: Node) => {
    for (const child of node.children ?? []) {
      if (child.type === 'text') { if (child.value) out[out.length - 1].push(child); continue; }
      const own = BLOCK.has(child.tagName ?? '');
      if (own) out.push([]);
      walk(child);
      if (own) out.push([]);
    }
  };
  walk(tree);
  return out.filter((b) => b.some((n) => n.value?.trim()));
}

/** Where *words* stand in *value*, whatever their case and their spacing. */
export function placesOf(value: string, words: string): number[] {
  const flat = value.replace(/\s/g, ' '), low = flat.toLowerCase();
  // a character whose lower case is longer (İ) moves every place after it: compare as written
  const [here, w] = low.length === flat.length ? [low, words.toLowerCase()] : [flat, words];
  const out: number[] = [];
  for (let at = w ? here.indexOf(w) : -1; at !== -1; at = here.indexOf(w, at + w.length)) out.push(at);
  return out;
}

/** Marks *words* in one block. A place that runs over several texts (a bold word in it) is
 *  several marks; all but the first carry `data-rest`, so it counts and is visited once. */
function mark(block: Node[], words: string) {
  const places = placesOf(block.map((n) => n.value).join(''), words);
  let start = 0;
  for (const node of block) {
    const value = node.value ?? '', end = start + value.length, parts: Node[] = [];
    let from = start;
    for (const at of places) {
      const a = Math.max(at, start), b = Math.min(at + words.length, end);
      if (a >= b) continue;
      if (a > from) parts.push(text(value.slice(from - start, a - start)));
      parts.push(element('mark', [text(value.slice(a - start, b - start))], { className: ['sw-found'], ...(a > at ? { dataRest: '' } : {}) }));
      from = b;
    }
    if (parts.length) {
      if (from < end) parts.push(text(value.slice(from - start)));
      Object.assign(node, element('span', parts), { value: undefined });
    }
    start = end;
  }
}

/** The rehype step. `line` (1-based, in the source) marks the smallest block that holds it;
 *  `into` takes the blocks' texts. */
export function rehypeSees({ words = '', line, into }: { words?: string; line?: number; into?: string[] }) {
  const holds = (n: Node) => !!line && !!n.position && n.position.start.line <= line && line <= n.position.end.line;
  return (tree: Node) => {
    inert(tree, true);
    if (line) {
      let at: Node | undefined;
      for (let n: Node | undefined = tree; n; n = n.children?.find((c) => c.type === 'element' && holds(c))) at = n;
      if (at && at !== tree) at.properties = { ...at.properties, className: [...((at.properties?.className as string[]) ?? []), 'sw-line'] };
    }
    const found = blocks(tree);
    into?.push(...found.map((b) => b.map((n) => n.value).join('')));
    if (words) for (const b of found) mark(b, words);
  };
}

/** The texts of *source*'s blocks as they are read. */
export function blocksOf(source: string): string[] {
  const into: string[] = [];
  Markdown({ children: source, remarkPlugins: REMARK, rehypePlugins: [[rehypeSees, { into }]] as never[], urlTransform: asWritten });
  return into;
}
