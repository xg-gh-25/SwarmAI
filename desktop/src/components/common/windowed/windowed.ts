/**
 * windowed — a long column of rows of which only those near the screen are on the page: the
 * blocks of a long Markdown document and the lines of a long comparison.
 *
 * - The rows stay in the normal flow, one after another, with one spacer for each run of rows
 *   that is not there: their margins, and a selection across them, are what they are in a short
 *   column. (react-window, which the file tree uses, places each row by itself and at a height
 *   known before it is drawn.)
 * - A row's height is estimated until it was on the page. When a row above what is read turns out
 *   to have another one, what is read stands still: the difference goes into the space above
 *   (`slip`) while the person scrolls, since a scroll place that is written then ends the
 *   movement in WebKit, and into the scroll place once they rest. When the width changes, the
 *   known heights change as the estimates do.
 * - What is in view is drawn at once, what is a screen away a little later, so one step of
 *   scrolling never draws much.
 * - A row that has the focus, a part of the selection or something open stays (`keep`).
 *
 * Imperative on purpose: a scroll or a width costs React nothing unless other rows come.
 *
 * @exports Windowed, WindowedConfig
 */
import { flushSync } from 'react-dom';
import { rectToCssScale } from '../../../utils/layoutViewport';

export interface WindowedConfig {
  count: number;
  /** A row's own name: its height is remembered under it. */
  idOf: (i: number) => number | string;
  /** Its height at a width, before it was seen. */
  estimate: (i: number, width: number) => number;
  /** What is still to come under the last row, px. */
  rest?: (width: number) => number;
  /** Rows that must stay on the page, besides those with the focus or the selection. */
  keep?: number[];
}

/** Drawn at once: this much over and under the view, px. */
const NEAR = 160;
/** Drawn when there is time: this many views over and under it, so many px at a time. */
const AHEAD = 1;
const STEP = 500;
/** Left on the page: up to this many views away. */
const LEAVE = 2;
/** So long after the last scroll event the person rests. */
const REST_MS = 150;
/** Without a layout (a test's page) the view is this high and wide. */
const NO_LAYOUT = { height: 900, width: 700 };
/** More rows than this at once are not mounted for a gap that is hardly there. */
const SMALL_GAP = 2;

export class Windowed {
  /** The rows on the page, in order. */
  rows: number[] = [];
  private config: WindowedConfig = { count: 0, idOf: (i) => i, estimate: () => 0 };
  private main: [number, number] = [0, 0];
  private view: HTMLElement | null = null;
  private inner: HTMLElement | null = null;
  private width = 0;
  /** Heights as they were measured, and at which width. */
  private readonly known = new Map<number | string, { size: number; width: number }>();
  private offsets = new Float64Array(1);
  /** The offsets are right up to this row's. */
  private sure = 0;
  private readonly told = new Set<() => void>();
  private timer: ReturnType<typeof setTimeout> | undefined;
  private readonly draw: () => void;
  private sizes: ResizeObserver | null = null;
  private readonly watched = new Set<HTMLElement>();
  private frame = 0;
  /** The rows stand this much lower (higher, below 0) than their heights add up to. */
  private slip = 0;
  private moving = false;
  private resting: ReturnType<typeof setTimeout> | undefined;
  private fixing = false;

  /** *draw*: the rows are other ones, render them. */
  constructor(draw: () => void) { this.draw = draw; }

  /** The scroll box and the column in it; returns how to let go of them. */
  attach(view: HTMLElement, inner: HTMLElement): () => void {
    this.view = view;
    this.inner = inner;
    this.width = this.layoutWidth();
    this.sure = 0;
    // the browser's own way of keeping the place would do it a second time
    view.style.setProperty('overflow-anchor', 'none');
    const onScroll = () => {
      this.moving = true;
      clearTimeout(this.resting);
      this.resting = setTimeout(() => this.rest(), REST_MS);
      this.look(true);
    };
    view.addEventListener('scroll', onScroll, { passive: true });
    if (typeof ResizeObserver !== 'undefined') {
      this.sizes = new ResizeObserver(() => { this.resized(); });
      this.sizes.observe(view); // not the column: its height is set here
    }
    return () => {
      clearTimeout(this.timer);
      clearTimeout(this.resting);
      cancelAnimationFrame(this.frame);
      view.removeEventListener('scroll', onScroll);
      view.style.removeProperty('overflow-anchor');
      this.sizes?.disconnect();
      this.sizes = null;
      this.watched.clear();
      this.view = null;
      this.inner = null;
    };
  }

