/**
 * ReadOnlyNote — the line above a file in the Canvas that cannot be changed there, and why: it
 * is outside the workspace, or SwarmAI's own (a system file it writes again at every start).
 *
 * @exports ReadOnlyNote (default)
 */
import { useTranslation } from 'react-i18next';

export default function ReadOnlyNote({ outside }: { outside?: boolean }) {
  const { t } = useTranslation();
  return (
    <div
      className="flex items-center gap-2 px-4 py-2 text-xs border-b border-[var(--color-border)] bg-amber-500/10 text-amber-700 dark:text-amber-300 shrink-0"
      data-testid="readonly-banner"
    >
      <span>{t(outside ? 'ui.FileEditorCore.outsideBanner' : 'ui.FileEditorCore.readonlyBanner')}</span>
    </div>
  );
}
