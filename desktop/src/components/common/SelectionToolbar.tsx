/**
 * SelectionToolbar — what can be done with a selection in a file, just under it: the same in
 * the text editor, its previews and an HTML page. Drawn on <body>: the Canvas column has
 * `contain: layout`, which makes it the containing block of a fixed descendant.
 *
 * @exports SelectionToolbar (default)
 */
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useEscape } from '../../hooks/useLayer';
import { usePressGuard } from '../../hooks/usePressGuard';
import { layoutViewportWidth } from '../../utils/layoutViewport';

export default function SelectionToolbar({ top, left, onComment, onEdit, onDelete, onAttach, onAway, pageText, boxRef }: {
  /** Layout CSS px. */
  top: number;
  left: number;
  onComment: () => void;
  /** Change the block the selection is in, or take the selected text away: only where they can. */
  onEdit?: () => void;
  onDelete?: () => void;
  onAttach: () => void;
  /** Escape, or a press elsewhere in the app: for a selection the app cannot see end (a
   *  framed page's). */
  onAway?: () => void;
  /** A framed page's selection: its script says what it is and where (usePressGuard). */
  pageText?: string;
  /** For a caller that moves it with the text. */
  boxRef?: RefObject<HTMLDivElement | null>;
}) {
  const { t } = useTranslation();
  const ownRef = useRef<HTMLDivElement>(null);
  const ref = boxRef ?? ownRef;
  useEscape(!!onAway, () => onAway?.(), undefined, { fromPage: () => true });
  const { press } = usePressGuard(pageText !== undefined, `${top} ${left} ${pageText}`);
  useEffect(() => {
    if (!onAway) return undefined;
    const onDown = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) onAway(); };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [onAway, ref]);
  // what it offers differs, and so does its width: it stays in the window whole
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => { setWidth(ref.current?.offsetWidth ?? 0); }, [ref, onEdit, onDelete, left]);
  return createPortal(
    <div
      ref={ref}
      className="fixed z-[999] flex flex-wrap items-center gap-1 p-1 w-max max-w-[calc(100*var(--app-vw)-16px)] rounded-lg bg-[var(--color-card)] border border-[var(--color-border)] shadow-lg"
      style={{ top, left: Math.max(8, Math.min(left, layoutViewportWidth() - width - 8)) }}
      onMouseDown={(e) => e.preventDefault()}
      data-testid="selection-toolbar"
    >
      <button className="btn-sm btn-primary" onClick={onComment} data-testid="selection-comment-btn">
        <span className="material-symbols-outlined icon-xs">comment</span>
        {t('ui.FileEditorCore.comment')}
      </button>
      {onEdit && (
        <button className="btn-sm btn-ghost" onClick={onEdit} title={t('ui.BlockEdit.editTitle')} data-testid="selection-edit-btn">
          <span className="material-symbols-outlined icon-xs">edit</span>
          {t('common.button.edit')}
        </button>
      )}
      {onDelete && (
        <button className="btn-sm btn-ghost" onClick={onDelete} data-testid="selection-delete-btn">
          <span className="material-symbols-outlined icon-xs">delete</span>
          {t('common.button.delete')}
        </button>
      )}
      <button className="btn-sm btn-ghost" onClick={press(onAttach)} data-testid="selection-attach-btn">
        <span className="material-symbols-outlined icon-xs">attach_file</span>
        {t('ui.FileEditorCore.attachToChat')}
      </button>
    </div>,
    document.body,
  );
}
