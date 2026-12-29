/**
 * VersionView — an older version of the file, read-only, over the file's own place, and the line
 * that says so with the two ways on: back to the newest, or restore this one.
 *
 * Drawn as the file is: Markdown and the other previews, text, a table; a page in the same
 * sandboxed frame (HtmlRenderer with the version's address: no script of the app's in it, no
 * comments), a picture or a PDF by its address. What has no view here can still be restored.
 *
 * A restore asks nothing, because it can be undone: what it replaces is a version first. When
 * the file is not the one the list was read with, nothing is written and the person is asked.
 *
 * @exports VersionView
 */
import { lazy, Suspense, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ToastContext } from '../../../contexts/ToastContext';
import { isGone, isNotText, listVersions, restoreVersion, versionText, versionUrl, type FileVersion } from '../../../services/canvasVersions';
import ConfirmDialog from '../../common/ConfirmDialog';
import { canDrawPreview, PreviewBody, previewKindOf } from '../../common/filePreviews';
import { useSelectAll } from '../../common/useSelectAll';
import { shouldProcessSync } from '../../common/editorLimits';
import { CanvasChat } from '../canvasChat';
import type { FileViewType } from '../utils/fileViewTypes';
import { ReviewContext, type FileReview } from './fileReview';

const ImageRenderer = lazy(() => import('../renderers/ImageRenderer'));
const PdfRenderer = lazy(() => import('../renderers/PdfRenderer'));
const HtmlRenderer = lazy(() => import('../renderers/HtmlRenderer'));
const CsvRenderer = lazy(() => import('../renderers/CsvRenderer'));
const LongTextEditor = lazy(() => import('../../common/longText/LongTextEditor'));

const BY_ADDRESS: Partial<Record<FileViewType, true>> = { image: true, pdf: true, 'html-preview': true };
const AS_TEXT: Partial<Record<FileViewType, true>> = { text: true, markdown: true, svg: true, csv: true };

const statusOf = (e: unknown) => (e as { statusCode?: number })?.statusCode ?? (e as { response?: { status?: number } })?.response?.status;

type Trouble = 'gone' | 'noView' | 'failed';

