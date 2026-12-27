/**
 * ReviewCommentsTray — review comments that are not sent yet, sent as one batch.
 *
 * Every way of commenting on a file adds to one list: a chat session's, over all its files
 * (SessionCommentsTray), or before a tab's first message the file's own (`useReviewMode`).
 * This tray shows it while it is not empty: a count that opens the list (each comment whole,
 * under its file, with the text it was made on, editable and removable) and one Send that
 * hands all of them to the chat as a single message, so the agent revises once. Comments
 * whose message has not left yet are only counted. What the last round made of its comments
 * (`round`, RoundComments) is said once beside the count, and is the second part of the list.
 *
 * The list is a layer: Escape and a press outside (in a framed page too) close it. Clear all asks once
 * (a second click clears).
 *
 * Key exports:
 * - `ReviewCommentsTray` (default) — count + list + Send
 */

import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal, flushSync } from 'react-dom';
import { useTranslation } from 'react-i18next';
import clsx from 'clsx';
import { useEscape, useFrameFocus, useLayerFocus } from '../../hooks/useLayer';
import { hasLines, type ReviewComment } from '../../utils/reviewMessage';
import { rectToCssScale } from '../../utils/layoutViewport';
import { COMMENT_POPOVER_CLASS, COMMENT_TEXTAREA_CLASS, placedStyle, usePopoverPlacement, type PopoverTarget } from './CommentPopover';

/** A comment of a list over several files says which one it is on; they come file by file.
 *  `mark`: its number on the page. */
export type TrayComment = ReviewComment & { file?: string; mark?: number };

/** The last round in the tray. */
export interface TrayRound {
  /** The round in a few words; '' when there is only `list` to see. */
  words: string;
  /** What a narrow bar shows of them. */
  short: string;
  /** Its part of the list. */
  list: (onClose: () => void) => ReactNode;
  /** The person opens the list. */
  onOpen: () => void;
  /** The list is to open, though the person did not press its button. */
  ask: boolean;
  /** It is open now: asked once, it does not open by itself again. */
  onAsked?: () => void;
}

interface ReviewCommentsTrayProps {
  comments: TrayComment[];
  /** How many are in a message that has not left yet. */
  going?: number;
  /** The message is being made: its pictures are cut. */
  busy?: boolean;
  onUpdate: (id: string, text: string) => void;
  onRemove: (id: string) => void;
  onClearAll: () => void;
  onSendAll: () => void;
  round?: TrayRound | null;
}

function useLocationLabel() {
  const { t } = useTranslation();
  return (c: ReviewComment): string => {
    const inPage = [
      c.page && t('ui.ReviewCommentsTray.page', { page: c.page }),
      t(c.block ? 'ui.ReviewCommentsTray.element' : 'ui.ReviewCommentsTray.previewSelection'),
    ].filter(Boolean).join(' · ');
    if (c.region) return t('ui.ReviewCommentsTray.region');
    const where = c.wholeFile ? t('ui.ReviewCommentsTray.wholeFile') : !hasLines(c)
      ? inPage
      : c.lineStart === c.lineEnd
        ? t('ui.ReviewCommentsTray.line', { line: c.lineStart })
        : t('ui.ReviewCommentsTray.lines', { start: c.lineStart, end: c.lineEnd });
    return c.diffContext ? `${where} · ${t(`ui.ReviewCommentsTray.diff_${c.diffContext.type}`)}` : where;
  };
}

