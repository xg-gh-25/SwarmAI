/**
 * RefTip — the tooltip of an id in a reply (RefName): shown when the pointer rests on it
 * and at once on keyboard focus (a native `title` shows on hover only). It is drawn on the
 * body, below its anchor or above it when there is no room, inside the window, and follows
 * the anchor while it scrolls (a focused id off screen is scrolled into view; a reply being
 * written scrolls by itself). The pointer may move onto it (its id can be selected). Leaving
 * both, Escape, or the anchor scrolling out of view closes it.
 *
 * @exports RefTip, useRefTip
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FocusEvent, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { useEscape } from '../../../hooks/useLayer';
import { APP_ZOOM_EVENT, layoutViewportHeight, layoutViewportWidth, rectToCssScale } from '../../../utils/layoutViewport';

const OPEN_MS = 250;    // the pointer only passing over a reply opens nothing
const CLOSE_MS = 120;   // time to move the pointer from the id onto the tooltip
const GAP = 6;
const EDGE = 8;
const MAX_W = 420;
/** No higher than this share of the window. */
const MAX_SHARE = 0.4;

/** Focus that came from the keyboard: a click, or focus coming back from a closed card, does
 *  not open the tooltip. A browser that cannot say counts every focus as one. */
function keyboardFocus(el: Element): boolean {
  try { return el.matches(':focus-visible'); } catch { return true; }
}

/** Whether the tooltip is open, and the handlers of its anchor. `ready`: there is something
 *  to show (an open tooltip with nothing in it must not take Escape). */
// eslint-disable-next-line react-refresh/only-export-components -- the hook and its tooltip are one part
export function useRefTip(ready: boolean, onOpen?: () => void) {
  const [open, setOpen] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const onTip = useRef(false);
  const keep = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
  }, []);
  useEffect(() => keep, [keep]);
  const show = () => { keep(); setOpen(true); onOpen?.(); };
  const close = useCallback(() => { keep(); onTip.current = false; setOpen(false); }, [keep]);
  const leave = () => { keep(); timer.current = setTimeout(close, CLOSE_MS); };
  useEscape(open && ready, close);
  return {
    open, close,
    tip: {
      onMouseEnter: () => { keep(); onTip.current = true; },
      onMouseLeave: () => { onTip.current = false; leave(); },
    },
    anchor: {
      onMouseEnter: () => { keep(); if (!open) timer.current = setTimeout(show, OPEN_MS); }, onMouseLeave: leave,
      onFocus: (e: FocusEvent<HTMLElement>) => { if (keyboardFocus(e.currentTarget)) show(); },
      // pressing on the tooltip to select its id takes the focus from the anchor
      onBlur: () => { if (!onTip.current) close(); },
    },
  };
}

export function RefTip({ id, anchor, tip, children }: {
  id: string; anchor: RefObject<HTMLElement | null>; tip: ReturnType<typeof useRefTip>; children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  const { close } = tip;
  const place = useCallback(() => {
    // an id broken over two lines has two boxes: the first is where it starts
    const a = anchor.current?.getClientRects()[0] ?? anchor.current?.getBoundingClientRect();
    const b = box.current;
    if (!a || !b) return;
    const s = rectToCssScale(), below = a.bottom * s + GAP;
    setAt({
      left: Math.max(EDGE, Math.min(a.left * s, layoutViewportWidth() - b.offsetWidth - EDGE)),
      top: below + b.offsetHeight + EDGE <= layoutViewportHeight() ? below : Math.max(EDGE, a.top * s - GAP - b.offsetHeight),
    });
  }, [anchor]);
  useLayoutEffect(place, [place, children]);
  useEffect(() => {
    const onScroll = (e: Event) => {
      const a = anchor.current?.getBoundingClientRect();
      if (!a || (e.target instanceof Node && box.current?.contains(e.target))) return;
      const view = e.target instanceof Element && e.target.contains(anchor.current)
        ? e.target.getBoundingClientRect() : { top: 0, bottom: layoutViewportHeight() / rectToCssScale() };
      if (a.bottom <= view.top || a.top >= view.bottom) close(); else place();
    };
    window.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', close);
    window.addEventListener(APP_ZOOM_EVENT, close);
    return () => {
      window.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', close);
      window.removeEventListener(APP_ZOOM_EVENT, close);
    };
  }, [anchor, close, place]);
  return createPortal(
    <div ref={box} id={id} role="tooltip" data-testid="ref-tip" {...tip.tip}
      style={{
        left: at?.left ?? 0, top: at?.top ?? 0, visibility: at ? 'visible' : 'hidden',
        maxWidth: Math.min(MAX_W, layoutViewportWidth() - 2 * EDGE), maxHeight: layoutViewportHeight() * MAX_SHARE,
      }}
      className="fixed z-[60] w-max overflow-y-auto rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-2 text-left text-small text-[var(--color-text)] shadow-lg">
      {children}
    </div>, document.body);
}
