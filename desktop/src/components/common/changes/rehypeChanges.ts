/**
 * rehypeChanges — draws the changes of a Markdown file into its preview, as one more step of
 * the preview's own rendering (after blockEdit's `rehypeSourceBlocks`, whose blocks and lines
 * it uses): each change gets a frame round its blocks, new words are marked, and old words are
 * put back, struck through, where they were.
 *
 * What cannot be marked word by word (code, a formula, a diagram) is framed whole, with the
 * lines that are gone above it.
 *
 * @exports rehypeChanges, plainText, CHANGE_TAG, NEW_TAG, GONE_TAG, CHANGE, WHAT
 */
import { FROM, KIND, TO, parse, type TreeNode } from '../blockEdit/markdownBlocks';
import { wordDiff, wordsOf, type Hunk, type TextChange } from './textChanges';

export const CHANGE_TAG = 'md-change';
export const NEW_TAG = 'md-new';
export const GONE_TAG = 'md-gone';
/** On the frame: the number of the change, and its kind. */
export const CHANGE = 'data-change';
export const WHAT = 'data-change-kind';

/** Blocks whose text is not drawn as words. */
const WHOLE = new Set(['pre', 'html', 'hr', 'other']);
/** Elements that take their text as one string, or whose content is not the source's. */
const ATOM = new Set(['code', 'img', 'input', 'svg']);
/** The text between their children is only layout. */
const SHELL = new Set(['ul', 'ol', 'table', 'thead', 'tbody', 'tr']);

const text = (value: string): TreeNode => ({ type: 'text', value });
const el = (tagName: string, children: TreeNode[], properties: Record<string, unknown> = {}): TreeNode =>
  ({ type: 'element', tagName, properties, children });

const BLOCKS = /^(root|paragraph|heading|list|listItem|blockquote|table|tableRow|tableCell|code|break)$/;

/** Lines longer than this together are shown with their markup: to read it takes time. */
const MAX_PLAIN = 20_000;

/** What lines of a document say, without their markup. *kind*: of the block they are from. */
export function plainText(lines: string[], kind = ''): string {
  if (WHOLE.has(kind) || lines.reduce((n, l) => n + l.length, 0) > MAX_PLAIN) return lines.join('\n');
  // taken out of their block they start at the margin, a table's row is no table, and
  // `[words][name]` and `[^1]` are without their definitions
  const inset = Math.min(...lines.filter((l) => l.trim()).map((l) => l.length - l.trimStart().length), 99);
  const row = kind === 'table';
  const source = lines.filter((l) => !(row && /^[\s|:-]+$/.test(l))).map((l) => l.slice(Math.min(inset, l.length))
    .replace(/\[\^[^[\]\s]+\]/g, '').replace(/\[([^[\]]+)\]\[[^[\]]*\]/g, '$1')).join('\n');
  let out = '';
  const walk = (n: TreeNode) => {
    if (n.children) n.children.forEach(walk);
    else if (n.value !== undefined) out += n.value;
    if (BLOCKS.test(n.type) && out && !out.endsWith('\n')) out += '\n';
  };
  walk(parse(source));
  return (row ? out.replace(/\s*\|\s*/g, '  ') : out).trim();
}

/** A word of the new text, where it is in the tree. An `atom` is one of an element that is
 *  marked whole. */
interface Word { line: number; at: number; end: number; node: TreeNode; atom?: boolean; own?: boolean; before?: string; after?: string }

const textOf = (n: TreeNode): string => n.value ?? (n.children ?? []).map(textOf).join('');

/** The words of a block with their source lines: from the parser, or counted on from the last
 *  known one (a soft line break is split off without a position). */
function wordsIn(block: TreeNode): Word[] {
  const out: Word[] = [];
  let line = 1;
  const read = (value: string, node: TreeNode, atom?: boolean) => {
    for (const w of wordsOf(value)) out.push({ ...w, line: line + value.slice(0, w.at).split('\n').length - 1, node, ...(atom && { atom }) });
  };
  const walk = (n: TreeNode, inside: string) => {
    if (n.position) line = n.position.start.line;
    // the number of a footnote is not in the source
    if (n.tagName === 'sup' && n.children?.some((c) => c.properties?.dataFootnoteRef !== undefined)) return;
    if (n.type === 'element' && ATOM.has(n.tagName ?? '')) {
      if (inside === 'pre') line += 1;                       // its fence is the line before
      read(textOf(n), n, true);
      return;
    }
    if (n.type === 'text' && n.value !== undefined) {
      if (!SHELL.has(inside) || n.value.trim()) read(n.value, n);
      line += n.value.split('\n').length - 1;
      return;
    }
    n.children?.forEach((c) => walk(c, n.tagName ?? ''));
  };
  walk(block, '');
  return out;
}

