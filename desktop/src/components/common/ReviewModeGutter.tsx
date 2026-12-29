/**
 * ReviewModeGutter — Gutter overlay for review mode in FileEditorCore.
 *
 * Replaces the standard LineGutter when review mode is active. Renders
 * clickable line numbers that open the CommentPopover. Lines with existing
 * comments show a yellow badge with a comment icon.
 *
 * Key exports:
 * - `ReviewModeGutter` (default) — Gutter overlay component
 * - `LineCommentBox` — the comment box of one line, for this gutter and a long text's
 */

import { useCallback, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import CommentPopover from './CommentPopover';
import { computeGutterWindow, GUTTER_VIRTUALIZE_MIN_LINES } from './gutterVirtualization';
import { lineBoxHeight, lineTop, textHeight, type LineLayout } from './lineLayout';
import type { ReviewComment } from '../../utils/reviewMessage';
import type { InjectOutcome } from '../../pages/chat/injectChatInput';

interface ReviewModeGutterProps {
  /** Where each line of the text beside the gutter sits. */
  layout: LineLayout;
  scrollTop: number;
  comments: ReviewComment[];
  activePopoverLine: number | null;
  editingCommentId: string | null;
  onLineClick: (lineNumber: number) => void;
  onAddComment: (lineStart: number, lineEnd: number, text: string) => void;
  onUpdateComment: (id: string, text: string) => void;
  onRemoveComment: (id: string) => void;
  onCancelPopover: () => void;
  getCommentForLine: (lineNumber: number) => ReviewComment | undefined;
  /** Send a single comment immediately to the agent (it does not stay in the pending
   *  batch). `existing` is the comment open in the box, if any. Returns what the chat
   *  did with it: 'none' (no chat listened) keeps the comment; 'handled': the list already
   *  says where the comment is. */
  onSendSingle?: (text: string, lineNumber: number, existing?: ReviewComment) => InjectOutcome | 'handled';
  /** Check if a comment has been applied (target lines changed). */
  isCommentApplied?: (comment: ReviewComment) => boolean;
  /** Scroll-area viewport height (px) — drives the virtualized line window. */
  viewportHeight?: number;
  /** The text of a line (1-based), quoted in the comment box. */
  getLineText?: (lineNumber: number) => string;
}

export default function ReviewModeGutter({
  layout,
  scrollTop,
  comments,
  activePopoverLine,
  editingCommentId,
  onLineClick,
  onAddComment,
  onUpdateComment,
  onRemoveComment,
  onCancelPopover,
  getCommentForLine,
  onSendSingle,
  isCommentApplied,
  viewportHeight = 0,
  getLineText,
}: ReviewModeGutterProps) {
  const { t } = useTranslation();
  const containerRef = useRef<HTMLDivElement>(null);
  const lineCount = layout.rowsBefore.length - 1;
  const gutterWidth = `${Math.max(3, String(lineCount).length) + 1}ch`;
  const virtualize = lineCount > GUTTER_VIRTUALIZE_MIN_LINES;
  const { start: winStart, end: winEnd } = virtualize
    ? computeGutterWindow(layout, scrollTop, viewportHeight)
    : { start: 0, end: lineCount };

  const handleLineClick = useCallback(
    (lineNumber: number) => {
      onLineClick(lineNumber);
    },
    [onLineClick],
  );

  return (
    <div ref={containerRef} className="relative shrink-0 select-none border-r border-[var(--color-border)] bg-[var(--color-card)] overflow-hidden" style={{ width: gutterWidth }}>
      {/* Line numbers — virtualized above GUTTER_VIRTUALIZE_MIN_LINES so a
          large file in review mode doesn't mount lineCount clickable divs.
          A full-height sizer preserves scroll height; the window is absolutely
          positioned at its start line, then shifted with translateY(-scrollTop)
          exactly like the small-file path. */}
      <div
        className="relative"
        style={{ transform: `translateY(-${scrollTop}px)` }}
      >
        {/* Sizer consistent with LineGutter: the whole text's height. */}
        {virtualize && (
          <div data-testid="review-gutter-sizer" style={{ height: `${textHeight(layout)}px` }} />
        )}
        <div
          data-testid="review-gutter-line-numbers"
          className={
            virtualize
              ? 'absolute left-0 right-0 font-mono text-xs leading-6 text-right pr-2'
              : 'font-mono text-xs leading-6 text-right pr-2 pt-4'
          }
          style={virtualize ? { top: `${lineTop(layout, winStart + 1) + layout.paddingTop}px` } : undefined}
        >
        {Array.from({ length: winEnd - winStart }, (_, i) => {
          const lineNum = winStart + i + 1;
          const comment = getCommentForLine(lineNum);
          const hasComment = !!comment;
          const isPopoverTarget = activePopoverLine === lineNum;
          const applied = hasComment && isCommentApplied ? isCommentApplied(comment) : false;

          return (
            <div
              key={lineNum}
              style={{ height: `${lineBoxHeight(layout, lineNum)}px` }}
              className={`relative cursor-pointer transition-colors ${
                isPopoverTarget
                  ? 'bg-[var(--color-primary)]/15 text-[var(--color-primary)]'
                  : applied
                    ? 'bg-green-500/10 text-green-600 dark:text-green-400'
                    : hasComment
                      ? 'bg-amber-500/10 text-amber-600 dark:text-amber-400'
                      : 'text-[var(--color-text-muted)] hover:bg-[var(--color-hover)] hover:text-[var(--color-text)]'
              }`}
              onClick={() => handleLineClick(lineNum)}
              title={
                applied && comment
                  ? t('ui.ReviewModeGutter.applied', { text: comment.text })
                  : hasComment && comment
                    ? t('ui.ReviewModeGutter.comment', { text: comment.text })
                    : t('ui.ReviewModeGutter.addComment', { line: lineNum })
              }
              role="button"
              aria-label={hasComment ? t('ui.ReviewModeGutter.editComment', { line: lineNum }) : t('ui.ReviewModeGutter.addComment', { line: lineNum })}
            >
              {applied ? (
                <span className="absolute left-0.5 top-0 text-[11px]">✅</span>
              ) : hasComment ? (
                <span className="absolute left-0.5 top-0 text-[11px]">💬</span>
              ) : null}
              <span className={hasComment || applied ? 'pl-3' : ''}>{lineNum}</span>
            </div>
          );
        })}
        </div>
      </div>

      {activePopoverLine != null && (
        <LineCommentBox
          line={activePopoverLine}
          lineText={getLineText?.(activePopoverLine)}
          comments={comments}
          editingCommentId={editingCommentId}
          getCommentForLine={getCommentForLine}
          onAddComment={onAddComment}
          onUpdateComment={onUpdateComment}
          onRemoveComment={onRemoveComment}
          onCancelPopover={onCancelPopover}
          onSendSingle={onSendSingle}
          topOffset={lineTop(layout, activePopoverLine) + layout.paddingTop - scrollTop}
          lineHeight={lineBoxHeight(layout, activePopoverLine)}
          anchorRef={containerRef}
        />
      )}
    </div>
  );
}

/** The comment box of a line of the text, beside its number: for a new comment, or the one that is
 *  there. The gutter of a long text (longText/LongTextEditor) opens the same. */
export function LineCommentBox({
  line, lineText, comments, editingCommentId, getCommentForLine, onAddComment, onUpdateComment, onRemoveComment, onCancelPopover, onSendSingle,
  ...place
}: Pick<ReviewModeGutterProps, 'comments' | 'editingCommentId' | 'getCommentForLine' | 'onAddComment' | 'onUpdateComment'
  | 'onRemoveComment' | 'onCancelPopover' | 'onSendSingle'> & {
  line: number;
  lineText?: string;
  topOffset: number;
  lineHeight: number;
  anchorRef: React.RefObject<HTMLDivElement | null>;
}) {
  const existing = editingCommentId ? comments.find((c) => c.id === editingCommentId) : getCommentForLine(line);
  return (
    <CommentPopover
      lineNumber={line}
      lineText={lineText}
      initialText={existing?.text ?? ''}
      onSubmit={(text) => { if (existing) onUpdateComment(existing.id, text); else onAddComment(line, line, text); }}
      onCancel={onCancelPopover}
      onDelete={existing ? () => onRemoveComment(existing.id) : undefined}
      onSendSingle={onSendSingle ? (text) => {
        // Sent now = no longer pending: the comment open in the box leaves the batch,
        // a new one never joins it, so the batch Send cannot send it a second time.
        // Nothing listened: it stays (or joins the batch), so the text is not lost.
        const outcome = onSendSingle(text, line, existing);
        if (outcome === 'handled') onCancelPopover();
        else if (outcome === 'none') {
          if (existing) onUpdateComment(existing.id, text);
          else onAddComment(line, line, text);
        } else if (existing) onRemoveComment(existing.id);
        else onCancelPopover();
      } : undefined}
      {...place}
    />
  );
}
