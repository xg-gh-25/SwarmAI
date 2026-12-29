/**
 * formattedCopy — a Markdown or HTML document as the HTML another program can take in: a
 * mail, a Word file, a web editor.
 *
 * What comes out is built up from a list of what is allowed, never cleaned by removing what
 * is not: headings, paragraphs, lists, tables, links, quotes, code, bold and the like, with
 * a few text styles written on the element. No script, no style sheet, no class, no colour
 * (they mean something only in this app or on that page), no link another program
 * cannot open and no picture it would have to fetch. The page is parsed into a document that runs and loads nothing.
 *
 * Markdown is parsed as the preview parses it (`remarkPlugins`), so what is a table there is
 * a table here. A picture becomes its description (the file is on this machine, or was not
 * loaded by the preview either), and a formula or a diagram its source text.
 *
 * @exports markdownCopy, longMarkdownCopy, pageCopy, clean, FormattedText
 */
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import ReactMarkdown from 'react-markdown';
import type { FormattedText } from '../../../utils/clipboard';
import { remarkPlugins } from '../../common/MarkdownRenderer';
import { htmlOf, withBoxes, LINK } from '../../common/longMarkdown/blockHtml';
import { readDocument, readRest } from '../../common/longMarkdown/markdownDocument';

export type { FormattedText } from '../../../utils/clipboard';

const KEEP = new Set(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'br', 'hr', 'div', 'ul', 'ol', 'li', 'dl', 'dt', 'dd',
  'blockquote', 'pre', 'code', 'kbd', 'strong', 'b', 'em', 'i', 'u', 's', 'del', 'ins', 'sub', 'sup', 'span', 'a', 'img',
  'table', 'caption', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'figure', 'figcaption']);
/** Elements with no meaning outside a page, as the plain one that lays out the same. Any
 *  other element gives its content only. */
const AS = new Map(Object.entries({
  section: 'div', article: 'div', main: 'div', header: 'div', footer: 'div', nav: 'div', aside: 'div',
  details: 'div', summary: 'p', address: 'p',
}));
/** Left out with everything inside. */
const DROP = new Set(['script', 'style', 'template', 'noscript', 'head', 'title', 'iframe', 'frame', 'object', 'embed',
  'svg', 'math', 'canvas', 'video', 'audio', 'button', 'select', 'textarea', 'datalist', 'dialog']);
const STYLES = ['text-align', 'font-weight', 'font-style', 'text-decoration', 'vertical-align'];
/** Only a picture that is in the page. One with an address would be fetched by whoever opens
 *  the mail it is pasted into, which tells its server so (a tracking picture). */
const PICTURE = /^data:image\/(png|jpe?g|gif|webp);base64,/i;
const NUMBER = /^\d{1,4}$/;

function copyInto(from: Node, to: HTMLElement): void {
  const doc = to.ownerDocument;
  for (const node of Array.from(from.childNodes)) {
    if (node.nodeType === Node.TEXT_NODE) { to.append(node.textContent ?? ''); continue; }
    if (node.nodeType !== Node.ELEMENT_NODE) continue;
    const el = node as HTMLElement;
    const name = el.localName;
    if (DROP.has(name)) continue;
    if (name === 'input') {
      // a task list's box
      if (el.getAttribute('type') === 'checkbox') to.append(el.hasAttribute('checked') ? '☑ ' : '☐ ');
      continue;
    }
    const attr = (key: string, ok: RegExp) => {
      const value = el.getAttribute(key)?.trim() ?? '';
      return ok.test(value) ? value : null;
    };
    if (name === 'img' && !attr('src', PICTURE)) { to.append(el.getAttribute('alt') ?? ''); continue; }
    const as = KEEP.has(name) ? name : AS.get(name);
    if (!as || (as === 'a' && !attr('href', LINK))) { copyInto(el, to); continue; }

    const out = doc.createElement(as);
    const carry = (key: string, ok: RegExp) => { const v = attr(key, ok); if (v) out.setAttribute(key, v); };
    if (as === 'a') carry('href', LINK);
    if (as === 'img') {
      carry('src', PICTURE);
      for (const key of ['width', 'height']) carry(key, NUMBER);
      out.setAttribute('alt', el.getAttribute('alt') ?? '');
    }
    if (as === 'td' || as === 'th') for (const key of ['colspan', 'rowspan']) carry(key, NUMBER);
    if (as === 'ol') carry('start', NUMBER);
    // A plain word or number: `var(…)` needs the page's style sheet, `url(…)` a file.
    const style = STYLES.map((key) => [key, el.style?.getPropertyValue(key) ?? ''])
      .filter(([, value]) => /^[a-z0-9 .%-]+$/i.test(value)).map(([key, value]) => `${key}:${value}`);
    if (as === 'table' && el.querySelector('th')) {
      // a data table: without these a mail shows its cells run together
      out.setAttribute('border', '1');
      out.setAttribute('cellpadding', '6');
      style.push('border-collapse:collapse');
    }
    if (style.length) out.setAttribute('style', style.join(';'));
    copyInto(el, out);
    to.append(out);
  }
}

