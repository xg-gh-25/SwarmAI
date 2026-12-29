/**
 * FileEditorCore — the text editor of the Canvas and of a file open beside a page
 * (file-viewer/FileViewer). Owns all editing state: content, syntax highlighting,
 * search, diff view, markdown preview, unsaved-changes guard.
 *
 * Key exports:
 * - `FileEditorCore`      — Main component (default export)
 * - `FileEditorCoreProps`  — Public prop interface
 *
 * What is long has parts of its own: a long Markdown document is drawn in pieces
 * (longMarkdown), the text of a long file is edited in longText, a long comparison draws the
 * lines near the screen (DiffView, windowed).
 *
 * Sub-components (module-private):
 * - `LineGutter`     — Synchronized line-number gutter
 * - `DiffView`       — Inline diff renderer
 * - `SearchBar`      — Floating Cmd+F search bar
 */

import { lazy, Suspense, useState, useEffect, useLayoutEffect, useRef, useCallback, useMemo, useDeferredValue, useContext, type ReactNode } from 'react';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
import { useHighlighter } from '../../utils/lazyLibs';
import Button from './Button';
import { computeLineDiff } from '../../utils/lineDiff';
import type { DiffLine } from '../../utils/lineDiff';
import { DiffRow, diffGutterWidth } from './DiffRow';
import api from '../../services/api';
import { useDialogLayer } from '../../hooks/useLayer';
import { copyPathNow } from './CopyPathButton';
import { previewKindOf, canDrawPreview, PreviewBody } from './filePreviews';
import { FLOATS, useBlockEdit } from './blockEdit/useBlockEdit';
import { BlockEditSurface } from './blockEdit/BlockEditSurface';
import { BlockEditBar } from './blockEdit/BlockEditBar';
import { PreviewOutline } from './previewFind/PreviewOutline';
import { FIND_BAR, usePreviewFind } from './previewFind/usePreviewFind';

import { rangeOf, readShown } from './previewFind/previewText';
import type { Block } from './longMarkdown/markdownDocument';
import { LongMarkdown, useMarkdownDocument, useReadText, type LongView } from './longMarkdown/LongMarkdown';
import { useLongFind } from './longMarkdown/useLongFind';
import { useLineMarks, type LineWords } from './longMarkdown/useLineMarks';
import { InertTextContext } from './inertText';
import { isLong } from './longMarkdown/blocksOf';
import { isAllOf, useSelectAll } from './useSelectAll';
import { highlightRegistry } from './highlightRegistry';
import { ChangesStep, SHOWS_CHANGES, TakeBackButton } from './changes/ChangeParts';
import { takeBack } from './changes/textChanges';
import { useTextRound } from './changes/useTextRound';
import { useReview } from '../file-viewer/review/fileReview';
import { openInSystemApp } from '../../utils/openExternal';
import { isMac } from '../../utils/platform';
import { subscribeFileChanged } from '../../hooks/fileChangedBroker';
import { detectLanguage, isDirtyState, findAllMatches } from './fileEditorText';
import type { SearchMatch } from './fileEditorText';
import { useReviewMode } from '../../hooks/useReviewMode';
import type { DiffContext, ReviewComment } from '../../hooks/useReviewMode';
import { quoted } from '../../utils/reviewMessage';
import { lineBoxHeight, lineTop, textHeight, useLineLayout, type LineLayout } from './lineLayout';
import ReviewModeGutter, { LineCommentBox } from './ReviewModeGutter';
import type { LineMark, LongText, LongTextMarks } from './longText/LongTextEditor';
import ReviewCommentsTray from './ReviewCommentsTray';
import SessionCommentsTray, { useSayOutcome, useSendComments } from './SessionCommentsTray';
import SelectionToolbar from './SelectionToolbar';
import {
  computeGutterWindow,
  GUTTER_VIRTUALIZE_MIN_LINES,
} from './gutterVirtualization';
import { CanvasShown } from '../file-viewer/CanvasBeside';
import { SendOut } from '../file-viewer/SendOut';
import { useCommentList } from '../file-viewer/canvasChat';
import { useWindowedRows } from './windowed/useWindowedRows';
import { SaveConflict } from './saveConflict';
import SaveQuestion from './SaveQuestion';
import CommentPopover, { CommentBox, type PopoverTarget } from './CommentPopover';
import { dispatchInjectChatInput, type InjectOutcome } from '../../pages/chat/injectChatInput';
import { ToastContext } from '../../contexts/ToastContext';
import { rectToCssScale, layoutViewportHeight, layoutViewportWidth } from '../../utils/layoutViewport';

// HIGHLIGHT_MAX_CHARS / shouldProcessSync live in ./editorLimits (shared with the
// preview table, ./filePreviews, which FileEditorCore imports — no import cycle).
export { HIGHLIGHT_MAX_CHARS, shouldProcessSync } from './editorLimits';
import { shouldProcessSync, TEXT_BOX_MAX_CHARS } from './editorLimits';
import type { CanvasFileViewReport, CanvasFileView } from '../../utils/uiContext';

/**
 * Debounce (ms) for the syntax-highlight overlay. hljs.highlight runs over the
 * full file synchronously; without a debounce it re-ran on every keystroke,
 * causing typing lag on medium files (40-99K chars, under the freeze ceiling).
 * 150ms is below the "done typing" perception threshold — the colored overlay
 * settles a beat after you pause; the textarea text/caret is never delayed.
 */
export const HIGHLIGHT_DEBOUNCE_MS = 150;

// CodeMirror: a chunk of its own, loaded when a long text is first shown as text
const LongTextEditor = lazy(() => import('./longText/LongTextEditor'));

/** Bottom padding of every content scroll layer, so the last lines
 *  scroll clear of the floating bar (a ~30px group + 10px inset + breathing room); more
 *  when the bar is higher. */
export const PANEL_FLOAT_PAD = 56;

/** `swarm:file-changed` for the open file: at most one read per this many ms (C5). */
export const FILE_CHANGE_COALESCE_MS = 250;

/** The changed-lines overlay as segments: each changed line on its own, each run of
 *  unchanged lines joined into one, nothing after the last changed line. DOM nodes
 *  grow with the changes, not with the file (C5). */
export function changedLineSegments(content: string, changed: Set<number>): Array<{ changed: boolean; text: string }> {
  const lines = content.split('\n');
  const last = Math.min(lines.length, Math.max(0, ...changed));
  const out: Array<{ changed: boolean; text: string }> = [];
  let run: string[] = [];
  for (let n = 1; n <= last; n++) {
    if (changed.has(n)) {
      if (run.length) { out.push({ changed: false, text: run.join('\n') }); run = []; }
      out.push({ changed: true, text: lines[n - 1] });
    } else {
      run.push(lines[n - 1]);
    }
  }
  return out;
}

/** The text cut at its search hits, in order; `match` is the hit's index. */
export function matchParts(content: string, matches: SearchMatch[]): Array<{ text: string; match?: number }> {
  const lineStart: number[] = [0];
  for (let i = content.indexOf('\n'); i !== -1; i = content.indexOf('\n', i + 1)) lineStart.push(i + 1);
  const out: Array<{ text: string; match?: number }> = [];
  let cursor = 0;
  matches.forEach((m, match) => {
    const at = lineStart[m.lineIndex] + m.startOffset;
    if (at > cursor) out.push({ text: content.slice(cursor, at) });
    out.push({ text: content.slice(at, at + m.length), match });
    cursor = at + m.length;
  });
  return out;
}

