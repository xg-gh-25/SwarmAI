/**
 * FileEditorCore — The shared editor surface used by both FileEditorModal
 * (fullscreen overlay) and FileEditorPanel (side panel).
 *
 * Extracted from FileEditorModal to enable dual-mount without duplicating
 * editor logic. Owns all editing state: content, syntax highlighting,
 * search, diff view, markdown preview, unsaved-changes guard.
 *
 * Key exports:
 * - `FileEditorCore`      — Main component (default export)
 * - `FileEditorCoreProps`  — Public prop interface
 *
 * Sub-components (module-private, carried over from FileEditorModal):
 * - `BreadcrumbBar`  — Breadcrumb path display
 * - `LineGutter`     — Synchronized line-number gutter
 * - `DiffView`       — Inline diff renderer
 * - `SearchBar`      — Floating Cmd+F search bar
 */

import { useState, useEffect, useLayoutEffect, useRef, useCallback, useMemo, useDeferredValue, useContext, type ReactNode } from 'react';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
import { useHighlighter } from '../../utils/lazyLibs';
import Button from './Button';
import type { GitStatus } from '../../types';
import type { FileTreeItem } from '../workspace-explorer/FileTreeNode';
import { gitStatusBadge } from '../../utils/fileUtils';
import { FileTypeIcon } from './FileTypeIcon';
import { computeLineDiff } from '../../utils/lineDiff';
import type { DiffLine } from '../../utils/lineDiff';
import { DiffRow, diffGutterWidth } from './DiffRow';
import api from '../../services/api';
import { useDialogLayer, useEscape } from '../../hooks/useLayer';
import { CopyPathButton, copyPathNow } from './CopyPathButton';
import { previewKindOf, canDrawPreview, PreviewBody } from './filePreviews';
import { FLOATS, useBlockEdit } from './blockEdit/useBlockEdit';
import { BlockEditSurface } from './blockEdit/BlockEditSurface';
import { BlockEditBar } from './blockEdit/BlockEditBar';
import { PreviewOutline } from './previewFind/PreviewOutline';
import { FIND_BAR, usePreviewFind } from './previewFind/usePreviewFind';
import { textPieces } from './previewFind/previewText';
import { highlightRegistry } from './highlightRegistry';
import { ChangesStep, SHOWS_CHANGES, TakeBackButton } from './changes/ChangeParts';
import { linesNear, takeBack } from './changes/textChanges';
import { useTextRound } from './changes/useTextRound';
import { openInSystemApp } from '../../utils/openExternal';
import { isMac } from '../../utils/platform';
import { subscribeFileChanged } from '../../hooks/fileChangedBroker';
import { detectLanguage, isDirtyState, findAllMatches } from './FileEditorModal';
import type { SearchMatch } from './FileEditorModal';
import { useReviewMode } from '../../hooks/useReviewMode';
import type { DiffContext, ReviewComment } from '../../hooks/useReviewMode';
import { quoted } from '../../utils/reviewMessage';
import { lineBoxHeight, lineTop, textHeight, useLineLayout, type LineLayout } from './lineLayout';
import ReviewModeGutter from './ReviewModeGutter';
import ReviewCommentsTray from './ReviewCommentsTray';
import SessionCommentsTray, { useSayOutcome, useSendComments } from './SessionCommentsTray';
import SelectionToolbar from './SelectionToolbar';
import {
  computeGutterWindow,
  GUTTER_VIRTUALIZE_MIN_LINES,
} from './gutterVirtualization';
import { CanvasShown } from '../file-viewer/CanvasBeside';
import { SendOut } from '../file-viewer/SendOut';
import { CanvasChat, useCommentSession } from '../file-viewer/canvasChat';
import { SaveConflict } from './saveConflict';
import CommentPopover, { CommentBox, type PopoverTarget } from './CommentPopover';
import { dispatchInjectChatInput, type InjectOutcome } from '../../pages/chat/injectChatInput';
import { ToastContext } from '../../contexts/ToastContext';
import { rectToCssScale, layoutViewportWidth } from '../../utils/layoutViewport';

// HIGHLIGHT_MAX_CHARS / shouldProcessSync live in ./editorLimits (shared with the
// preview table, ./filePreviews, which FileEditorCore imports — no import cycle).
export { HIGHLIGHT_MAX_CHARS, shouldProcessSync } from './editorLimits';
import { shouldProcessSync } from './editorLimits';
import type { CanvasFileViewReport, CanvasFileView } from '../../utils/uiContext';

/**
 * Debounce (ms) for the syntax-highlight overlay. hljs.highlight runs over the
 * full file synchronously; without a debounce it re-ran on every keystroke,
 * causing typing lag on medium files (40-99K chars, under the freeze ceiling).
 * 150ms is below the "done typing" perception threshold — the colored overlay
 * settles a beat after you pause; the textarea text/caret is never delayed.
 */
export const HIGHLIGHT_DEBOUNCE_MS = 150;

