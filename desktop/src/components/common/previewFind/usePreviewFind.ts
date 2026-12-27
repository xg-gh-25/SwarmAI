/**
 * usePreviewFind — find in the Markdown preview of a file, over the text as it is shown
 * (docs/design/2026-12-27-canvas-review-in-place.md §8). The editor owns the find bar and the
 * query; this hook finds, marks and scrolls.
 *
 * - It searches when typing pauses, and again when what the preview shows changed: another text,
 *   or colours and diagrams that came late.
 * - Matches are painted with the CSS Custom Highlight API: the preview's DOM is not touched and
 *   its React tree is not drawn again. Without that API it still counts and scrolls.
 * - A new query starts at the first match from where the person reads on; a new text keeps the
 *   place in the count and moves nothing.
 *
 * @exports usePreviewFind, FIND_PAUSE_MS, FIND_MAX_CHARS, FIND_BAR
 */
import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { rectToCssScale } from '../../../utils/layoutViewport';
import { FLOATS } from '../blockEdit/useBlockEdit';
import { highlightRegistry } from '../highlightRegistry';
import { findIn, rangeOf, readShown, type Hit, type ShownText } from './previewText';

export const FIND_PAUSE_MS = 120;
/** Past this a search would be felt at every pause (only a file shown as plain text is as long). */
export const FIND_MAX_CHARS = 2_000_000;

const ALL = 'swarm-find';
const CURRENT = 'swarm-find-current';
/** How long marking may hold up the page: at once, then per slice of what is left. */
const MARK_FIRST_MS = 30;
const MARK_SLICE_MS = 8;
/** The find bar lies over the first px of the preview. */
export const FIND_BAR = 48;

interface Found { query: string; shown: ShownText; hits: Hit[]; at: number }

function liveRange(shown: ShownText, hit: Hit): Range {
  const place = rangeOf(shown, hit);
  const r = document.createRange();
  r.setStart(place.startContainer, place.startOffset);
  r.setEnd(place.endContainer, place.endOffset);
  return r;
}
// jsdom has no layout: a range there has no rect
const rectOf = (r: Range): DOMRect | null => r.getBoundingClientRect?.() ?? null;

/** The first hit that does not stand above what is in view. */
function firstInView(view: Element, shown: ShownText, hits: Hit[]): number {
  const { top } = view.getBoundingClientRect();
  let low = 0;
  let high = hits.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    const r = rectOf(liveRange(shown, hits[mid]));
    if (r && r.bottom <= top) low = mid + 1;
    else high = mid;
  }
  return low < hits.length ? low : 0;
}

/** Mark every hit, from the *near*-th outwards. WebKit redraws the whole text node for each mark
 *  that is added: in a long text the ones far off are added in slices, so the page never waits
 *  for them. Returns how to stop. */
function markAll(shown: ShownText, hits: Hit[], near: number): () => void {
  const paint = highlightRegistry();
  if (!paint) return () => {};
  const marks = new paint.Highlight();
  paint.registry.set(ALL, marks);
  let up = near - 1;
  let down = near;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const slice = (ms: number) => {
    const until = performance.now() + ms;
    while (up >= 0 || down < hits.length) {
      if (down < hits.length) marks.add(new StaticRange(rangeOf(shown, hits[down++])));
      if (up >= 0) marks.add(new StaticRange(rangeOf(shown, hits[up--])));
      if (performance.now() > until) { timer = setTimeout(slice, MARK_SLICE_MS * 2, MARK_SLICE_MS); return; }
    }
  };
  slice(MARK_FIRST_MS);
  return () => clearTimeout(timer);
}

/** Scroll the range to the middle of the view when it is out of sight. */
function bringIntoView(view: HTMLElement, range: Range) {
  const sc = rectToCssScale();
  // a wide table or a code block scrolls sideways by itself
  for (let el = range.startContainer.parentElement; el && el !== view; el = el.parentElement) {
    if (el.scrollWidth <= el.clientWidth || !/auto|scroll/.test(getComputedStyle(el).overflowX)) continue;
    const r = rectOf(range);
    const f = el.getBoundingClientRect();
    if (r && (r.left < f.left || r.right > f.right)) el.scrollLeft += ((r.left + r.right - f.left - f.right) / 2) * sc;
  }
  const r = rectOf(range);
  const f = view.getBoundingClientRect();
  if (r && (r.top < f.top + FIND_BAR / sc || r.bottom > f.bottom - FLOATS / sc)) {
    view.scrollTop += ((r.top + r.bottom - f.top - f.bottom) / 2) * sc;
  }
}

