/**
 * blockHtml — a block of a long Markdown document as the HTML that goes on the clipboard, from the
 * parser's own tree while the document is read (markdownDocument), and all of them put together.
 * To make it at the copy would be to read 2 MB again: about 2 s.
 *
 * It is what `markdownCopy` (file-viewer/utils/formattedCopy) makes of a short document, by the
 * same rules: headings, paragraphs, lists, tables, links, code, bold and the like; no class, no
 * colour, no picture but its description, no link another program cannot open. Built up from text
 * that is escaped here and from nothing else.
 *
 * What only the whole document knows stands in it as a mark until it is put together: a link's
 * address given elsewhere, a footnote's number, whether an entry's list is a loose one.
 *
 * @exports blockHtml, htmlOf, tidy, withBoxes, textOfHtml, resolve, LINK, TABLE
 */
import type { TreeNode } from '../blockEdit/markdownBlocks';
import type { Block, MarkdownDocument } from './markdownDocument';

/** Addresses another program can open. */
export const LINK = /^(https?:|mailto:)/i;
/** A data table: without these a mail shows its cells run together. */
export const TABLE = '<table border="1" cellpadding="6" style="border-collapse:collapse">';

/* The marks: control characters, which `esc` takes out of every text. */
const [TO, OF, END, NOTE, SAID, P, P_END, DONE, OPEN] = '\x01\x02\x03\x04\x05\x06\x07\x0e\x0f';
/* eslint-disable no-control-regex */
const PARAGRAPH = /[\x06\x07]/g;
const BOX = /[\x0e\x0f]/g;
const LINKED = /\x01([^\x01-\x07]*)\x02([^\x01-\x07]*)\x03/g;
const NOTED = /\x04([^\x01-\x07]*)\x05/g;
const CONTROL = /[\0-\x08\x0b-\x1f]/g;
const ODD = /[&<>\u00a0\0-\x08\x0b-\x1f]/;
/* eslint-enable no-control-regex */
const esc = (s: string) => (ODD.test(s)
  ? s.replace(CONTROL, '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\u00a0/g, '&nbsp;') : s);
/** (Not by an expression: that takes the square of the time for a run of blanks in the middle.) */
function withoutBlank(line: string): string {
  let end = line.length;
  while (end && (line[end - 1] === ' ' || line[end - 1] === '\t')) end -= 1;
  return line.slice(0, end);
}
/** A name inside a mark: it is the document's own text and is not escaped anywhere else, so nothing of
 *  it but letters, digits and the like is left as it is. */
const coded = (name: string) => name.replace(/[^\w ^-]/g, (c) => `%${c.charCodeAt(0).toString(16)}.`);
const decoded = (code: string) => code.replace(/%([0-9a-f]+)\./g, (_, c: string) => String.fromCharCode(parseInt(c, 16)));
/** The start of a link, as the renderer writes its address; null for one that is not carried. */
function link(url: string): string | null {
  if (!LINK.test(url.trim())) return null;
  let to = url.trim();
  try { to = encodeURI(to).replace(/%25(?=[0-9a-f]{2})/gi, '%'); } catch { return null; } // (half a character)
  return `<a href="${esc(to).replace(/"/g, '&quot;')}">`;
}

type Node = TreeNode & {
  url?: string; alt?: string | null; label?: string; identifier?: string; checked?: boolean | null; ordered?: boolean; start?: number | null; spread?: boolean | null;
  align?: (string | null)[]; /** Rows of a table that began before. */ rows?: boolean;
};
type Name = (n: Node) => string;
const TAGS: Record<string, string> = { strong: 'strong', emphasis: 'em', delete: 'del', paragraph: 'p', blockquote: 'blockquote' };
const loose = (list: Node) => (list.children as Node[]).some((e) => e.spread) || !!list.spread;

/** *name*: a link's or a footnote's, as the document keeps it. *entry*: the node is an entry of a
 *  list at the top, whose list is not known yet. */
export function blockHtml(node: TreeNode, name: Name): string {
  const all = (n: Node): string => { let out = ''; for (const c of n.children ?? []) out += one(c as Node); return out; };
  const entry = (n: Node, isLoose: boolean | null): string => {
    let box = n.checked === true ? `${DONE} ` : n.checked === false ? `${OPEN} ` : '';
    let out = '';
    for (const c of (n.children ?? []) as Node[]) {
      const p = c.type === 'paragraph';
      const own = p ? box + all(c) : one(c);
      if (!p && box) out += box;
      else if (c.type === 'html' && out) out += ' '; // its source, which goes on in the entry's text
      box = '';
      out += !p || isLoose === false ? own : isLoose ? `<p>${own}</p>` : `${P}${own}${P_END}`;
    }
    return out + box;
  };
  const one = (n: Node): string => {
    const tag = TAGS[n.type];
    if (tag) return `<${tag}>${all(n)}</${tag}>`;
    switch (n.type) {
      // a line of the source is one on the page (remark-breaks, which only the renderer runs)
      case 'text': return /[\n\r]/.test(n.value!) ? n.value!.split(/\r?\n|\r/).map((l, i, all) => esc(i < all.length - 1 ? withoutBlank(l) : l)).join('<br>') : esc(n.value!);
      case 'heading': return `<h${n.depth}>${all(n)}</h${n.depth}>`;
      case 'break': return '<br>';
      case 'inlineCode': case 'inlineMath': return `<code>${esc((n.value ?? '').replace(/\r?\n|\r/g, ' '))}</code>`;
      case 'code': return `<pre><code>${n.value ? `${esc(n.value)}\n` : ''}</code></pre>`;
      case 'math': return `<pre><code>${esc(n.value ?? '')}</code></pre>`;
      case 'thematicBreak': return '<hr>';
      case 'link': { const a = link(n.url ?? ''); return a ? `${a}${all(n)}</a>` : all(n); }
      case 'linkReference': return `${TO}${coded(name(n))}${OF}${all(n)}${END}`;
      case 'image': case 'imageReference': return esc(n.alt ?? '');
      case 'footnoteReference': return `<sup>${NOTE}${coded(name(n))}${SAID}</sup>`;
      case 'list': {
        const tags = n.ordered ? [n.start != null && n.start !== 1 ? `<ol start="${n.start}">` : '<ol>', '</ol>'] : ['<ul>', '</ul>'];
        const is = loose(n);
        return `${tags[0]}${(n.children as Node[]).map((e) => `<li>${entry(e, is)}</li>`).join('')}${tags[1]}`;
      }
      case 'listItem': return entry(n, null);
      case 'table': return table(n);
      case 'definition': case 'footnoteDefinition': return '';
      default: return n.children ? all(n) : esc(n.value ?? '');
    }
  };
  const table = (n: Node) => {
    const rows = n.children as Node[];
    const wide = n.align?.length || rows[0]?.children?.length || 0;
    const row = (r: Node, cell: string) => `<tr>${Array.from({ length: wide }, (_, i) => {
      const at = n.align?.[i];
      const c = r.children?.[i] as Node | undefined;
      return `<${cell}${at ? ` style="text-align:${at}"` : ''}>${c ? all(c) : ''}</${cell}>`;
    }).join('')}</tr>`;
    const body = (n.rows ? rows : rows.slice(1)).map((r) => row(r, 'td')).join('');
    return `${TABLE}${n.rows ? '' : `<thead>${row(rows[0], 'th')}</thead>`}${body && `<tbody>${body}</tbody>`}</table>`;
  };
  // HTML at the top shows as its source, a block by itself
  return node.type === 'html' ? `<div>${esc(node.value ?? '')}</div>` : one(node as Node);
}

/** How a block that may be cut begins and ends: the parts of one are put together inside. */
const ROUND: Record<string, [string, string]> = {
  p: ['<p>', '</p>'], blockquote: ['<blockquote>', '</blockquote>'], pre: ['<pre><code>', '</code></pre>'], html: ['<div>', '</div>'],
  table: [`${TABLE}<tbody>`, '</tbody></table>'], notes: ['<div><h2>Footnotes</h2><ol>', '</ol></div>'],
};

/** The blocks from *first* up to *last* (the end not included) as one piece of HTML. */
export function htmlOf(doc: MarkdownDocument, first = 0, last = doc.blocks.length): string {
  let out = '';
  /** What is still to be written after the block before: nothing yet when this one goes on in it. */
  let after = '';
  let before: Block | null = null;
  for (let i = first; i < last; i++) {
    const b = doc.blocks[i];
    if (!b.kind) continue;
    const { list } = b;
    if (list) {
      if (before?.list !== list) {
        const from = list.first + b.nth!;
        out += `${after}${list.ordered ? `<ol${from === 1 ? '' : ` start="${from}"`}>` : '<ul>'}`;
        after = list.ordered ? '</ol>' : '</ul>';
      }
      out += `<li>${(b.html ?? '').replace(PARAGRAPH, (m) => (!list.loose ? '' : m === P ? '<p>' : '</p>'))}</li>`;
      before = b;
      continue;
    }
    const round = ROUND[b.kind];
    // what was not read is its text
    const own = b.html ?? (b.kind === 'p' ? `<p>${esc(b.shown).replace(/\n/g, '<br>')}</p>` : `${round[0]}${esc(b.shown)}${round[1]}`);
    if (b.wentOn && before?.kind === b.kind && own.startsWith(round[0])) {
      const line = doc.text[b.start - 1] === '\n';
      out += (b.kind === 'p' ? line && '<br>' : (b.kind === 'pre' || b.kind === 'html') && line && '\n') || '';
      out += own.slice(round[0].length, -round[1].length);
    } else {
      out += after;
      const cut = !!round && own.endsWith(round[1]);
      out += cut ? own.slice(0, -round[1].length) : own;
      after = cut ? `${b.kind === 'pre' && b.html === undefined ? '\n' : ''}${round[1]}` : '';
    }
    before = b;
  }
  return doc.known(out + after);
}

/** The marks of *html* as what the document says. */
export function resolve(html: string, address: (name: string) => string | undefined, number: (name: string) => number): string {
  // (a footnote may stand in a link)
  return html.replace(NOTED, (_, note: string) => String(number(decoded(note)))).replace(LINKED, (_, to: string, says: string) => {
    const a = link(address(decoded(to)) ?? '');
    return a ? `${a}${says}</a>` : says;
  });
}

const LETTERS: Record<string, string> = { '&lt;': '<', '&gt;': '>', '&nbsp;': ' ', '&quot;': '"', '&amp;': '&' };
/** Blocks after which a line is over. */
const LINE = new Set(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'ul', 'ol', 'div', 'pre', 'table', 'tr', 'blockquote', 'p']);

/** The HTML of a part of the page (`clean`): without the line ends between its elements, which are
 *  none of its text, and without what would be a mark here. */
export const tidy = (html: string): string => html.replace(CONTROL, '')
  .replace(/<pre\b[\s\S]*?<\/pre>|>(\s+)(?=<|$)|(<br>)\n/g, (all, space?: string, br?: string) => (space?.includes('\n') ? '>' : br ?? all));

/** *html* as it goes out: with the box of an entry that is ticked, or not yet. */
export const withBoxes = (html: string): string => html.replace(BOX, (m) => (m === DONE ? '\u2611' : '\u2610'));

/** Its text, which is what a browser makes of a short document that is selected: a line for a
 *  block, an empty one after a paragraph, a tab between cells, nothing for a box. */
export function textOfHtml(html: string): string {
  let text = '';
  let lines = 0;
  let cell = false;
  let at = 0;
  const say = (s: string) => {
    if (!s) return;
    if (lines && text) text += lines > 1 ? '\n\n' : '\n';
    lines = 0;
    text += s;
  };
  const tag = /<(\/?)([a-z]+\d?)[^>]*>/g;
  for (let m = tag.exec(html); m; m = tag.exec(html)) {
    const [, end, name] = m;
    const said = html.slice(at, m.index);
    say(end && name === 'code' && said.endsWith('\n') && html.startsWith('</pre>', tag.lastIndex) ? said.slice(0, -1) : said);
    at = tag.lastIndex;
    if (name === 'br') { say('\n'); } else if (name === 'td' || name === 'th') {
      if (!end && cell) say('\t');
      cell = true;
    } else if (LINE.has(name)) {
      if (name === 'tr' && !end) cell = false;
      lines = Math.max(lines, name === 'p' && end ? 2 : 1);
    }
  }
  say(html.slice(at));
  return text.replace(BOX, '').replace(/&(?:lt|gt|nbsp|quot|amp);/g, (e) => LETTERS[e]).trim();
}
