/**
 * PdfRenderer — Renders PDF documents within the FileViewer.
 *
 * Uses react-pdf v10 to display PDF pages from base64-encoded content.
 * Supports page navigation, zoom controls (fit-width, fit-page, manual),
 * drawn in the file's bar (ViewerBar).
 */

import { useState, useCallback, useMemo, useRef, memo } from 'react';
import { Document, Page, pdfjs } from 'react-pdf';
import { useTranslation } from 'react-i18next';
import { BarButton, BarControls, BarRule } from '../ViewerBar';
import { rawFileUrl } from '../utils/rawFileUrl';
import 'react-pdf/dist/Page/AnnotationLayer.css';
import 'react-pdf/dist/Page/TextLayer.css';

// Configure pdf.js worker for react-pdf v10
pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString();

interface RendererProps {
  filePath: string;
  fileName: string;
  content: string | null;
  encoding: 'utf-8' | 'base64';
  mimeType: string;
  fileSize: number;
  /** Another address than the file's: an older version of it. */
  src?: string;
}

/** Zoom presets and constraints. */
const MIN_ZOOM = 0.25;
const MAX_ZOOM = 4.0;
const ZOOM_STEP = 0.25;
const DEFAULT_ZOOM_PCT = 100;

type ZoomMode = 'fit-width' | 'fit-page' | 'manual';

/**
 * PdfRenderer displays a PDF from base64-encoded content with page navigation
 * and zoom controls. It renders the current page plus one buffer page for
 * smoother scrolling.
 */