export function usePreviewFind({ on, query, text, viewRef }: {
  /** The bar is open over a Markdown preview that is on screen. */
  on: boolean;
  query: string;
  /** The text the preview draws. */
  text: string;
  /** The preview's scroll box. */
  viewRef: RefObject<HTMLDivElement | null>;
}) {
  const [count, setCount] = useState({ at: 0, total: 0 });
  const found = useRef<Found | null>(null);
  const waiting = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const stopMarking = useRef(() => {});
  const tooLarge = text.length > FIND_MAX_CHARS;

  const show = useCallback((at: number, move: boolean) => {
    const f = found.current;
    if (!f) return;
    f.at = at;
    setCount((c) => (c.at === at && c.total === f.hits.length ? c : { at, total: f.hits.length }));
    const paint = highlightRegistry();
    const hit = f.hits[at];
    if (!hit) { paint?.registry.delete(CURRENT); return; }
    const range = liveRange(f.shown, hit);
    if (paint) {
      const mark = new paint.Highlight(range);
      mark.priority = 1; // over the mark every match has
      paint.registry.set(CURRENT, mark);
    }
    if (move && viewRef.current) bringIntoView(viewRef.current, range);
  }, [viewRef]);

  const search = useCallback(() => {
    clearTimeout(waiting.current);
    waiting.current = undefined;
    const view = viewRef.current;
    if (!view) return;
    const last = found.current;
    const fresh = last?.query !== query;
    const shown = query.trim() && !tooLarge ? readShown(view) : { text: '', nodes: [], starts: [] };
    const hits = findIn(shown.text, query);
    found.current = { query, shown, hits, at: 0 };
    stopMarking.current();
    const near = firstInView(view, shown, hits);
    stopMarking.current = markAll(shown, hits, near);
    show(fresh ? near : Math.max(0, Math.min(last.at, hits.length - 1)), fresh);
  }, [query, show, tooLarge, viewRef]);

  useEffect(() => {
    if (!on) return undefined;
    const later = () => {
      clearTimeout(waiting.current);
      waiting.current = setTimeout(search, FIND_PAUSE_MS);
    };
    later();
    const redrawn = new MutationObserver(later);
    if (viewRef.current) redrawn.observe(viewRef.current, { childList: true, characterData: true, subtree: true });
    return () => { redrawn.disconnect(); clearTimeout(waiting.current); waiting.current = undefined; };
  }, [on, search, viewRef]);

  // Out of sight (the Canvas folded, a page over it) the place is kept; closed, it is not.
  useEffect(() => {
    if (query) return;
    found.current = null;
    setCount({ at: 0, total: 0 });
  }, [query]);
  useEffect(() => {
    if (!on) return undefined;
    return () => {
      stopMarking.current();
      const paint = highlightRegistry();
      paint?.registry.delete(ALL);
      paint?.registry.delete(CURRENT);
    };
  }, [on]);

  const step = useCallback((by: 1 | -1) => {
    // Enter before the pause: what was typed is found first, and a redrawn text is read again
    if (waiting.current !== undefined) {
      const typed = found.current?.query !== query;
      search();
      if (typed) return;
    }
    const f = found.current;
    if (f?.hits.length) show((f.at + by + f.hits.length) % f.hits.length, true);
  }, [query, search, show]);

  return {
    ...count,
    tooLarge,
    next: useCallback(() => step(1), [step]),
    previous: useCallback(() => step(-1), [step]),
    /** The block the current match is in, for the focus when the bar closes. */
    block: useCallback(() => {
      const f = found.current;
      const hit = f?.hits[f.at];
      return f && hit ? rangeOf(f.shown, hit).startContainer.parentElement?.closest<HTMLElement>('.md-block') ?? null : null;
    }, []),
  };
}