/** Panel only: bottom padding of every content scroll layer, so the last lines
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

export interface FileEditorCoreProps {
  filePath: string;
  fileName: string;
  workspaceId: string;
  initialContent?: string;
  /** Rejects with `SaveConflict` when the file on disk is not the one being edited;
   *  `overwrite` then writes over exactly the version that was found there. */
  onSave: (content: string, opts?: { overwrite?: boolean }) => Promise<void>;
  /** The editor took the text on disk (a reload): that text and its revision, which the
   *  next save is checked against. */
  onDiskRead?: (content: string, revision: string | undefined) => void;
  onClose: () => void;
  gitStatus?: GitStatus;
  onAttachToChat?: (item: FileTreeItem) => void;
  /** No chat belongs to this view (a file beside a page): no comments, no review, no quote. */
  noChat?: boolean;
  isAttached?: boolean;
  readonly?: boolean;
  committedContent?: string;
  /** The committed baseline is still loading (FileViewer renders the content first
   *  and passes `committedContent` when it lands). Changes stays off until then. */
  baselinePending?: boolean;
  /**
   * When true, the editor opens with the diff view already shown (instead of
   * the default edit view). Used by the Radar ✍ Changes section so clicking a
   * changed file lands directly on its diff. Honored both on mount AND on the
   * file-switch reset effect (see below) — a prop-only useState init would be
   * clobbered by that effect, so the effect reads this too.
   */
  initialShowDiff?: boolean;
  /** 'panel' keeps editor open after save; 'modal' closes after save. */
  variant: 'panel' | 'modal';
  /** Toggle between panel ↔ modal mode. */
  onToggleMode?: () => void;
  /** Called after save when diff is non-empty (L2 auto-diff).
   *  Second arg is the fileName captured at save time to avoid stale closures. */
  onSaveWithDiff?: (diffSummary: string, fileName?: string) => void;
  /** Called on every content change so parent can track live edits.
   *  Used to preserve content across panel ↔ modal mode switches. */
  onContentChange?: (content: string) => void;
  /** Reports whether the editor holds unsaved edits: its content differs from its
   *  saved baseline. The editor is the one authority on this, because only it knows
   *  that baseline — a save or a reload from disk moves it, and a reload is not an
   *  edit (a parent comparing against its own copy from open time would call it one). */
  onDirtyChange?: (dirty: boolean) => void;
  /** Imperative close trigger from a parent-owned header (run_f49d3ff3 R2). When this
   *  counter INCREASES, FileEditorCore runs its OWN guarded close (handleCloseAttempt),
   *  so the unsaved-changes dialog is reused (not reimplemented). Used by FileViewer's
   *  unified file-chrome header in panel variant, where FileEditorCore's own filename+
   *  close chrome is suppressed. Undefined/0 = no external close (mount baseline). */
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
}

/* ------------------------------------------------------------------ */
/*  BreadcrumbBar                                                       */
/* ------------------------------------------------------------------ */