/** Every place the words stand in a long text, in order, none over another; case is ignored. */
export function findPlaces(content: string, query: string): [number, number][] {
  if (!query) return [];
  const out: [number, number][] = [];
  const words = new RegExp(query.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&'), 'gi');
  for (let m = words.exec(content); m; m = words.exec(content)) out.push([m.index, m.index + m[0].length]);
  return out;
}

/** The boxes drawn over the text end with their last mark, so they need room below it to
 *  scroll as far as the text does (more px than any panel is high). */
const OVERLAY_STYLE: React.CSSProperties = { scrollBehavior: 'auto', tabSize: 4, paddingBottom: 4000 };

/** 1-based numbers of the lines that differ between two versions, by position. */
export function changedLineSet(before: string, after: string): Set<number> {
  const a = before.split('\n');
  const b = after.split('\n');
  const changed = new Set<number>();
  for (let i = 0; i < Math.max(a.length, b.length); i++) if (a[i] !== b[i]) changed.add(i + 1);
  return changed;
}


/** The selected words without those struck through (what the last turn removed is drawn among
 *  them); null when none are. */
function withoutGone(range: Range): string | null {
  const part = range.cloneContents();
  const gone = part.querySelectorAll('[data-gone]');
  gone.forEach((el) => el.remove());
  return gone.length ? part.textContent : null;
}

/** A selection in a long document, block by block: its blocks go off the page and come back.
 *  *words*: what of the block's text it is, from *at* on; null: all of it. */
interface Piece { block: Block; words: string | null; at: number }

function piecesOf(view: LongView, range: Range): Piece[] {
  const there = new Map(view.shown().filter(({ el }) => range.intersectsNode(el)).map(({ block, el }) => [block, el]));
  const [first, ...more] = there.keys();
  if (!first) return [];
  const last = more[more.length - 1] ?? first;
  return view.blocks.slice(view.blocks.indexOf(first), view.blocks.indexOf(last) + 1).flatMap((block): Piece[] => {
    const el = there.get(block);
    if (!el) return [{ block, words: null, at: 0 }];
    const { text, nodes, starts } = readShown(el);
    const own = nodes.map((_, i) => i).filter((i) => range.intersectsNode(nodes[i]));
    if (!own.length) return [];
    const [a, b] = [own[0], own[own.length - 1]];
    const at = starts[a] + (nodes[a] === range.startContainer ? range.startOffset : 0);
    const end = starts[b] + (nodes[b] === range.endContainer ? range.endOffset : nodes[b].data.length);
    return end > at ? [{ block, words: text.slice(at, end), at }] : [];
  });
}
/** Where they are now, of those that are on the page and still say it. */
const rangesOf = (view: LongView, pieces: Piece[]): Range[] => pieces.flatMap(({ block, words, at }) => {
  const el = view.elementOf(block);
  if (!el) return [];
  const shown = readShown(el);
  const last = shown.nodes.length - 1;
  if (last < 0) return [];
  const from = words === null ? shown.starts[0] : shown.text.startsWith(words, at) ? at : shown.text.indexOf(words);
  if (from < 0) return [];
  const to = words === null ? shown.starts[last] + shown.nodes[last].data.length : from + words.length;
  const place = rangeOf(shown, [from, to]);
  const r = document.createRange();
  r.setStart(place.startContainer, place.startOffset);
  r.setEnd(place.endContainer, Math.min(place.endOffset, (place.endContainer as Text).data.length));
  return r;
});

/** A text that is no file (what a chat's model was given, components/sees): it is shown as
 *  Markdown that does nothing (./inertText), only to be read. Nothing is read from disk for it or
 *  written to it. */
export interface GivenText {
  /** Lines that stay marked. */
  keys?: LineWords[];
  /** The line to go to, once for each new object. */
  place?: { line: number; atTop?: boolean } | null;
  /** What stands at the right of the block that begins on a line. Stable. */
  beside?: (line: number) => ReactNode;
  /** A search over more texts than this one: the find bar is part of it while it goes on. */
  search?: {
    typed: string;
    words: string;
    /** Its places in the texts before this one, in this one (undefined: not counted yet), and in
     *  all of them. */
    before: number;
    here: number | undefined;
    total: number;
    /** It has places in other texts too. */
    more: boolean;
    /** It came here backwards: from the last place on. */
    last: boolean;
    /** Past the last place here, or before the first. */
    onPast: (by: 1 | -1) => void;
    onType: (typed: string) => void;
    onEnd: () => void;
    /** Takes what goes to the next place here, for whoever steps from outside; null: gone. */
    onStep: (step: ((by: 1 | -1) => void) | null) => void;
  } | null;
}

export interface FileEditorCoreProps {
  /** Empty for a `given` text. */
  filePath: string;
  fileName: string;
  initialContent?: string;
  /** Rejects with `SaveConflict` when the file on disk is not the one being edited;
   *  `overwrite` then writes over exactly the version that was found there. */
  onSave: (content: string, opts?: { overwrite?: boolean }) => Promise<unknown>;
  /** The editor took the text on disk (a reload): that text and its revision, which the
   *  next save is checked against. */
  onDiskRead?: (content: string, revision: string | undefined) => void;
  onClose: () => void;
  /** No chat belongs to this view (a file beside a page): no comments, no review, no quote. */
  noChat?: boolean;
  readonly?: boolean;
  committedContent?: string;
  /** The committed baseline is still loading (FileViewer renders the content first
   *  and passes `committedContent` when it lands). Changes stays off until then. */
  baselinePending?: boolean;
  /** Reports whether the editor holds unsaved edits: its content differs from its
   *  saved baseline. The editor is the one authority on this, because only it knows
   *  that baseline — a save or a reload from disk moves it, and a reload is not an
   *  edit (a parent comparing against its own copy from open time would call it one). */
  onDirtyChange?: (dirty: boolean) => void;
  /** Imperative close trigger from a parent-owned header (run_f49d3ff3 R2). When this
   *  counter INCREASES, FileEditorCore runs its OWN guarded close (handleCloseAttempt),
   *  so the unsaved-changes dialog is reused (not reimplemented). Undefined/0 = no external close (mount baseline). */
  closeSignal?: number;
  /** Called when the SHOWN view changes (preview / edit / changes, Review on/off) —
   *  not on typing or scrolling. A huge file whose preview falls back to the raw
   *  source reports `edit` (canvas-proprioception §3.2). */
  onViewChange?: (v: CanvasFileViewReport) => void;
  /** Escape on the editor's own surface goes here first: true when it was used. */
  onEscape?: () => boolean;
  /** The chat this file is open beside runs a turn, so Swarm may be writing the file: no
   *  direct edits in the preview until it is done. */
  turnRunning?: boolean;
  /** Another value each time the text on show is found to be an older one than on disk: it is
   *  read again, unless there are unsaved edits. */
  behind?: object | null;
  /** More for the file's bar: its versions. */
  bar?: ReactNode;
  /** Something else in the file's place (an older version of it): the bar has only `bar` then. */
  over?: ReactNode;
  given?: GivenText;
}

/* ------------------------------------------------------------------ */
/*  LineGutter                                                          */
/* ------------------------------------------------------------------ */

/** Line numbers beside the text. Above GUTTER_VIRTUALIZE_MIN_LINES only the visible window
 *  is rendered, offset by its first line, over a sizer as tall as the whole text. */
function LineGutter({ layout, scrollTop, activeLineNumber, viewportHeight = 0 }: {
  /** Where each line of the text sits (a wrapped line takes several rows). */
  layout: LineLayout;
  scrollTop: number;
  activeLineNumber?: number;
  viewportHeight?: number;
}) {
  const lineCount = layout.rowsBefore.length - 1;
  const gutterWidth = `${Math.max(3, String(lineCount).length) + 1}ch`;
  const virtualize = lineCount > GUTTER_VIRTUALIZE_MIN_LINES;
  const { start, end } = virtualize
    ? computeGutterWindow(layout, scrollTop, viewportHeight)
    : { start: 0, end: lineCount };
  return (
    <div
      className="shrink-0 select-none border-r border-[var(--color-border)] bg-[var(--color-card)] overflow-hidden"
      style={{ width: gutterWidth }}
    >
      <div className="relative" style={{ transform: `translateY(-${scrollTop}px)` }}>
        {virtualize && <div data-testid="gutter-sizer" style={{ height: `${textHeight(layout)}px` }} />}
        <div
          data-testid="gutter-line-numbers"
          className={clsx('font-mono text-xs leading-6 text-right pr-2', virtualize ? 'absolute left-0 right-0' : 'pt-4')}
          style={virtualize ? { top: `${lineTop(layout, start + 1) + layout.paddingTop}px` } : undefined}
        >
          {Array.from({ length: end - start }, (_, i) => {
            const lineNum = start + i + 1;
            return (
              <div
                key={lineNum}
                style={{ height: `${lineBoxHeight(layout, lineNum)}px` }}
                className={lineNum === activeLineNumber
                  ? 'text-[var(--color-text)] bg-[var(--color-hover)]'
                  : 'text-[var(--color-text-muted)]'
                }
              >
                {lineNum}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Comment selection mark                                              */
/* ------------------------------------------------------------------ */

/** Where a selection is, in layout CSS px: `top`/`left` are just under it (where the
 *  selection toolbar goes, kept inside the view), `selTop`/`selBottom` are its own top
 *  and bottom edges (not clamped: the comment box follows the selection itself). */
type SelectionPos = { top: number; left: number; selTop: number; selBottom: number };

/** A selection under comment: source-text offsets, or a DOM range in the preview. */
type CommentMark =
  | { kind: 'source'; start: number; end: number }
  | { kind: 'preview'; range: Range };

/** CSS Custom Highlight name; styled by `::highlight(...)` in index.css. */
const COMMENT_HIGHLIGHT = 'swarm-comment-selection';
/** The preview places that already carry a pending (not yet sent) comment. */
const PENDING_COMMENT_HIGHLIGHT = 'swarm-comment-pending';

/* ------------------------------------------------------------------ */
/*  SelectionCommentPopover                                             */
/* ------------------------------------------------------------------ */

/**
 * The comment box for a text selection (source view or markdown preview), placed
 * next to the selection from `selectionPopoverPos`.
 *
 * Add (the primary action, and Cmd/Ctrl+Enter) keeps the comment in the file's
 * pending list, sent later with the others in one message; Send now sends only
 * this one at once.
 */
function SelectionCommentPopover({
  getTarget,
  quote,
  onAdd,
  onSendNow,
  onCancel,
}: {
  /** The selection's live place (it follows scrolling), layout CSS px. */
  getTarget: () => PopoverTarget | null;
  quote: string;
  onAdd: (text: string) => void;
  onSendNow: (text: string) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  return (
    <CommentBox
      getTarget={getTarget}
      label={t('ui.FileEditorCore.commentOnSelection')}
      quote={quote}
      placeholder={t('ui.FileEditorCore.instructionPlaceholder')}
      primaryLabel={t('common.button.add')}
      onPrimary={onAdd}
      onSendNow={onSendNow}
      onCancel={onCancel}
      hint={t('ui.FileEditorCore.addHint')}
      testIds={{ root: 'selection-comment-popover', input: 'selection-comment-input', primary: 'selection-comment-add', sendNow: 'selection-comment-send' }}
    />
  );
}

/* ------------------------------------------------------------------ */
/*  DiffView                                                            */
/* ------------------------------------------------------------------ */

interface DiffViewProps {
  lines: DiffLine[];
  /** Currently active popover diff-line index (0-based). */
  activePopoverIndex?: number | null;
  /** Called when a diff line is clicked. Index is 0-based into `lines`. */
  onLineClick?: (index: number) => void;
  /** Called to add a new comment on a diff line. */
  onAddComment?: (lineStart: number, lineEnd: number, text: string, diffContext?: DiffContext) => void;
  /** Called to update an existing comment. */
  onUpdateComment?: (id: string, text: string) => void;
  /** Called to remove an existing comment. */
  onRemoveComment?: (id: string) => void;
  /** Called to close the popover. */
  onCancelPopover?: () => void;
  /** Get comment for a specific diff-line index (0-based). */
  getCommentForDiffIndex?: (index: number) => ReviewComment | undefined;
  /** Comment being edited (for existing comment editing). */
  editingComment?: ReviewComment | null;
  /** Extra scroll room at the end (the panel's floating bar covers the bottom). */
  bottomPad?: number;
  /** The last turn's changes, by the rows they end at: each can be taken back. `at`: the rows
   *  of the one stepped to. */
  round?: { at: [number, number] | null; moves: number; ends: Map<number, number>; takeBack?: (k: number) => void } | null;
}

/** A comparison of more lines than this draws only those near the screen: a thousand rows take
 *  about 60 ms (WebKit), and they are drawn again with every comment. */
const DIFF_WHOLE = 1000;
const DIFF_CHARS = 100_000;
/** A line that is longer (a file on one line) is not drawn whole, but from a little before what changed on. */
const LINE_WHOLE = 6_000;
const LINE_SHOWN = 2_000;
function shownOf(lines: DiffLine[], i: number): DiffLine {
  const line = lines[i];
  if (line.content.length <= LINE_WHOLE) return line;
  const other = [lines[i + 1], lines[i - 1]].find((l) => l && l.type !== 'unchanged' && l.type !== line.type)?.content;
  let same = 0;
  if (other && line.type !== 'unchanged') while (same < line.content.length && line.content.charCodeAt(same) === other.charCodeAt(same)) same += 1;
  const from = Math.min(Math.max(0, same - 500), line.content.length - LINE_SHOWN);
  const to = from + LINE_SHOWN;
  return { ...line, content: `${from ? '… ' : ''}${line.content.slice(from, to)}${to < line.content.length ? ' …' : ''}` };
}

function DiffView({
  lines,
  activePopoverIndex,
  onLineClick,
  onAddComment,
  onUpdateComment,
  onRemoveComment,
  onCancelPopover,
  getCommentForDiffIndex,
  editingComment,
  bottomPad,
  round,
}: DiffViewProps) {
  const gutterW = diffGutterWidth(lines);
  const { t } = useTranslation();
  const scrollRef = useRef<HTMLPreElement>(null);
  // Of a long comparison only the lines near the screen are on the page.
  const long = useMemo(() => { let n = 0; for (const l of lines) n += l.content.length; return n > DIFF_CHARS; }, [lines]);
  const estimate = useCallback((i: number, width: number) => 24 * Math.max(1, Math.ceil((lines[i].content.length > LINE_WHOLE ? LINE_SHOWN : lines[i].content.length) / Math.max(10, (width - 110) / 6.9))), [lines]);
  const { rows, inner, win } = useWindowedRows({ on: lines.length > DIFF_WHOLE || long, count: lines.length, estimate, keep: activePopoverIndex });
  const rowOf = (i: number) => (rows ? win.element(i) : inner.current?.children[i] as HTMLElement | undefined) ?? undefined;
  const isInteractive = !!onLineClick;

  // Track scroll position as state so CommentPopover re-renders on scroll
  const [diffScrollTop, setDiffScrollTop] = useState(0);
  const handleDiffScroll = useCallback(() => {
    if (scrollRef.current) {
      setDiffScrollTop(scrollRef.current.scrollTop);
    }
  }, []);

  // The change that was stepped to comes into view.
  const from = round?.at?.[0];
  useEffect(() => {
    const view = scrollRef.current;
    if (from === undefined || !view) return;
    if (rows) { queueMicrotask(() => win.goTo(from, view.clientHeight / 4)); return; }
    const row = inner.current?.children[from] as HTMLElement | undefined;
    if (row) view.scrollTop = Math.max(0, row.offsetTop - view.clientHeight / 4);
  }, [from, round?.moves]); // eslint-disable-line react-hooks/exhaustive-deps -- when it is stepped to

  // Active line for popover
  const activeLine = activePopoverIndex != null ? lines[activePopoverIndex] : null;
  // Its row as drawn: a long line wraps, so an index says nothing about where it is.
  const activeRow = activePopoverIndex != null ? rowOf(activePopoverIndex) : undefined;
  const topOfRow = (el: HTMLElement | undefined) => (el ? el.offsetTop + (el.offsetParent === inner.current ? inner.current!.offsetTop : 0) : 0);

  const drawRow = (i: number) => {
    const hasComment = getCommentForDiffIndex ? !!getCommentForDiffIndex(i) : false;
    const isPopoverTarget = activePopoverIndex === i;
    const change = round?.takeBack ? round.ends.get(i) : undefined;
    return (
      <DiffRow
        key={i}
        line={shownOf(lines, i)}
        gutterWidth={gutterW}
        className={clsx(
          isInteractive && 'cursor-pointer',
          isInteractive && !hasComment && !isPopoverTarget && 'hover:brightness-95 dark:hover:brightness-110',
          isPopoverTarget && 'ring-1 ring-[var(--color-primary)]/40',
          hasComment && !isPopoverTarget && 'ring-1 ring-amber-500/30',
          round?.at && i >= round.at[0] && i <= round.at[1] && 'diff-row-current',
        )}
        onClick={isInteractive ? () => onLineClick!(i) : undefined}
        label={isInteractive && change === undefined ? t('ui.FileEditorCore.commentOnDiffLine', { line: i + 1 }) : undefined}
        tail={(hasComment || change !== undefined) && (
          <>
            {hasComment && <span className="shrink-0 pr-2 text-[11px] self-center" title={t('ui.FileEditorCore.hasComment')}>💬</span>}
            {change !== undefined && <TakeBackButton k={change} onTakeBack={round!.takeBack!} />}
          </>
        )}
      />
    );
  };

  return (
    <pre
      ref={scrollRef}
      onScroll={handleDiffScroll}
      className="absolute inset-0 m-0 overflow-auto font-mono text-sm leading-6 bg-[var(--color-card)]"
      style={bottomPad ? { paddingBottom: bottomPad } : undefined}
      data-testid="diff-view"
    >
      <div ref={inner} className={rows ? 'relative' : undefined}>
        {rows ? rows.flatMap((i, k) => [
          ...(i !== (k ? rows[k - 1] + 1 : 0) ? [<div key={`gap-${i}`} data-gap="" aria-hidden="true" />] : []),
          <div key={i} data-row={i}>{drawRow(i)}</div>,
        ]) : lines.map((_, i) => drawRow(i))}
      </div>

      {/* CommentPopover for diff lines */}
      {activePopoverIndex != null && activeLine && onAddComment && onCancelPopover && scrollRef.current && (
        <CommentPopover
          lineNumber={activePopoverIndex + 1}
          initialText={editingComment?.text ?? ''}
          onSubmit={(text) => {
            if (editingComment && onUpdateComment) {
              onUpdateComment(editingComment.id, text);
            } else {
              // Use the real line number from the diff line for the comment model
              const lineNum = activeLine.newLineNumber ?? activeLine.oldLineNumber ?? activePopoverIndex + 1;
              onAddComment(lineNum, lineNum, text, {
                type: activeLine.type,
                oldLineNumber: activeLine.oldLineNumber,
                newLineNumber: activeLine.newLineNumber,
                content: activeLine.content,
              });
            }
          }}
          onCancel={onCancelPopover}
          onDelete={
            editingComment && onRemoveComment
              ? () => onRemoveComment(editingComment.id)
              : undefined
          }
          lineText={activeLine.content}
          topOffset={topOfRow(activeRow) - diffScrollTop}
          lineHeight={activeRow?.offsetHeight}
          anchorRef={scrollRef as unknown as React.RefObject<HTMLDivElement>}
          anchorEdge="left"
        />
      )}
    </pre>
  );
}

/* ------------------------------------------------------------------ */
/*  SearchBar                                                           */
/* ------------------------------------------------------------------ */

function SearchBar({
  searchQuery,
  onSearchChange,
  currentMatch,
  totalMatches,
  reading,
  onNext,
  onPrevious,
  onClose,
  inputRef,
  quiet,
}: {
  searchQuery: string;
  onSearchChange: (query: string) => void;
  currentMatch: number;
  totalMatches: number;
  /** The document is still being read. */
  reading?: boolean;
  onNext: () => void;
  onPrevious: () => void;
  onClose: () => void;
  inputRef: React.RefObject<HTMLInputElement | null>;
  /** The words are being typed elsewhere: the focus stays there. */
  quiet?: boolean;
}) {
  const { t } = useTranslation();

  useEffect(() => {
    if (!quiet) inputRef.current?.focus();
  }, [inputRef]); // eslint-disable-line react-hooks/exhaustive-deps -- when it opens

  const handleKeyDown = (e: React.KeyboardEvent) => {
    // Enter and Escape that end an input-method composition are the input method's
    if (e.nativeEvent.isComposing || e.keyCode === 229) { e.stopPropagation(); return; }
    if (e.key === 'Escape') {
      e.stopPropagation();
      onClose();
    } else if (e.key === 'Enter' && e.shiftKey) {
      e.preventDefault();
      onPrevious();
    } else if (e.key === 'Enter') {
      e.preventDefault();
      onNext();
    }
  };

  const count = t('ui.FileEditorCore.matchCount', { current: totalMatches > 0 ? currentMatch + 1 : 0, total: totalMatches });
  // what is not there yet may be in the rest
  const matchDisplay = reading && searchQuery ? t('ui.LongMarkdown.findReading', { shown: count }) : count;

  return (
    <div
      className="absolute top-0 right-0 z-10 flex items-center gap-1 max-w-[calc(100%-1rem)] px-2 py-1.5 m-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] shadow-lg"
      data-testid="search-bar"
    >
      <input
        ref={inputRef}
        type="text"
        value={searchQuery}
        onChange={(e) => onSearchChange(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder={t('ui.FileEditorCore.findPlaceholder')}
        className="w-40 min-w-0 px-2 py-0.5 text-xs rounded bg-[var(--color-input-bg)] text-[var(--color-text)] border border-[var(--color-border)] outline-none focus:border-[var(--color-primary)]"
        data-testid="search-input"
      />
      <span role="status" className="text-xs text-[var(--color-text-muted)] min-w-[4rem] text-center">
        {matchDisplay}
      </span>
      <button
        onClick={onPrevious}
        disabled={totalMatches === 0}
        className="p-0.5 rounded text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)] disabled:opacity-40"
        aria-label={t('ui.FileEditorCore.previousMatch')}
      >
        <span className="material-symbols-outlined icon-sm">keyboard_arrow_up</span>
      </button>
      <button
        onClick={onNext}
        disabled={totalMatches === 0}
        className="p-0.5 rounded text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)] disabled:opacity-40"
        aria-label={t('ui.FileEditorCore.nextMatch')}
      >
        <span className="material-symbols-outlined icon-sm">keyboard_arrow_down</span>
      </button>
      <button
        onClick={onClose}
        className="p-0.5 rounded text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)]"
        aria-label={t('ui.FileEditorCore.closeSearch')}
      >
        <span className="material-symbols-outlined icon-sm">close</span>
      </button>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  FileEditorCore                                                      */
/* ------------------------------------------------------------------ */

export default function FileEditorCore({
  filePath,
  fileName,
  initialContent = '',
  onSave,
  onDiskRead,
  onClose,
  noChat,
  readonly,
  committedContent,
  baselinePending,
  onDirtyChange,
  closeSignal,
  onViewChange,
  onEscape,
  turnRunning,
  behind,
  bar,
  over,
  given,
}: FileEditorCoreProps) {
  const { t } = useTranslation();
  const toast = useContext(ToastContext);
  // under an older version the editor stays as it is, and takes no keys
  const shown = useContext(CanvasShown) && !over;
  // The file's rendered preview, if it has one — the ONE table in ./filePreviews
  // (md / svg / ipynb / mermaid; canvas-file-types.md P3).
  const previewKind = given ? 'markdown' : previewKindOf(fileName);
  // Whether the initial content is small enough to draw the preview. A huge file
  // must NOT default to preview — it defaults to edit (Gate perf).
  const canPreviewInitial = !!previewKind && canDrawPreview(previewKind, initialContent);

  const [content, setContent] = useState(initialContent);
  const [originalContent, setOriginalContent] = useState(committedContent ?? initialContent);
  // Tracks the last content successfully saved to disk, so hasUnsavedEdits
  // resets after save without destroying the committed (HEAD) baseline in
  // originalContent.  Null means "nothing saved yet — use initialContent".
  const [savedContent, setSavedContent] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [showUnsavedWarning, setShowUnsavedWarning] = useState(false);
  // What the unsaved-changes question is about: closing, the Reload button, or a save
  // refused because the file on disk is a newer one, or is gone.
  const [unsavedAsk, setUnsavedAsk] = useState<'close' | 'reload' | 'conflict' | 'gone'>('close');
  const [showDiff, setShowDiff] = useState(false);
  // md/svg default to PREVIEW (view), not the raw edit textarea — a user opening
  // a doc in Canvas sees rendered content first. A huge .md defaults to edit, never
  // preview (perf — canPreviewInitial).
  const [previewOn, setPreviewOn] = useState(canPreviewInitial);
  const [searchOpen, setShowSearch] = useState(false);
  // Edit and the Markdown preview have a find; in another view the bar waits until they are back.
  const inPreview = previewKind === 'markdown' && previewOn && !showDiff;
  const hasFind = !showDiff && (inPreview || !previewOn);
  const wide = given?.search ?? null;
  const showSearch = (searchOpen || !!wide) && hasFind;
  const [searchQuery, setSearchQuery] = useState('');
  const [currentMatchIndex, setCurrentMatchIndex] = useState(0);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const beforeSearchRef = useRef<Element | null>(null); // what had the focus when the bar opened
  const [activeLineNumber, setActiveLineNumber] = useState<number | undefined>(undefined);
  const [selectionText, setSelectionText] = useState('');
  // Where the selection toolbar / comment popover sit, in layout CSS px (what
  // `style.top/left` are in). Producers scale rects by rectToCssScale(),
  // so the popover lands on the selection at any app zoom.
  const [selectionPopoverPos, setSelectionPopoverPos] = useState<SelectionPos | null>(null);
  const [showSelectionComment, setShowSelectionComment] = useState(false);
  // Lines of the current selection; null when the preview cannot tell them.
  const [selectionLines, setSelectionLines] = useState<[number, number] | null>(null);
  const previewRef = useRef<HTMLDivElement>(null);
  // The selection being commented on stays marked while the comment popover is open:
  // focusing the popover's input hides the textarea's own selection paint and
  // replaces the preview's window selection. The last non-empty selection of either
  // surface is kept here and frozen into `commentMark` when Comment is clicked.
  const lastSelectionRef = useRef<CommentMark | null>(null);
  const [commentMark, setCommentMark] = useState<CommentMark | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  // Viewport height of the scroll area — drives the virtualized gutter's window.
  // Seeded from the window's height so the FIRST paint never under-fills a tall
  // panel (Gate-2 B: a 0→fallback-1200 seed truncated the window on >1200px
  // displays for one frame). Corrected to the textarea's real clientHeight on
  // mount + scroll + resize below.
  const [viewportHeight, setViewportHeight] = useState(layoutViewportHeight);
  const [highlightedLines, setHighlightedLines] = useState<Set<number>>(new Set());
  const lastFetchRef = useRef(Date.now());
  const highlightTimerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // Debounce timer for the syntax-highlight overlay (distinct from the changed-line
  // decoration timer above). hljs.highlight is O(content-length) and ran synchronously
  // on every keystroke → typing lag on medium files. We debounce so it runs on a
  // typing pause; the textarea (which owns the caret + shows real text) is never
  // debounced, so input stays responsive.
  const highlightDebounceRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // Clear pending highlight timer on unmount (covers reload button's setTimeout)
  useEffect(() => () => {
    clearTimeout(highlightTimerRef.current);
    clearTimeout(highlightDebounceRef.current);
  }, []);
  const rootRef = useRef<HTMLDivElement>(null);
  useSelectAll(previewRef, rootRef, shown && !!previewKind && previewOn && !showDiff);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const currentMatchRef = useRef<HTMLElement>(null);
  const highlightRef = useRef<HTMLPreElement>(null);

  // Track the scroll-area viewport height for the virtualized gutter. Seed on
  // mount and follow window/panel resizes via ResizeObserver. handleScroll also
  // refreshes it, so the window stays correct during interaction.
  useEffect(() => {
    const ta = textareaRef.current;
    if (!ta) return;
    setViewportHeight(ta.clientHeight);
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => setViewportHeight(ta.clientHeight));
    ro.observe(ta);
    return () => ro.disconnect();
  }, []);

  // Resolve workspace root once on mount — avoids API call on every button click
  const wsRootRef = useRef<string>('');
  const noFile = !!given;
  useEffect(() => {
    if (noFile) return undefined;
    let cancelled = false;
    api.get<{ file_path?: string; filePath?: string }>('/workspace')
      .then((resp) => {
        if (!cancelled) {
          wsRootRef.current = resp.data.file_path ?? resp.data.filePath ?? '';
        }
      })
      .catch(() => { /* workspace config unavailable — absolutePath will use relative */ });
    return () => { cancelled = true; };
  }, [noFile]);

  /** Build absolute path from cached workspace root + relative filePath.
   *  If filePath is already absolute, return it as-is. */
  const getAbsolutePath = useCallback(() => {
    if (filePath.startsWith('/')) return filePath;
    const ws = wsRootRef.current;
    return ws ? `${ws}/${filePath}` : filePath;
  }, [filePath]);

  const toolBtn = 'icon-btn';

  // The markdown preview renders from a deferred copy (C5): parsing a large document
  // or one the agent is rewriting never blocks typing, scrolling or the panel; React
  // renders the newest content as soon as it is idle. Nothing is skipped.
  const drawnSoon = useDeferredValue(content);
  // a long document that was written anew is drawn once it is read
  const previewContent = useReadText(drawnSoon, filePath, inPreview);
  const isDirty = isDirtyState(content, originalContent);
  const hasUnsavedEdits = isDirtyState(content, savedContent ?? initialContent);
  const language = detectLanguage(fileName);

  // ── AC2: Auto-refresh — poll file content every 3s when editor is open ──
  // Uses refs to avoid stale closures without re-creating the interval on every render.
  const contentRef = useRef(content);
  contentRef.current = content;
  const hasUnsavedEditsRef = useRef(hasUnsavedEdits);
  hasUnsavedEditsRef.current = hasUnsavedEdits;
  const onDiskReadRef = useRef(onDiskRead);
  onDiskReadRef.current = onDiskRead;
  const tookFromDisk = useCallback((text: string, revision: string | undefined) => {
    setSavedContent(text);
    onDiskReadRef.current?.(text, revision);
  }, []);
  const onDirtyChangeRef = useRef(onDirtyChange);
  onDirtyChangeRef.current = onDirtyChange;

  // ── Auto-refresh via SSE file_changed event + diff highlight ──
  // A file the agent is writing can change many times a second. Events for this
  // file are coalesced (super-canvas-fixing.md C5): the first event schedules a read
  // FILE_CHANGE_COALESCE_MS later and the events after it join that read, at most one
  // read in flight (an event during a read schedules one more
  // after it), and a sequence number so only the newest read is ever applied.
  // A layout effect, so the subscription exists before the editor can be seen: as a
  // passive effect it ran after the paint, and a change announced in that gap was lost.
  useLayoutEffect(() => {
    if (noFile) return undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let inFlight = false;
    let again = false;
    let seq = 0;
    let alive = true;
    const read = async () => {
      timer = undefined;
      if (inFlight) { again = true; return; }
      if (hasUnsavedEditsRef.current) return; // Don't overwrite user's unsaved edits
      inFlight = true;
      const mine = ++seq;
      try {
        const resp = await api.get<{ content: string; revision?: string }>('/workspace/file', {
          params: { path: filePath, text_only: 1 },
        });
        const freshContent = resp.data.content;
        // Re-check after the await: the user may have typed while the read was in
        // flight, and those edits must not be overwritten by the disk copy.
        if (!alive || mine !== seq || hasUnsavedEditsRef.current) return;
        tookFromDisk(freshContent, resp.data.revision);
        if (freshContent !== contentRef.current) {
          setHighlightedLines(changedLineSet(contentRef.current || '', freshContent));
          setContent(freshContent);
          clearTimeout(highlightTimerRef.current);
          highlightTimerRef.current = setTimeout(() => setHighlightedLines(new Set()), 5000);
          lastFetchRef.current = Date.now();
        }
      } catch {
        // Silently ignore — file may have been deleted
      } finally {
        inFlight = false;
        if (alive && again) { again = false; timer = setTimeout(read, FILE_CHANGE_COALESCE_MS); }
      }
    };
    const handler = (e: Event) => {
      const changedPath = (e as CustomEvent<{ path: string }>).detail?.path;
      if (!changedPath) return;
      // Match: exact path, or absolute path ends with workspace-relative filePath
      const isMatch = changedPath === filePath
        || changedPath.endsWith(`/${filePath}`);
      if (!isMatch) return;
      // Throttle, not debounce: a later event never pushes the read back, so a file
      // written continuously still refreshes every FILE_CHANGE_COALESCE_MS.
      if (timer === undefined) timer = setTimeout(read, FILE_CHANGE_COALESCE_MS);
    };
    // D1 (run_5d9178bf): subscribe via the single fileChangedBroker.
    const unsub = subscribeFileChanged(handler);
    return () => { alive = false; unsub(); clearTimeout(timer); clearTimeout(highlightTimerRef.current); };
  }, [filePath, tookFromDisk, noFile]);

  // ── Visibility-based refetch: reload when app/tab becomes visible if >3s idle ──
  useEffect(() => {
    if (noFile) return undefined;
    const handleVisibility = async () => {
      if (document.hidden) return;
      if (Date.now() - lastFetchRef.current < 3000) return;
      if (hasUnsavedEditsRef.current) return;
      try {
        const resp = await api.get<{ content: string; revision?: string }>('/workspace/file', { params: { path: filePath, text_only: 1 } });
        const fresh = resp.data.content;
        if (hasUnsavedEditsRef.current) return;   // typed during the read: keep the edits
        tookFromDisk(fresh, resp.data.revision);
        if (fresh !== contentRef.current) {
          setHighlightedLines(changedLineSet(contentRef.current || '', fresh));
          setContent(fresh);
          clearTimeout(highlightTimerRef.current);
          highlightTimerRef.current = setTimeout(() => setHighlightedLines(new Set()), 5000);
          lastFetchRef.current = Date.now();
        }
      } catch { /* ignore */ }
    };
    // Also on window focus: clicking back from an editor beside SwarmAI never fires
    // visibilitychange (the window was not hidden). Same throttle + unsaved skip.
    document.addEventListener('visibilitychange', handleVisibility);
    window.addEventListener('focus', handleVisibility);
    return () => {
      document.removeEventListener('visibilitychange', handleVisibility);
      window.removeEventListener('focus', handleVisibility);
      clearTimeout(highlightTimerRef.current);
    };
  }, [filePath, tookFromDisk, noFile]);

  // L3: Review mode — inline comments (used for both normal review and diff review). They
  // are in the chat's one list; where there is no chat, in the hook.
  const commentList = useCommentList();
  const review = useReviewMode(content, filePath, noChat ? null : commentList);
  const sendComments = useSendComments(commentList);

  // Direct edits in the Markdown preview (blockEdit/useBlockEdit): which text to write is
  // decided there; the text, the save and the conflict question stay this editor's.
  const takeText = (text: string) => {
    contentRef.current = text; // `save` and a read from disk look here before the next render
    hasUnsavedEditsRef.current = isDirtyState(text, savedContent ?? initialContent);
    setContent(text);
  };
  // Asked because a direct edit's block is not there any more: the person's own version.
  // It becomes the text only when they choose it; until then the newer one stays.
  const refusedEditRef = useRef<string | null>(null);
  // The file left the panel while an edit was on its way: nothing is left to ask in, so a
  // refusal is said where the person is.
  const goneRef = useRef(false);
  const askedRef = useRef<'conflict' | 'gone' | null>(null); // asked, and not answered yet
  const sayNotSaved = (about: 'conflict' | 'gone') => {
    const reason = `${fileName}: ${about === 'gone' ? t('ui.FileEditorCore.goneTitle') : t('ui.FileEditorCore.conflictTitle')}`;
    toast?.addToast({ severity: 'error', message: t('ui.FileEditorCore.saveFailed', { reason }) });
  };
  const sayNotSavedRef = useRef(sayNotSaved);
  sayNotSavedRef.current = sayNotSaved;
  useLayoutEffect(() => {
    goneRef.current = false;
    return () => {
      goneRef.current = true;
      if (askedRef.current) sayNotSavedRef.current(askedRef.current);
    };
  }, []);
  const askWhichStays = (about: 'conflict' | 'gone') => {
    if (goneRef.current) { sayNotSaved(about); return; }
    askedRef.current = about;
    setUnsavedAsk(about);
    setShowUnsavedWarning(true);
  };
  const markdownDrawn = previewKind === 'markdown';
  const endRoundRef = useRef<(() => void) | undefined>(undefined);
  // The view of a long Markdown document, of which only a part is on the page; null for others.
  const longRef = useRef<LongView | null>(null);
  // The same of the text of a long file in Edit. Which of the two editors has the text is decided
  // when it comes (a file, a reload, another view), never while it is typed in: the caret would go.
  const longTextRef = useRef<LongText | null>(null);
  // Its code is loaded when it is first needed: what it is asked until then, it does once it is there.
  const forLongText = useRef<((it: LongText) => void) | null>(null);
  const setLongText = useCallback((it: LongText | null) => {
    longTextRef.current = it;
    if (it) forLongText.current?.(it);
    forLongText.current = null;
  }, []);
  const inLongTextOnce = useCallback((run: (it: LongText) => void) => {
    if (longTextRef.current) run(longTextRef.current); else forLongText.current = run;
  }, []);
  const typedRef = useRef<string | null>(null);
  const inLongText = useRef(false);
  const editShown = !showDiff && !(previewOn && previewKind);
  const editWasShown = useRef(false);
  if (!editShown || !editWasShown.current || typedRef.current !== content) inLongText.current = content.length > TEXT_BOX_MAX_CHARS;
  editWasShown.current = editShown;
  const longText = inLongText.current;
  const direct = useBlockEdit({
    on: markdownDrawn && previewOn && !showDiff && !review.isReviewMode && !over && !noFile,
    lines: !markdownDrawn && !over,
    why: readonly ? 'readonly' : turnRunning ? 'running' : null,
    content, contentRef, rendered: previewContent, saved: !hasUnsavedEdits, viewRef: previewRef, long: longRef,
    write: (text, by) => { if (by === 'edit') endRoundRef.current?.(); takeText(text); void save(false); },
    ask: (mine) => { refusedEditRef.current = mine; askWhichStays('conflict'); },
    placeToolbar: (top) => {
      if (top !== null) setSelectionPopoverPos((pos) => pos && { ...pos, top });
      else { setSelectionText(''); setSelectionPopoverPos(null); }
    },
    moveToolbar: () => moveToolbar(),
  });
  // Find over the Markdown preview as it is shown; the bar and the query are the ones Edit has.
  const boxOpen = direct.bar.open;
  // (a given text always: what is counted in it outside is counted in the same blocks)
  const long = previewKind === 'markdown' && (noFile || isLong(direct.shown));
  // it is read for the preview, and to say what a turn changed in it (its blocks are asked for then)
  const canvas = useReview();
  const { doc: readDoc, read: longRead } = useMarkdownDocument(long && (inPreview || canvas?.round || canvas?.goTo) ? direct.shown : null);
  const longDoc = inPreview ? readDoc : null;
  const finding = showSearch && inPreview && shown;
  const findWords = wide ? wide.words : searchQuery;
  const shortFind = usePreviewFind({ on: finding && !long, query: findWords, viewRef: previewRef });
  const longFind = useLongFind({ on: finding && long, query: findWords, fromLast: wide?.last, doc: longDoc, read: longRead, view: longRef, viewRef: previewRef });
  const find = long ? longFind : shortFind;
  const { block: foundBlock } = find;
  useLineMarks({ marks: given?.keys, doc: longDoc, read: longRead, view: longRef, viewRef: previewRef });
  // Of a search that goes on in other texts: past the last place here, or before the first.
  const stepFind = (by: 1 | -1) => {
    if (wide?.more) {
      if (wide.here === 0) { wide.onPast(by); return; }
      // (not before this text was searched for these words: that is what a step does first)
      if (longFind.of === findWords && longFind.at === (by > 0 ? longFind.total - 1 : 0)) {
        if (longFind.total === wide.here) wide.onPast(by);
        return; // else its rest is being read
      }
    }
    if (by > 0) find.next(); else find.previous();
  };
  const stepFindRef = useRef(stepFind);
  stepFindRef.current = stepFind;
  const onStep = useRef(wide?.onStep);
  onStep.current = wide?.onStep;
  const stepped = !!wide;
  useEffect(() => {
    if (!stepped) return undefined;
    const tell = onStep.current;
    tell?.((by) => stepFindRef.current(by));
    return () => tell?.(null);
  }, [stepped]);
  // To the line that was asked for, once it is read.
  const wentTo = useRef<object | null>(null);
  const placed = given?.place;
  useEffect(() => {
    if (!placed || wentTo.current === placed || !longDoc) return;
    if (!longDoc.done && (longDoc.blocks[longDoc.blocks.length - 1]?.to ?? 0) < placed.line) return;
    wentTo.current = placed;
    queueMicrotask(() => { const view = previewRef.current; if (view) longRef.current?.goTo(placed.line, placed.atTop ? 16 : view.clientHeight / 4); });
  }, [placed, longDoc, longRead]);
  useEffect(() => {
    if (!boxOpen) return;
    setShowSearch(false); // the focus is the box's: handleSearchClose would take it away
    setSearchQuery('');
  }, [boxOpen]);
  const directDirtyRef = useRef(false);
  directDirtyRef.current = direct.dirty;
  // No read from disk while it asks: "save mine anyway" covers the version it is about, and
  // one that came after it is refused by its revision.
  hasUnsavedEditsRef.current = hasUnsavedEdits || direct.asking;
  const unsavedForParent = hasUnsavedEdits || direct.dirty;
  useEffect(() => { onDirtyChangeRef.current?.(unsavedForParent); }, [unsavedForParent]);
  const contentLinesForReview = useMemo(() => (review.isReviewMode ? content.split('\n') : []), [review.isReviewMode, content]);

  // Diff-line comment tracking
  const [activeDiffPopoverIndex, setActiveDiffPopoverIndex] = useState<number | null>(null);
  const [editingDiffComment, setEditingDiffComment] = useState<ReviewComment | null>(null);

  // When a line is clicked in review mode gutter
  const handleReviewLineClick = useCallback(
    (lineNumber: number) => {
      const existing = review.getCommentForLine(lineNumber);
      if (existing) {
        // Edit existing comment
        review.setEditingCommentId(existing.id);
        review.setActivePopoverLine(lineNumber);
      } else {
        // New comment
        review.setEditingCommentId(null);
        review.setActivePopoverLine(lineNumber);
      }
    },
    [review],
  );

  // What the last turn changed: on the preview of a Markdown file, else in the line view.
  const onPreview = markdownDrawn;
  const round = useTextRound({
    text: onPreview ? direct.shown : content,
    drawable: onPreview,
    read: !(onPreview && long) || !!readDoc?.done,
    onPlace: (line, change) => {
      if (review.isReviewMode) review.toggleReviewMode();
      setShowDiff(!onPreview && change >= 0);
      setPreviewOn(onPreview);
      if (change >= 0) round.open(change);
      setPlace({ line, change });
    },
    onLost: () => toast?.addToast({ severity: 'info', message: t('ui.CanvasReview.placeGone'), autoDismiss: true, id: 'canvas-place' }),
  });
  endRoundRef.current = round.end;
  const [place, setPlace] = useState<{ line: number; change: number } | null>(null);
  const roundInLines = !onPreview && showDiff && round.on;
  // its line view goes with it: what is left would be a comparison with something else
  const wasInLines = useRef(false);
  useEffect(() => {
    if (wasInLines.current && !roundInLines && showDiff) setShowDiff(false);
    wasInLines.current = roundInLines;
  }, [roundInLines, showDiff]);
  /** In the line view, the one just taken back: its button is gone. */
  const tookBack = useRef<number | null>(null);
  useEffect(() => {
    const k = tookBack.current;
    const root = rootRef.current;
    if (k === null || !root) return;
    tookBack.current = null;
    const next = [...root.querySelectorAll<HTMLElement>('.md-take-back')];
    (next[Math.min(k, next.length - 1)] ?? root.querySelector<HTMLElement>('[data-shows-changes]:enabled') ?? root.querySelector<HTMLElement>('[role="radio"]:enabled'))
      ?.focus({ preventScroll: true });
  }, [round.changes]);
  const takeBackChange = readonly || turnRunning || !round.changes ? undefined : (k: number) => {
    const { now, list } = round.changes!;
    if (direct.takeBack(now, takeBack(now, list[k]), list[k].hunks[0].from) && roundInLines) tookBack.current = k;
  };

  // Compute diff lines — declared early because callbacks and memos below depend on it. Its cost
  // grows with what changed, not with the file (utils/lineDiff): 1.5 MB takes about 20 ms.
  const diffLines = useMemo(() => {
    if (!showDiff) return [];
    if (roundInLines && round.changes) return round.changes.lines;
    return computeLineDiff(originalContent, content);
  }, [showDiff, originalContent, content, roundInLines, round.changes]);
  // the rows of each change: runs of changed lines, one after the other
  const roundRows = useMemo(() => {
    if (!roundInLines) return [];
    const rows: [number, number][] = [];
    diffLines.forEach((l, i) => {
      if (l.type === 'unchanged') return;
      const last = rows[rows.length - 1];
      if (last && last[1] === i - 1) last[1] = i; else rows.push([i, i]);
    });
    return rows;
  }, [roundInLines, diffLines]);

  // Derived: maps diff-line index → comment id
  const diffCommentMap = useMemo(() => {
    if (!showDiff || diffLines.length === 0) return new Map<number, string>();
    const map = new Map<number, string>();
    for (const comment of review.comments) {
      if (!comment.diffContext) continue;
      const idx = diffLines.findIndex((dl) =>
        dl.type === comment.diffContext!.type &&
        dl.content === comment.diffContext!.content &&
        dl.oldLineNumber === comment.diffContext!.oldLineNumber &&
        dl.newLineNumber === comment.diffContext!.newLineNumber
      );
      if (idx !== -1) {
        map.set(idx, comment.id);
      }
    }
    return map;
  }, [review.comments, showDiff, diffLines]);

  // When a diff line is clicked
  const handleDiffLineClick = useCallback(
    (diffIndex: number) => {
      const existingCommentId = diffCommentMap.get(diffIndex);
      if (existingCommentId) {
        const comment = review.comments.find((c) => c.id === existingCommentId);
        setEditingDiffComment(comment ?? null);
      } else {
        setEditingDiffComment(null);
      }
      setActiveDiffPopoverIndex(diffIndex);
    },
    [diffCommentMap, review.comments],
  );

  // Get comment for a specific diff-line index
  const getCommentForDiffIndex = useCallback(
    (diffIndex: number): ReviewComment | undefined => {
      const commentId = diffCommentMap.get(diffIndex);
      if (!commentId) return undefined;
      return review.comments.find((c) => c.id === commentId);
    },
    [diffCommentMap, review.comments],
  );

  // Add comment on a diff line — wraps review.addComment with diff context
  const handleDiffAddComment = useCallback(
    (lineStart: number, lineEnd: number, text: string, diffContext?: DiffContext) => {
      review.addComment(lineStart, lineEnd, text, diffContext);
      setActiveDiffPopoverIndex(null);
    },
    [review],
  );

  const handleDiffCancelPopover = useCallback(() => {
    setActiveDiffPopoverIndex(null);
    setEditingDiffComment(null);
  }, []);

  // ── Send review comment with full context (filePath + selectedText + comment) ──
  // Review feedback goes to the chat with autoSend + append: sent when the chat box is
  // empty, added after the person's draft (not sent) when they were typing. What
  // happened is said whenever the chat may not show it: a kept draft, or no chat input at
  // all (a read-only tab), in which case the caller keeps the comments.
  const sayOutcome = useSayOutcome();
  const deliverReview = useCallback((text: string): InjectOutcome =>
    sayOutcome(dispatchInjectChatInput({ text, focus: true, autoSend: true, append: true })), [sayOutcome]);

  const handleSendReviewComment = useCallback(
    (comment: string, selectedTextOverride?: string): InjectOutcome => {
      const selected = selectedTextOverride ?? selectionText;
      let message: string;
      if (selected) {
        message = `[File Review: \`${filePath}\`]\n\nSelected text:\n\`\`\`\n${selected}\n\`\`\`\n\nInstruction: ${comment}`;
      } else {
        // Fallback: no selection, just file + comment
        message = `[File Review: \`${filePath}\`]\n\nInstruction: ${comment}`;
      }
      const outcome = deliverReview(message);
      if (outcome === 'none') return outcome; // the caller keeps the comment
      // Clear selection state after send
      setSelectionText('');
      setSelectionPopoverPos(null);
      setShowSelectionComment(false);
      return outcome;
    },
    [filePath, selectionText, deliverReview],
  );

  // ── Batch review: comments wait in the file's pending list, sent together ──
  // Preview DOM ranges of pending selection comments (by comment id), for the
  // pending highlight. Session-only: a range is dropped once it no longer covers its
  // comment's quote, and the comment itself (with its quote) stays in the list.
  const pendingRangesRef = useRef(new Map<string, Range>());
  const pendingPiecesRef = useRef(new Map<string, Piece[]>());
  const [pendingRangesVersion, setPendingRangesVersion] = useState(0);

  // Where the selection under comment is now: the box sits next to it, never on it,
  // and follows it when the view scrolls. Preview: the frozen range's own rect;
  // source: the place measured at selection time, moved by the textarea's scroll since.
  const commentOpenScrollRef = useRef(0);
  const getSelectionTarget = useCallback((): PopoverTarget | null => {
    const pos = selectionPopoverPos;
    if (!pos) return null;
    if (commentMark?.kind === 'preview' && typeof commentMark.range.getBoundingClientRect === 'function') {
      const r = commentMark.range.getBoundingClientRect();
      if (r.width || r.height) {
        const sc = rectToCssScale();
        return { top: r.top * sc, bottom: r.bottom * sc, left: pos.left };
      }
    }
    if (commentMark?.kind === 'source' && longTextRef.current) {
      return { ...(longTextRef.current.rectOf(commentMark.start, commentMark.end) ?? { top: pos.selTop, bottom: pos.selBottom }), left: pos.left };
    }
    const shift = commentMark?.kind === 'source' && textareaRef.current
      ? textareaRef.current.scrollTop - commentOpenScrollRef.current
      : 0;
    return { top: pos.selTop - shift, bottom: pos.selBottom - shift, left: pos.left };
  }, [selectionPopoverPos, commentMark]);

  const closeSelection = useCallback(() => {
    setSelectionText('');
    setSelectionPopoverPos(null);
    setSelectionLines(null);
    setShowSelectionComment(false);
    window.getSelection()?.removeAllRanges();
  }, []);

  const closeRound = round.close;
  const handleAddSelectionComment = useCallback(
    (text: string) => {
      const added = review.addSelectionComment(selectionText, text, selectionLines);
      const mark = commentMark;
      if (mark?.kind === 'preview') {
        if (longRef.current) pendingPiecesRef.current.set(added.id, piecesOf(longRef.current, mark.range));
        else pendingRangesRef.current.set(added.id, mark.range);
        setPendingRangesVersion((v) => v + 1);
      }
      closeSelection();
      closeRound();
    },
    [review, selectionText, selectionLines, commentMark, closeSelection, closeRound],
  );

  const handleSendAllComments = useCallback(() => {
    const message = review.formatFeedback(filePath);
    if (!message) return;
    // Nothing listened → the comments stay; otherwise they are in the chat now.
    if (deliverReview(message) !== 'none') review.clearComments();
  }, [review, filePath, deliverReview]);

  // Paint every pending preview comment (one highlight, many ranges). Ranges of
  // removed comments are dropped here; collapsed (re-rendered-away) ones paint nothing.
  useEffect(() => {
    const ranges = pendingRangesRef.current;
    const quotes = new Map(review.comments.map((c) => [c.id, c.quote ?? '']));
    // A range leaves with its comment, and when it no longer covers the quoted text
    // (the preview re-rendered: React may update text nodes in place).
    const norm = (x: string) => x.replace(/\s+/g, ' ').trim();
    const view = longRef.current;
    for (const [id, r] of [...ranges]) {
      const q = quotes.get(id);
      if (q === undefined || norm(r.toString()) !== norm(q)) ranges.delete(id);
    }
    const pieces = pendingPiecesRef.current;
    for (const id of [...pieces.keys()]) if (!quotes.has(id)) pieces.delete(id);
    const all = [...ranges.values(), ...(view ? [...pieces.values()].flatMap((p) => rangesOf(view, p)) : [])];
    const hl = highlightRegistry();
    if (!hl) return;
    if (!all.length) { hl.registry.delete(PENDING_COMMENT_HIGHLIGHT); return; }
    hl.registry.set(PENDING_COMMENT_HIGHLIGHT, new hl.Highlight(...all));
  }, [review.comments, pendingRangesVersion, previewContent]);
  // Other blocks of a long document are on the page: their marks and their Tab stop come too.
  const { redrawn } = direct;
  useEffect(() => {
    if (!longDoc) return undefined;
    redrawn();
    return longRef.current?.subscribe(() => { redrawn(); if (pendingPiecesRef.current.size) setPendingRangesVersion((v) => v + 1); });
  }, [longDoc, longRead, redrawn]);
  useEffect(() => () => highlightRegistry()?.registry.delete(PENDING_COMMENT_HIGHLIGHT), []);
  // Another file: its preview is a different document, so the old ranges are meaningless.
  useEffect(() => {
    pendingRangesRef.current.clear();
    pendingPiecesRef.current.clear();
    setPendingRangesVersion((v) => v + 1);
  }, [filePath]);

  const reviewTray = (
    <ReviewCommentsTray
      comments={review.comments}
      onUpdate={review.updateComment}
      onRemove={review.removeComment}
      onClearAll={review.clearComments}
      onSendAll={handleSendAllComments}
    />
  );

  // Send now in a session: the comment joins the list and goes alone, so it is followed like
  // any other; 'appended' or nothing listening leaves it in the list.
  const handleSelectionSendNow = (text: string) => {
    if (!commentList) {
      if (handleSendReviewComment(text) === 'none') handleAddSelectionComment(text);
      return;
    }
    const added = review.addSelectionComment(selectionText, text, selectionLines);
    closeSelection();
    closeRound();
    sendComments([added.id]);
  };
  const handleGutterSendNow = (text: string, lineNumber: number, existing?: ReviewComment): InjectOutcome | 'handled' => {
    if (!commentList) return handleSendSingleComment(text, lineNumber, existing);
    const id = existing ? review.updateComment(existing.id, text) : review.addComment(lineNumber, lineNumber, text).id;
    if (id) sendComments([id]);
    return 'handled';
  };

  // Send now from a gutter line: the text it is about is the open comment's own (a
  // selection comment spans its quote), else the clicked line.
  const handleSendSingleComment = useCallback(
    (text: string, lineNumber: number, existing?: ReviewComment): InjectOutcome => {
      const about = existing?.quote
        ?? (existing && existing.lineEnd > existing.lineStart
          ? content.split('\n').slice(existing.lineStart - 1, existing.lineEnd).join('\n')
          : content.split('\n')[lineNumber - 1] || '');
      return handleSendReviewComment(text, about);
    },
    [content, handleSendReviewComment],
  );

  // Selection in the markdown preview (round 2, G3): the window selection inside the
  // preview, placed under its rect. A collapsed selection clears the toolbar unless
  // the comment popover is open (same rule as the textarea).
  const onDirectSelect = direct.onSelect;
  const linesOfSelection = direct.selectedLines;
  const handlePreviewSelect = useCallback(() => {
    const sel = window.getSelection();
    const box = previewRef.current;
    const text = sel && !sel.isCollapsed ? sel.toString() : '';
    // (all of it is to be copied, not to be commented on: no toolbar)
    if (sel && text.trim() && box && sel.anchorNode && box.contains(sel.anchorNode) && !isAllOf(sel.getRangeAt(0), box)) {
      const range = sel.getRangeAt(0);
      const r = range.getBoundingClientRect();
      const sc = rectToCssScale();
      lastSelectionRef.current = { kind: 'preview', range: range.cloneRange() };
      onDirectSelect(range);
      setSelectionText(longRef.current?.textOf(range) ?? withoutGone(range) ?? text);
      setSelectionLines(linesOfSelection(range, content));
      setSelectionPopoverPos({ top: r.bottom * sc + 4, left: Math.max(8, Math.min(r.left * sc, layoutViewportWidth() - 240)), selTop: r.top * sc, selBottom: r.bottom * sc });
    } else if (!showSelectionComment) {
      onDirectSelect(null);
      setSelectionText('');
      setSelectionPopoverPos(null);
    }
  }, [showSelectionComment, onDirectSelect, linesOfSelection, content]);

  // Attach the selection to the chat (round 2, G4): a quote appended to what the
  // user typed, focused, not sent.
  const handleAttachSelection = useCallback(() => {
    if (!selectionText.trim()) return;
    const where = selectionLines
      ? (selectionLines[0] === selectionLines[1] ? ` line ${selectionLines[0]}` : ` lines ${selectionLines[0]}-${selectionLines[1]}`)
      : '';
    dispatchInjectChatInput({ text: `From \`${filePath}\`${where}:${quoted(selectionText)}\n`, focus: true, append: true });
    setSelectionText('');
    setSelectionPopoverPos(null);
    setSelectionLines(null);
    window.getSelection()?.removeAllRanges();
  }, [selectionText, selectionLines, filePath]);

  // --- Handlers ---

  // The selection toolbar stays inside the window at its right end, however many buttons it
  // has: only it knows how wide it is.
  const toolbarRef = useRef<HTMLDivElement>(null);
  /** With its text when the preview scrolls, and out of sight with it: it can delete that text. */
  const moveToolbar = () => {
    const bar = toolbarRef.current;
    const mark = lastSelectionRef.current;
    const view = previewRef.current;
    if (!bar || !view || mark?.kind !== 'preview' || typeof mark.range.getBoundingClientRect !== 'function') return;
    const r = mark.range.getBoundingClientRect();
    if (!r.width && !r.height) return; // under an open box
    const frame = view.getBoundingClientRect();
    bar.style.top = `${r.bottom * rectToCssScale() + 4}px`;
    bar.style.visibility = r.bottom < frame.top || r.top > frame.bottom ? 'hidden' : '';
  };
  useLayoutEffect(() => {
    const bar = toolbarRef.current;
    if (!bar || !selectionPopoverPos) return;
    const width = layoutViewportWidth();
    bar.style.maxWidth = `${width - 16}px`;
    bar.style.left = `${Math.max(8, Math.min(selectionPopoverPos.left, width - bar.offsetWidth - 8))}px`;
    moveToolbar();
  });

  // The mark lives exactly as long as the selection-comment popover (send, cancel,
  // click-outside and the Redo path all end by closing it).
  useEffect(() => {
    if (!showSelectionComment) setCommentMark(null);
  }, [showSelectionComment]);

  // Preview: paint the frozen range with the CSS Custom Highlight API (no DOM change,
  // so the rendered markdown is untouched). Without the API there is no mark.
  useEffect(() => {
    if (commentMark?.kind !== 'preview') return;
    const hl = highlightRegistry();
    if (!hl) return;
    hl.registry.set(COMMENT_HIGHLIGHT, new hl.Highlight(commentMark.range));
    return () => hl.registry.delete(COMMENT_HIGHLIGHT);
  }, [commentMark]);

  // The marks drawn over the text (changed lines, search hits, the selection under
  // comment): each is a box like the textarea's with the whole text in it, so its rows
  // wrap alike, and it scrolls with the textarea from the moment it appears.
  const overlaysRef = useRef(new Set<HTMLElement>());
  const overlayRef = useCallback((el: HTMLElement | null) => {
    if (!el) return undefined;
    overlaysRef.current.add(el);
    el.scrollTop = textareaRef.current?.scrollTop ?? 0;
    return () => { overlaysRef.current.delete(el); };
  }, []);

  const handleScroll = useCallback(() => {
    for (const el of overlaysRef.current) el.scrollTop = textareaRef.current?.scrollTop ?? 0;
    if (textareaRef.current && highlightRef.current) {
      const top = textareaRef.current.scrollTop;
      highlightRef.current.scrollTop = top;
      highlightRef.current.scrollLeft = textareaRef.current.scrollLeft;
      setScrollTop(top);
      // Keep the virtualized gutter's window sized to the real viewport.
      setViewportHeight(textareaRef.current.clientHeight);
    }
  }, []);

  const handleCloseAttempt = useCallback(() => {
    if (hasUnsavedEdits) {
      setShowUnsavedWarning(true);
    } else {
      onClose();
    }
  }, [hasUnsavedEdits, onClose]);

  // R2 (run_f49d3ff3): the parent (FileViewer) triggers this
  // editor's GUARDED close by increasing closeSignal. Reuse the existing
  // guard so the unsaved-changes dialog is preserved (no reimpl, no dialog-lift).
  // Amendment 1: skip the mount/0 baseline so a fresh mount (or a tab-switch remount —
  // FileViewer keys FileEditorCore on filePath) never auto-closes. Amendment 2: read the
  // dirty flag through hasUnsavedEditsRef (kept fresh above) rather than the
  // handleCloseAttempt closure, so a stale closure can't mis-judge dirty at fire time.
  const prevCloseSignalRef = useRef(closeSignal);
  useEffect(() => {
    if (closeSignal === undefined) return;
    if (prevCloseSignalRef.current === undefined) { prevCloseSignalRef.current = closeSignal; return; }
    if (closeSignal > prevCloseSignalRef.current) {
      prevCloseSignalRef.current = closeSignal;
      if (hasUnsavedEditsRef.current) setShowUnsavedWarning(true);
      else onClose();
    }
  }, [closeSignal, onClose]);

  // One save at a time: a second one sent before the first is answered would carry the
  // same revision and be refused over the person's own text. It runs after the first, with
  // the text as it is then.
  const savingRef = useRef(false);
  const saveAgainRef = useRef(false);
  const save = useCallback(async (overwrite: boolean) => {
    if (savingRef.current) { saveAgainRef.current = true; return; }
    savingRef.current = true;
    setIsSaving(true);
    let text = contentRef.current;
    try {
      for (let first = true; first || (saveAgainRef.current && contentRef.current !== text); first = false) {
        saveAgainRef.current = false;
        text = contentRef.current;
        await (first && overwrite ? onSave(text, { overwrite: true }) : onSave(text));
        // Track saved content separately so hasUnsavedEdits resets,
        // but originalContent (committed/HEAD baseline) stays intact for Show Changes.
        setSavedContent(text);
      }
      // Typed while the save was on its way: the parent has just been told the file is
      // clean, and the unsaved state itself did not change, so nothing else would say so.
      // (Or typed in a block's box that was opened meanwhile.)
      if (contentRef.current !== text || directDirtyRef.current) onDirtyChangeRef.current?.(true);

    } catch (error) {
      if (error instanceof SaveConflict) {
        askWhichStays(error.gone ? 'gone' : 'conflict');
      } else {
        // the api layer puts the backend's own reason, or a translated one, in `message`
        const reason = (error as { message?: string })?.message || String(error);
        toast?.addToast({ severity: 'error', message: t('ui.FileEditorCore.saveFailed', { reason }) });
      }
      console.error('Failed to save file:', error);
    } finally {
      savingRef.current = false;
      saveAgainRef.current = false;
      setIsSaving(false);
    }
  }, [onSave, fileName, toast, t]); // eslint-disable-line react-hooks/exhaustive-deps -- askWhichStays reads only fileName, toast and t
  const handleSave = useCallback(() => save(false), [save]);
  const handleOverwrite = useCallback(() => {
    askedRef.current = null;
    setShowUnsavedWarning(false);
    setUnsavedAsk('close');
    if (refusedEditRef.current !== null) {
      takeText(refusedEditRef.current);
      refusedEditRef.current = null;
      direct.drop();
    }
    return save(true);
  }, [save, direct.drop]); // eslint-disable-line react-hooks/exhaustive-deps -- takeText only sets this editor's text

  const endWide = wide?.onEnd;
  const handleSearchClose = useCallback(() => {
    endWide?.();
    setShowSearch(false);
    setSearchQuery('');
    setCurrentMatchIndex(0);
    // the person went on in the preview, by the outline or a click: they stay there
    const at = document.activeElement;
    const bar = searchInputRef.current?.parentElement;
    if (!textareaRef.current && !longTextRef.current && at !== rootRef.current && rootRef.current?.contains(at) && !bar?.contains(at)) return;
    // In the preview: on the part that was found, so reading (or Enter to edit) goes on there;
    // nothing found, where it was before.
    const places = [foundBlock(), beforeSearchRef.current].filter((el): el is HTMLElement =>
      el instanceof HTMLElement && el !== document.body && el.isConnected && el.matches('[tabindex], button, input, textarea, a'));
    if (longTextRef.current) longTextRef.current.focus();
    else (textareaRef.current ?? places[0] ?? rootRef.current)?.focus({ preventScroll: true });
  }, [foundBlock, endWide]);

  // --- Reset state when another file is shown in this editor ---
  // Only another file: `initialContent` changing under the same file is the parent handing
  // back what this editor saved or reloaded, sometimes later than the person typed on.
  // The first run is skipped by the same comparison: the state's initial values already
  // equal what this resets, and React runs it after the paint, over an edit made in that gap.
  const resetForRef = useRef({ filePath, fileName });
  useEffect(() => {
    const last = resetForRef.current;
    if (last.filePath === filePath && last.fileName === fileName) return;
    resetForRef.current = { filePath, fileName };
    setContent(initialContent);
    setOriginalContent(committedContent ?? initialContent);
    setSavedContent(null);
    setShowUnsavedWarning(false);
    setShowDiff(false);
    // Re-apply the md/svg preview default on file-switch (same formula as the
    // initializer). A huge .md re-defaults to edit via canPreviewInitial.
    setPreviewOn(canPreviewInitial);
    setShowSearch(false);
    setSearchQuery('');
    setCurrentMatchIndex(0);
    setActiveLineNumber(undefined);
    // L3: Hard-reset review mode on file switch (no dependency on isReviewMode)
    review.resetReviewMode();
    // Clear diff comment state
    setActiveDiffPopoverIndex(null);
    setEditingDiffComment(null);
    // fileName is a dep because the reset formula reads previewKind (derived from
    // fileName); filePath already changes in lockstep with it, so
    // this adds no extra fires but removes a latent stale-closure (Gate-2 MED).
    // committedContent is NOT a dep: it can land after the content (C5) and must not
    // reset what the user is doing; the effect below takes it on its own.
  }, [filePath, fileName, review.resetReviewMode]); // eslint-disable-line react-hooks/exhaustive-deps -- review object stable

  // The committed baseline landing after the content: it only changes what Changes
  // compares against, never the text, the view or the unsaved state.
  useEffect(() => {
    if (committedContent !== undefined) setOriginalContent(committedContent);
  }, [committedContent]);

  // Syntax highlighting. highlight.js loads on first use (utils/lazyLibs): until it
  // is in, the visible text layer shows the content plain, then this runs again.
  const hljs = useHighlighter();
  useEffect(() => {
    if (!highlightRef.current || showDiff) return;

    // A short file typed past the limit: this <pre> stays empty, not even plain text (a node with
    // 17 MB of it stopped WebKit for good); the textarea shows its own text then (largeContent).
    if (!shouldProcessSync(content.length)) {
      highlightRef.current.textContent = '';
      return;
    }

    if (!hljs) {
      highlightRef.current.textContent = content + '\n';
      return;
    }

    // Debounce the expensive hljs pass so rapid typing doesn't re-tokenize the
    // whole file per keystroke. Cancel any pending run first.
    clearTimeout(highlightDebounceRef.current);
    highlightDebounceRef.current = setTimeout(() => {
      if (!highlightRef.current) return;
      try {
        // highlight() escapes the text itself: escaped twice, `<` was drawn as `&lt;`
        // and every later character of its row stood beside the one being edited.
        const highlighted = hljs.highlight(content, { language }).value;
        highlightRef.current.innerHTML = highlighted + '\n';
      } catch {
        highlightRef.current.textContent = content + '\n';
      }
    }, HIGHLIGHT_DEBOUNCE_MS);

    return () => clearTimeout(highlightDebounceRef.current);
  }, [content, language, showDiff, previewOn, hljs]);

  // Focus-gate helper: only handle keyboard events that originate from within the
  // editor surface.
  const isFocusWithinEditor = useCallback(
    (e: KeyboardEvent) => !!rootRef.current?.contains(e.target as Node),
    [],
  );

  // Escape — close search first, then the editor (through the unsaved-changes guard).
  // The search box, a comment box and the editor itself take Escape first and mark it
  // handled. The editor is not a layer on the shared stack (hooks/useLayer): it answers
  // only an Escape that reached its own root (handleRootKeyDown).
  const handleEscape = useCallback(() => {
    if (showSearch) handleSearchClose();
    else handleCloseAttempt();
  }, [showSearch, handleSearchClose, handleCloseAttempt]);
  const handleRootKeyDown = useCallback((e: React.KeyboardEvent) => {
    if (e.key !== 'Escape' || e.defaultPrevented || e.nativeEvent.isComposing) return;
    // React also hands over keys pressed in what this editor draws outside itself (the
    // comment box, the unsaved question): those are layers and answer Escape themselves.
    if (!rootRef.current?.contains(e.target as Node)) return;
    e.preventDefault();
    if ((!showSearch || over) && onEscape?.()) return;
    if (over) return;
    handleEscape();
  }, [handleEscape, showSearch, onEscape, over]);
  // The unsaved-changes question is a layer of its own: Escape is "continue editing".
  const unsavedRef = useRef<HTMLDivElement>(null);

  // Ctrl+S / Cmd+S to save
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 's' && !showDiff && !readonly && isFocusWithinEditor(e)) {
        e.preventDefault();
        if (!e.repeat) handleSave();
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [showDiff, readonly, handleSave, isFocusWithinEditor]);

  // Cmd+F / Ctrl+F — open search
  // Always intercept when editor is visible: it is the primary editing surface, so
  // CMD+F should target it regardless of current focus.
  // Skipped in diff view, in a preview that is not Markdown, while a block is edited in place,
  // and in an editor that is mounted and not shown.
  const canFind = hasFind && shown && !(inPreview && boxOpen);
  const wideOn = !!wide;
  useEffect(() => {
    if (!canFind) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'f') {
        // Ctrl+F is a key of its own in a terminal, and in every text field of a Mac
        const at = e.target as HTMLElement;
        if (!e.metaKey && !rootRef.current?.contains(at) && at.closest?.(isMac() ? 'input, textarea' : '.xterm')) return;
        // a dialog over this editor has the keys
        if ([...document.querySelectorAll('[aria-modal="true"]')].some((d) => !d.contains(rootRef.current))) return;
        e.preventDefault();
        e.stopPropagation();
        if (!searchInputRef.current) beforeSearchRef.current = document.activeElement;
        if (!wideOn) setShowSearch(true);
        searchInputRef.current?.focus(); // open already: back to its field
        searchInputRef.current?.select();
      }
    };
    document.addEventListener('keydown', handleKeyDown, true); // capture phase
    return () => document.removeEventListener('keydown', handleKeyDown, true);
  }, [canFind, wideOn]);

  // Folded away, the text moves: the selection's toolbar would come back where it was.
  // A comment being written is kept.
  useEffect(() => {
    if (shown || showSelectionComment) return;
    setSelectionText('');
    setSelectionPopoverPos(null);
    setSelectionLines(null);
  }, [shown, showSelectionComment]);

  const handleDiscardChanges = useCallback(() => {
    setShowUnsavedWarning(false);
    // Revert to the last-saved baseline (savedContent) if there was an in-session
    // save, else the mount content — matches the hasUnsavedEdits baseline so a
    // prior save isn't visually lost on discard.
    const baseline = savedContent ?? initialContent;
    setContent(baseline);
    // CLEAR the parent's dirty flag BEFORE onClose. The parent (FileViewer) tracks
    // per-tab isDirty from onDirtyChange, and useFileViewerTabs.closeTab NO-OPS on a
    // dirty tab ("caller must confirm first"). The confirmed discard IS that
    // confirmation, but the hasUnsavedEdits effect would only report clean after this
    // render — too late for the close below, which would leave the tab open. So report
    // clean synchronously here.
    onDirtyChangeRef.current?.(false);
    onClose();
  }, [savedContent, initialContent, onClose]);

  const handleContinueEditing = useCallback(() => {
    askedRef.current = null;
    setShowUnsavedWarning(false);
    setUnsavedAsk('close');
    refusedEditRef.current = null;
  }, []);
  // WebKit focuses no button on a click, so after the Save button there is nothing to go
  // back to but the text itself.
  useDialogLayer(showUnsavedWarning, unsavedRef, handleContinueEditing, { first: true, fallback: () => textareaRef.current ?? rootRef.current?.querySelector<HTMLElement>('.cm-content') ?? null });
  // After the question gave the focus back: to the block's box, when that is what asked.
  const backToBox = direct.backToBox;
  useEffect(() => { if (!showUnsavedWarning) backToBox(); }, [showUnsavedWarning, backToBox]);
  // A comment box that closed leaves the caret where the text is, unless the person put it
  // elsewhere (another field, the chat after Send now).
  const commentOpen = review.activePopoverLine !== null || showSelectionComment || activeDiffPopoverIndex !== null;
  const commentWasOpen = useRef(false);
  useEffect(() => {
    if (commentWasOpen.current && !commentOpen && document.activeElement === document.body) {
      const ta = textareaRef.current;
      if (longTextRef.current) { longTextRef.current.deselect(); longTextRef.current.focus(); commentWasOpen.current = commentOpen; return; }
      // the comment is done with its selection; left in place, the closing key's own keyup
      // would select it again and bring its toolbar back
      ta?.setSelectionRange(ta.selectionEnd, ta.selectionEnd);
      (ta ?? rootRef.current)?.focus({ preventScroll: true });
    }
    commentWasOpen.current = commentOpen;
  }, [commentOpen]);

  /** Refetch the file from disk and apply it (with changed-line highlight).
   *  Shared by the Reload button and its unsaved-edits confirm path. */
  const doReload = useCallback(async (kind?: 'behind') => {
    try {
      const resp = await api.get<{ content: string; revision?: string }>('/workspace/file', { params: { path: filePath, text_only: 1 } });
      const fresh = resp.data.content;
      if (kind === 'behind' && hasUnsavedEditsRef.current) return; // typed during the read
      tookFromDisk(fresh, resp.data.revision);
      if (fresh !== contentRef.current) {
        const oldLines = (contentRef.current || '').split('\n');
        const newLines = fresh.split('\n');
        const changed = new Set<number>();
        for (let i = 0; i < Math.max(oldLines.length, newLines.length); i++) {
          if (oldLines[i] !== newLines[i]) changed.add(i + 1);
        }
        setContent(fresh);
        if (changed.size > 0) {
          setHighlightedLines(changed);
          clearTimeout(highlightTimerRef.current);
          highlightTimerRef.current = setTimeout(() => setHighlightedLines(new Set()), 5000);
        }
      }
    } catch { /* file gone — ignore */ }
  }, [filePath, tookFromDisk]);

  // Written by a program the turn ran, which tells nobody: the turn's version says so.
  useEffect(() => { if (behind && !hasUnsavedEditsRef.current) void doReload('behind'); }, [behind]); // eslint-disable-line react-hooks/exhaustive-deps -- once each time

  /** Discard unsaved edits AND reload from disk (Reload button's confirm path).
   *  Distinct from handleDiscardChanges (Close's path), which reverts + closes. */
  const handleDiscardAndReload = useCallback(async () => {
    askedRef.current = null;
    setShowUnsavedWarning(false);
    setUnsavedAsk('close');
    refusedEditRef.current = null;
    direct.forget();
    await doReload();
  }, [doReload, direct.forget]); // eslint-disable-line react-hooks/exhaustive-deps -- forget is stable

  // --- Computed ---

  // Where each line sits, for everything placed beside the text by line number.
  const layout = useLineLayout(textareaRef, longText ? '' : content, `${showDiff || previewOn} ${longText}`);

  // The text box of a short file whose text was typed past the limit: the highlight <pre> is
  // left empty (a full-content node there stops WebKit), so the textarea shows its own text
  // until the file is shown again, then in longText.
  const largeContent = !longText && !shouldProcessSync(content.length);

  const searchMatches = useMemo(
    () => (!searchQuery || inPreview || longText ? [] : findAllMatches(content, searchQuery)),
    [content, searchQuery, inPreview, longText],
  );
  // The same in a long file, as places in the text.
  const foundInLong = useMemo(() => (showSearch && longText && editShown ? findPlaces(content, searchQuery) : []), [content, searchQuery, showSearch, longText, editShown]);
  const matchCount = longText ? foundInLong.length : searchMatches.length;
  const longMarks = useMemo<LongTextMarks>(() => ({
    found: foundInLong, at: currentMatchIndex, changed: highlightedLines,
    comment: commentMark?.kind === 'source' ? [commentMark.start, commentMark.end] : null,
  }), [foundInLong, currentMatchIndex, highlightedLines, commentMark]);

  // To the place of a comment that is in no change, and to the change that was stepped to.
  const showLine = direct.showLine;
  const layoutRef = useRef(layout);
  layoutRef.current = layout;
  useEffect(() => {
    if (!place || place.change >= 0) return undefined;
    // not from within an effect: a long document draws the place it goes to at once
    if (onPreview) { queueMicrotask(() => showLine(place.line)); return undefined; }
    // the text may have come up only now: its lines are measured a frame later
    const id = requestAnimationFrame(() => {
      const ta = textareaRef.current;
      if (ta) ta.scrollTop = Math.max(0, lineTop(layoutRef.current, place.line) - ta.clientHeight / 4);
      else inLongTextOnce((it) => it.showLine(place.line, 0.25));
    });
    return () => cancelAnimationFrame(id);
  }, [place, onPreview, showLine, inLongTextOnce]);
  const { on: roundOn, at: roundAt, moves, changes } = round;
  useEffect(() => {
    if (!roundOn) return;
    const change = changes?.list[roundAt];
    queueMicrotask(() => {
      const view = previewRef.current;
      if (view && change) longRef.current?.goTo(change.blocks[0]?.from ?? change.hunks[0].from, view.clientHeight / 4);
      const el = view?.querySelector(`[data-change="${roundAt}"]`);
      if (!view || !el) return;
      const frame = view.getBoundingClientRect();
      view.scrollTop += (el.getBoundingClientRect().top - frame.top - frame.height / 4) * rectToCssScale();
    });
  }, [roundOn, moves]); // eslint-disable-line react-hooks/exhaustive-deps -- when it is stepped to; not when one before it was taken back

  const handleSelect = useCallback(() => {
    if (!textareaRef.current) return;
    const ta = textareaRef.current;
    const pos = ta.selectionStart;
    const textBefore = content.slice(0, pos);
    const line = textBefore.split('\n').length;
    setActiveLineNumber(line);

    // Track text selection for review comment
    const selected = content.slice(ta.selectionStart, ta.selectionEnd);
    if (selected && selected.length > 0 && ta.selectionStart !== ta.selectionEnd) {
      lastSelectionRef.current = { kind: 'source', start: ta.selectionStart, end: ta.selectionEnd };
      setSelectionText(selected);
      setSelectionLines([
        content.slice(0, ta.selectionStart).split('\n').length,
        content.slice(0, ta.selectionEnd).split('\n').length,
      ]);
      // Position floating button near end of selection using textarea geometry
      // The rect is client px; padding, line height and scrollTop are CSS px.
      const sc = rectToCssScale();
      const cr = ta.getBoundingClientRect();
      const rect = { top: cr.top * sc, bottom: cr.bottom * sc, left: cr.left * sc, right: cr.right * sc, width: cr.width * sc };
      const endLine = content.slice(0, ta.selectionEnd).split('\n').length;
      const startLine = content.slice(0, ta.selectionStart).split('\n').length;
      const textTop = rect.top + layout.paddingTop - ta.scrollTop;
      const top = textTop + lineTop(layout, endLine) + lineBoxHeight(layout, endLine);
      const selTop = textTop + lineTop(layout, startLine);
      const left = rect.left + Math.min(rect.width * 0.4, 200); // 40% of width, max 200px
      const shownTop = Math.max(rect.top + 8, Math.min(top, rect.bottom - 40));
      setSelectionPopoverPos({
        top: shownTop,
        left: Math.min(left, rect.right - 100),
        selTop,
        selBottom: top,
      });
    } else if (!showSelectionComment) {
      // Only clear selection state when the comment popover is NOT active.
      // Clicking the Comment button causes WebKit to collapse the textarea selection,
      // which would clear selectionText and prevent the popover from ever mounting.
      setSelectionText('');
      setSelectionPopoverPos(null);
      setShowSelectionComment(false);
    }
  }, [content, showSelectionComment, layout]);

  // Scroll textarea so the current search match is visible.
  // Does NOT steal focus — the search input keeps focus so user can
  // press Enter repeatedly to navigate matches.
  const scrollToMatch = useCallback((matchIndex: number) => {
    const found = foundInLong[matchIndex];
    if (found) inLongTextOnce((it) => it.showPlace(found[0], 1 / 3));
    if (!textareaRef.current || searchMatches.length === 0) return;
    if (!searchMatches[matchIndex]) return;
    const ta = textareaRef.current;
    // About a third from the top. The mark itself says where the match is: the overlay
    // is laid out like the text, so a match deep in a wrapped line is found too.
    ta.scrollTop = Math.max(0, (currentMatchRef.current?.offsetTop ?? 0) - ta.clientHeight / 3);
  }, [searchMatches, foundInLong, inLongTextOnce]);

  // When currentMatchIndex changes, scroll the viewport to that match.
  // Separated from the state setter to avoid side effects inside updaters.
  useEffect(() => {
    if (showSearch && matchCount > 0) {
      scrollToMatch(currentMatchIndex);
    }
  }, [currentMatchIndex, showSearch, matchCount, scrollToMatch]);

  const handleSearchNext = useCallback(() => {
    if (matchCount === 0) return;
    setCurrentMatchIndex((prev) => (prev + 1) % matchCount);
  }, [matchCount]);

  const handleSearchPrevious = useCallback(() => {
    if (matchCount === 0) return;
    setCurrentMatchIndex((prev) => (prev - 1 + matchCount) % matchCount);
  }, [matchCount]);

  // A selection in the text of a long file: what the textarea's handleSelect does for a short one.
  const handleLongSelect = useCallback((start: number, end: number, text: string, lines: [number, number]) => {
    if (text) {
      lastSelectionRef.current = { kind: 'source', start, end };
      setSelectionText(text);
      setSelectionLines(lines);
      const frame = rootRef.current?.getBoundingClientRect();
      const at = longTextRef.current?.rectOf(start, end);
      if (!at || !frame) return;
      const sc = rectToCssScale();
      setSelectionPopoverPos({
        top: Math.max(frame.top * sc + 8, Math.min(at.bottom, frame.bottom * sc - 40)),
        left: Math.min(frame.left * sc + Math.min(frame.width * sc * 0.4, 200), frame.right * sc - 100), selTop: at.top, selBottom: at.bottom,
      });
    } else if (!showSelectionComment) {
      setSelectionText('');
      setSelectionPopoverPos(null);
    }
  }, [showSelectionComment]);
  const { getCommentForLine, isCommentApplied, activePopoverLine } = review;
  const lineMark = useMemo(() => (longText && review.isReviewMode ? (line: number): LineMark => {
    const comment = getCommentForLine(line);
    const done = !!comment && isCommentApplied(comment);
    return {
      tone: activePopoverLine === line ? 'open' : done ? 'done' : comment ? 'said' : 'none',
      title: comment ? t(done ? 'ui.ReviewModeGutter.applied' : 'ui.ReviewModeGutter.comment', { text: comment.text }) : t('ui.ReviewModeGutter.addComment', { line }),
      label: t(comment ? 'ui.ReviewModeGutter.editComment' : 'ui.ReviewModeGutter.addComment', { line }),
    };
  } : null), [longText, review.isReviewMode, getCommentForLine, isCommentApplied, activePopoverLine, t]);
  const besideLine = longText && activePopoverLine !== null ? longTextRef.current?.besideLine(activePopoverLine) ?? null : null;

  // File actions of the floating bar.
  const reviewBtn = noChat ? null : (
    <button
      onClick={() => {
        // The review gutter lives in the editable view (round 2, G2): turning Review
        // on from a preview switches there, so the click visibly does something.
        if (!review.isReviewMode) setPreviewOn(false);
        review.toggleReviewMode();
      }}
      className={clsx(
        toolBtn, 'transition-colors',
        review.isReviewMode
          ? 'bg-amber-500/20 text-amber-600 dark:text-amber-400 font-medium'
          : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)]'
      )}
      data-testid="review-mode-toggle"
      title={review.isReviewMode ? t('ui.FileEditorCore.exitReviewModeTitle') : t('ui.FileEditorCore.reviewModeTitle')}
    >
      <span className="material-symbols-outlined icon-sm">rate_review</span>
    </button>
  );
  const openExternalBtn = (() => {
    const ext = fileName.split('.').pop()?.toLowerCase() ?? '';
    const browserRenderable = ['html', 'htm', 'svg'];
    const externalRenderable = ['html', 'htm', 'pdf', 'svg', 'xml'];
    if (!externalRenderable.includes(ext)) return null;
    const useBrowser = browserRenderable.includes(ext);
    return (
      <button
        onClick={async () => {
          const absolutePath = getAbsolutePath();
          try {
            // html/svg open in the default browser through their default app; a file://
            // URL is not an external link (openExternal refuses it)
            await openInSystemApp(absolutePath);
          } catch {
            // Fallback: copy the path so the user can paste it (toast on failure)
            await copyPathNow(absolutePath);
          }
        }}
        className={clsx(toolBtn, 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)] transition-colors')}
        data-testid="open-in-browser-btn"
        title={useBrowser ? t('ui.FileEditorCore.openInBrowser') : t('ui.FileEditorCore.openWithSystemApp')}
      >
        <span className="material-symbols-outlined icon-sm">open_in_browser</span>
      </button>
    );
  })();
  const reloadBtn = (
    <button
      onClick={async () => {
        // Guard unsaved edits, mirroring the SSE + visibility auto-refresh paths:
        // the warning opens in RELOAD mode, so its confirm reloads from disk.
        if (hasUnsavedEditsRef.current) {
          setUnsavedAsk('reload');
          setShowUnsavedWarning(true);
          return;
        }
        await doReload();
      }}
      className={clsx(toolBtn, 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)] transition-colors')}
      title={t('ui.FileEditorCore.reloadFromDisk')}
      data-testid="file-editor-reload"
    >
      <span className="material-symbols-outlined icon-sm">refresh</span>
    </button>
  );

  // ── Panel bar (Super Canvas, docs/design/super-canvas.md commit 3) ──
  // The panel has no header or footer: the controls FLOAT over the bottom of the
  // content — a raised group on the left (one Preview / Source / Changes control,
  // Review, Open, Send out) and Save on the right, shown only while there are unsaved
  // edits. Every scroll layer of the content gets the same `floatPad` bottom padding
  // (textarea, highlight and search overlays, previews, diff), so the last lines
  // scroll clear of the bar and the synced layers keep one scroll height. The
  // gutter needs none: it positions from scrollTop. Reload is in the group (the
  // editor also reloads on an agent write, on window focus and when the window is
  // shown again; an edit made elsewhere can still need it). Copy path and attach are in
  // the send-out menu (file-viewer/SendOut). No Close (the list is the selector).
  // In a narrow Canvas the bar is two rows high: the space follows it.
  const [barHeight, setBarHeight] = useState(0);
  const barRef = useCallback((bar: HTMLDivElement | null) => {
    if (!bar || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(() => setBarHeight(bar.offsetHeight));
    ro.observe(bar);
    return () => ro.disconnect();
  }, []);
  const floatPad = { paddingBottom: Math.max(PANEL_FLOAT_PAD, barHeight + 10) };
  const hasPreview = !!previewKind;
  const view: 'preview' | 'source' | 'changes' = showDiff ? 'changes' : previewOn ? 'preview' : 'source';
  // What the user actually sees: a preview too large to draw shows the raw source.
  const shownView: CanvasFileView = showDiff ? 'changes'
    : previewOn && previewKind && canDrawPreview(previewKind, direct.shown) ? 'preview' : 'edit';
  const reviewOn = review.isReviewMode;
  useEffect(() => {
    onViewChange?.({ path: filePath, view: shownView, review: reviewOn });
  }, [onViewChange, filePath, shownView, reviewOn]);
  // In the preview "Changes" is what the last turn changed, while there is that to see; in Edit
  // it stays the comparison with the original. A text without a drawn preview has the one view
  // for both.
  const offered = round.count > 0 && (onPreview ? previewOn && !showDiff : true);
  const changesOff = (!isDirty || !!baselinePending) && !showDiff && !offered;
  const pickView = (v: 'preview' | 'source' | 'changes') => {
    if (v === 'changes') {
      if (offered) round.open();
      if (!changesOff && !(offered && onPreview)) setShowDiff(true);
      return;
    }
    round.close();
    setShowDiff(false);
    if (hasPreview) setPreviewOn(v === 'preview');
  };
  const views = [
    ...(hasPreview ? [['preview', t('ui.FileEditorCore.preview'), 'visibility'] as const] : []),
    ['source', t('common.button.edit'), 'edit'] as const,
    ['changes', offered ? t('ui.CanvasReview.changesN', { count: round.count }) : t('ui.FileEditorCore.changes'), 'difference'] as const,
  ];
  const picked = round.on ? 'changes' : view;
  const panelBar = (
    <div
      ref={barRef}
      className="canvas-bar editor-float-ink absolute inset-x-0 bottom-0 z-[3] pointer-events-none"
      data-testid="editor-panel-bar"
    >
    <div className="canvas-bar-row px-2.5 pb-2.5">
      <div className="editor-float-group pointer-events-auto" role="toolbar" aria-label={t('ui.FileEditorCore.fileViewAndActions')}>
        {given && (
          <>
            <span className="h-6 px-2 rounded-md text-[11.5px] flex items-center editor-view-on" data-testid="given-read-only">{t('ui.WhatSwarmSees.readOnly')}</span>
            <PreviewOutline on={inPreview && shown} busy={false} under={showSearch ? FIND_BAR : undefined} text={direct.shown} long={longRef} read={longRead} viewRef={previewRef} className={toolBtn} />
          </>
        )}
        {!over && !given && <><div role="radiogroup" aria-label={t('ui.FileEditorCore.view')} className="flex items-center gap-px">
          {views.map(([id, label, icon]) => (
            <button
              key={id}
              {...(id === 'changes' && SHOWS_CHANGES)}
              type="button"
              role="radio"
              aria-checked={picked === id}
              disabled={id === 'changes' && changesOff}
              onClick={() => pickView(id)}
              data-testid={`editor-view-${id}`}
              title={id === 'changes'
                ? offered ? t('ui.CanvasReview.changesTitle') : round.count > 0 && onPreview && !showDiff ? t('ui.CanvasReview.inPreview') : (baselinePending && !showDiff ? t('ui.FileEditorCore.loadingCommitted') : changesOff ? t('ui.FileEditorCore.noChanges') : t('ui.FileEditorCore.showChangesTitle'))
                : label}
              className={clsx(
                'h-6 px-2 rounded-md text-[11.5px] transition-colors',
                picked === id
                  ? 'editor-view-on'
                  : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)]',
                id === 'changes' && changesOff && 'opacity-40 cursor-not-allowed hover:text-[var(--color-text-muted)]',
              )}
            >
              <span className="canvas-bar-word">{label}</span>
              <span className="material-symbols-outlined icon-sm canvas-bar-glyph" data-glyph={icon} aria-hidden="true" />
              {id === 'changes' && offered && <span className="canvas-bar-glyph-num" aria-hidden="true">{round.count}</span>}
            </button>
          ))}
        </div>
        {(round.on || roundInLines) && (
          <ChangesStep at={round.at} count={round.count} onStep={round.step}
            onClose={round.close} />
        )}
        <span className="w-px h-4 bg-[var(--color-border)] mx-0.5 shrink-0" aria-hidden="true" />
        <PreviewOutline key={filePath} on={inPreview && shown} busy={boxOpen} under={showSearch ? FIND_BAR : undefined} text={direct.shown} long={longRef} read={longRead} viewRef={previewRef} className={toolBtn} />
        {reloadBtn}
        {reviewBtn}
        {openExternalBtn}</>}
        {bar}
        {!over && !given && <SendOut filePath={filePath} fileName={fileName} unsaved={hasUnsavedEdits} />}
        {showDiff && !over && review.comments.length === 0 && (
          <span className="px-1.5 text-[11px] text-[var(--color-text-muted)] whitespace-nowrap" data-testid="diff-comment-hint">
            {t('ui.FileEditorCore.clickLineToComment')}
          </span>
        )}
      </div>
      <span className="canvas-bar-space" />
      {commentList ? !noChat && (
        <SessionCommentsTray className="canvas-bar-comments editor-float-group pointer-events-auto" />
      ) : review.comments.length > 0 && (
        <div className="editor-float-group pointer-events-auto">{reviewTray}</div>
      )}
      {hasUnsavedEdits && !readonly && (
        <Button
          variant="primary"
          size="sm"
          onClick={handleSave}
          isLoading={isSaving}
          disabled={showDiff}
          title={showDiff ? t('ui.FileEditorCore.backToSave') : t('ui.FileEditorCore.saveShortcut')}
          className="pointer-events-auto shadow-[0_2px_8px_rgba(0,0,0,0.18)]"
          data-testid="file-editor-save"
        >
          {t('common.button.save')}
        </Button>
      )}
    </div>
    </div>
  );

  const cancelLineComment = () => { review.setActivePopoverLine(null); review.setEditingCommentId(null); };
  // How many lines a reload changed: seen (✓), or to be changed again (Redo)
  const changedBar = highlightedLines.size > 0 && (
    <div className="absolute top-2 right-2 z-[2] flex items-center gap-1 px-2 py-1 rounded-lg bg-green-500/15 border border-green-500/30 backdrop-blur-sm">
      <span className="text-xs text-green-600 dark:text-green-400 font-medium">
        {t('ui.FileEditorCore.linesChanged', { count: highlightedLines.size })}
      </span>
      <button
        onClick={() => setHighlightedLines(new Set())}
        className="btn-sm btn-success dark:text-green-300 transition-colors"
        title={t('ui.FileEditorCore.dismissHighlights')}
      >
        ✓
      </button>
      <button
        onClick={() => {
          // Redo: pre-select the changed text and open comment
          const lines = content.split('\n');
          const changedText = [...highlightedLines]
            .sort((a, b) => a - b)
            .map(n => lines[n - 1] ?? '')
            .join('\n');
          if (!changedText.trim()) return; // Guard: no empty selection → stuck UI
          const changed = [...highlightedLines].sort((a, b) => a - b);
          setSelectionText(changedText);
          setSelectionLines([changed[0], changed[changed.length - 1]]);
          lastSelectionRef.current = null; // nothing selected on screen to mark
          setShowSelectionComment(true);
          const rootRect = rootRef.current?.getBoundingClientRect();
          const sc = rectToCssScale();
          const top = (rootRect?.top ?? 0) * sc + 50;
          setSelectionPopoverPos({ top, left: (rootRect?.left ?? 0) * sc + 100, selTop: top, selBottom: top });
          setHighlightedLines(new Set());
        }}
        className="btn-sm btn-warning dark:text-amber-300 transition-colors"
        title={t('ui.FileEditorCore.requestChanges')}
      >
        ↩ {t('ui.FileEditorCore.redo')}
      </button>
    </div>
  );

  return (
    <>
      <div
        ref={rootRef}
        tabIndex={-1}
        // the Canvas content card is the frame; no second card inside it
        className="relative bg-[var(--color-card)] flex flex-col h-full w-full overflow-hidden outline-none"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={handleRootKeyDown}
        data-testid="file-editor-core"
      >
        {/* Selection toolbar + comment popover (round 2, G3/G4) — one for the source
            view and the markdown preview. */}
        {shown && !noChat && selectionText && selectionPopoverPos && !showSelectionComment && (
          <SelectionToolbar
            boxRef={toolbarRef}
            top={selectionPopoverPos.top}
            left={selectionPopoverPos.left}
            onComment={() => { direct.drop(); commentOpenScrollRef.current = textareaRef.current?.scrollTop ?? 0; setCommentMark(lastSelectionRef.current); setShowSelectionComment(true); }}
            onEdit={direct.canEdit ? direct.editPicked : undefined}
            onDelete={direct.canDelete ? direct.deletePicked : undefined}
            onAttach={handleAttachSelection}
          />
        )}
        {showSelectionComment && selectionText && selectionPopoverPos && (
          <SelectionCommentPopover
            getTarget={getSelectionTarget}
            quote={selectionText}
            onAdd={handleAddSelectionComment}
            onSendNow={handleSelectionSendNow}
            onCancel={() => { setShowSelectionComment(false); setSelectionPopoverPos(null); }}
          />
        )}

        {/* Readonly banner */}
        {readonly && !given && (
          <div
            className="flex items-center gap-2 px-4 py-2 text-xs border-b border-[var(--color-border)] bg-amber-500/10 text-amber-700 dark:text-amber-300 shrink-0"
            data-testid="readonly-banner"
          >
            <span>{t('ui.FileEditorCore.readonlyBanner')}</span>
          </div>
        )}

        {/* Editor area */}
        <div className="flex-1 relative isolate overflow-hidden flex" inert={!!over}>
          {showSearch && (
            <SearchBar
              searchQuery={wide ? wide.typed : searchQuery}
              onSearchChange={wide ? wide.onType : (q) => { setSearchQuery(q); setCurrentMatchIndex(0); }}
              currentMatch={wide ? (wide.here ? wide.before + find.at : -1) : inPreview ? find.at : currentMatchIndex}
              totalMatches={wide ? wide.total : inPreview ? find.total : matchCount}
              reading={!!longDoc && !longDoc.done}
              quiet={!!wide}
              onNext={inPreview ? () => stepFind(1) : handleSearchNext}
              onPrevious={inPreview ? () => stepFind(-1) : handleSearchPrevious}
              onClose={handleSearchClose}
              inputRef={searchInputRef}
            />
          )}

          {showDiff ? (
            <div className="flex-1 relative overflow-hidden">
              <DiffView
                lines={diffLines}
                activePopoverIndex={activeDiffPopoverIndex}
                onLineClick={handleDiffLineClick}
                onAddComment={handleDiffAddComment}
                onUpdateComment={review.updateComment}
                onRemoveComment={review.removeComment}
                onCancelPopover={handleDiffCancelPopover}
                getCommentForDiffIndex={getCommentForDiffIndex}
                editingComment={editingDiffComment}
                bottomPad={floatPad.paddingBottom}
                round={roundInLines ? {
                  at: roundRows[round.at] ?? null, moves: round.moves, ends: new Map(roundRows.map(([, end], k) => [end, k])), takeBack: takeBackChange,
                } : null}
              />
            </div>
          ) : previewOn && previewKind ? (
            // the text that is drawn: a reload under an open box must not take the box away
            canDrawPreview(previewKind, direct.shown) ? (
              <div
                ref={previewRef}
                // (a path or an id with no place to break in it breaks at the column's edge)
                className="flex-1 relative overflow-auto break-words p-6 bg-[var(--color-card)]"
                // (words found in the first lines would lie under the bar the search brings with it)
                style={{ ...floatPad, scrollPaddingBottom: FLOATS, ...(wide && { paddingTop: FIND_BAR }) }}
                onMouseUp={handlePreviewSelect}
                onKeyUp={handlePreviewSelect}
                {...direct.view}
                data-testid={`${previewKind}-preview-box`}
              >
                <InertTextContext.Provider value={noFile}>
                <BlockEditSurface edit={direct} markdown={previewKind === 'markdown'}
                  changes={round.on && round.changes ? { of: round.changes, at: round.at, takeBack: takeBackChange } : null}>
                  {longDoc ? (
                    <LongMarkdown doc={longDoc} read={longRead} viewRef={previewRef} handle={longRef}
                      basePath={filePath.includes('/') ? filePath.replace(/\/[^/]*$/, '') : ''}
                      changes={round.on && round.changes ? { of: round.changes, at: round.at, takeBack: takeBackChange } : null}
                      keep={commentMark?.kind === 'preview' ? selectionLines : null} beside={given?.beside} />
                  ) : (
                  <PreviewBody
                    kind={previewKind}
                    content={direct.shown}
                    basePath={filePath.includes('/') ? filePath.replace(/\/[^/]*$/, '') : ''}
                  />
                  )}
                </BlockEditSurface>
                </InertTextContext.Provider>
              </div>
            ) : (
              // Drawing it would hold up the page (filePreviews says at which size): its source,
              // with a line that says so. The default never lands here, it starts in Edit.
              <div className="flex-1 flex flex-col overflow-hidden bg-[var(--color-card)]" data-testid="large-preview-fallback">
                <div className="flex items-center gap-2 px-4 py-2 text-xs border-b border-[var(--color-border)] bg-amber-500/10 text-amber-700 dark:text-amber-300 shrink-0">
                  <span className="material-symbols-outlined icon-xs">info</span>
                  <span>{t('ui.FileEditorCore.largePreviewNotice')}</span>
                </div>
                <div className="flex-1 relative">
                  <Suspense fallback={null}>
                    <LongTextEditor handle={setLongText} value={content} readOnly label={fileName} bottomPad={floatPad?.paddingBottom} onSelect={handleLongSelect} />
                  </Suspense>
                </div>
              </div>
            )
          ) : longText ? (
            <div className="flex-1 relative overflow-hidden" data-testid="long-text-box">
              <Suspense fallback={<div className="p-4 text-sm text-[var(--color-text-muted)]" role="status">{t('common.loading')}</div>}>
                <LongTextEditor
                  handle={setLongText}
                  value={content}
                  language={language}
                  readOnly={readonly || review.isReviewMode}
                  label={fileName}
                  bottomPad={floatPad?.paddingBottom}
                  marks={longMarks}
                  lineMark={lineMark}
                  onLine={handleReviewLineClick}
                  onChange={(text) => { typedRef.current = text; endRoundRef.current?.(); setContent(text); }}
                  onSelect={handleLongSelect}
                />
              </Suspense>
              {changedBar}
              {besideLine && activePopoverLine !== null && (
                <LineCommentBox
                  key={activePopoverLine}
                  line={activePopoverLine}
                  lineText={contentLinesForReview[activePopoverLine - 1] ?? ''}
                  comments={review.comments}
                  editingCommentId={review.editingCommentId}
                  getCommentForLine={getCommentForLine}
                  onAddComment={review.addComment}
                  onUpdateComment={review.updateComment}
                  onRemoveComment={review.removeComment}
                  onCancelPopover={cancelLineComment}
                  onSendSingle={handleGutterSendNow}
                  topOffset={besideLine.top}
                  lineHeight={besideLine.height}
                  anchorRef={{ current: besideLine.anchor }}
                />
              )}
            </div>
          ) : (
            <>
              {review.isReviewMode ? (
                <ReviewModeGutter
                  layout={layout}
                  scrollTop={scrollTop}
                  viewportHeight={viewportHeight}
                  comments={review.comments}
                  activePopoverLine={review.activePopoverLine}
                  editingCommentId={review.editingCommentId}
                  onLineClick={handleReviewLineClick}
                  onAddComment={review.addComment}
                  onUpdateComment={review.updateComment}
                  onRemoveComment={review.removeComment}
                  onCancelPopover={cancelLineComment}
                  getCommentForLine={review.getCommentForLine}
                  onSendSingle={handleGutterSendNow}
                  isCommentApplied={review.isCommentApplied}
                  getLineText={(n) => contentLinesForReview[n - 1] ?? ''}
                />
              ) : (
                <LineGutter
                  layout={layout}
                  scrollTop={scrollTop}
                  activeLineNumber={activeLineNumber}
                  viewportHeight={viewportHeight}
                />
              )}
              <div className="flex-1 relative overflow-hidden">
                <pre
                  ref={highlightRef}
                  data-testid="editor-highlight-layer"
                  className={clsx(
                    'absolute inset-0 m-0 p-4 overflow-y-scroll overflow-x-hidden',
                    'font-mono text-sm leading-6 whitespace-pre-wrap break-words',
                    'pointer-events-none',
                    'bg-[var(--color-card)]',
                  )}
                  style={{ tabSize: 4, ...floatPad }}
                  aria-hidden="true"
                />
                {/* Diff highlight overlay — shows green border on changed lines after
                    reload. Not when the text was typed past the limit: this is one more node
                    with all of it. (A long file's are drawn by longText.) */}
                {!largeContent && highlightedLines.size > 0 && (
                  <>
                    <pre
                      ref={overlayRef}
                      className={clsx(
                        'absolute inset-0 m-0 p-4 overflow-y-scroll overflow-x-hidden',
                        'font-mono text-sm leading-6 whitespace-pre-wrap break-words',
                        'pointer-events-none z-[1]',
                      )}
                      style={OVERLAY_STYLE}
                      aria-hidden="true"
                    >
                      {changedLineSegments(content, highlightedLines).map((seg, i) => (
                        seg.changed ? (
                          <div key={i} className="shadow-[inset_3px_0_0_var(--color-git-added)] bg-green-500/10 transition-opacity duration-1000" data-testid="changed-line">
                            <span className="invisible">{seg.text || ' '}</span>
                            {'\n'}
                          </div>
                        ) : (
                          // A run of unchanged lines: one text node, laid out (and
                          // wrapped) exactly like the textarea, so the marks below it
                          // land on the right rows without one node per line.
                          <span key={i} className="invisible">{seg.text}{'\n'}</span>
                        )
                      ))}
                    </pre>
                    {changedBar}
                  </>
                )}
                {/* Search highlight overlay */}
                {showSearch && searchMatches.length > 0 && (
                  <pre
                    ref={overlayRef}
                    className={clsx(
                      'absolute inset-0 m-0 p-4 overflow-y-scroll overflow-x-hidden',
                      'font-mono text-sm leading-6 whitespace-pre-wrap break-words',
                      'pointer-events-none z-[1]',
                    )}
                    style={OVERLAY_STYLE}
                    aria-hidden="true"
                    data-testid="search-marks"
                  >
                    {matchParts(content, searchMatches).map((part, i) => (part.match === undefined ? (
                      <span key={i} className="invisible">{part.text}</span>
                    ) : (
                      <mark
                        key={i}
                        ref={part.match === currentMatchIndex ? currentMatchRef : undefined}
                        className={part.match === currentMatchIndex
                          ? 'bg-[var(--color-warning)] text-[var(--find-ink)] rounded-sm'
                          : 'bg-[var(--color-warning)]/30 text-transparent rounded-sm'
                        }
                        data-testid={part.match === currentMatchIndex ? 'current-search-match' : undefined}
                      >
                        {part.text}
                      </mark>
                    )))}
                  </pre>
                )}
                {/* Selection-under-comment overlay: same box and typography as the
                    textarea, text invisible, only the selected span painted. Skipped
                    on large files, like the search overlay (no full-content node). */}
                {commentMark?.kind === 'source' && !largeContent && commentMark.end > commentMark.start && (
                  <pre
                    ref={overlayRef}
                    className={clsx(
                      'absolute inset-0 m-0 p-4 overflow-y-scroll overflow-x-hidden',
                      'font-mono text-sm leading-6 whitespace-pre-wrap break-words',
                      'pointer-events-none z-[1]',
                    )}
                    style={OVERLAY_STYLE}
                    aria-hidden="true"
                    data-testid="comment-selection-mark"
                  >
                    <span className="invisible">{content.slice(0, commentMark.start)}</span>
                    <mark className="bg-[var(--color-primary)]/25 text-transparent rounded-sm">
                      {content.slice(commentMark.start, commentMark.end)}
                    </mark>
                  </pre>
                )}
                <textarea
                  ref={textareaRef}
                  value={content}
                  onChange={(e) => { if (!readonly && !review.isReviewMode) { typedRef.current = e.target.value; endRoundRef.current?.(); setContent(e.target.value); } }}
                  onScroll={handleScroll}
                  onSelect={handleSelect}
                  onClick={handleSelect}
                  onKeyUp={handleSelect}
                  readOnly={readonly || review.isReviewMode}
                  className={clsx(
                    'absolute inset-0 m-0 p-4 resize-none appearance-none',
                    'font-mono text-sm leading-6 whitespace-pre-wrap break-words',
                    'bg-transparent caret-[var(--color-text)]',
                    // Small files: transparent (the highlight <pre> paints colored
                    // text underneath). Large files: the <pre> is empty (freeze
                    // guard), so the textarea itself must show the text.
                    largeContent ? 'text-[var(--color-text)]' : 'text-transparent',
                    'border-none outline-none',
                    'overflow-y-scroll overflow-x-hidden',
                    readonly && 'cursor-default'
                  )}
                  style={{ tabSize: 4, ...floatPad }}
                  spellCheck={false}
                  autoCapitalize="off"
                  autoCorrect="off"
                  data-testid="file-editor-textarea"
                />

              </div>
            </>
          )}
        </div>

        {over && <div className="absolute inset-0 z-[1]" data-testid="editor-over">{over}</div>}
        <BlockEditBar {...direct.bar} />
        {panelBar}

      </div>

      {showUnsavedWarning && (
        <SaveQuestion
          about={unsavedAsk}
          fileName={fileName}
          dialogRef={unsavedRef}
          onContinue={handleContinueEditing}
          onOverwrite={handleOverwrite}
          onDiscard={unsavedAsk === 'close' ? handleDiscardChanges : handleDiscardAndReload}
        />
      )}
    </>
  );
}
