/**
 * DiffRow — one line of a line diff: the old and the new line number, the sign, the text on
 * its added / removed tint. The one look of a diff line, drawn by the file editor's diff
 * view (FileEditorCore) and by the Swarm Out run pop-up's changes page (swarm-out/RunChanges).
 *
 * @exports DiffRow, diffGutterWidth
 */
/* eslint-disable react-refresh/only-export-components */
import type { ReactNode } from 'react';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
import type { DiffLine } from '../../utils/lineDiff';

/** The content width of a line-number column: its largest number. The column is
 *  ``box-content``, so its padding and divider come on top and never squeeze the digits. */
export function diffGutterWidth(lines: DiffLine[]): string {
  const max = lines.reduce((m, l) => Math.max(m, l.oldLineNumber ?? 0, l.newLineNumber ?? 0), 0);
  return `${Math.max(3, String(max).length)}ch`;
}

export function DiffRow({ line, gutterWidth, className, onClick, label, tail }: {
  line: DiffLine;
  gutterWidth: string;
  className?: string;
  /** the row is a button (the editor's review comments) */
  onClick?: () => void;
  /** Its name as a button. None: it only takes a click, because it holds a button of its own
   *  (what is inside a button is not told to a screen reader). */
  label?: string;
  tail?: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div
      className={clsx(
        'flex',
        line.type === 'added' && 'bg-[var(--color-git-added)]/15',
        line.type === 'removed' && 'bg-[var(--color-git-deleted)]/15',
        className,
      )}
      onClick={onClick}
      role={onClick && label ? 'button' : undefined}
      aria-label={label}
      data-diff={line.type}
    >
      {/* Two distinct gutters: OLD (before) is faint, NEW (after) is normal, separated by a
          2px divider, so the columns read as "before | after" instead of two duplicated
          line-number strips. The tint is gated on line.type so an added row doesn't carry
          a red old-gutter (and vice-versa). */}
      <span
        className={clsx(
          'box-content shrink-0 text-right pr-1 opacity-70 select-none text-[var(--color-text-faint,var(--color-text-muted))]',
          line.type === 'removed' && 'bg-[var(--color-git-deleted)]/[0.08]',
        )}
        style={{ width: gutterWidth }}
        title={t('ui.FileEditorCore.lineBefore')}
      >
        {line.oldLineNumber ?? ''}
      </span>
      <span
        className={clsx(
          'box-content shrink-0 text-right pr-1 pl-1 select-none border-r-2 border-[var(--color-border-strong,var(--color-border))] text-[var(--color-text-muted)]',
          line.type === 'added' && 'bg-[var(--color-git-added)]/[0.08]',
        )}
        style={{ width: gutterWidth }}
        title={t('ui.FileEditorCore.lineAfter')}
      >
        {line.newLineNumber ?? ''}
      </span>
      <span className="shrink-0 w-4 text-center select-none text-[var(--color-text-muted)]">
        {line.type === 'added' ? '+' : line.type === 'removed' ? '-' : ' '}
      </span>
      <span className="flex-1 min-w-0 whitespace-pre-wrap break-words px-2">
        {line.content}
      </span>
      {tail}
    </div>
  );
}
