/**
 * useLongFind — find in the preview of a long Markdown document (previewFind/usePreviewFind is
 * the one of a short one, where everything is on the page). It searches the text of the whole
 * document as it is shown, block by block, and marks what is on the page.
 *
 * - It searches a few milliseconds at a time, so typing and scrolling go on, and again when more
 *   of the document was read.
 * - A match is the n-th one of its block. In the block on the page the n-th place with these
 *   words is marked; a formula or a diagram, which is drawn with other text than its source has,
 *   is brought into view without a mark.
 *
 * @exports useLongFind
 */
import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { bringIntoView, CURRENT, ALL, FIND_PAUSE_MS, FIND_BAR } from '../previewFind/usePreviewFind';
import { findIn, rangeOf, readShown, type Hit, type ShownText } from '../previewFind/previewText';
import { highlightRegistry } from '../highlightRegistry';
import type { LongView } from './LongMarkdown';
import type { MarkdownDocument } from './markdownDocument';

const SLICE_MS = 8;

/** Where the matches are: `ends[i]` is how many there are up to and with block i. */
interface Found { query: string; view: LongView; ends: number[]; at: number }
const total = (f: Found | null) => f?.ends[f.ends.length - 1] ?? 0;
/** The block of a match, and which one it is in it. */
function placeOf(f: Found, at: number): { i: number; n: number } {
  let low = 0;
  let high = f.ends.length - 1;
  while (low < high) { const mid = (low + high) >> 1; if (f.ends[mid] > at) high = mid; else low = mid + 1; }
  return { i: low, n: at - (low ? f.ends[low - 1] : 0) };
}

export function useLongFind({ on, query, fromLast = false, doc, read, view, viewRef }: {
  on: boolean;
  query: string;
  /** The first search of these words goes to their last place, which is known once all of the
   *  document is read. */
  fromLast?: boolean;
  doc: MarkdownDocument | null;
  read: number;
  view: RefObject<LongView | null>;
  viewRef: RefObject<HTMLDivElement | null>;
}) {
  const [count, setCount] = useState({ at: 0, total: 0, of: '' });
  const found = useRef<Found | null>(null);
  const waiting = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // what each block on the page says and where its matches are, as long as it is not drawn anew
  const texts = useRef(new Map<HTMLElement, { query: string; shown: ShownText; hits: Hit[] }>());

  const hitsOf = useCallback((el: HTMLElement, q: string) => {
    let is = texts.current.get(el);
    if (!is || is.query !== q) {
      const shown = readShown(el);
      texts.current.set(el, is = { query: q, shown, hits: findIn(shown.text, q) });
    }
    return is;
  }, []);

  /** Mark the matches on the page, and the current one. */
  const mark = useCallback(() => {
    const f = found.current;
    const v = view.current;
    const paint = highlightRegistry();
    if (!paint) return;
    if (!f || !v || !total(f)) { paint.registry.delete(ALL); paint.registry.delete(CURRENT); return; }
    const marks = new paint.Highlight();
    const now = v.shown();
    const there = new Set(now.map((s) => s.el));
    for (const el of texts.current.keys()) if (!there.has(el)) texts.current.delete(el);
    for (const { el } of now) {
      const { shown, hits } = hitsOf(el, f.query);
      for (const h of hits) marks.add(new StaticRange(rangeOf(shown, h)));
    }
    paint.registry.set(ALL, marks);
    const range = rangeAt(f, v, hitsOf);
    if (!range) { paint.registry.delete(CURRENT); return; }
    const current = new paint.Highlight(range);
    current.priority = 1; // over the mark every match has
    paint.registry.set(CURRENT, current);
  }, [hitsOf, view]);

  const show = useCallback((at: number, move: boolean) => {
    const f = found.current;
    const v = view.current;
    const box = viewRef.current;
    if (!f || !v || !box) return;
    f.at = at;
    setCount((c) => (c.at === at && c.total === total(f) && c.of === f.query ? c : { at, total: total(f), of: f.query }));
    if (move && total(f)) {
      const block = f.view.blocks[placeOf(f, at).i];
      if (!v.elementOf(block)) v.goToBlock(block, Math.max(FIND_BAR, box.clientHeight / 3));
      const range = rangeAt(f, v, hitsOf);
      if (range) bringIntoView(box, range);
      else v.goToBlock(block, Math.max(FIND_BAR, box.clientHeight / 3));
    }
    mark();
  }, [hitsOf, mark, view, viewRef]);

  const search = useCallback(() => {
    clearTimeout(waiting.current);
    waiting.current = undefined;
    const v = view.current;
    if (!v) return;
    const last = found.current;
    // nothing yet, in what was read so far: the first one that comes is gone to
    const fresh = last?.query !== query || !total(last);
    if (fresh && fromLast && query.trim() && !v.doc.done) return;
    const ends: number[] = [];
    let sum = 0;
    const done = () => {
      waiting.current = undefined;
      if (view.current !== v) { waiting.current = setTimeout(search, 0); return; } // more was read meanwhile
      const f: Found = { query, view: v, ends, at: 0 };
      found.current = f;
      show(fresh ? (fromLast ? Math.max(0, sum - 1) : firstInView(f, v, viewRef.current, hitsOf)) : Math.max(0, Math.min(last?.at ?? 0, sum - 1)), fresh);
    };
    let i = 0;
    const slice = () => {
      const until = performance.now() + SLICE_MS;
      for (; i < v.blocks.length; i++) {
        sum += findIn(v.blocks[i].shown, query).length;
        ends.push(sum);
        if ((i & 63) === 63 && performance.now() > until) { i += 1; waiting.current = setTimeout(slice, 0); return; }
      }
      done();
    };
    if (query.trim()) slice(); else done();
  }, [hitsOf, query, fromLast, show, view, viewRef]);

  useEffect(() => {
    if (!on || !doc) return undefined;
    clearTimeout(waiting.current);
    // what was found stays while more of the document comes in
    waiting.current = setTimeout(search, FIND_PAUSE_MS);
    return () => { clearTimeout(waiting.current); waiting.current = undefined; };
  }, [on, doc, read, search]);

  // Other blocks on the page, or colours and diagrams that came late: they are marked too.
  useEffect(() => {
    const box = viewRef.current;
    if (!on || !doc || !box) return undefined;
    let frame = 0;
    const later = () => { frame ||= requestAnimationFrame(() => { frame = 0; mark(); }); };
    const redrawn = new MutationObserver((changes) => {
      for (const c of changes) for (const el of texts.current.keys()) if (el.contains(c.target)) texts.current.delete(el);
      later();
    });
    redrawn.observe(box, { childList: true, characterData: true, subtree: true });
    return () => { redrawn.disconnect(); cancelAnimationFrame(frame); };
  }, [on, doc, mark, viewRef]);

  useEffect(() => {
    if (query) return;
    found.current = null;
    setCount({ at: 0, total: 0, of: '' });
  }, [query]);
  const used = on && !!doc;
  useEffect(() => {
    if (!used) return undefined;
    const kept = texts.current;
    return () => {
      kept.clear();
      const paint = highlightRegistry();
      paint?.registry.delete(ALL);
      paint?.registry.delete(CURRENT);
    };
  }, [used]);

  const step = useCallback((by: 1 | -1) => {
    // Enter before the pause: what was typed is found first
    if (waiting.current !== undefined && found.current?.query !== query) { search(); return; }
    const f = found.current;
    const all = total(f);
    if (f && all) show((f.at + by + all) % all, true);
  }, [query, search, show]);

  return {
    /** `of`: the words `at` and `total` are for; others than *query* until those were searched. */
    ...count,
    next: useCallback(() => step(1), [step]),
    previous: useCallback(() => step(-1), [step]),
    block: useCallback(() => {
      const f = found.current;
      const v = view.current;
      return f && v && total(f) ? v.elementOf(f.view.blocks[placeOf(f, f.at).i]) : null;
    }, [view]),
  };
}