const PdfRenderer = memo(function PdfRenderer({
  filePath,
  content,
  fileName,
  src,
}: RendererProps) {
  const { t } = useTranslation();
  const [numPages, setNumPages] = useState<number>(0);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [zoomMode, setZoomMode] = useState<ZoomMode>('fit-width');
  const [zoomPct, setZoomPct] = useState<number>(DEFAULT_ZOOM_PCT);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const rootRef = useRef<HTMLDivElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // Decode base64 content to Uint8Array for react-pdf (memoized to prevent re-load on every render)
  const pdfData = useMemo(() => {
    if (!content) return null;
    try {
      const binaryString = atob(content);
      const bytes = new Uint8Array(binaryString.length);
      for (let i = 0; i < binaryString.length; i++) {
        bytes[i] = binaryString.charCodeAt(i);
      }
      return bytes;
    } catch {
      return null;
    }
  }, [content]);

  // Stream from the raw endpoint (Cycle C, run_b454ce39) — react-pdf v10 accepts
  // a URL string as `file`; avoids decoding a whole base64 PDF into a Uint8Array
  // held in memory. Falls back to the in-memory bytes only if a caller still
  // passes base64 `content` (backward-compat; FileViewer no longer does).
  const fileSource = useMemo(
    () => (content ? (pdfData ? { data: pdfData } : null)
                   : src ?? rawFileUrl(filePath)),
    [content, pdfData, filePath, src],
  );

  /** Calculate pixel width for current zoom mode. */
  const getPageWidth = useCallback((): number | undefined => {
    const container = containerRef.current;
    if (!container) return undefined;
    const containerWidth = container.clientWidth - 48; // padding
    if (zoomMode === 'fit-width') return containerWidth;
    if (zoomMode === 'manual') return (containerWidth * zoomPct) / 100;
    // fit-page: handled via height prop, width auto
    return undefined;
  }, [zoomMode, zoomPct]);

  /** Calculate pixel height for fit-page mode. */
  const getPageHeight = useCallback((): number | undefined => {
    if (zoomMode !== 'fit-page') return undefined;
    const container = containerRef.current;
    if (!container) return undefined;
    return container.clientHeight - 80; // leave room for nav
  }, [zoomMode]);

  // --- Handlers ---

  const onDocumentLoadSuccess = useCallback(
    ({ numPages: total }: { numPages: number }) => {
      setNumPages(total);
      setCurrentPage(1);
      setLoading(false);
      setError(null);
    },
    [],
  );

  const onDocumentLoadError = useCallback((err: Error) => {
    console.error('PDF load error:', err);
    setError(err.message || t('ui.PdfRenderer.loadFailed'));
    setLoading(false);
  }, [t]);

  const goToPage = useCallback(
    (page: number) => {
      const clamped = Math.max(1, Math.min(page, numPages));
      setCurrentPage(clamped);
    },
    [numPages],
  );

  const prevPage = useCallback(() => goToPage(currentPage - 1), [currentPage, goToPage]);
  const nextPage = useCallback(() => goToPage(currentPage + 1), [currentPage, goToPage]);
  // From the bar. On the first and last page the clicked button goes off and loses the focus:
  // the document takes it, so the arrow keys still turn the page.
  const turn = (by: 1 | -1) => {
    goToPage(currentPage + by);
    if (currentPage + by <= 1 || currentPage + by >= numPages) rootRef.current?.focus({ preventScroll: true });
  };

  const handleFitWidth = useCallback(() => {
    setZoomMode('fit-width');
  }, []);

  const handleFitPage = useCallback(() => {
    setZoomMode('fit-page');
  }, []);

  const handleZoomIn = useCallback(() => {
    setZoomMode('manual');
    setZoomPct((prev) => Math.min(prev + ZOOM_STEP * 100, MAX_ZOOM * 100));
  }, []);

  const handleZoomOut = useCallback(() => {
    setZoomMode('manual');
    setZoomPct((prev) => Math.max(prev - ZOOM_STEP * 100, MIN_ZOOM * 100));
  }, []);

  // Left / right turn the page while focus is in this viewer. A window listener took the
  // arrows from the message box beside it; up / down are left to scrolling.
  const handleKeyDown = useCallback((e: React.KeyboardEvent) => {
    if (e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    if (e.key === 'ArrowLeft') prevPage(); else nextPage();
  }, [prevPage, nextPage]);

  // --- No content ---
  // fileSource is the /raw URL string (streaming path) OR {data} (base64 fallback).
  // Only truly absent when neither content nor filePath produced a source.
  if (!fileSource) {
    return (
      <div className="flex flex-col items-center justify-center h-full text-[var(--color-text-muted)]">
        <span className="material-symbols-outlined icon-xl mb-2">picture_as_pdf</span>
        <p className="text-sm">{t('ui.PdfRenderer.noContent')}</p>
      </div>
    );
  }

  // --- Error state ---
  if (error) {
    return (
      <div className="flex flex-col items-center justify-center h-full p-6 text-center">
        <span className="material-symbols-outlined icon-xl text-red-400 mb-3">error</span>
        <p className="text-sm font-medium text-[var(--color-text)] mb-1">
          {t('ui.PdfRenderer.renderFailed')}
        </p>
        <p className="text-xs text-[var(--color-text-muted)] max-w-md">{error}</p>
        <p className="text-xs text-[var(--color-text-muted)] mt-2">{fileName}</p>
      </div>
    );
  }

  // Buffer page: render next page for smoother experience
  const bufferPage = currentPage < numPages ? currentPage + 1 : null;

  return (
    // Focusable by script and click only. The bar's buttons are drawn outside this element but
    // are its children for React, so the arrow keys work from them too.
    <div ref={rootRef} className="flex flex-col h-full outline-none" tabIndex={-1} onKeyDown={handleKeyDown} data-testid="pdf-viewer">
      <BarControls>
        <BarButton icon="chevron_left" title={t('ui.PdfRenderer.previousPage')} onClick={() => turn(-1)} disabled={currentPage <= 1} />
        <span className="canvas-bar-num">
          {loading ? '…' : t('ui.PdfRenderer.pageOf', { page: currentPage, total: numPages })}
        </span>
        <BarButton icon="chevron_right" title={t('ui.PdfRenderer.nextPage')} onClick={() => turn(1)} disabled={currentPage >= numPages} />
        <BarRule />
        <BarButton icon="width_normal" title={t('ui.PdfRenderer.fitWidth')} on={zoomMode === 'fit-width'} onClick={handleFitWidth} />
        <BarButton icon="fit_page" title={t('ui.PdfRenderer.fitPage')} on={zoomMode === 'fit-page'} onClick={handleFitPage} />
        <BarButton icon="remove" title={t('ui.PdfRenderer.zoomOut')} onClick={handleZoomOut} />
        {zoomMode === 'manual' && <span className="canvas-bar-num">{zoomPct}%</span>}
        <BarButton icon="add" title={t('ui.PdfRenderer.zoomIn')} onClick={handleZoomIn} />
      </BarControls>

      {/* PDF content area */}
      <div
        ref={containerRef}
        tabIndex={0}
        role="region"
        aria-label={fileName}
        className="outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-[var(--color-primary)] flex-1 overflow-auto flex flex-col items-center py-4 px-6 bg-[var(--color-bg)]"
      >
        {loading && (
          <div className="flex items-center gap-2 text-[var(--color-text-muted)] py-12">
            <span className="material-symbols-outlined icon-sm animate-spin">progress_activity</span>
            <span className="text-sm">{t('ui.PdfRenderer.loadingPdf')}</span>
          </div>
        )}

        <Document
          file={fileSource}
          onLoadSuccess={onDocumentLoadSuccess}
          onLoadError={onDocumentLoadError}
          loading={null}
          className="flex flex-col items-center gap-4"
        >
          {/* Current page */}
          <div className="shadow-lg rounded border border-[var(--color-border)]">
            <Page
              pageNumber={currentPage}
              width={getPageWidth()}
              height={getPageHeight()}
              loading={
                <div className="flex items-center justify-center p-12 text-[var(--color-text-muted)]">
                  <span className="material-symbols-outlined icon-sm animate-spin mr-2">progress_activity</span>
                  <span className="text-sm">{t('ui.PdfRenderer.renderingPage', { page: currentPage })}</span>
                </div>
              }
            />
          </div>

          {/* Buffer page (next page, pre-rendered for smooth scroll) */}
          {bufferPage && (
            <div className="shadow-lg rounded border border-[var(--color-border)]">
              <Page
                pageNumber={bufferPage}
                width={getPageWidth()}
                height={getPageHeight()}
                loading={
                  <div className="flex items-center justify-center p-12 text-[var(--color-text-muted)]">
                    <span className="text-sm">{t('ui.PdfRenderer.renderingPage', { page: bufferPage })}</span>
                  </div>
                }
              />
            </div>
          )}
        </Document>
      </div>
    </div>
  );
});

export default PdfRenderer;
