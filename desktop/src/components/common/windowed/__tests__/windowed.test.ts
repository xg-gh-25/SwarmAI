/**
 * windowed — which rows are on the page, and that what is read stands still.
 *
 * Methodology: the REAL Windowed over a page with a layout of its own: jsdom has none, so rows
 * have heights here, the scroll box ends where its content does, and a row stands under what is
 * over it. The true heights are far from the estimates, as in a document.
 *
 * Questions: can every row be reached, at the place asked for? Is the view always covered? Does
 * the row that is read move by what was scrolled and by nothing else, up and down, while the
 * heights over it become known, when the width changes, and when other rows come over it?
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Windowed, type WindowedConfig } from '../windowed';

const HIGH = 800;
let width = 700;
let sized: (() => void)[] = [];
/** The true height of a row, by its id. */
const real = (id: number) => (20 + ((id * 37) % 260)) * (700 / width);

function page(ids: number[], more: Partial<WindowedConfig> = {}) {
  let list = ids;
  const view = document.createElement('div');
  const inner = document.createElement('div');
  view.append(inner);
  document.body.append(view);
  let scrolled = 0;
  const high = () => parseFloat(inner.style.height) || 0;
  Object.defineProperties(view, {
    clientHeight: { get: () => HIGH },
    scrollHeight: { get: () => high() },
    scrollTop: { get: () => scrolled, set: (y: number) => { scrolled = Math.max(0, Math.min(y, high() - HIGH)); } },
  });
  Object.defineProperties(inner, { clientWidth: { get: () => width }, offsetTop: { get: () => 0 } });
  const rect = (top: number, height: number) => ({ top, height, bottom: top + height, left: 0, right: width, width, x: 0, y: top, toJSON: () => '' });
  inner.getBoundingClientRect = () => rect(-scrolled, high());
  const heightOf = (el: Element) => (el.hasAttribute('data-gap') ? parseFloat((el as HTMLElement).style.height) || 0 : real(Number((el as HTMLElement).dataset.id)));
  const topOf = (el: Element) => { let y = -scrolled; for (let e = el.previousElementSibling; e; e = e.previousElementSibling) y += heightOf(e); return y; };

  let anchor: ReturnType<Windowed['reading']>;
  const draw = () => {
    const had = new Map([...inner.children].map((el) => [(el as HTMLElement).dataset.key!, el as HTMLElement]));
    const now: HTMLElement[] = [];
    let prev = -1;
    const make = (key: string) => { const el = had.get(key) ?? document.createElement('div'); el.dataset.key = key; el.getBoundingClientRect = () => rect(topOf(el), heightOf(el)); return el; };
    for (const r of win.rows) {
      if (r !== prev + 1) { const g = make(`gap-${list[r]}`); g.setAttribute('data-gap', ''); now.push(g); }
      prev = r;
      const el = make(`${list[r]}`);
      el.dataset.row = String(r);
      el.dataset.id = String(list[r]);
      el.tabIndex = -1;
      now.push(el);
    }
    for (const el of [...inner.children]) if (!now.includes(el as HTMLElement)) el.remove();
    now.forEach((el, i) => { if (inner.children[i] !== el) inner.insertBefore(el, inner.children[i] ?? null); });
    win.settle(anchor);
    anchor = undefined;
    win.fill();
  };
  const win = new Windowed(draw);
  const config = (): WindowedConfig => ({ count: list.length, idOf: (i) => list[i], estimate: (_, w) => 60 * (700 / w), ...more });
  win.set(config());
  const letGo = win.attach(view, inner);
  draw();
  const row = (id: number) => inner.querySelector<HTMLElement>(`[data-id="${id}"]`);
  return {
    win, view, inner, row, letGo,
    top: (id: number) => { const el = row(id); return el ? topOf(el) : NaN; },
    scroll: (by: number) => { view.scrollTop += by; view.dispatchEvent(new Event('scroll')); },
    /** Other rows, as the document's component gives them. */
    rows: (next: number[]) => { anchor = win.reading(); list = next; win.set(config()); draw(); },
    /** The view is covered by rows that follow one another. */
    covered: () => {
      const els = [...inner.children].filter((el) => topOf(el) + heightOf(el) > 0.5 && topOf(el) < HIGH - 0.5);
      return els.length > 0 && els.every((el) => !el.hasAttribute('data-gap'));
    },
    first: () => [...inner.children].find((el) => el.hasAttribute('data-row') && topOf(el) + heightOf(el) > 1) as HTMLElement,
  };
}
const many = (n: number, from = 0) => Array.from({ length: n }, (_, i) => from + i);