  /** Other rows. What is read keeps its place by the row it is in, or the one that took it.
   *  Called while rendering: nothing on the page is touched here. */
  set(config: WindowedConfig): void {
    const read = this.reading();
    const was = read ? this.at(this.offset()) : 0;
    this.config = config;
    this.sure = 0;
    // the rows on the page are the same ones, wherever they stand now: none is drawn again
    const is = read ? this.find(read.id, was) : -1;
    const by = is < 0 ? 0 : is - was;
    const within = (i: number) => Math.max(0, Math.min(i + by, config.count));
    this.main = [within(this.main[0]), within(this.main[1])];
    if (!this.view && this.main[1] === 0) this.main = this.around(0, this.high() + NEAR);
    this.rows = this.list();
  }

  /** Say when other rows are on the page, or they were drawn anew. */
  subscribe(run: () => void): () => void {
    this.told.add(run);
    return () => { this.told.delete(run); };
  }

  /* ---- where things are, px from the top of the column ---- */

  topOf(i: number): number { return this.places()[Math.max(0, Math.min(i, this.config.count))]; }
  /** The row at *y*. */
  at(y: number): number {
    const p = this.places();
    let low = 0;
    let high = Math.max(0, this.config.count - 1);
    while (low < high) { const mid = (low + high + 1) >> 1; if (p[mid] <= y) low = mid; else high = mid - 1; }
    return low;
  }
  height(): number { return this.places()[this.config.count] + (this.config.rest?.(this.width) ?? 0); }
  /** How far the column is scrolled. */
  offset(): number { return (this.view?.scrollTop ?? 0) - this.lead() - this.slip; }
  element(i: number): HTMLElement | null {
    return this.inner?.querySelector<HTMLElement>(`:scope > [data-row="${i}"]`) ?? null;
  }
  /** The row an element of the page is in; -1: none of these. */
  rowOf(node: Node | null): number {
    let el = node instanceof Element ? node : node?.parentElement ?? null;
    while (el && el.parentElement !== this.inner) el = el.parentElement;
    const row = el?.getAttribute('data-row');
    return row ? Number(row) : -1;
  }

  /** Bring a row to *under* px below the view's top edge. It is on the page afterwards. */
  goTo(i: number, under = 0): HTMLElement | null {
    const { view } = this;
    if (!view || i < 0 || i >= this.config.count) return null;
    this.rest();
    // the heights over it are estimates until its neighbours are drawn: at most a few times
    for (let tries = 0; tries < 6; tries++) {
      const to = this.topOf(i) + this.lead() - under;
      view.scrollTop = to;
      this.show(this.around(this.offset() - NEAR, this.offset() + this.high() + NEAR, i), true);
      const end = view.scrollHeight - view.clientHeight;
      if (Math.abs(this.topOf(i) + this.lead() - under - view.scrollTop) < 1 || (view.scrollTop >= end - 1 && to >= end)) break;
    }
    this.later();
    return this.element(i);
  }