const gone = (value: string) => el(GONE_TAG, [text(value)]);
/** Lines that are gone and have no block they were in: each block of theirs on its own line. */
const goneBlock = (value: string, mono: boolean) => el(GONE_TAG, [text(inShort(value))], { 'data-block': mono ? 'mono' : 'text' });
/** A whole chapter that is gone is told by its beginning, and how many lines more there were. */
function inShort(value: string): string {
  if (value.length <= MAX_PLAIN) return value;
  const end = Math.max(value.lastIndexOf('\n', MAX_PLAIN), MAX_PLAIN / 2);
  return `${value.slice(0, end)}\n… +${value.slice(end + 1).split('\n').length}`;
}

/** An item or a row that is gone, where it was in its list or table; false: neither. */
function putRow(block: TreeNode, h: Hunk, said: string): boolean {
  const find = (n: TreeNode, tags: string[]): TreeNode | null => (tags.includes(n.tagName ?? '') ? n
    : (n.children ?? []).reduce<TreeNode | null>((got, c) => got ?? find(c, tags), null));
  const list = find(block, ['ul', 'ol', 'table']);
  if (!list) return false;
  const holder = list.tagName === 'table' ? find(list, ['tbody']) ?? list : list;
  const row = list.tagName === 'table' ? el('tr', [el('td', [gone(said)])]) : el('li', [gone(said)]);
  const at = (holder.children ?? []).findIndex((c) => c.type === 'element' && (c.position?.start.line ?? 0) >= h.from);
  holder.children = at < 0 ? [...(holder.children ?? []), row] : [...holder.children!.slice(0, at), row, ...holder.children!.slice(at)];
  return true;
}

const plus = (was: string | undefined, more: string) => (was ? `${was} ${more}` : more);

/** Mark what one run of lines changed, among *all* the words of its blocks. False: nothing can
 *  be marked (only a link's address changed, or its words are not drawn). The tree is written
 *  once for all runs of a change (`apply`): the words of the next one are still where they were. */
function markWords(blocks: TreeNode[], all: Word[], h: Hunk): boolean {
  const before = plainText(h.old, String(blocks[0]?.properties?.[KIND] ?? ''));
  const words = all.filter((w) => w.line >= h.from && w.line <= h.to);
  if (!words.length) {
    if (!before || !blocks.length) return false;
    if (before.split('\n').map((said) => putRow(blocks[0], h, said)).some(Boolean)) return true;
    const next = all.find((w) => w.line >= h.from) ?? all[all.length - 1];
    if (!next) return false;
    if (next.line >= h.from) next.before = plus(next.before, before); else next.after = plus(next.after, before);
    return true;
  }
  const said = words.map((w) => (w.atom ? textOf(w.node) : w.node.value!).slice(w.at, w.end));
  const { added, gone: old } = wordDiff(before, said);
  words.forEach((w, i) => { w.own = added[i]; });
  for (const [i, was] of old) {
    // right before what took its place; else after what it followed, not in the next cell or item
    if (i < words.length && (added[i] || i === 0)) words[i].before = plus(words[i].before, was);
    else { const w = words[Math.min(i, words.length) - 1]; w.after = plus(w.after, was); }
  }
  return old.size > 0 || added.some(Boolean);
}

