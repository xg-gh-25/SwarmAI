/**
 * canvasSplit — how wide the Canvas is beside what is left of it, and the one gesture that
 * changes it (docs/design/2026-12-27-canvas-review-in-place.md §1).
 *
 * The grip goes to any width. The left side keeps at least `leftMin` px and the Canvas
 * `CANVAS_MIN`; dragged on past either end, that side folds to a strip: past the left end
 * the Canvas has the row (`full`), past the right end the Canvas is the strip (`folded`).
 * The same drag brings a side back out, and so does a drag that starts on a strip.
 *
 * What is stored is the width the person last dragged to, never a full or folded state. It
 * is kept as asked for and fitted to the window each time it is used, so a small window or
 * an app zoom narrows the Canvas and gives the width back afterwards.
 *
 * Nothing here knows the chat page: any page that has something on the left may use it.
 *
 * @exports useCanvasSplit, splitAt, canvasCeiling, SPLIT, CanvasSide
 */
import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { LAYOUT_CONSTANTS } from '../../contexts/LayoutContext';
import { APP_ZOOM_EVENT, clientToCssScale, layoutViewportWidth } from '../../utils/layoutViewport';

export const SPLIT = {
  CANVAS_MIN: 320,
  /** The chat's least width. Below it the composer's controls no longer fit. */
  LEFT_MIN: 300,
  /** The space right of the Canvas. */
  RIGHT_GAP: 12,
  /** Width of a folded side. */
  STRIP: 38,
  /** Before any drag: this share of the window, at most DEFAULT_MAX. */
  DEFAULT_FRACTION: 0.34,
  DEFAULT_MAX: 900,
  /** One arrow key press on the grip. */
  KEY_STEP: 24,
  STORAGE_KEY: 'fileViewerPanelWidth',
} as const;

/** `split`: both sides show. `full`: the Canvas has the row. `folded`: the Canvas is a strip. */
export type CanvasSide = 'split' | 'full' | 'folded';

/** The widest the Canvas can be with the left side still at *leftMin* (CSS px, the layout
 *  viewport: under the app's zoom window.innerWidth is another unit). The Canvas's own
 *  minimum wins in a window too narrow for both. */
export function canvasCeiling(viewportWidth: number, leftMin: number = SPLIT.LEFT_MIN): number {
  return Math.max(SPLIT.CANVAS_MIN, viewportWidth - LAYOUT_CONSTANTS.LEFT_SIDEBAR_WIDTH
    - LAYOUT_CONSTANTS.SHEET_INSET - leftMin - SPLIT.RIGHT_GAP);
}

/** Where a drag that asks for *requested* px leaves the two sides. A side folds once it is
 *  asked to be under half its minimum, so stopping at the minimum is easy. */
export function splitAt(requested: number, ceiling: number, leftMin: number = SPLIT.LEFT_MIN): { side: CanvasSide; width: number } {
  const width = Math.round(Math.max(SPLIT.CANVAS_MIN, Math.min(ceiling, requested)));
  if (requested > ceiling + leftMin / 2) return { side: 'full', width };
  if (requested < SPLIT.CANVAS_MIN / 2) return { side: 'folded', width };
  return { side: 'split', width };
}

function readStored(): number | null {
  try {
    const n = parseInt(localStorage.getItem(SPLIT.STORAGE_KEY) ?? '', 10);
    return Number.isNaN(n) ? null : n;
  } catch { return null; }
}

function store(width: number): void {
  try { localStorage.setItem(SPLIT.STORAGE_KEY, String(width)); } catch { /* storage unavailable */ }
}

/** Pointer travel (client px) before a press on a strip is a drag and not a click. */
const DRAG_SLOP = 3;

export interface CanvasSplit {
  /** The Canvas width while `side` is `split`. */
  width: number;
  ceiling: number;
  dragging: boolean;
  /** The press has become a drag (it moved). */
  moving: boolean;
  /** Mouse down on the grip, or on a strip (`side` says which one is folded). */
  startDrag: (e: { button: number; clientX: number; preventDefault: () => void }) => void;
  /** Whether the press that just ended was a drag: the click after it opens nothing. */
  wasDrag: () => boolean;
  /** Arrow keys on the grip. */
  nudge: (px: number) => void;
}