  /** After each render: read the heights, put the spacers right, keep the place. */
  settle(anchor?: { id: number | string; into: number }): void {
    const { inner, view } = this;
    if (!inner || !view || this.fixing) return;
    this.fixing = true;
    if (anchor) this.slip = 0;
    const top = this.offset();
    const a = this.at(top);
    const old = this.topOf(a);
    const here = new Map(Array.from(inner.children, (el) => [Number(el.getAttribute('data-row') ?? -1), el as HTMLElement]));
    const els = this.rows.map((i) => here.get(i) ?? null);
    const laidOut = view.clientHeight > 0;
    if (laidOut) {
      const sc = rectToCssScale();
      const tops = els.map((el) => (el ? el.getBoundingClientRect().top * sc : NaN));
      for (let k = 0; k + 1 < els.length; k++) {
        if (this.rows[k + 1] === this.rows[k] + 1) this.learn(this.rows[k], tops[k + 1] - tops[k]);
      }
      const end = els.length - 1;
      if (els[end] && this.rows[end] === this.config.count - 1) this.learn(this.rows[end], els[end].getBoundingClientRect().height * sc);
      const by = anchor || top <= 0 ? 0 : this.topOf(a) - old;
      let move = 0;
      // not where the rows would reach over the column's top edge: there is no scrolling to them
      if (Math.abs(by) >= 0.01) {
        if (this.moving && this.rows[0] > 0 && this.topOf(this.rows[0]) + this.slip - by > this.high()) this.slip -= by;
        else move = by;
      }
      // the last row of a run has no row under it: its own box, which its lower margin is not in
      const from = inner.getBoundingClientRect().top * sc;
      let moved = 0;
      els.forEach((el, k) => {
        const gap = el?.previousElementSibling as HTMLElement | null;
        if (!el || !gap?.hasAttribute('data-gap')) return;
        const more = this.topOf(this.rows[k]) + this.slip - (tops[k] - from + moved);
        if (Math.abs(more) < 0.01) return;
        const is = parseFloat(gap.style.height) || 0;
        gap.style.height = `${Math.max(0, is + more)}px`;
        moved += Math.max(-is, more);
      });
      if (Math.abs(move) >= 0.5) { inner.style.height = `${this.height() + this.slip}px`; view.scrollTop += move; }
    }
    inner.style.height = `${this.height() + this.slip}px`;
    if (anchor) {
      const i = this.find(anchor.id, a);
      if (i >= 0) view.scrollTop = this.topOf(i) + anchor.into + this.lead();
    }
    this.watch(els);
    this.fixing = false;
  }

  /** The person rests: the rows stand where they belong, and the scroll place moves with them. */
  private rest() {
    clearTimeout(this.resting);
    this.moving = false;
    const { slip, view } = this;
    if (!slip || !view) return;
    this.slip = 0;
    view.scrollTop -= slip;
    this.settle();
  }

  /** What is read now: the row at the top of the view, and how far into it. */
  reading(): { id: number | string; into: number } | undefined {
    if (!this.view || !this.config.count) return undefined;
    const top = this.offset();
    if (top <= 0) return undefined;
    const i = this.at(top);
    return { id: this.config.idOf(i), into: top - this.topOf(i) };
  }

  /** After `settle` in a layout effect: other rows than before may be needed. */
  fill(): void { this.look(false); }

  tell(): void { for (const run of [...this.told]) run(); }

  /* ------------------------------ inside ------------------------------ */

  private high(): number { return this.view?.clientHeight || NO_LAYOUT.height; }
  private layoutWidth(): number { return this.inner?.clientWidth || NO_LAYOUT.width; }
  /** The view's own space over the column. */
  private lead(): number { return this.inner?.offsetTop ?? 0; }

  private find(id: number | string, near: number): number {
    const { idOf, count } = this.config;
    for (let d = 0; d < count; d++) {
      if (near + d < count && idOf(near + d) === id) return near + d;
      if (near - d >= 0 && idOf(near - d) === id) return near - d;
    }
    return -1;
  }

  private sizeOf(i: number): number {
    const { estimate, idOf } = this.config;
    const is = this.known.get(idOf(i));
    if (!is) return estimate(i, this.width);
    if (is.width === this.width) return is.size;
    const was = estimate(i, is.width);
    return was > 0 ? is.size * (estimate(i, this.width) / was) : is.size;
  }

  private places(): Float64Array {
    const { count } = this.config;
    if (this.offsets.length !== count + 1) { this.offsets = new Float64Array(count + 1); this.sure = 0; }
    for (let i = this.sure; i < count; i++) this.offsets[i + 1] = this.offsets[i] + this.sizeOf(i);
    this.sure = count;
    return this.offsets;
  }

  private learn(i: number, size: number) {
    const id = this.config.idOf(i);
    const is = this.known.get(id);
    if (is && is.width === this.width && Math.abs(is.size - size) < 0.01) return;
    this.known.set(id, { size, width: this.width });
    this.sure = Math.min(this.sure, i);
  }

  /** The rows between two heights of the column. *with*: that one in any case. */
  private around(from: number, to: number, with_ = -1): [number, number] {
    const { count } = this.config;
    if (!count) return [0, 0];
    let a = this.at(Math.max(0, from));
    let b = this.at(Math.max(0, to)) + 1;
    if (with_ >= 0) { a = Math.min(a, with_); b = Math.max(b, with_ + 1); }
    return [a, Math.min(count, b)];
  }

