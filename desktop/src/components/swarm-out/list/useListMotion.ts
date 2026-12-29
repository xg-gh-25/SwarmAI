/**
 * useListMotion — says what changed in a list of runs, once: a row whose state changed
 * flashes in the colour of its new state, a row that moved slides from where it was, and a
 * bee flies to a run that just started, from the run it waited for or from the chat that
 * sent it. Nothing on the first draw, under reduced motion, while the window is hidden, or
 * where the browser cannot animate.
 *
 * ``settling``: what the list is built from is still being read, so nothing counts as news.
 * Returns the keys that are new since the list was first drawn (they fade in).
 *
 * Exports: useListMotion, flyBee
 */
import { useLayoutEffect, useRef, type RefObject } from 'react';
import { usePrefersReducedMotion } from '../../../hooks/usePrefersReducedMotion';
import { layoutViewportHeight, rectToCssScale } from '../../../utils/layoutViewport';
import type { RowState, TaskView } from './taskModel';

const EASE = 'cubic-bezier(.22,.9,.24,1)';
const TINT: Partial<Record<RowState, string>> = {
  merged: 'var(--color-status-success)', done: 'var(--color-status-success)', review: 'var(--line-judge)', run: 'var(--color-status-running)',
  you: 'var(--color-status-warning)', stopped: 'var(--color-status-error)',
};

/** One flash of a row in its new state's colour: a sheet over it that fades. */
function flash(row: HTMLElement, tint: string): void {
  const sheet = document.createElement('div');
  sheet.className = 'rl-flash';
  sheet.setAttribute('aria-hidden', 'true');
  sheet.style.background = tint;
  row.append(sheet);
  const anim = sheet.animate([{ opacity: 0.24 }, { opacity: 0 }], { duration: 1400, easing: 'ease-out' });
  const end = () => sheet.remove();
  anim.onfinish = end;
  anim.oncancel = end;
}

/** A bee from one place to another, drawn over the page; the glyph is a bee on screen. */
export function flyBee(a: DOMRect, z: DOMRect, glyph: Element | null): void {
  const s = rectToCssScale();
  if (!glyph || !a.width || !z.width || z.bottom < 0 || z.top * s > layoutViewportHeight()) return;
  const e = document.createElement('div');
  e.className = 'rl-flyer';
  e.setAttribute('aria-hidden', 'true');
  e.append(glyph.cloneNode(true));
  document.body.append(e);
  const x0 = a.left * s + 8, y0 = a.top * s + 6, x1 = z.left * s + 6, y1 = z.top * s + 4, face = x1 < x0 ? -1 : 1;
  const at = (x: number, y: number, s: number) => `translate(${x}px, ${y}px) scale(${face * s}, ${s})`;
  const anim = e.animate([
    { transform: at(x0, y0, 1), opacity: 1 },
    { transform: at((x0 + x1) / 2, Math.min(y0, y1) - 44, 1.15), opacity: 1, offset: 0.5 },
    { transform: at(x1, y1, 0.85), opacity: 1, offset: 0.94 },
    { transform: at(x1, y1, 0.5), opacity: 0 },
  ], { duration: 1200, easing: 'ease-in-out' });
  const end = () => e.remove();
  anim.onfinish = end;
  anim.oncancel = end;
}

export function useListMotion(ref: RefObject<HTMLElement | null>, task: TaskView, settling = false): Set<string> {
  const reduced = usePrefersReducedMotion();
  const was = useRef<Map<string, { y: number; state: string }> | null>(null);
  const first = useRef<Set<string> | null>(null);
  if (settling || !first.current) first.current = new Set(task.rows.map((r) => r.key));
  const signature = task.rows.map((r) => `${r.key}:${r.state}`).join('|');
  const last = useRef(signature);
  // every commit measures: a row that opened or a line that grew moved the others too, and
  // that is not news
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box) return;
    const els = [...box.querySelectorAll<HTMLElement>('[data-k]')];
    const at = els.map((e) => e.getBoundingClientRect());
    const top = box.getBoundingClientRect().top, s = rectToCssScale();
    const now = new Map(els.map((e, i) => [e.dataset.k as string, { y: (at[i].top - top) * s, state: e.dataset.state ?? '' }]));
    const old = was.current, changed = last.current !== signature;
    was.current = settling ? null : now;
    last.current = signature;
    if (!old || !changed || settling || reduced || document.hidden || !box.offsetParent) return;
    const glyph = box.querySelector('.rl-bee svg');
    els.forEach((e, i) => {
      if (typeof e.animate !== 'function') return;
      const key = e.dataset.k as string, b = now.get(key)!, a = old.get(key);
      const tint = TINT[b.state as RowState];
      if (a && a.state !== b.state && tint) flash(e, tint);
      if (b.state === 'run' && (!a || a.state === 'waits' || a.state === 'ready')) {
        const row = task.rows.find((r) => r.key === key);
        const from = row?.after.length ? box.querySelector(`[data-n="${row.after[row.after.length - 1]}"]`)
          : document.querySelector('[data-testid="swarm-out-chat-head"]');
        if (from) flyBee(from.getBoundingClientRect(), at[i], glyph);
      }
      if (a && Math.abs(a.y - b.y) > 2) e.animate([{ transform: `translateY(${a.y - b.y}px)` }, { transform: 'none' }], { duration: 480, easing: EASE });
    });
  });
  const known = first.current;
  return new Set(task.rows.filter((r) => !known.has(r.key)).map((r) => r.key));
}
