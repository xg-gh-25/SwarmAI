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
 *
 * COMMENTS (docs/design/2026-12-27-canvas-review-in-place.md §3): in comment mode a drag draws
 * a box and a click makes a small one; the comment box opens under it, and only its buttons
 * put a comment into the chat session's list (services/canvasComments). By keyboard: Enter puts
 * a box in the middle of what is shown, the arrows move it, Shift+arrows size it, Enter
 * comments. A box is kept as fractions of the picture (utils/pictureBox) and drawn from where
 * the picture is, so zoom, pan and a new width never move it on the picture. Out of comment
 * mode the picture pans and zooms as ever; the numbers of its comments still open them.
 */
import { useState, useRef, useCallback, useContext, useEffect, useLayoutEffect, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { BarButton, BarControls, BarRule } from '../ViewerBar';
import { CanvasShown } from '../CanvasBeside';
import { CanvasChat, useCommentSession } from '../canvasChat';
import { useReview } from '../review/fileReview';
import { rawFileUrl } from '../utils/rawFileUrl';
import { CommentBox, type PopoverTarget } from '../../common/CommentPopover';
import { useSendComments } from '../../common/SessionCommentsTray';
import { useEscape } from '../../../hooks/useLayer';
import {
  addCanvasComment, onPage, removeCanvasComment, sameFile, updateCanvasComment, useCanvasComments,
} from '../../../services/canvasComments';
import { clientToCssScale, rectToCssScale } from '../../../utils/layoutViewport';
import {
  boxAround, boxOf, inContainer, keptInView, middleOf, moveBox, shownAt, sizeBox, toPicture, toPixels, type Box, type Drawn, type Pt,
} from '../../../utils/pictureBox';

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
  /** Changes when the file was written again: the picture is read again, and what is typed or
   *  zoomed stays. */
  reload?: number;
  /** Another address than the file's: an older version of it. */
  src?: string;
}

/** What the comment box is open on; with an id, the comment being changed. `byKeys`: the box was
 *  put by the keyboard, and is still there when the comment is given up. */
interface OpenBox { n: number; box: Box; id?: string; text?: string; byKeys?: boolean }
/** The picture's element in its container, and the container's own size, layout px. */
interface Laid extends Drawn { roomW: number; roomH: number }
const NOT_LAID: Laid = { left: 0, top: 0, width: 0, height: 0, roomW: 0, roomH: 0 };

/** A press that moves less than this is a click, px. */
const DRAG_PX = 8;
/** An arrow key's step on screen, px. */
const STEP_PX = 8;
const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [-STEP_PX, 0], ArrowRight: [STEP_PX, 0], ArrowUp: [0, -STEP_PX], ArrowDown: [0, STEP_PX],
};

