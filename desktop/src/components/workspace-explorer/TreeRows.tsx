/**
 * TreeRows — the rows of one tree, of which only those on screen are drawn. The tree is as long
 * as its rows and moves in the page's own scroll (or the window's), so several trees can stand
 * beside and under each other without a scroll of their own each.
 *
 * @exports TreeRows, TreeRowsHandle, useKeepInSight, ROW_HEIGHT
 */
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type ComponentType, type CSSProperties, type Ref, type RefObject } from 'react';
import { APP_ZOOM_EVENT, layoutViewportHeight, rectToCssScale } from '../../utils/layoutViewport';

export const ROW_HEIGHT = 32;
/** Rows drawn before and after what is on screen, so a quick scroll shows no gap. */
const MORE = 8;
/** What is left free around a row that is brought into sight. */
const ROOM = 48;

export interface TreeRowsHandle {
  /** Brings a row into sight, drawn or not; nothing moves when it is there already. */
  scrollToRow: (index: number) => void;
}

function scrollerOf(el: HTMLElement): HTMLElement | null {
  for (let e = el.parentElement; e; e = e.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(e).overflowY)) return e;
  }
  return null;
}
/** Where the tree and what is seen of it stand, in CSS px like a row's height: under the app's
 *  zoom a rect is in another unit. */
function measured(el: HTMLElement, scroller: HTMLElement | null) {
  const scale = rectToCssScale(), view = scroller?.getBoundingClientRect();
  return { top: el.getBoundingClientRect().top * scale, from: view ? view.top * scale : 0, to: view ? view.bottom * scale : layoutViewportHeight() };
}

export function TreeRows<P extends object>({ count, keyOf, Row, rowProps, label, handle }: {
  count: number;
  /** what a row is of: its element goes with it when rows come in above it */
  keyOf: (index: number) => string;
  Row: ComponentType<{ index: number; style: CSSProperties } & P>;
  rowProps: P;
  label: string;
  handle?: Ref<TreeRowsHandle>;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [[from, to], setRange] = useState([0, 2 * MORE]);
  const look = useRef(() => {});
  look.current = () => {
    const el = box.current;
    if (!el) return;
    const { top, from: above, to: below } = measured(el, scrollerOf(el));
    const first = Math.max(0, Math.floor((above - top) / ROW_HEIGHT) - MORE), end = Math.max(0, Math.ceil((below - top) / ROW_HEIGHT) + MORE);
    setRange((was) => (was[0] === first && was[1] === end ? was : [first, end]));
  };
  // a tree above this one may have become longer with the same draw
  useLayoutEffect(() => { look.current(); });
  useEffect(() => {
    const scroller = box.current && scrollerOf(box.current);
    const on = () => look.current();
    (scroller ?? window).addEventListener('scroll', on, { passive: true });
    window.addEventListener('resize', on);
    window.addEventListener(APP_ZOOM_EVENT, on);
    // what stands above can change its height by itself (a bar that wraps)
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(on);
    if (scroller) { ro?.observe(scroller); if (scroller.firstElementChild) ro?.observe(scroller.firstElementChild); }
    return () => { (scroller ?? window).removeEventListener('scroll', on); window.removeEventListener('resize', on); window.removeEventListener(APP_ZOOM_EVENT, on); ro?.disconnect(); };
  }, []);
  useImperativeHandle(handle, () => ({
    scrollToRow: (index) => {
      const scroller = box.current && scrollerOf(box.current);
      if (!scroller) return;
      const at = measured(box.current!, scroller), top = at.top + index * ROW_HEIGHT;
      if (top < at.from) scroller.scrollTop += top - at.from - ROOM;
      else if (top + ROW_HEIGHT > at.to) scroller.scrollTop += top + ROW_HEIGHT - at.to + ROOM;
      look.current();
    },
  }), []);
  const rows = [];
  for (let i = from; i < Math.min(to, count); i += 1) {
    rows.push(<Row key={keyOf(i)} index={i} style={{ position: 'absolute', top: i * ROW_HEIGHT, left: 0, width: '100%', height: ROW_HEIGHT }} {...rowProps} />);
  }
  return <div ref={box} role="tree" aria-label={label} className="ou-tree" style={{ position: 'relative', height: count * ROW_HEIGHT }}>{rows}</div>;
}

/** With a file beside it the page becomes narrow over a moment, and two trees beside each other
 *  come to stand one under the other: `bring` is called while that goes on, until the person
 *  scrolls. `open`: the file; nothing happens without one. */
export function useKeepInSight(el: RefObject<HTMLElement | null>, open: string | null | undefined, bring: () => void): void {
  const latest = useRef(bring);
  latest.current = bring;
  useEffect(() => {
    const scroller = open && el.current && scrollerOf(el.current);
    if (!scroller || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(() => latest.current());
    ro.observe(scroller);
    const own = () => ro.disconnect();
    const gestures = ['wheel', 'touchmove', 'pointerdown'] as const;
    gestures.forEach((g) => scroller.addEventListener(g, own, { passive: true }));
    return () => { own(); gestures.forEach((g) => scroller.removeEventListener(g, own)); };
  }, [el, open]);
}
