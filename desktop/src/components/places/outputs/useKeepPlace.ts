/**
 * useKeepPlace — where the page is, and where the focus is, across a file opened beside it.
 *
 * With a file beside it the page is a list, so the same number of pixels is somewhere else:
 * the open row is brought into sight and kept there while the width changes, also when ↑ and ↓ walk to another one, and closing the
 * file or folding it away puts the page back where it was before. Over the full width the page
 * is not drawn at all, which changes nothing here. Another list (`list` changes) starts at its
 * top.
 *
 * What was clicked may not be on screen any more (the large outcome, once the page is a list),
 * and some browsers give a clicked button no focus: the open row takes it, so ↑ ↓ and Escape
 * go on from there. On a page so wide that it stays as it is, the large outcome is that row.
 * A single file listed beside its outcome's card is a row of its own. Focus that is in the file, in a text field or on what is still seen in
 * the open row stays. When the file is closed and nothing has the focus, the row has it again.
 *
 * @exports useKeepPlace
 */
import { useLayoutEffect, useRef, type RefObject } from 'react';
import type { Side } from '../pageFiles';

const seen = (el: HTMLElement) => el.offsetParent !== null;
const mainOf = (row: HTMLElement) => row.querySelector<HTMLElement>('button:not([tabindex="-1"])');
const nowhere = (el: Element | null) => !el || el === document.body;

/** `open`: the file that is open, null when none is. `side`: where it is shown, null when none
 *  is. `ready`: the rows are there. */
export function useKeepPlace(page: RefObject<HTMLElement | null>, { list, side, open, ready }: { list: string; side: Side | null; open: string | null; ready: boolean }): void {
  const beside = side === 'split' || side === 'full';
  const at = useRef(0);
  const narrow = useRef(false);
  /** the file whose row was brought into sight last, and that row */
  const last = useRef(beside ? open : null);
  const row = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    const el = page.current;
    if (!el) return undefined;
    const onScroll = () => { if (!narrow.current) at.current = el.scrollTop; };
    el.addEventListener('scroll', onScroll, { passive: true });
    return () => el.removeEventListener('scroll', onScroll);
  }, [page]);
  useLayoutEffect(() => {
    at.current = 0;
    if (page.current) page.current.scrollTop = 0;
  }, [page, list]);
  useLayoutEffect(() => {
    const was = narrow.current;
    narrow.current = beside;
    const el = page.current;
    if (!was || beside || !el) return;
    el.scrollTop = at.current;
    last.current = null;
    if (!nowhere(document.activeElement) || !row.current?.isConnected) return;
    // the newest outcome is not a card while it is shown large
    (seen(row.current) ? mainOf(row.current) : el.querySelector<HTMLElement>('[data-testid="outputs-large-open"]'))?.focus({ preventScroll: true });
  }, [page, beside]);
  useLayoutEffect(() => {
    const el = page.current;
    if (side !== 'split' || !open || !ready || !el) return undefined;
    const bring = () => {
      const rows = [...el.querySelectorAll<HTMLElement>('[data-row][data-open], .ou-large[data-open]')].filter(seen);
      const its = rows.find((r) => r.dataset.path === open) ?? rows[0];
      if (its) { row.current = its; its.scrollIntoView?.({ block: 'nearest' }); }
      return its;
    };
    const its = bring();
    if (!its) return undefined;
    const moved = last.current !== open;
    last.current = open;
    const held = document.activeElement as HTMLElement | null;
    const stays = !moved || (!nowhere(held) && !el.contains(held)) || held?.closest('input, textarea, select, .ou-unfold')
      || (!nowhere(held) && its.contains(held) && seen(held!));
    if (!stays) mainOf(its)?.focus({ preventScroll: true });
    if (typeof ResizeObserver === 'undefined') return undefined;
    // the Canvas grows to its width and the cards get fewer columns: the row moves on after
    // it was brought into sight. It is followed until the person scrolls.
    const io = new ResizeObserver(() => { bring(); });
    io.observe(el);
    const own = () => io.disconnect();
    const gestures = ['wheel', 'touchmove', 'pointerdown'] as const;
    gestures.forEach((g) => el.addEventListener(g, own, { passive: true }));
    return () => { own(); gestures.forEach((g) => el.removeEventListener(g, own)); };
  }, [page, side, open, ready]);
}
