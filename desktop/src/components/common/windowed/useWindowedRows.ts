/**
 * useWindowedRows — a long list of rows that do not change by themselves (the lines of a
 * comparison), drawn near the screen only (./windowed). The scroll box holds one element, the
 * column (*inner*), and that the rows: each `<div data-row={i}>`, and `<div data-gap>` wherever
 * `rows` leaves some out.
 *
 * @exports useWindowedRows
 */
import { useLayoutEffect, useReducer, useRef, useState, type RefObject } from 'react';
import { Windowed } from './windowed';

export function useWindowedRows({ on, count, estimate, keep }: {
  /** The list is long; a short one is drawn whole. */
  on: boolean;
  count: number;
  estimate: (i: number, width: number) => number;
  keep?: number | null;
}): { rows: number[] | null; inner: RefObject<HTMLDivElement | null>; win: Windowed } {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const [win] = useState(() => new Windowed(redraw));
  const inner = useRef<HTMLDivElement>(null);
  const had = useRef<unknown[]>([]);
  if (on && (had.current[0] !== count || had.current[1] !== estimate || had.current[2] !== keep)) {
    had.current = [count, estimate, keep];
    win.set({ count, idOf: (i) => i, estimate, keep: keep == null ? undefined : [keep] });
  }
  useLayoutEffect(() => {
    const view = inner.current?.parentElement;
    return on && view ? win.attach(view, inner.current!) : undefined;
  }, [on, win]);
  useLayoutEffect(() => { if (on) { win.settle(); win.fill(); } });
  return { rows: on ? win.rows : null, inner, win };
}
