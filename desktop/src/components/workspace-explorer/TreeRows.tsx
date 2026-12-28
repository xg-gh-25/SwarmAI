/**
 * TreeRows — the rows of one tree, of which only those on screen are drawn. The tree is as long
 * as its rows and moves in the page's own scroll (or the window's), so several trees can stand
 * beside and under each other without a scroll of their own each.
 *
 * @exports TreeRows, TreeRowsHandle, useKeepInSight, ROW_HEIGHT
 */
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type ComponentType, type CSSProperties, type Ref, type RefObject } from 'react';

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
const viewOf = (scroller: HTMLElement | null) => scroller?.getBoundingClientRect() ?? { top: 0, bottom: window.innerHeight };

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
    const view = viewOf(scrollerOf(el)), { top } = el.getBoundingClientRect();
    const first = Math.max(0, Math.floor((view.top - top) / ROW_HEIGHT) - MORE), end = Math.max(0, Math.ceil((view.bottom - top) / ROW_HEIGHT) + MORE);
    setRange((was) => (was[0] === first && was[1] === end ? was : [first, end]));
  };
  // a tree above this one may have become longer with the same draw
  useLayoutEffect(() => { look.current(); });
  useEffect(() => {
    const scroller = box.current && scrollerOf(box.current);
    const on = () => look.current();
    (scroller ?? window).addEventListener('scroll', on, { passive: true });
    window.addEventListener('resize', on);
    // what stands above can change its height by itself (a bar that wraps)
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(on);
    if (scroller) { ro?.observe(scroller); if (scroller.firstElementChild) ro?.observe(scroller.firstElementChild); }
    return () => { (scroller ?? window).removeEventListener('scroll', on); window.removeEventListener('resize', on); ro?.disconnect(); };
  }, []);
  useImperativeHandle(handle, () => ({
    scrollToRow: (index) => {
      const scroller = box.current && scrollerOf(box.current);
      if (!scroller) return;
      const view = viewOf(scroller), top = box.current!.getBoundingClientRect().top + index * ROW_HEIGHT;
      if (top < view.top) scroller.scrollTop += top - view.top - ROOM;
      else if (top + ROW_HEIGHT > view.bottom) scroller.scrollTop += top + ROW_HEIGHT - view.bottom + ROOM;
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
