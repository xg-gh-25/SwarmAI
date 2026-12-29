/**
 * CanvasBeside — the Canvas half of a row: the grip, the two strips and the Canvas itself
 * (docs/design/2026-12-27-canvas-review-in-place.md §1).
 *
 * It is the last child of a flex row (`.app-row`); what is before it is the left side, the
 * chat or any page. This component knows neither: the row's owner keeps `side` and gives
 * the left side a name and, when it has one, a state. In `full` it marks the row, and
 * `.app-row[data-canvas-full]` (index.css) hides the left side, which stays mounted.
 *
 * The children are never unmounted by folding or by full row: an open editor keeps its
 * unsaved text and an HTML page its place.
 *
 * @exports CanvasBeside
 */
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
import { useEscape } from '../../hooks/useLayer';
import { SPLIT, useCanvasSplit, type CanvasSide } from './canvasSplit';
import { pressedInCanvas } from './canvasPress';

/** Whether what is in the Canvas is on screen. Folded it stays mounted, so what it draws
 *  outside itself (a toolbar over a selection) and the keys it takes need this. */
export const CanvasShown = createContext(true);

/** What the left side is doing, shown on its strip while it is folded. */
export type LeftState = 'idle' | 'working' | 'waiting';

interface CanvasBesideProps {
  side: CanvasSide;
  onSide: (side: CanvasSide) => void;
  /** The left side's name on its strip ("Chat"). */
  leftLabel: string;
  leftState?: LeftState;
  /** Whose state it is (a chat tab): another one starts with no "done". */
  leftKey?: string;
  leftMin?: number;
  /** The Canvas strip: its name, and what to say about it (a count). */
  railLabel: string;
  railNote?: ReactNode;
  railTestId?: string;
  /** No width ease (a tab switch: the change must land at once). */
  still?: boolean;
  children: ReactNode;
}

/** The left side folded beside a Canvas that has the row. Its state is why it is not just a
 *  button: folded, the person would otherwise not see that they are waited for. */
function LeftStrip({ label, state, onOpen, onPress }: {
  label: string; state: LeftState; onOpen: () => void; onPress: (e: React.MouseEvent) => void;
}) {
  const { t } = useTranslation();
  // "Done" is said once work was seen here: the strip appears idle otherwise.
  const [done, setDone] = useState(false);
  const was = useRef(state);
  useEffect(() => {
    if (was.current === 'working' && state === 'idle') setDone(true);
    else if (state !== 'idle') setDone(false);
    was.current = state;
  }, [state]);
  const says = state === 'waiting' ? t('ui.CanvasBeside.waiting') : state === 'working' ? t('ui.CanvasBeside.working')
    : done ? t('ui.CanvasBeside.done') : '';
  return (
    <button
      type="button"
      className="canvas-strip shrink-0"
      style={{ width: SPLIT.STRIP }}
      data-state={state === 'idle' && done ? 'done' : state}
      onMouseDown={onPress}
      onClick={onOpen}
      title={t('ui.CanvasBeside.openLeft', { name: label })}
      aria-label={says ? `${t('ui.CanvasBeside.openLeft', { name: label })}. ${says}` : t('ui.CanvasBeside.openLeft', { name: label })}
      data-testid="canvas-left-strip"
    >
      <span className="material-symbols-outlined icon-md" aria-hidden>chevron_right</span>
      <span className="canvas-strip-dot" aria-hidden />
      <span className="canvas-rail-text text-[12px]" aria-live="polite">{says ? `${label} · ${says}` : label}</span>
    </button>
  );
}

