/**
 * previewText — the text a Markdown preview shows, as one string to search, and where each
 * part of it stands on the page.
 *
 * - Between two blocks (paragraphs, list items, cells, headings …) stands SEPARATOR, which no
 *   query can match: a match runs through bold, links and code marks, never into the next block.
 * - What the app draws round the document is not its text: buttons, icons, the head of a code
 *   block or a diagram, a diagram opened over the page, the hidden copy KaTeX keeps of a formula.
 *
 * @exports readShown, findIn, rangeOf, textPieces, ShownText, Hit
 */

const SEPARATOR = '\u0000';
/** Elements that do not end the line of text they stand in; every other one is a block. */
const INLINE = new Set(['a', 'abbr', 'b', 'br', 'code', 'del', 'em', 'i', 'img', 'input', 'kbd', 'mark', 's', 'small', 'span', 'strong', 'sub', 'sup', 'tspan', 'u']);
const NOT_TEXT = new Set(['button', 'script', 'style', 'title', 'desc', 'textarea']);
const NOT_TEXT_CLASS = /(?:^|\s)(?:material-symbols-[\w-]+|katex-mathml|file-badge)(?:\s|$)/;

export interface ShownText {
  text: string;
  nodes: Text[];
  /** Where each node's text starts in *text*. */
  starts: number[];
}
/** A match: offsets in the text, the end not included. */
export type Hit = [start: number, end: number];

function isApps(el: Element): boolean {
  if (NOT_TEXT.has(el.localName) || el.hasAttribute('hidden') || el.hasAttribute('aria-modal')) return true;
  if (el.localName === 'details' && !el.hasAttribute('open')) return true;
  if (NOT_TEXT_CLASS.test(el.getAttribute('class') ?? '')) return true;
  // the head of a code block (its language, Copy) or of a diagram (its tools)
  const next = el.localName === 'div' ? el.nextElementSibling : null;
  return !!next && (next.localName === 'pre' || next.firstElementChild?.localName === 'svg');
}

export function readShown(root: Element): ShownText {
  const parts: string[] = [];
  const nodes: Text[] = [];
  const starts: number[] = [];
  let length = 0;
  const cut = () => {
    if (parts[parts.length - 1] === SEPARATOR) return;
    parts.push(SEPARATOR);
    length += 1;
  };
  const walk = (el: Element) => {
    for (let n = el.firstChild; n; n = n.nextSibling) {
      if (n.nodeType === Node.TEXT_NODE) {
        const { data } = n as Text;
        if (!data) continue;
        nodes.push(n as Text);
        starts.push(length);
        parts.push(data);
        length += data.length;
      } else if (n.nodeType === Node.ELEMENT_NODE && !isApps(n as Element)) {
        const block = !INLINE.has((n as Element).localName);
        if (block) cut();
        walk(n as Element);
        if (block) cut();
      }
    }
  };
  walk(root);
  return { text: parts.join(''), nodes, starts };
}

/** Every place *query* stands in the text, in order, none over another. Case is ignored, and
 *  white space is one space as on the page (a line that wraps in the source is one line there). */
export function findIn(text: string, query: string): Hit[] {
  const wanted = query.split(SEPARATOR).join('');
  if (!wanted.trim()) return [];
  const source = wanted.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&').replace(/\s+/g, '\\s+');
  const hits: Hit[] = [];
  for (const m of text.matchAll(new RegExp(source, 'giu'))) hits.push([m.index, m.index + m[0].length]);
  return hits;
}

/** The hit on the page. */
export function rangeOf({ nodes, starts }: ShownText, [start, end]: Hit): StaticRangeInit {
  // the last node that starts at or before *at*
  const nodeAt = (at: number) => {
    let low = 0;
    let high = starts.length - 1;
    while (low < high) {
      const mid = (low + high + 1) >> 1;
      if (starts[mid] <= at) low = mid;
      else high = mid - 1;
    }
    return low;
  };
  const a = nodeAt(start);
  const b = nodeAt(end - 1);
  return { startContainer: nodes[a], startOffset: start - starts[a], endContainer: nodes[b], endOffset: end - starts[b] };
}

/** A long text for one element, as pieces cut after a line: each becomes a text node of its own.
 *  WebKit redraws a whole text node for every mark in it, so in one node of 400 KB a thousand
 *  marks took seconds. */
export function textPieces(text: string, size = 4000): string[] {
  const pieces: string[] = [];
  for (let at = 0; at < text.length;) {
    const cut = text.indexOf('\n', at + size);
    const end = cut < 0 ? text.length : cut + 1;
    pieces.push(text.slice(at, end));
    at = end;
  }
  return pieces;
}
