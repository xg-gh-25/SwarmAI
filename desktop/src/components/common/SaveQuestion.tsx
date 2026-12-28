/**
 * SaveQuestion — asked before a person's text would be lost: the file is closed or read again
 * with unsaved edits, or a save was refused because the file on disk is not the one that was
 * edited (`conflict`), or is gone (`gone`). The same for the text editor and for words changed
 * in a page.
 *
 * Only what is seen: whoever asks owns the layer (`useDialogLayer` on `dialogRef`), because
 * the focus goes back to a place of theirs.
 *
 * @exports SaveQuestion (default)
 */
import type { RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import Button from './Button';

export type SaveQuestionAbout = 'close' | 'reload' | 'conflict' | 'gone';

export default function SaveQuestion({ about, fileName, dialogRef, onContinue, onOverwrite, onDiscard }: {
  about: SaveQuestionAbout;
  fileName: string;
  dialogRef: RefObject<HTMLDivElement | null>;
  onContinue: () => void;
  /** Write mine over what is on disk now. */
  onOverwrite: () => void;
  /** Drop mine. */
  onDiscard: () => void;
}) {
  const { t } = useTranslation();
  const refused = about === 'conflict' || about === 'gone';
  return (
    /* pt-11 + max-h-full: kept below the macOS title bar (top 28px, TitleBarStyle::Overlay),
       same as Modal. */
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center px-4 pb-4 pt-11 bg-black/50"
      onMouseDown={(e) => e.stopPropagation()}
    >
      <div ref={dialogRef} role="alertdialog" aria-modal="true" aria-labelledby="unsaved-warning-title" tabIndex={-1}
        className="w-full max-w-md max-h-full overflow-y-auto bg-[var(--color-card)] border border-[var(--color-border)] rounded-xl shadow-2xl p-6 outline-none">
        <div className="flex items-center gap-3 mb-4">
          <span className="material-symbols-outlined icon-md text-[var(--color-warning)]" aria-hidden="true">
            warning
          </span>
          <h3 id="unsaved-warning-title" className="text-lg font-semibold text-[var(--color-text)]">
            {about === 'gone' ? t('ui.FileEditorCore.goneTitle')
              : about === 'conflict' ? t('ui.FileEditorCore.conflictTitle') : t('ui.FileEditorCore.unsavedTitle')}
          </h3>
        </div>
        <p className="text-[var(--color-text-muted)] mb-6">
          {refused ? (
            <><strong>{fileName}</strong>{about === 'gone' ? t('ui.FileEditorCore.goneBody') : t('ui.FileEditorCore.conflictBody')}</>
          ) : (
            <>
              {t('ui.FileEditorCore.unsavedBefore')}<strong>{fileName}</strong>{t('ui.FileEditorCore.unsavedAfter')}
              {about === 'reload'
                ? t('ui.FileEditorCore.unsavedReloadQuestion')
                : t('ui.FileEditorCore.unsavedDiscardQuestion')}
            </>
          )}
        </p>
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="secondary" size="sm" onClick={onContinue} data-testid="unsaved-warning-continue">
            {t('ui.FileEditorCore.continueEditing')}
          </Button>
          {refused && (
            <Button variant="secondary" size="sm" onClick={onOverwrite} data-testid="unsaved-warning-overwrite">
              {about === 'gone' ? t('ui.FileEditorCore.goneSave') : t('ui.FileEditorCore.conflictOverwrite')}
            </Button>
          )}
          {about !== 'gone' && <Button variant="danger" size="sm" onClick={onDiscard} data-testid="unsaved-warning-discard">
            {about === 'conflict' ? t('ui.FileEditorCore.conflictUseDisk')
              : about === 'reload' ? t('ui.FileEditorCore.discardAndReload')
                : t('ui.FileEditorCore.discardChanges')}
          </Button>}
        </div>
      </div>
    </div>
  );
}