type HitsOf = (el: HTMLElement, query: string) => { shown: ShownText; hits: Hit[] };

/** The current match on the page; null when its block is not, or shows other text than it has. */
function rangeAt(f: Found, v: LongView, hitsOf: HitsOf): Range | null {
  if (!total(f)) return null;
  const { i, n } = placeOf(f, f.at);
  const el = v.elementOf(f.view.blocks[i]);
  if (!el) return null;
  const { shown, hits } = hitsOf(el, f.query);
  if (!hits[n]) return null;
  const place = rangeOf(shown, hits[n]);
  const r = document.createRange();
  r.setStart(place.startContainer, place.startOffset);
  r.setEnd(place.endContainer, place.endOffset);
  return r;
}

/** The first match that does not stand above what is in view; the first of all when none does. */
function firstInView(f: Found, v: LongView, box: HTMLElement | null, hitsOf: HitsOf): number {
  if (!total(f) || !box) return 0;
  const line = v.lineAt(0);
  let i = v.blocks.findIndex((b) => b.from >= line);
  if (i < 0) return 0;
  const before = i ? f.ends[i - 1] : 0;
  const el = v.element(line);
  if (el && f.ends[i] > before) {
    // the block at the top edge is cut by it: its matches over the edge were read already
    const { top } = box.getBoundingClientRect();
    const { shown, hits } = hitsOf(el, f.query);
    for (let n = 0; n < f.ends[i] - before; n++) {
      if (!hits[n]) return before + n;
      const place = rangeOf(shown, hits[n]);
      const r = document.createRange();
      r.setStart(place.startContainer, place.startOffset);
      r.setEnd(place.endContainer, place.endOffset);
      const rect = r.getBoundingClientRect?.();
      if (!rect || rect.bottom > top) return before + n;
    }
    i += 1;
  }
  const at = f.ends[Math.max(0, i - 1)] ?? 0;
  const from = el && f.ends[i - 1] !== undefined ? at : before;
  return from < total(f) ? from : 0;
}
