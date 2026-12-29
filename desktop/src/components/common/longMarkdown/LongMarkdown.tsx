/**
 * LongMarkdown — the preview of a long Markdown document: its blocks (markdownDocument), of which
 * only those near the screen are drawn (../windowed), each by the MarkdownRenderer that draws a
 * short document whole, with the same look. `LongView` is what the outline, find, comments, edits
 * and a copy ask instead of the page, where most of the document is not.
 *
 * The surface round it (blockEdit/BlockEditSurface) is the one a short document has: a block that
 * is opened for an edit, and the frames of what the last turn changed, are the same parts.
 *
 * @exports LongMarkdown, LongMarkdownPreview, LongView, useMarkdownDocument, useReadText, estimateBlock
 */
/* eslint-disable react-refresh/only-export-components */
import { memo, useContext, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useReducer, useRef, type ReactNode, type Ref, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import MarkdownRenderer from '../MarkdownRenderer';
import { MarkdownExtensionContext, type MarkdownExtension } from '../markdownExtension';
import { MarkdownBlock } from '../blockEdit/MarkdownBlock';
import { BlockEditContext } from '../blockEdit/blockEditContext';
import { FROM, KIND, TO } from '../blockEdit/markdownBlocks';
import { CHANGE_COMPONENTS, type ChangesView } from '../changes/ChangeParts';
import { rehypeChanges } from '../changes/rehypeChanges';
import { Windowed } from '../windowed/windowed';
import { isLong } from './blocksOf';
import { CUT, documentOf, letGo, readDocument, readRest, type Block, type MarkdownDocument } from './markdownDocument';
import { htmlOf, textOfHtml, tidy, withBoxes } from './blockHtml';
import { clean } from '../../file-viewer/utils/formattedCopy';
import { copyInEvent, copyRichWhenReady, type FormattedText } from '../../../utils/clipboard';
import { useCopyNotice } from '../useCopyNotice';
import { LONG_COMPONENTS, WHOLE_COMPONENTS, looseList, rehypeOwn, rehypePart } from './rehypeLong';

/* ------------------------------ reading ------------------------------ */

/** Read for this long, then let the page do what waits. */
const SLICE_MS = 8;
const PAUSE_MS = 4;
/** The documents read last are kept this long after the last one was closed. */
const LET_GO_MS = 60_000;
let onShow = 0;
/** What is read so far is shown this often: each time costs a rendering. */
const TELL_MS = 300;

/** Read at once after an edit, as long as this at most: what comes after it is taken over then. */
const JOIN_MS = 60;

/** The text to draw when the file on disk was written anew: the one that is drawn stays until the
 *  new one is read, or the page would jump to its top while it is. *file*: another one is drawn at once. */
export function useReadText(text: string, file: string, on: boolean): string {
  const last = useRef({ text, file });
  const [, again] = useReducer((n: number) => n + 1, 0);
  const was = last.current;
  let doc: MarkdownDocument | null = null;
  if (on && was.text !== text && was.file === file && isLong(text) && isLong(was.text)) {
    const from = documentOf(was.text);
    if (from) {
      doc = readDocument(text, from);
      if (!doc.done) doc.run(JOIN_MS / 2);
    }
  }
  const wait = doc && !doc.done ? doc : null;
  useEffect(() => {
    if (!wait) { last.current = { text, file }; return undefined; }
    let timer: ReturnType<typeof setTimeout>;
    const go = () => { wait.run(SLICE_MS); if (wait.done) again(); else timer = setTimeout(go, PAUSE_MS); };
    timer = setTimeout(go, 0);
    return () => clearTimeout(timer);
  }, [wait, text, file]);
  return wait ? was.text : text;
}

/** The document of *text*, read on in the background; the component renders again as it grows.
 *  Null for no text. `read`: another value whenever more of it is known. */
export function useMarkdownDocument(text: string | null): { doc: MarkdownDocument | null; read: number } {
  const last = useRef<MarkdownDocument | null>(null);
  const [read, more] = useReducer((n: number) => n + 1, 0);
  const doc = useMemo(() => {
    if (text === null) return null;
    const is = readDocument(text, last.current);
    if (last.current && !is.done) is.run(JOIN_MS);
    return is;
  }, [text]);
  useEffect(() => {
    last.current = doc;
    if (!doc || doc.done) return undefined;
    let told = 0;
    let timer: ReturnType<typeof setTimeout>;
    const go = () => {
      doc.run(SLICE_MS);
      const now = performance.now();
      if (doc.done || now - told > TELL_MS) { told = now; more(); }
      if (!doc.done) timer = setTimeout(go, PAUSE_MS);
    };
    timer = setTimeout(go, 0);
    return () => clearTimeout(timer);
  }, [doc]);
  return { doc, read };
}

/* ------------------------------ the view ------------------------------ */

/** One row: a block, or the blocks of a change that is framed as one. */
interface Row { id: number; from: number; to: number; changes?: number[] }

export interface LongView {
  readonly doc: MarkdownDocument;
  /** The drawn blocks, in order. */
  readonly blocks: Block[];
  /** Bring the block on that line to *under* px below the view's top edge: it is on the page then. */
  goTo: (line: number, under: number) => HTMLElement | null;
  /** Where the block on that line begins, px below the view's top edge; known or estimated. */
  topOf: (line: number) => number;
  /** The first line that is not above *y* px below the view's top edge. */
  lineAt: (y: number) => number;
  /** The block on that line when it is on the page. */
  element: (line: number) => HTMLElement | null;
  /** The same of a block (one of `blocks`, now or before more was read): two may stand on one line. */
  goToBlock: (b: Block, under: number) => HTMLElement | null;
  elementOf: (b: Block) => HTMLElement | null;
  /** The next (1) or previous (-1) block of an element's, brought into view. */
  beside: (el: HTMLElement, by: 1 | -1) => HTMLElement | null;
  /** The text of a selection some of whose blocks are not on the page; null when all are. */
  textOf: (range: Range) => string | null;
  /** The same as it is copied, both forms, made when it is asked for; null when the browser has all
   *  of it. Of a selection round the whole document that is all of the document. */
  copyOf: (range: Range) => (() => FormattedText) | null;
  /** The blocks on the page now. */
  shown: () => { block: Block; el: HTMLElement }[];
  /** Say when other blocks are on the page. */
  subscribe: (run: () => void) => () => void;
}

const LINE = 20.8;
/** Wide characters take two places of a line. */
const WIDE = /[\u1100-\u115F\u2E80-\uA4CF\uAC00-\uD7A3\uF900-\uFAFF\uFE30-\uFE4F\uFF00-\uFF60\uFFE0-\uFFE6]/g;
/** How long each paragraph of a block is, in narrow characters. */
function partsOf(b: Block) {
  if (!b.size) {
    const parts = b.shown.split(/[\0\n]/).map((p) => p.length + (p.match(WIDE)?.length ?? 0));
    b.size = { parts, lines: b.shown.split('\n').length };
  }
  return b.size;
}
/** About how high a block is, by its text: what it is until it was drawn. */
export function estimateBlock(b: Block, width: number): number {
  const { parts, lines } = partsOf(b);
  const rows = (w: number) => parts.reduce((n, p) => n + Math.max(1, Math.ceil(p / Math.max(8, w / 6.1))), 0);
  if (b.plain && b.kind === 'pre') return parts.reduce((n, p) => n + Math.max(1, Math.ceil(p / Math.max(8, (width - 26) / 6.9))), 0) * 17.8;
  if (b.kind === 'pre') return lines * 18.5 + 52;
  if (b.kind === 'hr') return 21;
  if (b.kind === 'table') return (b.to - b.from) * 38 + 14;
  if (/^h\d$/.test(b.kind)) return rows(width * 0.85) * 21 + 19;
  if (b.list) return rows(width - 18) * LINE + (b.list.loose ? 6.5 : 0) + 2;
  return rows(width) * LINE + 6.5;
}

function rowsOf(blocks: Block[], changes: ChangesView | null): Row[] {
  if (!changes) return blocks.map((b, i) => ({ id: b.id, from: i, to: i }));
  // a change is framed as one: its blocks are one row, and what is gone stands over the next one
  const at = new Map<number, number>();
  blocks.forEach((b, i) => at.set(b.from, i));
  // (not the footnotes: what is gone at the end stands under the last block)
  let end = blocks.length;
  while (end > 1 && blocks[end - 1].kind === 'notes') end -= 1;
  const after = (line: number) => {
    let low = 0;
    let high = end - 1;
    while (low < high) { const mid = (low + high) >> 1; if (blocks[mid].from >= line) high = mid; else low = mid + 1; }
    return low;
  };
  const spans = changes.of.list.map((c, k) => {
    const mine = c.blocks.flatMap((b) => at.get(b.from) ?? []);
    const i = mine.length ? Math.min(...mine) : after(c.hunks[0].from);
    return { from: i, to: mine.length ? Math.max(...mine) : i, k };
  });
  const rows: Row[] = [];
  let next = 0;
  for (let i = 0; i < blocks.length;) {
    let to = i;
    const mine: number[] = [];
    while (next < spans.length && spans[next].from <= to) { to = Math.max(to, spans[next].to); mine.push(spans[next].k); next += 1; }
    rows.push({ id: blocks[i].id, from: i, to, ...(mine.length && { changes: mine }) });
    i = to + 1;
  }
  return rows;
}

export function LongMarkdown({ doc, read, viewRef, basePath, changes = null, keep, beside, handle }: {
  doc: MarkdownDocument;
  /** From useMarkdownDocument: more of the document is read. */
  read: number;
  /** The scroll box, whose direct child this is. */
  viewRef: RefObject<HTMLDivElement | null>;
  basePath: string;
  changes?: ChangesView | null;
  /** Lines of blocks that must stay on the page: the ones being commented on. */
  keep?: [number, number] | null;
  /** What stands at the right of the block that begins on that line, if anything. Stable. */
  beside?: (line: number) => ReactNode;
  handle?: Ref<LongView>;
}) {
  const { t } = useTranslation();
  const inner = useRef<HTMLDivElement>(null);
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const win = useRef<Windowed | null>(null);
  win.current ??= new Windowed(redraw);
  const w = win.current;
  const box = useContext(BlockEditContext)?.box ?? null;

  const drawn = changes?.of ?? null;
  const { blocks, rows } = useMemo(() => {
    void read; // the document grew
    const list = doc.blocks.filter((b) => b.kind);
    return { blocks: list, rows: rowsOf(list, changes) };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- of `changes` only what they are, not which one is looked at
  }, [doc, read, drawn]);

  const rowAt = (line: number) => {
    let low = 0;
    let high = rows.length - 1;
    while (low < high) { const mid = (low + high + 1) >> 1; if (blocks[rows[mid].from].from <= line) low = mid; else high = mid - 1; }
    return low;
  };

  // The place is kept over another text by the row that is read, whose id stays.
  const place = useRef<ReturnType<Windowed['reading']>>(undefined);
  const had = useRef<Row[] | null>(null);
  const held = [...(box ? [rowAt(box.from)] : []), ...(keep ? [rowAt(keep[0]), rowAt(keep[1])] : [])].join();
  const was = useRef('');
  if (had.current !== rows || was.current !== held) {
    if (had.current && had.current !== rows) place.current ??= w.reading();
    had.current = rows;
    was.current = held;
    w.set({
      count: rows.length,
      idOf: (i) => rows[i].id,
      estimate: (i, width) => { let h = 0; for (let k = rows[i].from; k <= rows[i].to; k++) h += estimateBlock(blocks[k], width); return h; },
      // as the part that is read is, so is the rest
      rest: () => (doc.done || !doc.at ? 0 : ((doc.text.length - doc.at) / doc.at) * w.topOf(rows.length)),
      keep: held ? held.split(',').map(Number) : undefined,
    });
  }

  useLayoutEffect(() => {
    // the scroll box itself: its ref is not set yet when this is mounted with it
    const view = inner.current?.parentElement;
    return view ? w.attach(view, inner.current!) : undefined;
  }, [w]);
  useLayoutEffect(() => {
    w.settle(place.current);
    place.current = undefined;
    w.fill();
  });
  useEffect(() => { w.tell(); }, [w, rows]);
  useEffect(() => {
    onShow += 1;
    return () => { onShow -= 1; if (!onShow) setTimeout(() => { if (!onShow) letGo(); }, LET_GO_MS); };
  }, []);

  const view = useMemo<LongView>(() => {
    const blockAt = (line: number): number => {
      let low = 0;
      let high = blocks.length - 1;
      while (low < high) { const mid = (low + high + 1) >> 1; if (blocks[mid].from <= line) low = mid; else high = mid - 1; }
      return low;
    };
    const place = (i: number) => {
      let low = 0;
      let high = rows.length - 1;
      while (low < high) { const mid = (low + high + 1) >> 1; if (rows[mid].from <= i) low = mid; else high = mid - 1; }
      return low;
    };
    const inRow = (i: number) => {
      const el = blocks[i] ? w.element(place(i)) : null;
      return el?.querySelector<HTMLElement>(`[${FROM}="${blocks[i].from}"]`) ?? (blocks[i]?.fixed ? el : null);
    };
    let ids: Map<number, number> | null = null;
    const byId = (b: Block) => (ids ??= new Map(blocks.map((x, i) => [x.id, i]))).get(b.id) ?? -1;
    const goToAt = (i: number, under: number) => {
      if (!blocks[i]) return null;
      const r = place(i);
      const el = w.goTo(r, under);
      const mine = inRow(i);
      const v = viewRef.current;
      // a block further down in a framed row
      if (mine && el && v && rows[r].from !== i) v.scrollTop += mine.offsetTop - el.offsetTop;
      return mine ?? el;
    };
    /** The rows a selection begins and ends in, -1 for over and under them all; null when it is
     *  not in the document. `all`: every row from the one to the other is on the page. */
    const placed = (range: Range) => {
      if (!inner.current || !range.intersectsNode(inner.current)) return null;
      const a = w.rowOf(range.startContainer);
      const b = w.rowOf(range.endContainer);
      const there = new Set(w.rows);
      let all = true;
      for (let i = Math.max(0, a); i <= (b < 0 ? rows.length - 1 : b) && all; i++) all = there.has(i);
      return { a, b, all };
    };
    /** What is selected of the row it begins in, or ends in, and of what is over or under them. */
    const partOf = (range: Range, a: number, b: number, start: boolean): Range => {
      const r = range.cloneRange();
      const el = start ? (a < 0 ? inner.current! : w.element(a)!) : (b < 0 ? inner.current! : w.element(b)!);
      if (start) { if (a < 0) r.setEndBefore(el); else r.setEndAfter(el); } else if (b < 0) r.setStartAfter(el); else r.setStartBefore(el);
      return r;
    };
    /** The blocks between these rows: the first one, and the one after the last. */
    const between = (a: number, b: number): [number, number] => [rows[a < 0 ? 0 : a + 1]?.from ?? blocks.length, b < 0 ? blocks.length : rows[b].from];
    return {
      doc,
      blocks,
      goTo: (line, under) => goToAt(blockAt(line), under),
      goToBlock: (b, under) => goToAt(byId(b), under),
      elementOf: (b) => { const i = byId(b); return i < 0 ? null : inRow(i); },
      topOf: (line) => w.topOf(place(blockAt(line))) - w.offset(),
      lineAt: (y) => blocks[rows[w.at(w.offset() + y)]?.from]?.from ?? 1,
      element: (line) => inRow(blockAt(line)),
      beside: (el, by) => {
        let i = blockAt(Number(el.getAttribute(FROM))) + by;
        while (blocks[i]?.fixed) i += by; // what is not edited here takes no focus
        if (!blocks[i]) return null;
        const v = viewRef.current;
        return inRow(i) ?? goToAt(i, (v?.clientHeight ?? 0) / 3);
      },
      textOf: (range) => {
        const at = placed(range);
        if (!at || at.all) return null;
        const { a, b } = at;
        return [partOf(range, a, b, true).toString(), ...blocks.slice(...between(a, b)).map((x) => x.shown.split(CUT).join('\n')), partOf(range, a, b, false).toString()]
          .filter((x) => x.trim()).join('\n');
      },
      copyOf: (range) => {
        const at = placed(range);
        const box = inner.current?.parentElement;
        // (what goes on outside the preview is more than the document)
        if (!at || !box?.contains(range.startContainer) || !box.contains(range.endContainer)) return null;
        const { a, b, all } = at;
        if (all && (a >= 0 || b >= 0)) return null;
        // what is on the page is taken now; the blocks between, when they are all known
        const [over, under] = [a, b].map((row, i) => (row < 0 ? '' : tidy(clean(partOf(range, a, b, !i).cloneContents()).innerHTML)));
        // (by their place in the document, which stays while more of it is read; what is drawn may be a step behind)
        const [from, to] = between(a, b).map((i) => {
          const at = doc.blocks.indexOf(blocks[i]);
          return at < 0 && blocks[i] ? doc.blocks.findIndex((x) => x.start === blocks[i].start && x.kind === blocks[i].kind) : at;
        });
        return () => {
          const html = `${over}${htmlOf(doc, a < 0 ? 0 : from < 0 ? doc.blocks.length : from, b < 0 ? undefined : to)}${under}`;
          return { html: withBoxes(html), text: textOfHtml(html) };
        };
      },
      shown: () => w.rows.flatMap((r) => {
        const row = rows[r];
        if (!row) return [];
        const out: { block: Block; el: HTMLElement }[] = [];
        for (let i = row.from; i <= row.to; i++) { const el = inRow(i); if (el) out.push({ block: blocks[i], el }); }
        return out;
      }),
      subscribe: (run) => w.subscribe(run),
    };
  }, [doc, blocks, rows, w, viewRef]);
  useImperativeHandle(handle, () => view, [view]);

  // What is copied is what is selected, on the page or not.
  const notice = useCopyNotice();
  useEffect(() => {
    const onCopy = (e: ClipboardEvent) => {
      const sel = window.getSelection();
      if (e.defaultPrevented || !sel?.rangeCount || sel.isCollapsed || (e.target as Element | null)?.closest?.('textarea, input')) return;
      if (!e.clipboardData) return;
      const make = view.copyOf(sel.getRangeAt(0));
      const text = make ? '' : view.textOf(sel.getRangeAt(0));
      if (text === null) return;
      e.preventDefault();
      if (!make) e.clipboardData.setData('text/plain', text);
      else if (doc.done) copyInEvent(e.clipboardData, make());
      else void notice(copyRichWhenReady(readRest(doc).then(make)), true);
    };
    document.addEventListener('copy', onCopy);
    return () => document.removeEventListener('copy', onCopy);
  }, [view, doc, notice]);

  const out = [];
  let prev = -1;
  for (const r of w.rows) {
    const row = rows[r];
    if (!row) continue;
    if (r !== prev + 1) out.push(<div key={`gap-${row.id}`} data-gap="" aria-hidden="true" />);
    prev = r;
    out.push(
      <div key={row.id} data-row={r} data-goes-on={blocks[row.to + 1]?.wentOn || undefined} data-went-on={blocks[row.from].wentOn || undefined}>
        {row.changes && changes
          ? <Framed doc={doc} blocks={blocks.slice(row.from, row.to + 1)} of={changes.of} only={row.changes} basePath={basePath} />
          : <OneBlock doc={doc} block={blocks[row.from]} last={isLast(blocks, row.from)} more={!!blocks[row.from + 1]?.wentOn} basePath={basePath} beside={beside?.(blocks[row.from].from)} />}
      </div>,
    );
  }
  return (
    <>
      <div ref={inner} className="long-markdown relative max-w-4xl mx-auto" data-testid="long-markdown" data-read={doc.done ? 'all' : 'part'}>{out}</div>
      <div className="sr-only" role="status">{doc.done ? '' : t('ui.LongMarkdown.reading')}</div>
    </>
  );
}

/** A long document to be looked at only (an older version of a file): the direct child of a scroll box. */
export function LongMarkdownPreview({ text, basePath }: { text: string; basePath: string }) {
  const { doc, read } = useMarkdownDocument(text);
  const none = useRef<HTMLDivElement>(null);
  return doc && <LongMarkdown doc={doc} read={read} viewRef={none} basePath={basePath} />;
}

/** The last entry of its list has the list's own margin under it. */
const isLast = (blocks: Block[], i: number) => !blocks[i].list || blocks[i + 1]?.list !== blocks[i].list;

/* ------------------------------ a row ------------------------------ */

/** *more*: it goes on in the next one. */
function OneBlock({ doc, block, last, more, basePath, beside }: { doc: MarkdownDocument; block: Block; last: boolean; more: boolean; basePath: string; beside?: ReactNode }) {
  const notes = block.kind === 'notes';
  const before = notes ? '' : doc.before(block);
  const source = notes ? doc.notesSource(block) : doc.text.slice(block.start, block.end);
  const { list } = block;
  const drawn = block.plain ? (
    <div className="markdown-content canvas-doc">
      <p className={`mb-2 whitespace-pre-wrap break-words text-[var(--color-text)] ${block.kind === 'pre' ? `border-x border-[var(--color-border)] bg-[var(--color-card)] px-3 font-mono text-[11.5px] leading-[1.55] ${block.wentOn ? '' : 'mt-1.5 rounded-t-lg border-t pt-2'} ${more ? '' : 'rounded-b-lg border-b pb-2'}` : ''}`} data-testid="plain-block">{block.shown || '\u00a0'}</p>
    </div>
  ) : (
    <Drawn
      before={before} source={(block.head ?? '') + source} basePath={basePath} notes={notes} last={last} loose={!!list?.loose}
      number={notes ? block.nth! + 1 : list?.ordered ? list.first + block.nth! : 0} place={list ? block.nth! + 1 : 0} of={list?.entries ?? 0}
      calls={block.calls?.map((c) => doc.noteNumber(c)).join() ?? ''} went={!!block.wentOn} cols={block.cols?.join() ?? ''}
    />
  );
  if (block.fixed) return drawn;
  const own = <MarkdownBlock {...{ [FROM]: block.from, [TO]: block.to, [KIND]: block.kind }}>{drawn}</MarkdownBlock>;
  return beside ? <div className="flex items-start gap-2.5"><div className="flex-1 min-w-0">{own}</div>{beside}</div> : own;
}

/** Its text through the renderer. Every prop is a plain value: a line added above, or more of the
 *  document read, draws none of the blocks on the page again. */
const Drawn = memo(function Drawn({ before, source, basePath, notes, last, loose, number, place, of, calls, went, cols }: {
  before: string; source: string; basePath: string; notes: boolean; last: boolean; loose: boolean; number: number; place: number; of: number; calls: string; went: boolean; cols: string;
}) {
  const extension = useMemo<MarkdownExtension>(() => ({
    remarkPlugins: loose ? [looseList] : undefined,
    rehypePlugins: [[rehypeOwn, { down: before.split('\n').length - 1, notes, last, number, place, of, calls, went, cols }]],
    components: LONG_COMPONENTS,
  }), [before, notes, last, loose, number, place, of, calls, went, cols]);
  return (
    <MarkdownExtensionContext.Provider value={extension}>
      <MarkdownRenderer content={before + source} className="canvas-doc" basePath={basePath} />
    </MarkdownExtensionContext.Provider>
  );
});

const WHOLE = { ...WHOLE_COMPONENTS, ...CHANGE_COMPONENTS };

/** The blocks of a change, with its marks. */
function Framed({ doc, blocks, of, only, basePath }: { doc: MarkdownDocument; blocks: Block[]; of: ChangesView['of']; only: number[]; basePath: string }) {
  const before = [...new Set(blocks.map((b) => doc.before(b)))].join('');
  const head = blocks[0].head ?? '';
  const key = only.join();
  const extension = useMemo<MarkdownExtension>(() => ({
    remarkPlugins: blocks.some((b) => b.list?.loose) ? [looseList] : undefined,
    rehypePlugins: [[rehypePart, { doc, blocks, down: before.split('\n').length - 1, head: head.split('\n').length - 1 }], [rehypeChanges, of, key.split(',').map(Number)]],
    components: WHOLE,
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the blocks are of the document
  }), [doc, of, key, before, head]);
  return (
    <MarkdownExtensionContext.Provider value={extension}>
      <MarkdownRenderer content={before + head + doc.text.slice(blocks[0].start, blocks[blocks.length - 1].end)} className="canvas-doc" basePath={basePath} />
    </MarkdownExtensionContext.Provider>
  );
}
