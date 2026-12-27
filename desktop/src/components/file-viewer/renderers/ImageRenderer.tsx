/**
 * ImageRenderer -- Renders images the webview can decode (PNG, JPG, GIF, WebP, AVIF, BMP,
 * ICO, and HEIC/TIFF where the platform can — macOS WebKit; onUnsupported otherwise)
 * with zoom/pan controls ported from BinaryPreviewModal.
 *
 * Features:
 *   - Renders from base64 data-URI
 *   - Mouse-wheel zoom (0.1x -- 10x, step 0.1)
 *   - Click-drag panning when zoomed > 1x
 *   - Fit / 100% / zoom out / zoom in, in the file's bar (ViewerBar)
 *   - Checkerboard background for transparency (PNG, WebP)
 *   - Reports natural dimensions via onStatusInfo on load
 */
import { useState, useRef, useCallback, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { BarButton, BarControls } from '../ViewerBar';
import { rawFileUrl } from '../utils/rawFileUrl';

interface RendererProps {
  filePath: string;
  fileName: string;
  content: string | null;
  encoding: 'utf-8' | 'base64';
  mimeType: string;
  fileSize: number;
  onStatusInfo?: (info: { dimensions?: string; pageInfo?: string; rowColCount?: string; customInfo?: string }) => void;
  /** The image could not be decoded here (e.g. HEIC/TIFF outside WebKit). */
  onUnsupported?: () => void;
}

const MIN_ZOOM = 0.1;
const MAX_ZOOM = 10;
const ZOOM_STEP = 0.1;

export default function ImageRenderer({
  filePath,
  fileName,
  content,
  mimeType,
  onStatusInfo,
  onUnsupported,
}: RendererProps) {
  const { t } = useTranslation();
  const [scale, setScale] = useState(1);
  const [translate, setTranslate] = useState({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 });
  const [fitMode, setFitMode] = useState(true);

  const containerRef = useRef<HTMLDivElement>(null);

  /* ------------------------------------------------------------------ */
  /*  Zoom helpers                                                       */
  /* ------------------------------------------------------------------ */

  const clampZoom = (val: number) => Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, val));

  const resetToFit = useCallback(() => {
    setScale(1);
    setTranslate({ x: 0, y: 0 });
    setFitMode(true);
  }, []);

  const resetTo100 = useCallback(() => {
    setScale(1);
    setTranslate({ x: 0, y: 0 });
    setFitMode(false);
  }, []);

  const zoomIn = useCallback(() => {
    setScale((prev) => clampZoom(prev + ZOOM_STEP));
    setFitMode(false);
  }, []);

  const zoomOut = useCallback(() => {
    setScale((prev) => clampZoom(prev - ZOOM_STEP));
    setFitMode(false);
  }, []);

  /* ------------------------------------------------------------------ */
  /*  Mouse wheel zoom                                                   */
  /* ------------------------------------------------------------------ */

  const handleWheel = useCallback((e: React.WheelEvent) => {
    e.preventDefault();
    setScale((prev) => clampZoom(prev + (e.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP)));
    setFitMode(false);
  }, []);

  /* ------------------------------------------------------------------ */
  /*  Click-drag pan (only when zoomed > 1x)                             */
  /* ------------------------------------------------------------------ */

  const handleMouseDown = useCallback(
    (e: React.MouseEvent) => {
      if (scale <= 1 && fitMode) return;
      e.preventDefault();
      setIsDragging(true);
      setDragStart({ x: e.clientX - translate.x, y: e.clientY - translate.y });
    },
    [scale, fitMode, translate],
  );

  const handleMouseMove = useCallback(
    (e: React.MouseEvent) => {
      if (!isDragging) return;
      setTranslate({
        x: e.clientX - dragStart.x,
        y: e.clientY - dragStart.y,
      });
    },
    [isDragging, dragStart],
  );

  const handleMouseUp = useCallback(() => {
    setIsDragging(false);
  }, []);

  /* ------------------------------------------------------------------ */
  /*  Image load -- report dimensions                                    */
  /* ------------------------------------------------------------------ */

  const handleImageLoad = useCallback(
    (e: React.SyntheticEvent<HTMLImageElement>) => {
      const img = e.currentTarget;
      onStatusInfo?.({ dimensions: `${img.naturalWidth} × ${img.naturalHeight}` });
    },
    [onStatusInfo],
  );

  /* Reset zoom/pan on file switch. Keyed on filePath (NOT content): the
   * streaming path (Cycle C) makes content always '' , so a [content] dep would
   * never fire on an image→image switch, carrying the prior image's zoom over
   * (Gate-2 HIGH). filePath is the real "which image" signal. */
  useEffect(() => {
    resetToFit();
  }, [filePath, content, resetToFit]);

  // Stream from the raw endpoint (Cycle C, run_b454ce39) — same pattern as
  // Video/AudioRenderer. Avoids the +33% base64 bloat + a decoded copy pinned in
  // the JS content cache until tab close. Falls back to a base64 data-URI only if
  // a caller still passes `content` (backward-compat; FileViewer no longer does).
  const rawUrl = rawFileUrl(filePath);
  const imgSrc = content ? `data:${mimeType};base64,${content}` : rawUrl;
  const showCheckerboard = /png|webp|avif|gif|svg/i.test(mimeType);
  const canPan = scale > 1 || !fitMode;

  return (
    <div className="flex flex-col h-full w-full">
      <BarControls>
        <BarButton icon="fit_screen" label={t('ui.HtmlRenderer.fit')} title={t('ui.ImageRenderer.fitTitle')} on={fitMode} onClick={resetToFit} />
        <BarButton label="100%" title={t('ui.ImageRenderer.actualSizeTitle')} onClick={resetTo100} />
        <BarButton icon="remove" title={t('ui.ImageRenderer.zoomOut')} onClick={zoomOut} />
        {!fitMode && <span className="canvas-bar-num">{Math.round(scale * 100)}%</span>}
        <BarButton icon="add" title={t('ui.ImageRenderer.zoomIn')} onClick={zoomIn} />
      </BarControls>

      {/* Image canvas */}
      <div
        ref={containerRef}
        className="flex-1 overflow-hidden flex items-center justify-center min-h-0"
        style={{
          cursor: canPan ? (isDragging ? 'grabbing' : 'grab') : 'default',
          /* Checkerboard pattern for transparency */
          ...(showCheckerboard
            ? {
                backgroundImage:
                  'linear-gradient(45deg, var(--color-hover) 25%, transparent 25%), ' +
                  'linear-gradient(-45deg, var(--color-hover) 25%, transparent 25%), ' +
                  'linear-gradient(45deg, transparent 75%, var(--color-hover) 75%), ' +
                  'linear-gradient(-45deg, transparent 75%, var(--color-hover) 75%)',
                backgroundSize: '20px 20px',
                backgroundPosition: '0 0, 0 10px, 10px -10px, -10px 0px',
              }
            : {}),
        }}
        onWheel={handleWheel}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseUp}
      >
        <img
          src={imgSrc}
          alt={fileName}
          onLoad={handleImageLoad}
          onError={() => onUnsupported?.()}
          draggable={false}
          style={{
            ...(fitMode
              ? { objectFit: 'contain' as const, maxWidth: '100%', maxHeight: '100%' }
              : {}),
            transform: `translate(${translate.x}px, ${translate.y}px) scale(${scale})`,
            transformOrigin: 'center center',
            transition: isDragging ? 'none' : 'transform 0.1s ease-out',
            userSelect: 'none',
          }}
        />
      </div>
    </div>
  );
}