  private kept(): number[] {
    const { inner } = this;
    if (!inner) return this.config.keep ?? [];
    const sel = window.getSelection();
    // a mere caret too: a press with Shift further down selects from there
    const nodes = [document.activeElement, sel?.anchorNode ?? null, sel?.focusNode ?? null];
    return [...(this.config.keep ?? []), ...nodes.filter((n) => n && n !== inner && inner.contains(n)).map((n) => this.rowOf(n))]
      .filter((i) => i >= 0 && i < this.config.count);
  }

  private list(): number[] {
    const [a, b] = this.main;
    const rows = new Set<number>();
    for (let i = a; i < b; i++) rows.add(i);
    for (const i of this.kept()) rows.add(i);
    const out = [...rows].sort((x, y) => x - y);
    // a gap of a row or two is drawn: its margins are most of its height
    return out.flatMap((i, k) => {
      const gap = k ? i - out[k - 1] - 1 : 0;
      return gap > 0 && gap <= SMALL_GAP ? [...Array.from({ length: gap }, (_, n) => out[k - 1] + 1 + n), i] : [i];
    });
  }

  private show(main: [number, number], now: boolean): boolean {
    this.main = main;
    const rows = this.list();
    if (rows.length === this.rows.length && rows.every((r, k) => r === this.rows[k])) return false;
    this.rows = rows;
    if (now) flushSync(this.draw); else this.draw();
    this.tell();
    return true;
  }

  /** *now*: before the next frame is drawn; not from an effect, where React draws by itself. */
  private look(now: boolean) {
    if (!this.view || this.fixing) return;
    const top = this.offset();
    const high = this.high();
    const near = this.around(top - NEAR, top + high + NEAR);
    const [a, b] = this.main;
    if (near[0] < a || near[1] > b) {
      // what is there already stays when the new ones follow on it
      const goesOn = near[0] <= b && near[1] >= a;
      const far = this.around(top - LEAVE * high, top + (LEAVE + 1) * high);
      this.show(goesOn ? [Math.max(far[0], Math.min(a, near[0])), Math.min(far[1], Math.max(b, near[1]))] : near, now);
    }
    this.later();
  }

  /** Draw on, over and under the view, a little at a time. */
  private later() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      if (!this.view) return;
      const top = this.offset();
      const high = this.high();
      const [a, b] = this.main;
      const want = this.around(top - AHEAD * high, top + (AHEAD + 1) * high);
      const down = b < want[1] ? Math.min(want[1], Math.max(b + 1, this.at(this.topOf(b) + STEP))) : b;
      const up = down === b && a > want[0] ? Math.max(want[0], Math.min(a - 1, this.at(this.topOf(a) - STEP))) : a;
      const far = this.around(top - LEAVE * high, top + (LEAVE + 1) * high);
      const next: [number, number] = [Math.max(up, Math.min(far[0], want[0])), Math.min(down, Math.max(far[1], want[1]))];
      if (next[0] === a && next[1] === b) return;
      this.show(next, true);
      if (next[0] > want[0] || next[1] < want[1]) this.later();
    }, 16);
  }

  private resized() {
    if (!this.view || !this.inner) return;
    const width = this.layoutWidth();
    if (width !== this.width) {
      this.rest();
      const top = this.offset();
      const i = this.at(top);
      const into = top - this.topOf(i);
      const was = this.sizeOf(i);
      this.width = width;
      this.sure = 0;
      const part = was > 0 ? into / was : 0;
      this.settle();
      if (top > 0) this.view.scrollTop = this.topOf(i) + part * this.sizeOf(i) + this.lead();
    } else this.settle();
    this.look(true);
  }

  /** A picture that came, a diagram that was drawn, a box that opened: the row says so. */
  private watch(els: (HTMLElement | null)[]) {
    if (!this.sizes) return;
    const now = new Set(els);
    for (const el of this.watched) if (!now.has(el)) { this.sizes.unobserve(el); this.watched.delete(el); }
    // a frame later: begun inside the observer's own round, the browser reports it as an error
    cancelAnimationFrame(this.frame);
    this.frame = requestAnimationFrame(() => {
      for (const el of els) if (el?.isConnected && !this.watched.has(el)) { this.watched.add(el); this.sizes?.observe(el); }
    });
  }
}