export function CanvasBeside({
  side, onSide, leftLabel, leftState = 'idle', leftKey, leftMin = SPLIT.LEFT_MIN, railLabel, railNote, railTestId = 'canvas-rail', still, children,
}: CanvasBesideProps) {
  const { t } = useTranslation();
  const rootRef = useRef<HTMLDivElement>(null);
  const rowShown = useContext(CanvasShown); // false behind a page opened over the whole row
  const { width, ceiling, dragging, moving, startDrag, wasDrag, nudge } = useCanvasSplit({ side, onSide, leftMin });

  // Opened, the Canvas grows from its least width, never from 0: what it holds measures
  // itself on mount, and a 0-wide first frame is remembered as its size.
  const [entered, setEntered] = useState(false);
  useEffect(() => {
    const id = requestAnimationFrame(() => setEntered(true));
    return () => cancelAnimationFrame(id);
  }, []);

  // The row hides its left side while the Canvas has it.
  useLayoutEffect(() => {
    const row = rootRef.current?.parentElement;
    if (!row || side !== 'full') return undefined;
    // The focus does not stay in a message box that is no longer shown: Escape there would
    // stop Swarm's turn instead of leaving the full row.
    const at = document.activeElement;
    if (at instanceof HTMLElement && row.contains(at) && !rootRef.current?.contains(at)) at.blur();
    row.setAttribute('data-canvas-full', '');
    return () => row.removeAttribute('data-canvas-full');
  }, [side]);
  // Nothing in the row takes the pointer during a drag: over a framed page, on either side,
  // the document would get no more moves and the drag would stop there. Not from the press on:
  // released outside what it was pressed on, a click or a double click is none.
  useLayoutEffect(() => {
    const row = rootRef.current?.parentElement;
    if (!row || !moving) return undefined;
    row.setAttribute('data-canvas-drag', '');
    return () => row.removeAttribute('data-canvas-drag');
  }, [moving]);

  const split = useCallback(() => { if (!wasDrag()) onSide('split'); }, [onSide, wasDrag]);
  // Not Escape pressed elsewhere: beside a full row the terminal is still at work.
  useEscape(side === 'full', () => onSide('split'), rootRef, { lasting: true, fromPage: () => true });

  const onKeyDown = (e: KeyboardEvent) => {
    const step = e.key === 'ArrowLeft' ? SPLIT.KEY_STEP : e.key === 'ArrowRight' ? -SPLIT.KEY_STEP : 0;
    if (step) { e.preventDefault(); if (side === 'full') onSide('split'); nudge(step); }
    if (e.key === 'Enter') { e.preventDefault(); onSide(side === 'full' ? 'split' : 'full'); }
  };

  const folded = side === 'folded';
  const full = side === 'full';
  // The content fades in behind the growing width. Settled when the Canvas opens: the class
  // put on a column that is already shown would play again.
  const fade = useRef(!still);
  const wasFolded = useRef(folded);
  if (wasFolded.current !== folded) {
    wasFolded.current = folded;
    if (!folded) fade.current = !still;
  }
  return (
    <div
      ref={rootRef}
      className={clsx('canvas-panel relative flex', full ? 'flex-1 min-w-0' : 'shrink-0', !dragging && !still && !full && 'canvas-width-reveal')}
      style={{
        width: full ? undefined : folded ? SPLIT.STRIP : entered ? width : Math.min(SPLIT.CANVAS_MIN, width),
        marginRight: SPLIT.RIGHT_GAP,
      }}
      data-side={side}
      onMouseDownCapture={pressedInCanvas}
      data-testid="file-viewer-panel"
    >
      {full && <LeftStrip key={leftKey} label={leftLabel} state={leftState} onOpen={split} onPress={startDrag} />}
      {!folded && (
        <div
          className={clsx('canvas-divider shrink-0', dragging && 'canvas-grip-active')}
          onMouseDown={startDrag}
          onDoubleClick={() => onSide(full ? 'split' : 'full')}
          onKeyDown={onKeyDown}
          tabIndex={0}
          role="separator"
          aria-orientation="vertical"
          aria-valuenow={full ? ceiling + leftMin : width}
          aria-valuemin={SPLIT.CANVAS_MIN}
          aria-valuemax={full ? ceiling + leftMin : ceiling}
          aria-label={t('ui.FileViewerPanel.resizePanel')}
          title={t('ui.CanvasBeside.gripHint')}
          data-testid="panel-resize-handle"
        />
      )}
      {folded && (
        <button
          type="button"
          onMouseDown={startDrag}
          onClick={split}
          className="canvas-rail group w-full h-full flex flex-col items-center gap-3 pt-3 cursor-pointer"
          title={t('ui.FileViewerPanel.expandCanvas')}
          aria-label={t('ui.FileViewerPanel.expandCanvas')}
          data-testid={railTestId}
        >
          <span className="material-symbols-outlined icon-md text-[var(--color-text-muted)] group-hover:text-[var(--color-text)]" aria-hidden>chevron_left</span>
          <span className="canvas-rail-text text-[11px] font-bold tracking-[0.12em] uppercase text-[var(--color-text)]">{railLabel}</span>
          {railNote}
        </button>
      )}
      {/* `contain: layout`: the chat's own
          reflow (its box growing as you type) never lays this side out again. It makes this
          the containing block of `position: fixed` inside, so what is fixed is portaled. */}
      <div
        className={folded ? 'hidden' : clsx('flex-1 min-w-0 flex flex-col overflow-hidden', fade.current && 'canvas-content-fade')}
        style={{ contain: 'layout', pointerEvents: dragging ? 'none' : undefined }}
        data-testid="canvas-content-column"
      >
        <CanvasShown.Provider value={rowShown && !folded}>{children}</CanvasShown.Provider>
      </div>
    </div>
  );
}
