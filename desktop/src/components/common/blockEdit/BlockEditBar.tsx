/**
 * BlockEditBar — the one short line of direct editing, above the file's bar: how to save
 * while a box is open, "Changed · Undo" after a save, or why a double click did not open a
 * box. The last two leave by themselves; the Undo waits while the pointer or the focus is on
 * it. The preview keeps the caret above this line (useBlockEdit `follow`). Words changed in a
 * page say it with this line too (`page`).
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { BlockEditNote } from './useBlockEdit';

const TEXT: Record<BlockEditNote['kind'], string> = {
  changed: 'ui.BlockEdit.changed',
  readonly: 'ui.BlockEdit.readonly',
  running: 'ui.BlockEdit.running',
  tooLarge: 'ui.BlockEdit.tooLarge',
  noBlock: 'ui.BlockEdit.noBlock',
  choose: 'ui.PageEdit.choose',
};
const STAYS_MS = { changed: 8000, why: 5000 };

export function BlockEditBar({ note, open, hintId, canUndo, onUndo, onGone, page }: {
  note: BlockEditNote | null;
  /** A box is open: the line says how to leave it. */
  open: boolean;
  hintId: string;
  canUndo: boolean;
  onUndo: () => void;
  onGone: () => void;
  /** Over a framed page (file-viewer/pageEdit): its bar is below it, not on it, and a key
   *  pressed in the page is the page's, so there is none for Undo. */
  page?: boolean;
}) {
  const { t } = useTranslation();
  const [held, setHeld] = useState(false);
  const id = note?.id;
  const changed = note?.kind === 'changed';
  useEffect(() => {
    if (id === undefined || held) return;
    const timer = setTimeout(onGone, changed ? STAYS_MS.changed : STAYS_MS.why);
    return () => clearTimeout(timer);
  }, [id, changed, held, onGone]);
  useEffect(() => { if (id === undefined) setHeld(false); }, [id]);
  return (
    <div className={`absolute inset-x-2 ${page ? 'bottom-3' : 'bottom-[52px]'} z-[4] flex justify-center pointer-events-none`}>
      {open && (
        <div id={hintId} className="max-w-full rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-1 text-[11.5px] text-[var(--color-text-muted)] shadow-lg" data-testid="block-edit-hint">
          {t('ui.BlockEdit.boxHint')}
        </div>
      )}
      {/* always there: a status region is read out only when its text changes under it */}
      <div role="status" className="max-w-full">
        {!open && note && (
          <div
            className="flex items-center gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-1.5 text-[12.5px] text-[var(--color-text)] shadow-lg pointer-events-auto"
            onMouseEnter={() => setHeld(true)}
            onMouseLeave={() => setHeld(false)}
            onFocus={() => setHeld(true)}
            onBlur={() => setHeld(false)}
            data-testid={changed ? 'block-edit-changed' : 'block-edit-why'}
          >
            <span>{t(TEXT[note.kind])}</span>
            {changed && canUndo && (
              <>
                <span aria-hidden="true">·</span>
                <button type="button" className="btn-sm btn-soft" onClick={onUndo} title={page ? undefined : t('ui.BlockEdit.undoTitle')} data-testid="block-edit-undo">
                  {t('ui.BlockEdit.undo')}
                </button>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
