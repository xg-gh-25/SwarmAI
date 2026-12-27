/**
 * useOnScreen — which rows of a scrolling list have been on screen: what is asked for a row
 * (its short title, where it stopped) is asked only then.
 *
 * `watch` is the ref of a row's element, which names its chat in `data-chat`. A row under a
 * closed group or in a hidden list is not on screen.
 *
 * @exports useOnScreen
 */
import { useCallback, useRef, useState } from 'react';

export function useOnScreen(): { seen: string[]; watch: (el: HTMLElement | null) => (() => void) | undefined } {
  const [seen, setSeen] = useState<string[]>([]);
  // one per list that scrolls, for as long as it has rows: a list that comes back is another element
  const watching = useRef(new Map<Element | null, { io: IntersectionObserver; rows: number }>());
  const watch = useCallback((el: HTMLElement | null) => {
    if (!el || typeof IntersectionObserver === 'undefined') return undefined;
    const root = el.closest('.pl-work, [data-scrolls]');
    let list = watching.current.get(root);
    if (!list) {
      list = { rows: 0, io: new IntersectionObserver((entries, own) => {
        const now = entries.filter((e) => e.isIntersecting);
        now.forEach((e) => own.unobserve(e.target));
        const ids = now.map((e) => (e.target as HTMLElement).dataset.chat!);
        if (ids.length) setSeen((was) => { const all = new Set([...was, ...ids]); return all.size === was.length ? was : [...all]; });
      }, { root }) };
      watching.current.set(root, list);
    }
    const mine = list;
    mine.rows += 1;
    mine.io.observe(el);
    return () => {
      mine.io.unobserve(el);
      mine.rows -= 1;
      if (mine.rows > 0) return;
      mine.io.disconnect();
      if (watching.current.get(root) === mine) watching.current.delete(root);
    };
  }, []);
  return { seen, watch };
}
