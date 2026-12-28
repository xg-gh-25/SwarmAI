/**
 * The scroll of a run's frame, the same on its page and in its pop-up: the changes take the
 * frame's height in place of the rest, which comes back where it was read; another run is read
 * from its top. ``data-review`` tells run.css that the changes are shown.
 *
 * @exports useRunScroll
 */
import { useCallback, useLayoutEffect, useRef, useState, type UIEvent } from 'react';

export function useRunScroll(id: string) {
  const ref = useRef<HTMLDivElement>(null);
  const [review, setReview] = useState(false);
  const reviewing = useRef(false);
  const at = useRef(0);
  const onReview = useCallback((on: boolean) => { reviewing.current = on; setReview(on); }, []);
  useLayoutEffect(() => { if (ref.current) ref.current.scrollTop = review ? 0 : at.current; }, [review]);
  const shown = useRef(id);
  useLayoutEffect(() => {
    if (shown.current === id) return;
    shown.current = id; at.current = 0;
    if (ref.current) ref.current.scrollTop = 0;
  }, [id]);
  const onScroll = useCallback((e: UIEvent<HTMLDivElement>) => { if (e.target === e.currentTarget && !reviewing.current) at.current = e.currentTarget.scrollTop; }, []);
  return { review, onReview, scroll: { ref, onScroll, 'data-review': review || undefined } };
}
