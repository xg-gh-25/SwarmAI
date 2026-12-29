/**
 * rehypeLong — steps of the preview's own rendering for a part of a long document: what only the
 * whole document knows (an entry's number, whether its list is a loose one, the number of a
 * footnote) is put on the tree of the part, and what was put before it to be read is taken off.
 *
 * @exports looseList, rehypeOwn, rehypePart, LONG_COMPONENTS, WHOLE_COMPONENTS
 */
import type { ComponentType, ReactNode } from 'react';
import { MarkdownBlock } from '../blockEdit/MarkdownBlock';
import { BLOCK_TAGS, FROM, KIND, TO, kindOfElement, type TreeNode } from '../blockEdit/markdownBlocks';
import type { Block, MarkdownDocument } from './markdownDocument';

/** remark step: the lists at the top are loose ones, whatever this part of them says. */
export function looseList() {
  return (tree: TreeNode) => {
    for (const n of tree.children ?? []) if (n.type === 'list') (n as { spread?: boolean }).spread = true;
  };
}

const isNotes = (n: TreeNode) => n.properties?.dataFootnotes !== undefined;

/** The footnotes' numbers as the whole document counts them. */
function number(tree: TreeNode, numbers: number[]) {
  let at = 0;
  const walk = (n: TreeNode) => {
    if (n.tagName === 'a' && n.properties?.dataFootnoteRef !== undefined) {
      const is = numbers[at++];
      if (is) n.children = [{ type: 'text', value: String(is) }];
    } else n.children?.forEach(walk);
  };
  walk(tree);
}

/** What the part's own list is: which entry this is, and that the list goes on under it. */
function markList(list: TreeNode, { last, number: start, place, of }: { last: boolean; number: number; place: number; of: number }) {
  list.properties = { ...list.properties, ...(start && { start }), ...(!last && { dataGoesOn: '' }) };
  for (const li of list.children ?? []) if (li.tagName === 'li') li.properties = { ...li.properties, ariaPosInSet: place, ariaSetSize: of };
}

const find = (n: TreeNode, tag: string): TreeNode | null => (n.tagName === tag ? n
  : (n.children ?? []).reduce<TreeNode | null>((got, c) => got ?? find(c, tag), null));

/** A part of a table that is cut: its columns are as wide as in the other parts, and only the
 *  first one has the heading. */
function part(tree: TreeNode, { went, cols }: { went: boolean; cols: number[] }) {
  const table = find(tree, 'table');
  if (!table) return;
  const own = (table.children ?? []).filter((c) => !(went && c.tagName === 'thead'));
  const col = (w: number): TreeNode => ({ type: 'element', tagName: 'col', properties: { style: `width:${w}em` }, children: [] });
  table.children = [{ type: 'element', tagName: 'colgroup', properties: {}, children: cols.map(col) }, ...own];
}

/** rehype step for one block. *down*: so many lines were put before it. *went*: it goes on from the
 *  one before; *cols*: of a table that is cut. *number*: of an entry, or of the first footnote. */
export function rehypeOwn(is: { down: number; notes: boolean; last: boolean; number: number; place: number; of: number; calls: string; went: boolean; cols: string }) {
  return (tree: TreeNode) => {
    tree.children = (tree.children ?? []).filter((n) => (is.notes ? isNotes(n) : !isNotes(n) && (n.position?.start.line ?? 0) > is.down));
    if (is.cols) part(tree, { went: is.went, cols: is.cols.split(',').map(Number) });
    if (is.notes) for (const n of tree.children) {
      const list = find(n, 'ol');
      if (list) list.properties = { ...list.properties, start: is.number };
      if (is.went) n.children = n.children?.filter((c) => c.tagName !== 'h2');
    }
    if (is.place) for (const n of tree.children) if (n.tagName === 'ul' || n.tagName === 'ol') markList(n, is);
    if (is.calls && !is.notes) number(tree, is.calls.split(',').map(Number));
  };
}

/** rehype step for several blocks: each in the element that carries its source lines, as
 *  `rehypeSourceBlocks` does it for a whole document, with the document's line numbers. *head*:
 *  so many lines of a table's heading were put before its lines. */
export function rehypePart({ doc, blocks, down, head }: { doc: MarkdownDocument; blocks: Block[]; down: number; head: number }) {
  return (tree: TreeNode) => {
    const by = blocks[0].from - 1 - down - head;
    const move = (n: TreeNode) => {
      if (n.position) n.position = { start: { ...n.position.start, line: n.position.start.line + by }, end: { ...n.position.end, line: n.position.end.line + by } };
      n.children?.forEach(move);
    };
    const own = (tree.children ?? []).filter((n) => !isNotes(n) && (n.position?.start.line ?? 0) > down);
    const [{ cols, wentOn }] = blocks;
    if (cols && own[0]) part(own[0], { went: !!wentOn, cols });
    own.forEach(move);
    number({ type: 'root', children: own }, blocks.flatMap((b) => b.calls ?? []).map((c) => doc.noteNumber(c)));
    const wrap = (n: TreeNode, b: Block): TreeNode => (b.fixed ? n : {
      type: 'element', tagName: kindOfElement(n), children: [n], position: n.position,
      properties: { [FROM]: b.from, [TO]: b.to, [KIND]: b.kind },
    });
    tree.children = own.flatMap((n) => {
      const mine = blocks.filter((b) => b.from >= n.position!.start.line && b.from <= Math.max(n.position!.end.line, n.position!.start.line + head));
      if (!mine[0]?.list) return mine[0] ? [wrap(n, mine[0])] : [n];
      const entries = (n.children ?? []).filter((c) => c.tagName === 'li');
      return entries.flatMap((li, i) => {
        const b = mine[i];
        if (!b) return [];
        const list: TreeNode = { ...n, children: [li], position: li.position };
        markList(list, { last: b.nth === b.list!.entries - 1, number: b.list!.ordered ? b.list!.first + b.nth! : 0, place: b.nth! + 1, of: b.list!.entries });
        return [wrap(list, b)];
      });
    });
  };
}

/* ------------------------------ elements ------------------------------ */

interface ListProps { children?: ReactNode; start?: number; 'data-goes-on'?: string }
const under = (p: ListProps) => (p['data-goes-on'] === undefined ? 'mb-2' : 'mb-0.5');
interface EntryProps { children?: ReactNode; 'aria-posinset'?: number; 'aria-setsize'?: number }

/** Lists as MarkdownRenderer draws them, but for the number an entry has and the space under it. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- react-markdown's component props
export const LONG_COMPONENTS: Record<string, ComponentType<any>> = {
  ul: (p: ListProps) => <ul className={`list-disc list-outside pl-5 ${under(p)} space-y-0.5 text-[var(--color-text)]`}>{p.children}</ul>,
  ol: (p: ListProps) => <ol start={p.start} className={`list-decimal list-outside pl-5 ${under(p)} space-y-0.5 text-[var(--color-text)]`}>{p.children}</ol>,
  li: (p: EntryProps) => <li aria-posinset={p['aria-posinset']} aria-setsize={p['aria-setsize']} className="text-[var(--color-text)] leading-normal pl-0.5">{p.children}</li>,
};
export const WHOLE_COMPONENTS = { ...Object.fromEntries(BLOCK_TAGS.map((tag) => [tag, MarkdownBlock])), ...LONG_COMPONENTS };
