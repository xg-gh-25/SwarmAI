/**
 * usePressGuard — a press on something a framed page placed: what came, moved or changed under
 * the pointer just before the press was not what it was meant for, so the press does nothing.
 *
 * @exports usePressGuard, SETTLE_MS
 */
import { useCallback, useLayoutEffect, useRef, type MouseEvent } from 'react';

export const SETTLE_MS = 400;

/** `press(act)` as an onClick. `place`: where it is and what it is about; every change of it
 *  starts the wait, except one within the wait after `seen()` (the person acts on it: its own
 *  growing under their typing). A key on the button (detail 0) always counts. */
export function usePressGuard(on: boolean, place: string | null) {
  const seenAt = useRef(0);
  const movedAt = useRef(0);
  useLayoutEffect(() => { if (Date.now() - seenAt.current > SETTLE_MS) movedAt.current = Date.now(); }, [place]);
  const seen = useCallback(() => { seenAt.current = Date.now(); movedAt.current = 0; }, []);
  const press = (act: () => void) => (e: MouseEvent) => {
    if (on && e.detail > 0 && Date.now() - movedAt.current < SETTLE_MS) return;
    act();
  };
  return { press, seen };
}