function CommentItem({
  comment,
  onUpdate,
  onRemove,
  editors,
}: {
  comment: TrayComment;
  onUpdate: (id: string, text: string) => void;
  onRemove: (id: string) => void;
  /** The comments whose words are being changed. */
  editors: React.RefObject<Set<string>>;
}) {
  const { t } = useTranslation();
  const label = useLocationLabel();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(comment.text);
  useEffect(() => {
    if (!editing) return undefined;
    const open = editors.current;
    open.add(comment.id);
    return () => { open.delete(comment.id); };
  }, [editing, editors, comment.id]);
  const quote = comment.quote ?? comment.diffContext?.content ?? comment.originalLineContent;

  const save = () => {
    const trimmed = draft.trim();
    if (trimmed) onUpdate(comment.id, trimmed);
    setEditing(false);
  };

  return (
    <li className="px-3 py-2 border-b border-[var(--color-border)] last:border-b-0" data-testid="review-tray-item">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] text-[var(--color-text-muted)]">
          {comment.mark && (
            <span className="mr-1.5 inline-block min-w-[16px] h-4 px-1 rounded-full bg-[#b45309] text-white text-center text-[10px] leading-4 font-semibold" data-testid="review-tray-mark">
              {comment.mark}
            </span>
          )}
          {label(comment)}
        </span>
        {!editing && (
          <span className="flex items-center gap-0.5">
            <button
              className="p-0.5 rounded text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)]"
              onClick={() => { setDraft(comment.text); setEditing(true); }}
              aria-label={t('common.button.edit')}
              title={t('common.button.edit')}
              data-testid="review-tray-edit"
            >
              <span className="material-symbols-outlined icon-xs">edit</span>
            </button>
            <button
              className="p-0.5 rounded text-[var(--color-text-muted)] hover:text-red-400 hover:bg-red-500/10"
              onClick={() => onRemove(comment.id)}
              aria-label={t('common.button.delete')}
              title={t('common.button.delete')}
              data-testid="review-tray-remove"
            >
              <span className="material-symbols-outlined icon-xs">delete</span>
            </button>
          </span>
        )}
      </div>
      {quote?.trim() && (
        <div
          className="mt-1 pl-2 border-l-2 border-[var(--color-border)] text-xs text-[var(--color-text-muted)] whitespace-pre-wrap line-clamp-3"
          title={quote}
        >
          {quote}
        </div>
      )}
      {editing ? (
        <div className="mt-1.5">
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); }
            }}
            rows={3}
            className={COMMENT_TEXTAREA_CLASS.replace('min-h-[7.5rem]', 'min-h-[4.5rem]')}
            autoFocus
            data-testid="review-tray-edit-input"
          />
          <div className="flex justify-end gap-1 mt-1">
            <button className="btn-sm btn-ghost" onClick={() => setEditing(false)}>{t('common.button.cancel')}</button>
            <button className="btn-sm btn-primary" onClick={save} disabled={!draft.trim()} data-testid="review-tray-edit-save">
              {t('common.button.save')}
            </button>
          </div>
        </div>
      ) : (
        <div className="mt-1 text-sm text-[var(--color-text)] whitespace-pre-wrap">{comment.text}</div>
      )}
    </li>
  );
}

/** The open list: a layer above the count chip, kept on screen while it changes size. */
function TrayList({
  listRef,
  chipRef,
  onClose,
  comments,
  onUpdate,
  onRemove,
  onClearAll,
  round,
}: {
  listRef: React.RefObject<HTMLDivElement | null>;
  chipRef: React.RefObject<HTMLElement | null>;
  onClose: () => void;
} & Omit<ReviewCommentsTrayProps, 'onSendAll' | 'going' | 'busy'>) {
  const { t } = useTranslation();
  const [confirmClear, setConfirmClear] = useState(false);
  // a framed page can take the focus or report an Escape by itself: typed words stay
  const editors = useRef(new Set<string>());
  const idle = () => editors.current.size === 0;
  useEscape(true, onClose, listRef, { fromPage: idle });
  // the person is in the page: the focus the closed list gives back goes there again
  useFrameFocus(() => {
    if (!idle()) return;
    const page = document.activeElement as HTMLElement | null;
    flushSync(onClose);
    page?.focus();
  });

  // Above the count chip (the tray sits at the bottom of the panel).
  const getTarget = useCallback((): PopoverTarget | null => {
    const chip = chipRef.current;
    if (!chip) return null;
    const r = chip.getBoundingClientRect();
    const s = rectToCssScale();
    return { top: r.top * s, bottom: r.bottom * s, left: r.left * s, prefer: 'above' };
  }, [chipRef]);
  const placement = usePopoverPlacement(listRef, getTarget);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (listRef.current?.contains(target) || chipRef.current?.contains(target)) return;
      onClose();
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [listRef, chipRef, onClose]);

  return createPortal(
    <div
      ref={listRef}
      tabIndex={-1}
      className={`${COMMENT_POPOVER_CLASS} outline-none`}
      // transparent, not hidden, until it is placed: a hidden element takes no focus
      style={placement ? placedStyle(placement) : { top: 0, left: 0, opacity: 0 }}
      role="dialog"
      aria-label={t('ui.ReviewCommentsTray.listTitle')}
      data-testid="review-tray-list"
    >
      {comments.length > 0 && <div className="flex items-center justify-between px-3 py-1.5 border-b border-[var(--color-border)] bg-[var(--color-hover)] rounded-t-lg">
        <span className="text-xs font-medium text-[var(--color-text-muted)]">
          {t('ui.ReviewCommentsTray.count', { count: comments.length })}
        </span>
        <button
          className={confirmClear
            ? 'px-1.5 py-0.5 text-[11px] rounded text-red-400 bg-red-500/10 font-medium'
            : 'px-1.5 py-0.5 text-[11px] rounded text-[var(--color-text-muted)] hover:text-red-400 hover:bg-red-500/10'}
          // Two clicks: the first asks, the second clears (typed comments are not undoable).
          onClick={() => (confirmClear ? onClearAll() : setConfirmClear(true))}
          onBlur={() => setConfirmClear(false)}
          data-testid="review-tray-clear"
        >
          {confirmClear
            ? t('ui.ReviewCommentsTray.confirmClear', { count: comments.length })
            : t('ui.ReviewCommentsTray.clearAll')}
        </button>
      </div>}
      <ul>
        {comments.map((c, i) => (
          <Fragment key={c.id}>
            {c.file && c.file !== comments[i - 1]?.file && (
              <li className="px-3 pt-2 text-[11.5px] font-semibold text-[var(--color-text)] truncate" title={c.file} data-testid="review-tray-file">
                {c.file.split('/').pop()}
              </li>
            )}
            <CommentItem comment={c} onUpdate={onUpdate} onRemove={onRemove} editors={editors} />
          </Fragment>
        ))}
      </ul>
      {round?.list(onClose)}
    </div>,
    document.body,
  );
}