beforeEach(() => {
  vi.useFakeTimers();
  width = 700;
  sized = [];
  vi.stubGlobal('ResizeObserver', class { constructor(run: () => void) { sized.push(run); } observe() {} unobserve() {} disconnect() {} });
});
afterEach(() => { document.body.replaceChildren(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('the rows on the page', () => {
  it('are a small part of a long column', () => {
    const p = page(many(5000));
    vi.advanceTimersByTime(2000);
    expect(p.win.rows.length).toBeGreaterThan(5);
    expect(p.win.rows.length).toBeLessThan(80);
    expect(p.covered()).toBe(true);
  });

  it('every row can be reached, at the place asked for, from anywhere', () => {
    const p = page(many(3000));
    for (const i of [2999, 0, 1500, 2990, 3, 777, 778, 40, 2000]) {
      expect(p.win.goTo(i, 100)).toBe(p.row(i));
      const y = p.top(i);
      const atEnd = p.view.scrollTop + HIGH >= p.view.scrollHeight - 1;
      if (p.view.scrollTop > 0 && !atEnd) expect(y).toBeCloseTo(100, 0);
      expect(y).toBeGreaterThanOrEqual(0);
      expect(y + real(i)).toBeLessThanOrEqual(HIGH + 0.5);
      expect(p.covered()).toBe(true);
    }
  });

  it('the one with the focus stays, and so does one that is kept', () => {
    const p = page(many(3000), { keep: [2500] });
    p.row(3)!.focus();
    p.win.goTo(1500);
    vi.advanceTimersByTime(2000);
    expect(p.row(3)).toBe(document.activeElement);
    expect(p.row(2500)).toBeTruthy();
    expect(p.row(200)).toBeNull();
    (document.activeElement as HTMLElement).blur();
    p.win.goTo(1000);
    expect(p.row(3)).toBeNull();
  });
});

it('ends where its last row ends, whatever that was thought to be', () => {
  const p = page(many(40));
  p.win.goTo(39);
  vi.advanceTimersByTime(1000);
  p.scroll(9000);
  vi.advanceTimersByTime(1000);
  expect(p.top(39) + real(39)).toBeCloseTo(HIGH, 0);
});

describe('what is read stands still', () => {
  it.each([['down', 1, 0], ['up', -1, 3000]] as const)('scrolling %s, while the heights become known', (_n, way, from) => {
    const p = page(many(4000));
    if (from) p.win.goTo(from);
    for (let k = 0; k < 400; k++) {
      const el = p.first();
      const id = Number(el.dataset.id);
      const was = p.top(id);
      const at = p.view.scrollTop;
      p.scroll(way * 90);
      if (p.row(id)) expect(p.top(id) - was).toBeCloseTo(-(way * 90), 0);
      expect(p.covered()).toBe(true);
      expect(Math.abs(p.view.scrollTop - at)).toBeCloseTo(90, 0); // nothing else wrote it: WebKit would stop
      // a pause for a frame or two; sometimes the person rests
      const seen = p.first();
      const y = p.top(Number(seen.dataset.id));
      const y0 = p.view.scrollTop;
      vi.advanceTimersByTime(k % 7 === 6 ? 400 : 16);
      if (k % 7 !== 6) expect(p.view.scrollTop).toBe(y0);
      expect(p.top(Number(seen.dataset.id))).toBeCloseTo(y, 0);
    }
  });

  it('when the width changes', () => {
    const p = page(many(4000));
    p.win.goTo(2000);
    vi.advanceTimersByTime(1000);
    p.scroll(8);
    vi.advanceTimersByTime(1000);
    for (const w of [690, 650, 500, 380, 520, 700]) {
      width = w;
      sized.forEach((run) => run());
      expect(p.first().dataset.id).toBe('2000');
      expect(p.covered()).toBe(true);
      vi.advanceTimersByTime(500);
      expect(p.first().dataset.id).toBe('2000');
    }
  });

  it('when rows come and go over it, and when it is gone itself the next one has its place', () => {
    const p = page(many(2000));
    p.win.goTo(1200);
    p.scroll(5);
    vi.advanceTimersByTime(1000);
    const y = p.top(1200);
    p.rows([...many(300, 9000), ...many(1950, 50)]);
    expect(p.top(1200)).toBeCloseTo(y, 0);
    vi.advanceTimersByTime(1000);
    expect(p.top(1200)).toBeCloseTo(y, 0);
    expect(p.covered()).toBe(true);
  });
});

it('lets go of everything', () => {
  const p = page(many(500));
  p.scroll(500);
  p.letGo();
  const rows = p.win.rows;
  p.scroll(9000);
  vi.advanceTimersByTime(2000);
  expect(p.win.rows).toBe(rows);
});
