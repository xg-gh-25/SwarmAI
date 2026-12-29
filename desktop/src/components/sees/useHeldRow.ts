/**
 * useHeldRow — the row that was pressed stays where it is on the screen while the Canvas unfolds:
 * the chat gets narrower step by step, the panel moves with its button, and what stands over the
 * row may take another line. The list scrolls by what the row was moved.
 *
 * Over as soon as the person scrolls, and when nothing moved for a moment.
 *
 * @exports useHeldRow
 */
import { useCallback, useEffect, useRef, type RefObject } from 'react';
import { rectToCssScale } from '../../utils/layoutViewport';

/** The Canvas may need this long to appear, and is at rest when nothing moved for this long. */
const WAIT_MS = 1200;
const REST_MS = 300;

export function useHeldRow(panel: RefObject<HTMLElement | null>, body: RefObject<HTMLElement | null>) {
  const frame = useRef(0);
  const until = useRef(0);
  const letGo = useCallback(() => { cancelAnimationFrame(frame.current); frame.current = 0; }, []);
  useEffect(() => {
    const box = panel.current;
    if (!box) return undefined;
    // a wheel, a finger, the scroll bar, a key that scrolls: from there on the list is theirs
    const names = ['wheel', 'touchmove', 'pointerdown', 'keydown'] as const;
    for (const name of names) box.addEventListener(name, letGo, { capture: true, passive: true });
    return () => { letGo(); for (const name of names) box.removeEventListener(name, letGo, { capture: true }); };
  }, [panel, letGo]);
  /** Hold *row*, which was just pressed; nothing when it is not in the list. *starts*: the Canvas
   *  begins to unfold with this press; else it is held only while one still does. */
  const hold = useCallback((row: Element | null, starts: boolean) => {
    letGo();
    const el = body.current;
    if (starts) until.current = performance.now() + WAIT_MS;
    if (!el || !row || !el.contains(row) || performance.now() >= until.current) return;
    const { top } = row.getBoundingClientRect();
    const follow = () => {
      const by = row.getBoundingClientRect().top - top;
      if (Math.abs(by) >= 0.5) {
        const at = el.scrollTop;
        el.scrollTop += by * rectToCssScale();
        if (el.scrollTop !== at) until.current = Math.max(until.current, performance.now() + REST_MS);
      }
      frame.current = row.isConnected && performance.now() < until.current ? requestAnimationFrame(follow) : 0;
    };
    frame.current = requestAnimationFrame(follow);
  }, [body, letGo]);
  return { hold, holding: useCallback(() => frame.current !== 0, []) };
}