export default function ReviewCommentsTray({ comments, going = 0, busy = false, onUpdate, onRemove, onClearAll, onSendAll, round }: ReviewCommentsTrayProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const chipRef = useRef<HTMLSpanElement>(null);        // what opens the list: a press on it is not one outside
  const close = useCallback(() => setOpen(false), []);

  // Nothing left to show → nothing to keep open.
  const some = comments.length > 0 || !!round;
  useEffect(() => { if (!some) setOpen(false); }, [some]);
  const ask = !!round?.ask;
  const { onOpen, onAsked } = round ?? {};
  useEffect(() => {
    if (!ask) return;
    onOpen?.();
    onAsked?.();
    setOpen(true);
  }, [ask, onOpen, onAsked]);
  const toggle = (e: React.MouseEvent<HTMLElement>) => {
    e.currentTarget.focus({ preventScroll: true });          // WebKit gives a clicked button none
    if (!open) onOpen?.();
    setOpen(!open);
  };
  // the list is at the end of the document: the keys go into it, and back to what opened it
  const listRef = useRef<HTMLDivElement>(null);
  useLayerFocus(open && some, listRef, { trap: false, fallback: () => chipRef.current?.querySelector('button') ?? null });

  if (!some && going === 0) return null;
  const onTheWay = going > 0 && (
    <span className="canvas-bar-num" title={t('ui.ReviewCommentsTray.goingTitle')} data-testid="review-tray-going">
      {t('ui.ReviewCommentsTray.going', { count: going })}
    </span>
  );
  if (!some) return <div className="flex items-center" data-testid="review-tray">{onTheWay}</div>;

  return (
    <div className="flex items-center gap-1" data-testid="review-tray">
      {onTheWay}
      <span role="status" className={busy ? 'canvas-bar-num inline-flex items-center gap-1' : 'sr-only'} data-testid="review-tray-busy">
        {busy && <><span className="material-symbols-outlined icon-xs animate-spin" aria-hidden="true">progress_activity</span>{t('ui.ReviewCommentsTray.preparing')}</>}
      </span>
      <span ref={chipRef} className="inline-flex items-center gap-1">
      {round && (
        <button
          type="button"
          onClick={toggle}
          aria-expanded={open}
          className={clsx('btn-sm btn-ghost', open && 'bg-[var(--color-hover)]')}
          title={t('ui.ReviewCommentsTray.showList')}
          aria-label={round.words || t('ui.CanvasReview.goneTitle')}
          data-testid="round-words"
        >
          <span className="material-symbols-outlined icon-xs" aria-hidden="true">checklist</span>
          <span className="canvas-bar-long">{round.words || t('ui.CanvasReview.goneTitle')}</span>
          <span className="canvas-bar-short" aria-hidden="true">{round.short}</span>
        </button>
      )}
      {comments.length > 0 && <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        className={clsx(
          'btn-sm btn-ghost review-count',
          open && 'bg-amber-500/15',
        )}
        data-testid="review-tray-count"
        title={t('ui.ReviewCommentsTray.showList')}
        aria-label={t('ui.ReviewCommentsTray.count', { count: comments.length })}
      >
        <span className="material-symbols-outlined icon-xs">comment</span>
        <span className="canvas-bar-long">{t('ui.ReviewCommentsTray.count', { count: comments.length })}</span>
        <span className="canvas-bar-short" aria-hidden="true">{comments.length}</span>
      </button>}
      </span>
      {comments.length > 0 && <button
        type="button"
        className="btn-sm btn-primary disabled:opacity-50 disabled:cursor-default"
        onClick={() => { setOpen(false); onSendAll(); }}
        disabled={busy}
        aria-busy={busy}
        data-testid="review-tray-send"
        title={t('ui.ReviewCommentsTray.sendTitle', { count: comments.length })}
        aria-label={t('ui.ReviewCommentsTray.send')}
      >
        <span className="material-symbols-outlined icon-xs">send</span>
        <span className="canvas-bar-long">{t('ui.ReviewCommentsTray.send')}</span>
      </button>}
      {open && (
        <TrayList
          listRef={listRef}
          chipRef={chipRef}
          onClose={close}
          comments={comments}
          onUpdate={onUpdate}
          onRemove={onRemove}
          onClearAll={onClearAll}
          round={round}
        />
      )}
    </div>
  );
}