function Body({ version, review, viewType, fileName, onGone }: {
  version: FileVersion; review: FileReview; viewType: FileViewType; fileName: string;
  /** It is not kept any more: there is nothing to restore either. */
  onGone: () => void;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState<{ of: string; is?: string; not?: Trouble } | null>(null);
  const [tries, setTries] = useState(0);
  const asText = !!AS_TEXT[viewType];
  const { session, path } = review;
  const box = useRef<HTMLDivElement>(null);
  useSelectAll(box, box, true);
  useEffect(() => {
    if (!asText) return undefined;
    let live = true;
    versionText(version, session).then((is) => { if (live) setText({ of: version.id, is }); }, (e) => {
      if (!live) return;
      setText({ of: version.id, not: isGone(e) ? 'gone' : isNotText(e) ? 'noView' : 'failed' });
      if (isGone(e)) onGone();
    });
    return () => { live = false; };
  }, [asText, version, session, tries, onGone]);

  const say = (words: string) => <p className="p-6 text-center text-sm text-[var(--color-text-muted)]" role="status" data-testid="version-note">{words}</p>;
  const about = { filePath: path, fileName };
  if (BY_ADDRESS[viewType]) {
    if (text?.of === version.id && text.not) return say(t('ui.CanvasReview.noView'));
    const src = versionUrl(version.id, session);
    return (
      // no chat and no round: an older version is only looked at
      <CanvasChat.Provider value={null}><ReviewContext.Provider value={null}>
      <Suspense fallback={say(t('common.loading'))}>
        {viewType === 'image' && <ImageRenderer key={version.id} {...about} mimeType="" src={src} onUnsupported={() => setText({ of: version.id, not: 'noView' })} />}
        {viewType === 'pdf' && <PdfRenderer key={version.id} {...about} src={src} />}
        {viewType === 'html-preview' && <HtmlRenderer key={version.id} {...about} src={src} />}
      </Suspense>
      </ReviewContext.Provider></CanvasChat.Provider>
    );
  }
  if (!asText) return say(t('ui.CanvasReview.noView'));
  if (text?.of !== version.id) return say(t('common.loading'));
  if (text.not === 'failed') {
    return (
      <div className="flex flex-col items-center gap-1">
        {say(t('ui.CanvasReview.versionNotLoaded'))}
        <button type="button" className="btn-sm btn-soft" onClick={() => { setText(null); setTries((n) => n + 1); }}>{t('ui.CanvasReview.tryAgain')}</button>
      </div>
    );
  }
  if (text.is === undefined) return say(t(text.not === 'gone' ? 'ui.CanvasReview.versionGone' : 'ui.CanvasReview.noView'));
  if (viewType === 'csv') return <Suspense fallback={say(t('common.loading'))}><CsvRenderer key={version.id} {...about} content={text.is} /></Suspense>;
  const kind = previewKindOf(fileName);
  if (!(kind && canDrawPreview(kind, text.is)) && !shouldProcessSync(text.is.length)) {
    return (
      <div className="relative h-full">
        <Suspense fallback={say(t('common.loading'))}><LongTextEditor value={text.is} readOnly bottomPad={56} label={t('ui.CanvasReview.version', { n: version.n })} /></Suspense>
      </div>
    );
  }
  return (
    <div ref={box} className="h-full overflow-auto p-6 pb-14" tabIndex={0} role="document" aria-label={t('ui.CanvasReview.version', { n: version.n })}>
      {kind && canDrawPreview(kind, text.is)
        ? <PreviewBody kind={kind} content={text.is} basePath={path.includes('/') ? path.replace(/\/[^/]*$/, '') : ''} />
        : <pre className="m-0 whitespace-pre-wrap font-mono text-sm leading-6 [overflow-wrap:anywhere]">{text.is}</pre>}
    </div>
  );
}

export function VersionView({ review, version, viewType, fileName, unsaved, readOnly, onRestored }: {
  review: FileReview;
  version: FileVersion;
  viewType: FileViewType;
  fileName: string;
  /** The editor holds text that is not saved: a restore would leave it on an older version. */
  unsaved: boolean;
  readOnly: boolean;
  /** The file is that version now: read it again. */
  onRestored: () => void;
}) {
  const { t } = useTranslation();
  const toast = useContext(ToastContext);
  const [busy, setBusy] = useState(false);
  // the file changed since the list was read: what it is now, to be replaced when they say so
  const [found, setFound] = useState<string | null>(null);
  const live = useRef(true);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  const [gone, setGone] = useState(false);
  const isLost = useCallback(() => setGone(true), []);
  const could = !!review.file?.restorable && !readOnly && !gone;
  const mayRestore = could && !review.running;
  const why = !could ? null : review.running ? 'ui.CanvasReview.restoreRunning' : unsaved ? 'ui.CanvasReview.restoreUnsaved' : null;

  const restore = async (expected: string) => {
    if (busy) return;
    setBusy(true);
    setFound(null);
    try {
      await restoreVersion(version.id, expected);
      review.focusMenu.current = true;
      onRestored();
      toast?.addToast({ severity: 'success', message: t('ui.CanvasReview.restored', { n: version.n }), autoDismiss: true, id: 'canvas-restore' });
    } catch (e) {
      try {
        if (statusOf(e) !== 409) throw e;
        const { revision } = await listVersions(review.session, review.path);
        if (live.current) setFound(revision);
      } catch (error) {
        toast?.addToast({ severity: 'error', message: t('ui.CanvasReview.restoreFailed', { reason: (error as { message?: string })?.message ?? String(error) }), id: 'canvas-restore' });
      }
    } finally { if (live.current) setBusy(false); }
  };

  return (
    <div className="flex h-full flex-col bg-[var(--color-card)]" data-testid="version-view">
      <div className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-b border-[var(--color-border)] bg-[color-mix(in_srgb,var(--color-text)_7%,var(--color-card))] px-3 py-1.5 text-[12.5px] text-[var(--color-text)]" data-testid="version-line">
        <span className="material-symbols-outlined icon-sm text-[var(--color-text-muted)]" aria-hidden="true">history</span>
        <span>{t('ui.CanvasReview.lookingAt', { n: version.n })}</span>
        <span className="mr-auto text-[var(--color-text-muted)]" data-testid="version-why">{why && t(why)}</span>
        <button type="button" className="btn-sm btn-ghost" onClick={(e) => { e.currentTarget.blur(); review.focusMenu.current = true; review.see(null); }} data-testid="version-back">{t('ui.CanvasReview.backToNewest')}</button>
        {mayRestore && (
          <button type="button" className="btn-sm btn-soft" disabled={busy || unsaved} onClick={() => { void restore(review.file!.revision); }}
            title={t('ui.CanvasReview.restoreTitle')} data-testid="version-restore">{t('ui.CanvasReview.restore')}</button>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-hidden"><Body version={version} review={review} viewType={viewType} fileName={fileName} onGone={isLost} /></div>
      <ConfirmDialog
        isOpen={found !== null}
        onClose={() => setFound(null)}
        onConfirm={() => { void restore(found!); }}
        variant="warning"
        title={t('ui.FileEditorCore.conflictTitle')}
        message={<><strong>{fileName}</strong>{t('ui.CanvasReview.restoreConflict', { n: version.n })}</>}
        confirmText={t('ui.CanvasReview.restoreAnyway')}
      />
    </div>
  );
}
