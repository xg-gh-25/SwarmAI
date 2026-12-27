/**
 * OutputPreview — the picked output beside the Artifacts list: its name, its file shown
 * read-only by the same viewer the Canvas uses, and the two things to do with it.
 *
 * - **Change this** goes back to the chat that made it (the session whose messages name the
 *   outcome most, GET /artifacts/session), with the file open in its Canvas. When no chat is
 *   known, or it cannot be opened, a chat tab gets the request written out, not sent.
 * - **Open in Canvas** shows it beside the current chat.
 *
 * @exports OutputPreview
 */
import { Suspense, lazy, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { OverlayLoading } from './OverlayState';
import { continueInSession } from './continueInSession';
import { radarService, type Product } from '../../services/radar';
import { baseName, outputNames, type Outcome } from './outcomes';

const FileViewer = lazy(() => import('../file-viewer/FileViewer'));
const noop = () => {};

/** The window CustomEvent that opens a file in the current tab's Canvas. */
export const OPEN_FILE_EVENT = 'swarm:open-file';
const openInCanvas = (path: string) => document.dispatchEvent(new CustomEvent(OPEN_FILE_EVENT, { detail: { path } }));
/** Two frames: the tab that was just chosen is on screen, so the file opens in its Canvas and
 *  not in that of the tab left behind (the wait continueInSession makes for the composer). */
const onceShown = (run: () => void) => requestAnimationFrame(() => requestAnimationFrame(run));

async function madeBy(o: Outcome): Promise<string | null> {
  for (const name of outputNames(o)) {
    const id = await radarService.fetchOutputSession(name).catch(() => null);
    if (id) return id;
  }
  return null;
}

export function OutputPreview({ o, file, close, onBack, onDispatch, resumeSession }: {
  o: Outcome; file: Product;
  /** close the page (the file is shown somewhere else) */
  close: () => void;
  /** close the preview: the list has the page to itself again */
  onBack: () => void;
  /** Puts a request in a chat tab, not sent; false when no tab can take it. */
  onDispatch: (prompt: string) => boolean;
  resumeSession?: (session: unknown) => boolean;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  // one object per path: the viewer opens a file when this changes
  const initialFile = useMemo(() => ({ filePath: file.path, fileName: baseName(file.path) }), [file.path]);

  const change = async () => {
    setBusy(true);
    try {
      const sessionId = await madeBy(o);
      const landed = (sessionId && await continueInSession(sessionId, '', resumeSession))
        || onDispatch(t('ui.OutputPreview.changePrompt', { path: file.path }));
      if (!landed) return;
      close();
      onceShown(() => openInCanvas(file.path));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col pr-4" aria-label={o.title} data-testid="output-preview">
      <div className="flex h-14 flex-none items-center gap-2.5 pl-2">
        <h2 className="min-w-0 truncate text-heading font-semibold" title={file.path}>{o.title}</h2>
        {o.files.length > 1 && <span className="min-w-0 truncate text-small text-[var(--color-text-muted)]">{baseName(file.path)}</span>}
        <span className="flex-1" />
        <button type="button" className="btn-md btn-ghost" onClick={() => { close(); openInCanvas(file.path); }} data-testid="output-canvas">
          {t('ui.OutputPreview.openInCanvas')}
        </button>
        <button type="button" className="btn-md btn-primary" onClick={() => { void change(); }} disabled={busy} data-testid="output-change">
          <span className="material-symbols-outlined icon-sm" aria-hidden>edit</span>{t('ui.OutputPreview.change')}
        </button>
        <button type="button" className="icon-btn rounded-full" onClick={onBack} title={t('ui.OutputPreview.close')} aria-label={t('ui.OutputPreview.close')} data-testid="output-close">
          <span className="material-symbols-outlined icon-sm" aria-hidden>close</span>
        </button>
      </div>
      <div className="mb-4 min-h-0 flex-1 overflow-hidden rounded-2xl" data-testid="output-file">
        <Suspense fallback={<OverlayLoading />}>
          <FileViewer variant="panel" readOnly initialFile={initialFile} onClose={noop} />
        </Suspense>
      </div>
    </section>
  );
}