function BreadcrumbBar({ filePath }: { filePath: string }) {
  const segments = filePath.split('/').filter(Boolean);
  return (
    <div
      className="flex items-center gap-1 text-xs min-w-0 overflow-hidden"
      style={{ direction: 'rtl' }}
      title={filePath}
    >
      <span style={{ direction: 'ltr', whiteSpace: 'nowrap' }} className="flex items-center gap-1">
        {segments.map((seg, i) => {
          const isLast = i === segments.length - 1;
          return (
            <span key={i} className="flex items-center gap-1 shrink-0">
              {i > 0 && (
                <span className="text-[var(--color-text-muted)]">&rsaquo;</span>
              )}
              <span
                className={isLast
                  ? 'font-semibold text-[var(--color-text)]'
                  : 'text-[var(--color-text-muted)]'
                }
              >
                {seg}
              </span>
            </span>
          );
        })}
      </span>
    </div>
  );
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
      className="shrink-0 select-none border-r border-[var(--color-border)] bg-[var(--color-background)] overflow-hidden"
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
    const row = from === undefined ? undefined : scrollRef.current?.children[from] as HTMLElement | undefined;
    if (row && scrollRef.current) scrollRef.current.scrollTop = Math.max(0, row.offsetTop - scrollRef.current.clientHeight / 4);
  }, [from, round?.moves]);

  // Active line for popover
  const activeLine = activePopoverIndex != null ? lines[activePopoverIndex] : null;
  // Its row as drawn: a long line wraps, so an index says nothing about where it is.
  const activeRow = activePopoverIndex != null
    ? scrollRef.current?.children[activePopoverIndex] as HTMLElement | undefined
    : undefined;

  return (
    <pre
      ref={scrollRef}
      onScroll={handleDiffScroll}
      className="absolute inset-0 m-0 overflow-auto font-mono text-sm leading-6 bg-[var(--color-background)]"
      style={bottomPad ? { paddingBottom: bottomPad } : undefined}
      data-testid="diff-view"
    >
      {lines.map((line, i) => {
        const hasComment = getCommentForDiffIndex ? !!getCommentForDiffIndex(i) : false;
        const isPopoverTarget = activePopoverIndex === i;
        const change = round?.takeBack ? round.ends.get(i) : undefined;
        return (
          <DiffRow
            key={i}
            line={line}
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
      })}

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
          topOffset={(activeRow?.offsetTop ?? 0) - diffScrollTop}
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
  onNext,
  onPrevious,
  onClose,
  disabled = false,
  inputRef,
}: {
  searchQuery: string;
  onSearchChange: (query: string) => void;
  currentMatch: number;
  totalMatches: number;
  onNext: () => void;
  onPrevious: () => void;
  onClose: () => void;
  /** True when search is unavailable (file too large for sync scan). */
  disabled?: boolean;
  inputRef: React.RefObject<HTMLInputElement | null>;
}) {
  const { t } = useTranslation();

  useEffect(() => {
    inputRef.current?.focus();
  }, [inputRef]);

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

  const matchDisplay = disabled
    ? t('ui.FileEditorCore.searchDisabled')
    : t('ui.FileEditorCore.matchCount', {
        current: totalMatches > 0 ? currentMatch + 1 : 0,
        total: totalMatches,
      });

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
        className="w-40 min-w-0 px-2 py-0.5 text-xs rounded bg-[var(--color-background)] text-[var(--color-text)] border border-[var(--color-border)] outline-none focus:border-[var(--color-primary)]"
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
  workspaceId,
  initialContent = '',
  onSave,
  onDiskRead,
  onClose,
  gitStatus,
  onAttachToChat,
  noChat,
  isAttached,
  readonly,
  committedContent,
  baselinePending,
  initialShowDiff,
  variant,
  onToggleMode,
  onSaveWithDiff,
  onContentChange,
  onDirtyChange,
  closeSignal,
  onViewChange,
  onEscape,
  turnRunning,
  behind,
  bar,
  over,
}: FileEditorCoreProps) {
  const { t } = useTranslation();
  const toast = useContext(ToastContext);
  // under an older version the editor stays as it is, and takes no keys
  const shown = useContext(CanvasShown) && !over;
  // The file's rendered preview, if it has one — the ONE table in ./filePreviews
  // (md / svg / ipynb / mermaid; canvas-file-types.md P3).
  const previewKind = previewKindOf(fileName);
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
  const refused = unsavedAsk === 'conflict' || unsavedAsk === 'gone';
  const [showDiff, setShowDiff] = useState(initialShowDiff ?? false);
  // md/svg default to PREVIEW (view), not the raw edit textarea — a user opening
  // a doc in Canvas sees rendered content first. Guards: (1) a file opened with
  // autoDiff shows the diff, so preview must NOT also be on (Gate-1 Risk 4: else
  // "Back to Edit" would land on preview, not edit) — hence `!(initialShowDiff)`;
  // (2) a huge .md defaults to edit, never preview (perf — canPreviewInitial).
  const [previewOn, setPreviewOn] = useState(canPreviewInitial && !initialShowDiff);
  const [searchOpen, setShowSearch] = useState(false);
  // Edit and the Markdown preview have a find; in another view the bar waits until they are back.
  const inPreview = previewKind === 'markdown' && previewOn && !showDiff;
  const hasFind = !showDiff && (inPreview || !previewOn);
  const showSearch = searchOpen && hasFind;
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
  const [attachFeedback, setAttachFeedback] = useState(false);
  const [scrollTop, setScrollTop] = useState(0);
  // Viewport height of the scroll area — drives the virtualized gutter's window.
  // Seeded from window.innerHeight so the FIRST paint never under-fills a tall
  // panel (Gate-2 B: a 0→fallback-1200 seed truncated the window on >1200px
  // displays for one frame). Corrected to the textarea's real clientHeight on
  // mount + scroll + resize below.
  const [viewportHeight, setViewportHeight] = useState(
    () => (typeof window !== 'undefined' ? window.innerHeight : 0),
  );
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
  useEffect(() => {
    let cancelled = false;
    api.get<{ file_path?: string; filePath?: string }>('/workspace')
      .then((resp) => {
        if (!cancelled) {
          wsRootRef.current = resp.data.file_path ?? resp.data.filePath ?? '';
        }
      })
      .catch(() => { /* workspace config unavailable — absolutePath will use relative */ });
    return () => { cancelled = true; };
  }, []);

  /** Build absolute path from cached workspace root + relative filePath.
   *  If filePath is already absolute, return it as-is. */
  const getAbsolutePath = useCallback(() => {
    if (filePath.startsWith('/')) return filePath;
    const ws = wsRootRef.current;
    return ws ? `${ws}/${filePath}` : filePath;
  }, [filePath]);

  // Panel variant (Canvas) uses a compact icon-only header — buttons drop their
  // text spans and carry the label in `title` (hover tooltip) instead, grouped by
  // vertical dividers. Stateful toggles keep their active-tint so the state signal
  // survives without text. Modal variant keeps the roomy icon+text header. `iconOnly`
  // gates the text spans; label always lives in `title` so nothing is lost.
  const iconOnly = variant === 'panel';
  // Header toolbar buttons: an icon button (icon-btn + icon-sm, index.css scale) in
  // the panel, a labelled chip in the modal. One definition for every button below.
  const toolBtn = iconOnly ? 'icon-btn' : 'flex items-center gap-1 px-2 py-1 rounded-lg text-xs';

  // The markdown preview renders from a deferred copy (C5): parsing a large document
  // or one the agent is rewriting never blocks typing, scrolling or the panel; React
  // renders the newest content as soon as it is idle. Nothing is skipped.
  const previewContent = useDeferredValue(content);
  const isDirty = isDirtyState(content, originalContent);
  const hasUnsavedEdits = isDirtyState(content, savedContent ?? initialContent);
  const language = detectLanguage(fileName);

  // ── AC2: Auto-refresh — poll file content every 3s when editor is open ──
  // Uses refs to avoid stale closures without re-creating the interval on every render.
  const contentRef = useRef(content);
  contentRef.current = content;
  const hasUnsavedEditsRef = useRef(hasUnsavedEdits);
  hasUnsavedEditsRef.current = hasUnsavedEdits;
  const onContentChangeRef = useRef(onContentChange);
  onContentChangeRef.current = onContentChange;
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
          onContentChangeRef.current?.(freshContent);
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
  }, [filePath, tookFromDisk]);

  // ── Visibility-based refetch: reload when app/tab becomes visible if >3s idle ──
  useEffect(() => {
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
          onContentChangeRef.current?.(fresh);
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
  }, [filePath, tookFromDisk]);

  // L3: Review mode — inline comments (used for both normal review and diff review). They
  // are in the chat session's one list; before the tab's first message, in the hook.
  const commentSession = useCommentSession();
  const chatTab = useContext(CanvasChat)?.tabId;
  const review = useReviewMode(content, filePath, { session: noChat ? null : commentSession, tabId: chatTab });
  const sendComments = useSendComments(commentSession, variant === 'modal');

  // Direct edits in the Markdown preview (blockEdit/useBlockEdit): which text to write is
  // decided there; the text, the save and the conflict question stay this editor's.
  const takeText = (text: string) => {
    contentRef.current = text; // `save` and a read from disk look here before the next render
    hasUnsavedEditsRef.current = isDirtyState(text, savedContent ?? initialContent);
    setContent(text);
    onContentChange?.(text);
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
  const markdownDrawn = variant === 'panel' && previewKind === 'markdown';
  const endRoundRef = useRef<(() => void) | undefined>(undefined);
  const direct = useBlockEdit({
    on: markdownDrawn && previewOn && !showDiff && !review.isReviewMode && !over,
    lines: !(markdownDrawn && canDrawPreview('markdown', content)) && !over,
    why: readonly ? 'readonly' : turnRunning ? 'running' : null,
    content, contentRef, rendered: previewContent, saved: !hasUnsavedEdits, viewRef: previewRef,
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
  const find = usePreviewFind({ on: showSearch && inPreview && shown, query: searchQuery, text: direct.shown, viewRef: previewRef });
  const { block: foundBlock } = find;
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
  const onPreview = markdownDrawn && canDrawPreview('markdown', direct.shown);
  const round = useTextRound({
    text: onPreview ? direct.shown : content,
    drawable: onPreview,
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

  // Compute diff lines — declared early because callbacks and memos below depend on it.
  // Skip on large files: computeLineDiff is an O(n) LCS that blocks the main thread.
  const diffLines = useMemo(() => {
    if (!showDiff) return [];
    if (roundInLines && round.changes) return shouldProcessSync(content.length) ? round.changes.lines : linesNear(round.changes.lines, 3);
    if (!shouldProcessSync(content.length) || !shouldProcessSync(originalContent.length)) return [];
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
  // happened is said whenever the chat may not show it: a kept draft, the full-screen
  // editor (the chat is behind it), or no chat input at all (a read-only tab), in
  // which case the caller keeps the comments.
  const sayOutcome = useSayOutcome(variant === 'modal');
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
        pendingRangesRef.current.set(added.id, mark.range);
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
    for (const [id, r] of [...ranges]) {
      const q = quotes.get(id);
      if (q === undefined || norm(r.toString()) !== norm(q)) ranges.delete(id);
    }
    const hl = highlightRegistry();
    if (!hl) return;
    if (ranges.size === 0) { hl.registry.delete(PENDING_COMMENT_HIGHLIGHT); return; }
    hl.registry.set(PENDING_COMMENT_HIGHLIGHT, new hl.Highlight(...ranges.values()));
  }, [review.comments, pendingRangesVersion, previewContent]);
  useEffect(() => () => highlightRegistry()?.registry.delete(PENDING_COMMENT_HIGHLIGHT), []);
  // Another file: its preview is a different document, so the old ranges are meaningless.
  useEffect(() => {
    pendingRangesRef.current.clear();
    setPendingRangesVersion((v) => v + 1);
  }, [filePath]);

  const reviewTray = commentSession ? (
    <SessionCommentsTray chatHidden={variant === 'modal'} />
  ) : (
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
    if (!commentSession) {
      if (handleSendReviewComment(text) === 'none') handleAddSelectionComment(text);
      return;
    }
    const added = review.addSelectionComment(selectionText, text, selectionLines);
    closeSelection();
    closeRound();
    sendComments([added.id]);
  };
  const handleGutterSendNow = (text: string, lineNumber: number, existing?: ReviewComment): InjectOutcome | 'handled' => {
    if (!commentSession) return handleSendSingleComment(text, lineNumber, existing);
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
    if (sel && text.trim() && box && sel.anchorNode && box.contains(sel.anchorNode)) {
      const range = sel.getRangeAt(0);
      const r = range.getBoundingClientRect();
      const sc = rectToCssScale();
      lastSelectionRef.current = { kind: 'preview', range: range.cloneRange() };
      onDirectSelect(range);
      setSelectionText(withoutGone(range) ?? text);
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

  // R2 (run_f49d3ff3): a parent-owned unified header (FileViewer, panel variant)
  // triggers this editor's GUARDED close by increasing closeSignal. Reuse the existing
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

      savingRef.current = false; // what follows is not the save
      // L2: Auto-diff feedback — fetch diff after save and notify parent
      if (onSaveWithDiff) {
        try {
          const diffResp = await api.get<{ summary: string; hunks: unknown[] }>(
            '/workspace/file/diff',
            { params: { path: filePath } },
          );
          if (diffResp.data.hunks && diffResp.data.hunks.length > 0) {
            onSaveWithDiff(diffResp.data.summary, fileName);
          }
        } catch {
          // Diff fetch failure is non-critical — save still succeeded
        }
      }

      // In modal mode: close after save (legacy behavior), unless there is more to save.
      // In panel mode: stay open so user can see Swarm's response
      if (variant === 'modal' && contentRef.current === text) {
        onClose();
      }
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
  }, [onSave, onClose, variant, filePath, fileName, onSaveWithDiff, toast, t]); // eslint-disable-line react-hooks/exhaustive-deps -- askWhichStays reads only fileName, toast and t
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

  const handleSearchClose = useCallback(() => {
    setShowSearch(false);
    setSearchQuery('');
    setCurrentMatchIndex(0);
    // the person went on in the preview, by the outline or a click: they stay there
    const at = document.activeElement;
    const bar = searchInputRef.current?.parentElement;
    if (!textareaRef.current && at !== rootRef.current && rootRef.current?.contains(at) && !bar?.contains(at)) return;
    // In the preview: on the part that was found, so reading (or Enter to edit) goes on there;
    // nothing found, where it was before.
    const places = [foundBlock(), beforeSearchRef.current].filter((el): el is HTMLElement =>
      el instanceof HTMLElement && el !== document.body && el.isConnected && el.matches('[tabindex], button, input, textarea, a'));
    (textareaRef.current ?? places[0] ?? rootRef.current)?.focus({ preventScroll: true });
  }, [foundBlock]);

  // --- Reset state when another file is shown in this editor ---
  // Only another file: `initialContent` changing under the same file is the parent handing
  // back what this editor saved or reloaded, sometimes later than the person typed on.
  // The first run is skipped by the same comparison: the state's initial values already
  // equal what this resets, and React runs it after the paint, over an edit made in that gap.
  const resetForRef = useRef({ filePath, fileName, initialShowDiff });
  useEffect(() => {
    const last = resetForRef.current;
    if (last.filePath === filePath && last.fileName === fileName && last.initialShowDiff === initialShowDiff) return;
    resetForRef.current = { filePath, fileName, initialShowDiff };
    setContent(initialContent);
    setOriginalContent(committedContent ?? initialContent);
    setSavedContent(null);
    setShowUnsavedWarning(false);
    // Honor initialShowDiff on file-switch too — a bare `false` here would
    // clobber the auto-diff intent the moment the file's content loads
    // (this effect's deps include filePath/committedContent). Switching to a
    // file opened WITHOUT autoDiff still resets to edit view (prop is false).
    setShowDiff(initialShowDiff ?? false);
    // Re-apply the md/svg preview default on file-switch (same formula as the
    // initializers). `!initialShowDiff` keeps preview OFF when the file opened on
    // the diff, so toggling the diff off lands on EDIT, not a sticky preview
    // (Gate-1 Risk 4). A huge .md re-defaults to edit via canPreviewInitial.
    setPreviewOn(canPreviewInitial && !initialShowDiff);
    setShowSearch(false);
    setSearchQuery('');
    setCurrentMatchIndex(0);
    setActiveLineNumber(undefined);
    setAttachFeedback(false);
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
  }, [filePath, fileName, initialShowDiff, review.resetReviewMode]); // eslint-disable-line react-hooks/exhaustive-deps -- review object stable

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

    // Large files: do NOT paint content here at all. This <pre> is the visible
    // text layer (the textarea is text-transparent), but a full-content text node
    // is exactly what froze WKWebView on a 17MB file — the old guard skipped hljs
    // *markup* yet still wrote the whole raw string into this node (the real
    // freeze, run_f71e5920). Leave it EMPTY; on large files the textarea below is
    // made visible (see `largeContent` / textarea className) and paints its own
    // text, which the browser virtualizes internally. No debounce needed.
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

  // Focus-gate helper: in panel mode, only handle keyboard events that
  // originate from within the editor surface. In modal mode, the overlay
  // blocks interaction with the rest of the page so global capture is safe.
  const isFocusWithinEditor = useCallback(
    (e: KeyboardEvent) => {
      if (variant === 'modal') return true;
      return !!rootRef.current?.contains(e.target as Node);
    },
    [variant],
  );

  // Escape — close search first, then the editor (through the unsaved-changes guard).
  // The search box, a comment box and the editor itself take Escape first and mark it
  // handled. In the modal the editor is a layer on the shared stack (hooks/useLayer),
  // so a dialog over it gets Escape before it does; in the panel it is not a layer and
  // answers only an Escape that reached its own root (handleRootKeyDown).
  const handleEscape = useCallback(() => {
    if (showSearch) handleSearchClose();
    else handleCloseAttempt();
  }, [showSearch, handleSearchClose, handleCloseAttempt]);
  useEscape(variant === 'modal', handleEscape, rootRef);
  const handleRootKeyDown = useCallback((e: React.KeyboardEvent) => {
    if (variant === 'modal' || e.key !== 'Escape' || e.defaultPrevented || e.nativeEvent.isComposing) return;
    // React also hands over keys pressed in what this editor draws outside itself (the
    // comment box, the unsaved question): those are layers and answer Escape themselves.
    if (!rootRef.current?.contains(e.target as Node)) return;
    e.preventDefault();
    if ((!showSearch || over) && onEscape?.()) return;
    if (over) return;
    handleEscape();
  }, [variant, handleEscape, showSearch, onEscape, over]);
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
  // Always intercept when editor is visible: in modal mode the overlay blocks
  // other interactions anyway; in panel mode, the editor is the primary editing
  // surface so CMD+F should target it regardless of current focus.
  // Skipped in diff view, in a preview that is not Markdown, while a block is edited in place,
  // and in an editor that is mounted and not shown.
  const canFind = hasFind && shown && !(inPreview && boxOpen);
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
        setShowSearch(true);
        searchInputRef.current?.focus(); // open already: back to its field
        searchInputRef.current?.select();
      }
    };
    document.addEventListener('keydown', handleKeyDown, true); // capture phase
    return () => document.removeEventListener('keydown', handleKeyDown, true);
  }, [canFind]);

  // Folded away, the text moves: the selection's toolbar would come back where it was.
  // A comment being written is kept.
  useEffect(() => {
    if (shown || showSelectionComment) return;
    setSelectionText('');
    setSelectionPopoverPos(null);
    setSelectionLines(null);
  }, [shown, showSelectionComment]);

  const handleCancel = useCallback(() => {
    if (hasUnsavedEdits) {
      setShowUnsavedWarning(true);
    } else {
      onClose();
    }
  }, [hasUnsavedEdits, onClose]);

  const handleDiscardChanges = useCallback(() => {
    setShowUnsavedWarning(false);
    // Revert to the last-saved baseline (savedContent) if there was an in-session
    // save, else the mount content — matches the hasUnsavedEdits baseline so a
    // prior save isn't visually lost on discard.
    const baseline = savedContent ?? initialContent;
    setContent(baseline);
    onContentChange?.(baseline);
    // CLEAR the parent's dirty flag BEFORE onClose. The parent (FileViewer) tracks
    // per-tab isDirty from onDirtyChange, and useFileViewerTabs.closeTab NO-OPS on a
    // dirty tab ("caller must confirm first"). The confirmed discard IS that
    // confirmation, but the hasUnsavedEdits effect would only report clean after this
    // render — too late for the close below, which would leave the tab open. So report
    // clean synchronously here.
    onDirtyChangeRef.current?.(false);
    onClose();
  }, [savedContent, initialContent, onClose, onContentChange]);

  const handleContinueEditing = useCallback(() => {
    askedRef.current = null;
    setShowUnsavedWarning(false);
    setUnsavedAsk('close');
    refusedEditRef.current = null;
  }, []);
  // WebKit focuses no button on a click, so after the Save button there is nothing to go
  // back to but the text itself.
  useDialogLayer(showUnsavedWarning, unsavedRef, handleContinueEditing, { first: true, fallback: () => textareaRef.current });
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
        onContentChange?.(fresh);
        if (changed.size > 0) {
          setHighlightedLines(changed);
          clearTimeout(highlightTimerRef.current);
          highlightTimerRef.current = setTimeout(() => setHighlightedLines(new Set()), 5000);
        }
      }
    } catch { /* file gone — ignore */ }
  }, [filePath, onContentChange, tookFromDisk]);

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
  const layout = useLineLayout(textareaRef, content, showDiff || previewOn);

  // True when the file is too large for synchronous highlight/diff/search — those
  // features degrade silently, so the UI surfaces this flag as an explicit notice
  // (a matching search otherwise shows a misleading "0 of 0").
  const syncDisabled = !shouldProcessSync(content.length);
  // On a large file the highlight <pre> is intentionally left EMPTY (it would
  // otherwise be a freeze-causing full-content node), so the textarea must paint
  // its own text — flip it from text-transparent to visible. Small files keep the
  // transparent textarea + highlight-<pre> overlay (syntax colors preserved).
  const largeContent = syncDisabled;

  const searchMatches = useMemo(() => {
    if (!searchQuery || inPreview) return [];
    // Skip on large files: findAllMatches is an O(n) per-line scan on every keystroke.
    if (!shouldProcessSync(content.length)) return [];
    return findAllMatches(content, searchQuery);
  }, [content, searchQuery, inPreview]);

  // To the place of a comment that is in no change, and to the change that was stepped to.
  const showLine = direct.showLine;
  const layoutRef = useRef(layout);
  layoutRef.current = layout;
  useEffect(() => {
    if (!place || place.change >= 0) return undefined;
    if (onPreview) { showLine(place.line); return undefined; }
    // the text may have come up only now: its lines are measured a frame later
    const id = requestAnimationFrame(() => {
      const ta = textareaRef.current;
      if (ta) ta.scrollTop = Math.max(0, lineTop(layoutRef.current, place.line) - ta.clientHeight / 4);
    });
    return () => cancelAnimationFrame(id);
  }, [place, onPreview, showLine]);
  const { on: roundOn, at: roundAt, moves } = round;
  useEffect(() => {
    const view = previewRef.current;
    const el = roundOn ? view?.querySelector(`[data-change="${roundAt}"]`) : null;
    if (!view || !el) return;
    const frame = view.getBoundingClientRect();
    view.scrollTop += (el.getBoundingClientRect().top - frame.top - frame.height / 4) * rectToCssScale();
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

  const handleAttachToChat = useCallback(() => {
    if (!onAttachToChat || isAttached || attachFeedback) return;
    const item: FileTreeItem = {
      id: filePath,
      name: fileName,
      type: 'file',
      path: filePath,
      workspaceId,
      workspaceName: '',
    };
    try {
      onAttachToChat(item);
      setAttachFeedback(true);
      setTimeout(() => setAttachFeedback(false), 2000);
    } catch (err) {
      console.error('Failed to attach file to chat:', err);
    }
  }, [onAttachToChat, isAttached, attachFeedback, filePath, fileName, workspaceId]);

  const handleToggleDiff = useCallback(() => {
    setShowDiff((prev) => !prev);
  }, []);

  // Scroll textarea so the current search match is visible.
  // Does NOT steal focus — the search input keeps focus so user can
  // press Enter repeatedly to navigate matches.
  const scrollToMatch = useCallback((matchIndex: number) => {
    if (!textareaRef.current || searchMatches.length === 0) return;
    if (!searchMatches[matchIndex]) return;
    const ta = textareaRef.current;
    // About a third from the top. The mark itself says where the match is: the overlay
    // is laid out like the text, so a match deep in a wrapped line is found too.
    ta.scrollTop = Math.max(0, (currentMatchRef.current?.offsetTop ?? 0) - ta.clientHeight / 3);
  }, [searchMatches]);

  // When currentMatchIndex changes, scroll the viewport to that match.
  // Separated from the state setter to avoid side effects inside updaters.
  useEffect(() => {
    if (showSearch && searchMatches.length > 0) {
      scrollToMatch(currentMatchIndex);
    }
  }, [currentMatchIndex, showSearch, searchMatches.length, scrollToMatch]);

  const handleSearchNext = useCallback(() => {
    if (searchMatches.length === 0) return;
    setCurrentMatchIndex((prev) => (prev + 1) % searchMatches.length);
  }, [searchMatches.length]);

  const handleSearchPrevious = useCallback(() => {
    if (searchMatches.length === 0) return;
    setCurrentMatchIndex((prev) => (prev - 1 + searchMatches.length) % searchMatches.length);
  }, [searchMatches.length]);

  // File actions shared by the modal header and the panel's floating bar.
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
      {!iconOnly && (review.isReviewMode ? t('ui.FileEditorCore.exitReview') : t('ui.FileEditorCore.review'))}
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
        {!iconOnly && t('ui.FileEditorCore.open')}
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
  const copyPathBtn = (
    <CopyPathButton
      path={getAbsolutePath()}
      label={iconOnly ? undefined : t('common.copy.path')}
      className={clsx(toolBtn, 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)]')}
    />
  );
  const attachBtn = onAttachToChat ? (
    <button
      onClick={handleAttachToChat}
      disabled={isAttached || attachFeedback}
      className={clsx(
        toolBtn, 'transition-colors',
        isAttached || attachFeedback
          ? 'text-[var(--color-success)] cursor-default'
          : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)]'
      )}
      data-testid="attach-to-chat-btn"
      title={isAttached || attachFeedback ? t('ui.FileEditorCore.attachedToChat') : t('ui.FileEditorCore.attachToChat')}
    >
      <span className="material-symbols-outlined icon-sm">
        {isAttached || attachFeedback ? 'check_circle' : 'attach_file'}
      </span>
      {!iconOnly && (isAttached || attachFeedback ? t('ui.FileEditorCore.attached') : t('ui.FileEditorCore.attach'))}
    </button>
  ) : null;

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
  const floatPad = iconOnly ? { paddingBottom: Math.max(PANEL_FLOAT_PAD, barHeight + 10) } : undefined;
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
        {!over && <><div role="radiogroup" aria-label={t('ui.FileEditorCore.view')} className="flex items-center gap-px">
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
        <PreviewOutline key={filePath} on={inPreview && shown} busy={boxOpen} under={showSearch ? FIND_BAR : undefined} text={direct.shown} viewRef={previewRef} className={toolBtn} />
        {reloadBtn}
        {reviewBtn}
        {openExternalBtn}</>}
        {bar}
        {!over && <SendOut filePath={filePath} fileName={fileName} unsaved={hasUnsavedEdits} />}
        {syncDisabled && (
          <span
            className="px-1.5 text-[11px] text-[var(--color-warning,#d97706)] whitespace-nowrap"
          title={t('ui.FileEditorCore.largeFileTitle')}
            data-testid="large-file-notice"
          >
            {t('ui.FileEditorCore.largeFile')}
          </span>
        )}
        {showDiff && !over && review.comments.length === 0 && (
          <span className="px-1.5 text-[11px] text-[var(--color-text-muted)] whitespace-nowrap" data-testid="diff-comment-hint">
            {t('ui.FileEditorCore.clickLineToComment')}
          </span>
        )}
      </div>
      <span className="canvas-bar-space" />
      {commentSession ? !noChat && (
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

  return (
    <>
      <div
        ref={rootRef}
        tabIndex={-1}
        className={iconOnly
          // Panel: the Canvas content card is the frame; no second card inside it.
          ? 'relative bg-[var(--color-card)] flex flex-col h-full w-full overflow-hidden outline-none'
          : 'bg-[var(--color-card)] border border-[var(--color-border)] shadow-2xl flex flex-col h-full w-full rounded-xl overflow-hidden outline-none'}
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={handleRootKeyDown}
        data-testid="file-editor-core"
      >
        {/* Header — modal only. In the panel (Super Canvas) the Canvas list names the
            file and the editor's controls float at the bottom (PanelBar below). */}
        {!iconOnly && (
        <div className="flex items-center justify-between px-4 py-2.5 border-b border-[var(--color-border)] shrink-0">
          <div className="flex items-center gap-2 min-w-0 flex-1">
            {!iconOnly && (
              <>
                <FileTypeIcon name={fileName} />
                {gitStatus && (() => {
                  const badge = gitStatusBadge(gitStatus);
                  if (!badge) return null;
                  return (
                    <span
                      className="text-[11px] font-bold px-1 py-0.5 rounded shrink-0"
                      style={{ color: badge.color, backgroundColor: badge.bg }}
                    >
                      {badge.label}
                    </span>
                  );
                })()}
                <BreadcrumbBar filePath={filePath} />
                {hasUnsavedEdits && (
                  <span className="text-xs px-1.5 py-0.5 rounded bg-[var(--color-warning)] bg-opacity-20 text-[var(--color-warning)] shrink-0">
                    {t('ui.FileEditorCore.modified')}
                  </span>
                )}
              </>
            )}
          </div>
          <div className="flex items-center gap-1 shrink-0 ml-2">
            {/* Preview toggle (modal) — one for every preview kind */}
            {previewKind && (
              <button
                onClick={() => { setPreviewOn((p) => !p); if (showDiff) setShowDiff(false); }}
                title={previewOn ? t('ui.FileEditorCore.editSource') : t('ui.FileEditorCore.preview')}
                className={clsx(
                  toolBtn, 'transition-colors',
                  previewOn
                    ? 'bg-blue-500/20 text-[var(--color-primary)] font-medium'
                    : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)]'
                )}
                data-testid="preview-toggle"
              >
                <span className="material-symbols-outlined icon-sm">
                  {previewOn ? 'edit' : 'visibility'}
                </span>
                {!iconOnly && (previewOn ? t('common.button.edit') : t('ui.FileEditorCore.preview'))}
              </button>
            )}
            {reloadBtn}
            {reviewBtn}
            {/* Show Changes toggle */}
            <button
              onClick={handleToggleDiff}
              disabled={!isDirty && !showDiff}
              className={clsx(
                toolBtn, 'transition-colors',
                showDiff
                  ? 'bg-blue-500/20 text-[var(--color-primary)] font-medium'
                  : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)]',
                !isDirty && !showDiff && 'opacity-40 cursor-not-allowed'
              )}
              data-testid="show-changes-toggle"
              title={showDiff ? t('ui.FileEditorCore.backToEditTitle') : t('ui.FileEditorCore.showChangesTitle')}
            >
              <span className="material-symbols-outlined icon-sm">
                {showDiff ? 'edit' : 'difference'}
              </span>
              {!iconOnly && (showDiff ? t('ui.FileEditorCore.backToEdit') : t('ui.FileEditorCore.showChanges'))}
            </button>
            {openExternalBtn}
            {copyPathBtn}
            {attachBtn}
            {/* Mode toggle: panel ↔ modal */}
            {onToggleMode && (
              <button
                onClick={onToggleMode}
                className="icon-btn text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)] transition-colors"
                aria-label={t('ui.FileEditorCore.dockAsPanel')}
                title={t('ui.FileEditorCore.dockAsSidePanel')}
                data-testid="mode-toggle"
              >
                <span className="material-symbols-outlined icon-sm">close_fullscreen</span>
              </button>
            )}
            <button
              onClick={handleCloseAttempt}
              className="p-1 rounded-lg text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)] transition-colors"
              aria-label={t('common.button.close')}
            >
              <span className="material-symbols-outlined icon-md">close</span>
            </button>
          </div>
        </div>
        )}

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
        {readonly && (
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
              searchQuery={searchQuery}
              onSearchChange={(q) => { setSearchQuery(q); setCurrentMatchIndex(0); }}
              currentMatch={inPreview ? find.at : currentMatchIndex}
              totalMatches={inPreview ? find.total : searchMatches.length}
              disabled={inPreview ? find.tooLarge : syncDisabled}
              onNext={inPreview ? find.next : handleSearchNext}
              onPrevious={inPreview ? find.previous : handleSearchPrevious}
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
                bottomPad={floatPad?.paddingBottom}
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
                className="flex-1 relative overflow-auto p-6 bg-[var(--color-background)]"
                style={floatPad && { ...floatPad, scrollPaddingBottom: FLOATS }}
                onMouseUp={handlePreviewSelect}
                onKeyUp={handlePreviewSelect}
                {...direct.view}
                data-testid={`${previewKind}-preview-box`}
              >
                <BlockEditSurface edit={direct} markdown={previewKind === 'markdown'}
                  changes={round.on && round.changes ? { of: round.changes, at: round.at, takeBack: takeBackChange } : null}>
                  <PreviewBody
                    kind={previewKind}
                    content={direct.shown}
                    basePath={filePath.includes('/') ? filePath.replace(/\/[^/]*$/, '') : ''}
                  />
                </BlockEditSurface>
              </div>
            ) : (
              // Large-file guard (one for every kind): drawing a huge preview would
              // block the panel, so the raw source shows with a notice (a manual
              // Preview click on a huge file; the default never lands here, it
              // starts in Edit via canPreviewInitial).
              <div
                ref={previewRef}
                className="flex-1 relative overflow-auto bg-[var(--color-background)]"
                style={floatPad}
                onDoubleClick={previewKind === 'markdown' ? direct.sayTooLarge : undefined}
                data-testid="large-preview-fallback"
              >
                <div className="flex items-center gap-2 px-4 py-2 text-xs border-b border-[var(--color-border)] bg-amber-500/10 text-amber-700 dark:text-amber-300 shrink-0">
                  <span className="material-symbols-outlined icon-xs">info</span>
                  <span>{t('ui.FileEditorCore.largePreviewNotice')}</span>
                </div>
                <pre className="m-0 p-4 font-mono text-sm leading-6 whitespace-pre-wrap break-words [word-break:break-all]">
                  {textPieces(content)}
                </pre>
              </div>
            )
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
                  onCancelPopover={() => {
                    review.setActivePopoverLine(null);
                    review.setEditingCommentId(null);
                  }}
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
                    'bg-[var(--color-background)]',
                    '[word-break:break-all]'
                  )}
                  style={{ tabSize: 4, ...floatPad }}
                  aria-hidden="true"
                />
                {/* Diff highlight overlay — shows green border on changed lines after
                    reload. Gated on !syncDisabled: on a large file this maps
                    content.split('\n') into a full-content DOM node (the same freeze
                    class as the highlight <pre>), so it must not build for big files
                    (run_f71e5920). highlightedLines only ever populates post-reload
                    diff, which is itself sync-gated, so this loses nothing on large files. */}
                {!syncDisabled && highlightedLines.size > 0 && (
                  <>
                    <pre
                      ref={overlayRef}
                      className={clsx(
                        'absolute inset-0 m-0 p-4 overflow-y-scroll overflow-x-hidden',
                        'font-mono text-sm leading-6 whitespace-pre-wrap break-words',
                        'pointer-events-none z-[1]',
                        '[word-break:break-all]'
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
                    {/* Confirm/Redo floating bar */}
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
                      '[word-break:break-all]'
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
                      '[word-break:break-all]'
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
                  onChange={(e) => { if (!readonly && !review.isReviewMode) { endRoundRef.current?.(); setContent(e.target.value); onContentChange?.(e.target.value); } }}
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
                    '[word-break:break-all]',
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

        {/* Diff review hint — shown when in diff mode with no comments yet */}
        {!iconOnly && showDiff && review.comments.length === 0 && (
          <div className="flex items-center gap-2 px-4 py-1.5 border-t border-[var(--color-border)] bg-[var(--color-hover)]/50 shrink-0">
            <span className="material-symbols-outlined icon-xs text-[var(--color-text-muted)]">touch_app</span>
            <span className="text-xs text-[var(--color-text-muted)]">
              {t('ui.FileEditorCore.clickAnyLineToReview')}
            </span>
          </div>
        )}


        {over && <div className="absolute inset-0 z-[1]" data-testid="editor-over">{over}</div>}
        {iconOnly && <BlockEditBar {...direct.bar} />}
        {iconOnly && panelBar}

        {/* Footer — modal only (the panel's Save floats in panelBar). */}
        {!iconOnly && (
        <div className="flex items-center justify-between px-4 py-2.5 border-t border-[var(--color-border)] shrink-0">
          <div className="flex items-center gap-2 text-xs text-[var(--color-text-muted)]">
            {language !== 'plaintext' && (
              <span className="px-2 py-1 rounded bg-[var(--color-hover)]">
                {language}
              </span>
            )}
            {syncDisabled && (
              <span
                className="px-2 py-1 rounded bg-[var(--color-hover)] text-[var(--color-warning,#d97706)]"
                title={t('ui.FileEditorCore.largeFileTitle')}
                data-testid="large-file-notice"
              >
                {t('ui.FileEditorCore.largeFileFooter')}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            {reviewTray}
            {/* Footer Close/Cancel — suppressed in PANEL variant (run_f49d3ff3 R2):
                the unified FileViewer file-chrome header owns the ONE close there, so a
                footer "Close" would be a SECOND close affordance for editor types (the
                exact non-unification the refactor removes). Save STAYS (editor-specific).
                MODAL keeps "Cancel" (its header close + this are the modal's own chrome). */}
            {!iconOnly && (
              <Button
                variant="secondary"
                size="sm"
                onClick={handleCancel}
                disabled={isSaving}
                data-testid="file-editor-cancel"
              >
                {t('common.button.cancel')}
              </Button>
            )}
            <Button
              variant="primary"
              size="sm"
              onClick={handleSave}
              isLoading={isSaving}
              disabled={!hasUnsavedEdits || showDiff || readonly}
              data-testid="file-editor-save"
            >
              {t('common.button.save')}
            </Button>
          </div>
        </div>
        )}
      </div>

      {/* Unsaved Changes Warning. pt-11 + max-h-full: kept below the macOS title bar
          (top 28px, TitleBarStyle::Overlay), same as Modal. */}
      {showUnsavedWarning && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center px-4 pb-4 pt-11 bg-black/50"
          onMouseDown={(e) => e.stopPropagation()}
        >
          <div ref={unsavedRef} role="alertdialog" aria-modal="true" aria-labelledby="unsaved-warning-title" tabIndex={-1}
            className="w-full max-w-md max-h-full overflow-y-auto bg-[var(--color-card)] border border-[var(--color-border)] rounded-xl shadow-2xl p-6 outline-none">
            <div className="flex items-center gap-3 mb-4">
              <span className="material-symbols-outlined icon-md text-[var(--color-warning)]" aria-hidden="true">
                warning
              </span>
              <h3 id="unsaved-warning-title" className="text-lg font-semibold text-[var(--color-text)]">
                {unsavedAsk === 'gone' ? t('ui.FileEditorCore.goneTitle')
                  : unsavedAsk === 'conflict' ? t('ui.FileEditorCore.conflictTitle') : t('ui.FileEditorCore.unsavedTitle')}
              </h3>
            </div>
            <p className="text-[var(--color-text-muted)] mb-6">
              {refused ? (
                <><strong>{fileName}</strong>{unsavedAsk === 'gone' ? t('ui.FileEditorCore.goneBody') : t('ui.FileEditorCore.conflictBody')}</>
              ) : (
                <>
                  {t('ui.FileEditorCore.unsavedBefore')}<strong>{fileName}</strong>{t('ui.FileEditorCore.unsavedAfter')}
                  {unsavedAsk === 'reload'
                    ? t('ui.FileEditorCore.unsavedReloadQuestion')
                    : t('ui.FileEditorCore.unsavedDiscardQuestion')}
                </>
              )}
            </p>
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={handleContinueEditing}
                data-testid="unsaved-warning-continue"
              >
                {t('ui.FileEditorCore.continueEditing')}
              </Button>
              {refused && (
                <Button variant="secondary" size="sm" onClick={handleOverwrite} data-testid="unsaved-warning-overwrite">
                  {unsavedAsk === 'gone' ? t('ui.FileEditorCore.goneSave') : t('ui.FileEditorCore.conflictOverwrite')}
                </Button>
              )}
              {unsavedAsk !== 'gone' && <Button
                variant="danger"
                size="sm"
                onClick={unsavedAsk === 'close' ? handleDiscardChanges : handleDiscardAndReload}
                data-testid="unsaved-warning-discard"
              >
                {unsavedAsk === 'conflict' ? t('ui.FileEditorCore.conflictUseDisk')
                  : unsavedAsk === 'reload' ? t('ui.FileEditorCore.discardAndReload')
                    : t('ui.FileEditorCore.discardChanges')}
              </Button>}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