let reads = 0;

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
  reload = 0,
  src,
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

  const startPan = useCallback(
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
      setNatural([img.naturalWidth, img.naturalHeight]);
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

  /* ------------------------------------------------------------------ */
  /*  Comments on a box                                                  */
  /* ------------------------------------------------------------------ */

  const imgRef = useRef<HTMLImageElement>(null);
  const [natural, setNatural] = useState<[number, number]>([0, 0]);
  const [laid, setLaid] = useState<Laid>(NOT_LAID);
  const measure = useCallback(() => {
    const [img, c] = [imgRef.current, containerRef.current];
    if (!img || !c) return;
    const next = { left: img.offsetLeft, top: img.offsetTop, width: img.offsetWidth, height: img.offsetHeight, roomW: c.clientWidth, roomH: c.clientHeight };
    setLaid((was) => ((Object.keys(next) as (keyof Laid)[]).every((k) => was[k] === next[k]) ? was : next));
  }, []);
  // Fit and 100% lay the element out differently, and so does a new picture
  useLayoutEffect(measure, [measure, fitMode, natural]);
  useEffect(() => {
    if (typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(measure);
    [containerRef.current, imgRef.current].forEach((el) => el && ro.observe(el));
    return () => ro.disconnect();
  }, [measure, reload]);
  const at = useMemo(() => shownAt(laid, natural, scale, translate), [laid, natural, scale, translate]);
  const atRef = useRef(at);
  atRef.current = at;

  const session = useCommentSession();
  const chat = useContext(CanvasChat);
  const shown = useContext(CanvasShown);
  const send = useSendComments(session);
  const { pending } = useCanvasComments(session);
  const marks = useMemo(() => onPage(pending.filter((c) => sameFile(c.path, filePath))), [pending, filePath]);
  const [commenting, setCommenting] = useState(false);
  /** the box being drawn, or the one the keyboard put */
  const [draft, setDraft] = useState<Box | null>(null);
  const [open, setOpen] = useState<OpenBox | null>(null);
  const opened = useRef(0);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const openOn = (b: Omit<OpenBox, 'n'>) => { setDraft(null); setOpen({ ...b, n: ++opened.current }); };
  const typed = () => !!open && (inputRef.current?.value ?? '') !== (open.text ?? '');

  const stopDrawing = useRef<(() => void) | null>(null);
  useEffect(() => () => stopDrawing.current?.(), []);
  const leaveMode = () => { stopDrawing.current?.(); setDraft(null); setCommenting(false); };
  useEffect(() => { if (!session) { stopDrawing.current?.(); setDraft(null); setCommenting(false); setOpen(null); } }, [session]);
  // the comment box is a layer of its own above this one
  useEscape(commenting && shown, () => { if (draft) { stopDrawing.current?.(); setDraft(null); } else leaveMode(); });

  /** Where a press is, in the container's layout px (see utils/layoutViewport). */
  const pointOf = (e: { clientX: number; clientY: number }): Pt => {
    const r = containerRef.current!.getBoundingClientRect();
    const [c, k] = [clientToCssScale(), rectToCssScale()];
    return { x: e.clientX * c - r.left * k, y: e.clientY * c - r.top * k };
  };
  const startDrawing = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    stopDrawing.current?.();
    containerRef.current?.focus({ preventScroll: true });
    const from = toPicture(pointOf(e), atRef.current);
    let drawn: Box | null = null;
    let far = false;
    const move = (m: MouseEvent) => {
      far ||= Math.hypot(m.clientX - e.clientX, m.clientY - e.clientY) >= DRAG_PX;
      if (!far) return;
      drawn = boxOf(from, toPicture(pointOf(m), atRef.current), atRef.current);
      setDraft(drawn);
    };
    const stop = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      stopDrawing.current = null;
    };
    const up = () => {
      stop();
      const box = drawn ?? boxAround(from, atRef.current);
      if (box) openOn({ box }); else setDraft(null);
    };
    stopDrawing.current = stop;
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  };
  const handleMouseDown = (e: React.MouseEvent) => {
    if (typed()) {
      // the press stays here: outside the comment box it would drop the typed words
      e.stopPropagation();
      e.preventDefault();
      inputRef.current?.focus();
      return;
    }
    if ((e.target as Element).closest('button')) return;
    if (commenting && !space.current && e.button !== 1) startDrawing(e); else startPan(e);
  };
  // held in comment mode: a drag pans, to get to another part of a picture that is near
  const space = useRef(false);
  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (commenting && e.key === ' ' && e.target === e.currentTarget) { e.preventDefault(); space.current = true; return; }
    if (!commenting || e.target !== e.currentTarget || e.metaKey || e.ctrlKey || e.altKey || stopDrawing.current) return;
    const arrow = ARROWS[e.key];
    if (e.key !== 'Enter' && !(arrow && draft)) return;
    e.preventDefault();
    e.stopPropagation();
    if (!draft) { setDraft(middleOf(at, laid.roomW, laid.roomH)); return; }
    if (e.key === 'Enter') { openOn({ box: draft, byKeys: true }); return; }
    const next = (e.shiftKey ? sizeBox : moveBox)(draft, arrow[0], arrow[1], at);
    setDraft(next);
    const by = keptInView(next, at, laid.roomW, laid.roomH);
    if (by.x || by.y) setTranslate((was) => ({ x: was.x + by.x, y: was.y + by.y }));
  };

  // The place of a comment of the last round, asked for in the list: pointed at for a moment.
  const review = useReview();
  const { goTo, went } = review ?? {};
  const [seen, setSeen] = useState<Box | null>(null);
  useEffect(() => {
    if (!goTo || !went || !sameFile(goTo.comment.path, filePath) || !laid.width || !natural[0]) return;
    went();
    const { box } = goTo.comment.anchor;
    if (!box) return;
    setSeen(box);
    const by = keptInView(box, atRef.current, laid.roomW, laid.roomH);
    if (by.x || by.y) setTranslate((was) => ({ x: was.x + by.x, y: was.y + by.y }));
  }, [goTo, went, filePath, laid, natural]);
  useEffect(() => {
    if (!seen) return undefined;
    const timer = setTimeout(() => setSeen(null), 2500);
    return () => clearTimeout(timer);
  }, [seen]);

  const getTarget = useCallback((): PopoverTarget | null => {
    const c = containerRef.current?.getBoundingClientRect();
    if (!c || !open) return null;
    const k = rectToCssScale();
    const b = inContainer(open.box, at);
    const [x, y] = [(v: number) => Math.min(Math.max(v, 0), laid.roomW), (v: number) => Math.min(Math.max(v, 0), laid.roomH)];
    return { top: c.top * k + y(b.top), bottom: c.top * k + y(b.top + b.height), left: c.left * k + x(b.left) };
  }, [open, at, laid]);
  const closeBox = () => {
    setOpen(null);
    // the keys go back to the picture, unless the person put them elsewhere (Send now: the chat)
    if (document.activeElement?.closest('[role="dialog"]') || document.activeElement === document.body) containerRef.current?.focus({ preventScroll: true });
  };
  /** The box's words into the list: a new comment, or the change of one. Its id. */
  const save = (text: string): string | null => {
    if (!session || !open) return null;
    if (open.id) {
      const id = updateCanvasComment(session, open.id, text);
      // changed words of a comment that is gone meanwhile are a new comment
      if (id || text === open.text) return id;
    }
    return addCanvasComment(session, filePath, text, { kind: 'region', box: open.box, size: natural }).id;
  };

  // The boxes move with the picture: eased while it eases to a zoom, at once when the room
  // it is in changes, as the picture itself does.
  const easedFor = useRef(laid);
  const eased = easedFor.current === laid && !isDragging;
  useEffect(() => { easedFor.current = laid; });
  const boxStyle = (b: Box): React.CSSProperties => ({
    ...inContainer(b, at), ...(eased && { transition: ['left', 'top', 'width', 'height'].map((k) => `${k} 0.1s ease-out`).join(', ') }),
  });
  const draftPx = draft && natural[0] > 0 ? toPixels(draft, natural) : null;

  // Stream from the raw endpoint (Cycle C, run_b454ce39) — same pattern as
  // Video/AudioRenderer. Avoids the +33% base64 bloat + a decoded copy pinned in
  // the JS content cache until tab close. Falls back to a base64 data-URI only if
  // a caller still passes `content` (backward-compat; FileViewer no longer does).
  const rawUrl = src ?? rawFileUrl(filePath);
  // an address of its own for every read: for one it has seen, the webview may show the picture
  // it still holds, also after the file was written again
  const read = useMemo(() => `${Date.now()}-${++reads}`, [filePath, reload]); // eslint-disable-line react-hooks/exhaustive-deps -- a new read, not its value
  const imgSrc = content ? `data:${mimeType};base64,${content}` : src ? rawUrl : `${rawUrl}&v=${read}`;
  const showCheckerboard = /png|webp|avif|gif|svg/i.test(mimeType);
  const canPan = scale > 1 || !fitMode;

  return (
    <div className="flex flex-col h-full w-full">
      {/* a press on the zoom is one outside the comment box: it keeps the typed words too */}
      <div className="contents" onMouseDown={(e) => { if (typed()) e.stopPropagation(); }}>
      <BarControls>
        <BarButton icon="fit_screen" label={t('ui.HtmlRenderer.fit')} title={t('ui.ImageRenderer.fitTitle')} on={fitMode} onClick={resetToFit} />
        <BarButton label="100%" title={t('ui.ImageRenderer.actualSizeTitle')} onClick={resetTo100} />
        <BarButton icon="remove" title={t('ui.ImageRenderer.zoomOut')} onClick={zoomOut} />
        {!fitMode && <span className="canvas-bar-num">{Math.round(scale * 100)}%</span>}
        <BarButton icon="add" title={t('ui.ImageRenderer.zoomIn')} onClick={zoomIn} />
        {chat && (
          <>
            <BarRule />
            {session ? (
              <BarButton icon="add_comment" label={t('ui.FileEditorCore.comment')} on={commenting} disabled={!natural[0]}
                title={t(commenting ? 'ui.HtmlRenderer.leaveCommentTitle' : 'ui.ImageRenderer.commentTitle')}
                // the keys go to the picture: a box can be put with them too
                onClick={() => { if (commenting) leaveMode(); else { setCommenting(true); containerRef.current?.focus({ preventScroll: true }); } }}
                testId="image-comment-mode" />
            ) : (
              <BarButton icon="add_comment" label={t('ui.FileEditorCore.comment')} disabled onClick={() => {}} testId="image-comment-off"
                title={t(chat.sessionId ? 'ui.HtmlRenderer.noCommentHiveTitle' : 'ui.HtmlRenderer.noCommentYetTitle')} />
            )}
          </>
        )}
      </BarControls>
      </div>
      {open && session && (
        <CommentBox
          key={open.n}
          getTarget={getTarget}
          label={t('ui.ImageRenderer.commentOnBox')}
          initialText={open.text}
          placeholder={t('ui.CommentPopover.placeholder')}
          primaryLabel={open.id ? t('ui.CommentPopover.update') : t('common.button.add')}
          onPrimary={(text) => { save(text); closeBox(); }}
          onSendNow={(text) => { const id = save(text); closeBox(); if (id) send([id]); }}
          onDelete={open.id ? () => { removeCanvasComment(session, open.id!); closeBox(); } : undefined}
          onCancel={() => { closeBox(); if (open.byKeys && commenting) setDraft(open.box); }}
          hint={t(open.id ? 'ui.CommentPopover.keyHint' : 'ui.FileEditorCore.addHint')}
          inputRef={inputRef}
          testIds={{ root: 'image-comment-box', input: 'image-comment-input', primary: 'image-comment-add', sendNow: 'image-comment-send', delete: 'image-comment-delete' }}
        />
      )}

      {/* Image canvas */}
      <div
        ref={containerRef}
        className="picture-stage relative flex-1 overflow-hidden flex items-center justify-center min-h-0"
        data-testid="image-stage"
        tabIndex={commenting ? 0 : -1}
        {...(commenting && { role: 'group', 'aria-label': t('ui.ImageRenderer.stage') })}
        onKeyDown={handleKeyDown}
        onKeyUp={(e) => { if (e.key === ' ') space.current = false; }}
        onBlur={() => { space.current = false; }}
        style={{
          cursor: commenting ? 'crosshair' : canPan ? (isDragging ? 'grabbing' : 'grab') : 'default',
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
          key={reload}
          ref={imgRef}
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
        {natural[0] > 0 && marks.map((c, i) => c.anchor.box && (
          <div key={c.id} className={`picture-box${open?.id === c.id ? ' picture-box-open' : ''}`} style={boxStyle(c.anchor.box)} data-testid="image-box">
            <button type="button" className="picture-box-n" data-testid="image-box-number"
              title={t('ui.HtmlRenderer.openComment')} aria-label={t('ui.ImageRenderer.openComment', { n: i + 1, text: c.text })}
              onClick={() => { if (typed()) inputRef.current?.focus(); else openOn({ id: c.id, box: c.anchor.box!, text: c.text }); }}>
              {i + 1}
            </button>
          </div>
        ))}
        {natural[0] > 0 && seen && <div className="picture-box picture-box-open" style={boxStyle(seen)} data-testid="image-box-seen" />}
        {natural[0] > 0 && [draft, open && !open.id ? open.box : null].map((b, i) => b && (
          <div key={i} className="picture-box picture-box-new" style={boxStyle(b)} data-testid="image-box-new" />
        ))}
        {/* what the keyboard does to the box, for who cannot see it */}
        <span className="sr-only" role="status">
          {draftPx && !stopDrawing.current && t('ui.ImageRenderer.boxAt', { x: draftPx.left, y: draftPx.top, w: draftPx.width, h: draftPx.height })}
        </span>
      </div>
    </div>
  );
}