/** *from* with nothing in it but what is allowed. */
export function clean(from: Node): HTMLElement {
  const body = document.implementation.createHTMLDocument('').body;
  copyInto(from, body);
  return body;
}

const BLOCK = new Set(['div', 'ul', 'ol', 'dl', 'dt', 'dd', 'blockquote', 'caption', 'tr', 'hr', 'figure', 'figcaption']);

/** The words of a cleaned page, a line per block and a tab between cells. */
function plain(body: HTMLElement): string {
  // Code keeps its own spaces and lines: its place is marked, and it is put back at the end.
  const code: string[] = [];
  const raw = (node: Node): string => (node.nodeName.toLowerCase() === 'br' ? '\n'
    : node.nodeType === Node.TEXT_NODE ? node.textContent ?? '' : Array.from(node.childNodes).map(raw).join(''));
  const walk = (node: Node): string => {
    if (node.nodeType === Node.TEXT_NODE) return (node.textContent ?? '').replace(/[\s\0]+/g, ' ');
    const el = node as HTMLElement;
    const name = el.localName;
    if (name === 'br') return '\n';
    if (name === 'pre') return `\n\n\0${code.push(raw(el).replace(/\n$/, '')) - 1}\0\n\n`;
    const inside = Array.from(el.childNodes).map(walk).join('');
    if (name === 'td' || name === 'th') return `${inside.trim()}\t`;
    if (/^h[1-6]$/.test(name) || name === 'p' || name === 'table') return `\n\n${inside}\n\n`;
    if (name === 'li') {
      const list = el.parentElement;
      const n = list?.localName === 'ol' ? Number(list.getAttribute('start') ?? 1) + Array.from(list.children).indexOf(el) : 0;
      return `\n${n ? `${n}.` : '-'} ${inside.trim()}\n`;
    }
    return BLOCK.has(name) ? `\n${inside}\n` : inside;
  };
  const text = walk(body).replace(/[ \t]+$/gm, '').replace(/^ +/gm, '').replace(/\n{3,}/g, '\n\n').trim();
  // the mark, which no text of the page holds
  return text.replace(/\0(\d+)\0/g, (_, i) => code[Number(i)]);
}

/** A Markdown document. Its plain form is its own source, which is made to be read as text.
 *  Call it from an event handler, not from a render or an effect (it renders at once). A long one
 *  takes seconds that way: `longMarkdownCopy`. */
export function markdownCopy(source: string): FormattedText {
  const box = document.createElement('div');
  const root = createRoot(box);
  flushSync(() => root.render(
    <ReactMarkdown remarkPlugins={remarkPlugins} components={{ img: ({ alt }) => <>{alt}</> }}>{source}</ReactMarkdown>,
  ));
  const html = clean(box).innerHTML;
  root.unmount();
  return { html, text: source };
}

/** The same of a long document, whose blocks have it (longMarkdown/blockHtml). It is read a few
 *  milliseconds at a time when no preview did it yet, as long as *wanted* says so. */
export async function longMarkdownCopy(source: string, wanted: () => boolean): Promise<FormattedText> {
  const doc = readDocument(source);
  if (!await readRest(doc, wanted)) throw new Error('not wanted any more');
  return { html: withBoxes(htmlOf(doc)), text: source };
}

/** An HTML page, from its source: what a script would draw is not in it. */
export function pageCopy(source: string): FormattedText {
  const body = clean(new DOMParser().parseFromString(source, 'text/html').body);
  return { html: body.innerHTML.trim(), text: plain(body) };
}