export function useCanvasSplit({ side, onSide, leftMin = SPLIT.LEFT_MIN }: {
  side: CanvasSide;
  /** Called when a drag folds a side or brings it back. */
  onSide: (side: CanvasSide) => void;
  leftMin?: number;
}): CanvasSplit {
  const [wanted, setWanted] = useState<number | null>(readStored);
  const [dragging, setDragging] = useState(false);
  const [moving, setMoving] = useState(false);
  const [, refit] = useReducer((n: number) => n + 1, 0);

  const vw = typeof window === 'undefined' ? 1280 : layoutViewportWidth();
  const ceiling = canvasCeiling(vw, leftMin);
  const width = splitAt(
    Math.max(SPLIT.CANVAS_MIN, Math.min(ceiling, wanted ?? Math.min(SPLIT.DEFAULT_MAX, Math.round(SPLIT.DEFAULT_FRACTION * vw)))),
    ceiling, leftMin,
  ).width;

  const live = useRef({ side, onSide, leftMin, width, wanted });
  live.current = { side, onSide, leftMin, width, wanted };
  const drag = useRef({ startX: 0, startW: 0, scale: 1, lastX: 0, asked: 0, moved: false, before: null as number | null, side });

  const startDrag = useCallback<CanvasSplit['startDrag']>((e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const l = live.current;
    const startW = l.side === 'folded' ? SPLIT.STRIP
      : l.side === 'full' ? canvasCeiling(layoutViewportWidth(), l.leftMin) + l.leftMin - SPLIT.STRIP
        : l.width;
    drag.current = { startX: e.clientX, lastX: e.clientX, startW, asked: startW, scale: clientToCssScale(), moved: false, before: l.wanted, side: l.side };
    setDragging(true);
  }, []);

  useEffect(() => {
    if (!dragging) return undefined;
    let raf: number | null = null;
    // One layout per frame: the moves of a frame only change what is asked for.
    const apply = () => {
      const d = drag.current;
      const { leftMin: min } = live.current;
      const at = splitAt(d.asked, canvasCeiling(layoutViewportWidth(), min), min);
      if (at.side === 'split') setWanted(at.width);
      if (at.side !== d.side) { d.side = at.side; live.current.onSide(at.side); }
      return at;
    };
    const onMove = (e: MouseEvent) => {
      const d = drag.current;
      if (!d.moved && Math.abs(e.clientX - d.startX) < DRAG_SLOP) return;
      if (!d.moved) { d.moved = true; setMoving(true); }
      d.lastX = e.clientX;
      d.asked = d.startW + (d.startX - e.clientX) * d.scale;
      if (raf === null) raf = requestAnimationFrame(() => { raf = null; apply(); });
    };
    const finish = () => {
      if (raf !== null) { cancelAnimationFrame(raf); raf = null; }
      if (!drag.current.moved) return;
      const at = apply();
      // A drag that ends in a fold leaves the width to come back to as it was.
      if (at.side === 'split') store(at.width); else setWanted(drag.current.before);
    };
    let ended = false;
    const onUp = () => {
      ended = true;
      finish();
      setDragging(false);
      setMoving(false);
      // The browser's click follows the release at once; a later one (a key press on the
      // strip sends one too) is a click of its own.
      setTimeout(() => { drag.current.moved = false; }, 0);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
    document.body.style.userSelect = 'none';
    document.body.style.cursor = 'col-resize';
    return () => {
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
      document.body.style.userSelect = '';
      document.body.style.cursor = '';
      if (!ended) finish(); // unmounted mid-drag: the width is not lost
    };
  }, [dragging]);

  // The window or the app zoom changed the room. Mid-drag the baseline is taken again from
  // where the pointer is: what it asks for is its distance to the right edge, in the new px.
  const vwRef = useRef(vw);
  useEffect(() => {
    const onRoom = () => {
      const d = drag.current;
      const scale = clientToCssScale();
      const now = layoutViewportWidth();
      const wider = d.scale === scale ? now - vwRef.current : 0;
      vwRef.current = now;
      d.asked = d.asked * (scale / d.scale) + wider;
      d.startX = d.lastX;
      d.startW = d.asked;
      d.scale = scale;
      refit();
    };
    window.addEventListener('resize', onRoom);
    window.addEventListener(APP_ZOOM_EVENT, onRoom);
    return () => {
      window.removeEventListener('resize', onRoom);
      window.removeEventListener(APP_ZOOM_EVENT, onRoom);
    };
  }, []);

  const nudge = useCallback((px: number) => {
    const { width: w, leftMin: min } = live.current;
    const ceil = canvasCeiling(layoutViewportWidth(), min);
    const next = Math.max(SPLIT.CANVAS_MIN, Math.min(ceil, w + px));
    if (next === w) return; // no room: the width asked for before stays remembered
    setWanted(next);
    store(next);
  }, []);
  const wasDrag = useCallback(() => drag.current.moved, []);

  return { width, ceiling, dragging, moving, startDrag, wasDrag, nudge };
}