/** Write the marks into the tree: each text that has one becomes its pieces. */
function apply(words: Word[]) {
  const by = new Map<TreeNode, Word[]>();
  for (const w of words) { const mine = by.get(w.node); if (mine) mine.push(w); else by.set(w.node, [w]); }
  for (const [node, mine] of by) {
    if (!mine.some((w) => w.own || w.before || w.after)) continue;
    const out: TreeNode[] = [];
    if (mine[0].atom) {
      const self = { ...node };
      const was = mine.flatMap((w) => [w.before, w.after]).filter(Boolean).join(' ');
      if (was) out.push(gone(was));
      out.push(mine.some((w) => w.own) ? el(NEW_TAG, [self]) : self);
    } else {
      const value = node.value!;
      let from = 0;
      let open = -1;                                        // where the run of new words began
      const plain = (to: number) => { if (to > from) out.push(text(value.slice(from, to))); from = to; };
      const close = (to: number) => { if (open >= 0) { out.push(el(NEW_TAG, [text(value.slice(open, to))])); open = -1; from = to; } };
      mine.forEach((w, i) => {
        if (open >= 0 && (!w.own || w.before)) close(mine[i - 1].end);
        if (w.before) { plain(w.at); out.push(gone(w.before)); }
        if (w.own && open < 0) { plain(w.at); open = w.at; }
        if (w.after) { if (open >= 0) close(w.end); else plain(w.end); out.push(gone(w.after)); }
      });
      close(mine[mine.length - 1].end);
      plain(value.length);
    }
    // the node itself becomes what holds the pieces: its parent keeps its place for it
    Object.assign(node, { type: 'element', tagName: 'span', properties: {}, children: out, value: undefined });
  }
}

/** rehype step. *changes*: `changesOf` this very text, or nothing is drawn. *only*: the tree is a
 *  part of that text (with the text's line numbers), and these are the changes in it. */
export function rehypeChanges({ now, list }: { now: string; list: TextChange[] }, only?: number[]) {
  return (tree: TreeNode, file: { value: unknown }) => {
    if (!only && String(file.value) !== now) return;
    const top = tree.children ?? [];
    const lines = (n: TreeNode) => [Number(n.properties?.[FROM] ?? NaN), Number(n.properties?.[TO] ?? NaN)];
    /** Where what was framed already begins. */
    const begins = new Map<TreeNode, number>();
    // from the last to the first: what is put in moves nothing that is still to be done
    for (const k of (only ?? list.map((_, i) => i)).slice().reverse()) {
      const change = list[k];
      const mine = top.flatMap((n, i) => (change.blocks.some((b) => b.from === lines(n)[0] && b.to === lines(n)[1]) ? [i] : []));
      const props = { [CHANGE]: k, [WHAT]: change.kind };
      if (!mine.length) {
        const { from } = change.hunks[0];
        const at = top.findIndex((n) => (begins.get(n) ?? lines(n)[0]) >= from);
        // not drawn (front matter, a link's address): what is there now is said in its own words
        const parts = change.hunks.flatMap((h) => {
          const nowLines = change.kind === 'removed' ? [] : now.split(/\r\n|\n|\r/).slice(h.from - 1, h.to);
          const raw = change.kind !== 'removed';
          const was = raw ? h.old.join('\n') : plainText(h.old);
          return [...(was.trim() ? [goneBlock(was, raw)] : []),
            ...(nowLines.join('').trim() ? [el(NEW_TAG, [text(nowLines.join('\n'))], { 'data-block': 'mono' })] : [])];
        });
        // a definition and its like say nothing in the preview, but their change is one
        const frame = el(CHANGE_TAG, parts, props);
        begins.set(frame, from);
        top.splice(at < 0 ? top.length : at, 0, frame);
        continue;
      }
      const [first, last] = [mine[0], mine[mine.length - 1]];
      const blocks = mine.map((i) => top[i]);
      const above: TreeNode[] = [];
      let whole = change.kind === 'added';
      if (change.kind === 'changed') {
        const said = new Map(blocks.map((b) => [b, WHOLE.has(String(b.properties?.[KIND])) ? null : wordsIn(b)]));
        for (const h of change.hunks) {
          const its = blocks.filter((b) => lines(b)[0] <= Math.max(h.to, h.from - 1) && lines(b)[1] >= Math.min(h.from, h.to + 1));
          if (its.every((b) => said.get(b)) && markWords(its, its.flatMap((b) => said.get(b)!), h)) continue;
          whole = true;
          // its words may be the same (another address of a link): the source says what is not
          const was = h.old.join('\n');
          if (was.trim()) above.push(goneBlock(was, true));
        }
        for (const words of said.values()) if (words) apply(words);
      }
      const frame = el(CHANGE_TAG, [...above, ...top.slice(first, last + 1)], { ...props, ...(whole && { 'data-whole': 'true' }) });
      begins.set(frame, lines(top[first])[0]);
      top.splice(first, last - first + 1, frame);
    }
    tree.children = top;
  };
}
