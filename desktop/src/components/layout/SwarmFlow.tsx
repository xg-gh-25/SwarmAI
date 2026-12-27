/**
 * SwarmFlow — the strand of light that ties the shell together: everything grows out of
 * the Swarm key. It leaves the key twice, down through the left nav's keys and right under
 * the chat tabs (or into the Swarm Out bar), and it says two things:
 *
 * - **Where the person is.** The way from Swarm to the open place or the current chat is
 *   lit; the rest is dim.
 * - **What is working.** A spark travels from Swarm to each chat whose turn runs. Nothing
 *   working: nothing moves.
 *
 * It is drawn from the elements' own positions, found by marks they carry (no refs across
 * the tree): `data-strand="key" | "logo" | "stop"` in LeftNav (stops in order), "bar" on
 * the bar of Swarm Out or of an open page, "tabs" on the tab list, whose tabs carry `aria-selected` and
 * `data-working` / `data-marked`; "row" is the content row under them. `strandGeometry` is
 * the pure drawing: rectangles in, shapes out.
 *
 * Cost: it measures only when something it draws from changed (the place, the strip
 * signature published by ChatPage, a resize, a scroll of the tab list, a zoom), once per
 * frame at most, and never from React state of a streaming chat. The two layers are
 * apart: the lit shapes (which carry a glow filter) never move, and the moving sparks
 * carry no filter, so an animation frame repaints a few small circles. At most
 * `MAX_SPARKS`; none with prefers-reduced-motion. Decoration only: aria-hidden, no
 * pointer events; the state it shows is also said by the tab marks and `aria-pressed`.
 *
 * @exports SwarmFlow, strandGeometry, MAX_SPARKS, and the types of its input and output
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useOverlay } from '../../contexts/OverlayContext';
import { useMainPlace } from '../../stores/mainPlaceStore';
import { APP_ZOOM_EVENT, clientToCssScale } from '../../utils/layoutViewport';
import { placeOf, type PlaceId } from './navTable';

export const MAX_SPARKS = 6;

/** A box in the layer's own CSS px. */
export interface Box { l: number; r: number; t: number; b: number }
export interface TabBox extends Box { current: boolean; working: boolean; marked: boolean }

export interface StrandInput {
  key: Box;
  /** the logo's centre: the strand going down runs under it */
  logoX: number;
  /** the nav's keys, top to bottom */
  stops: Box[];
  /** the last stop the light reaches; -1 when the person is in the chats */
  litStop: number;
  /** the bar of Swarm Out or of an open page, while one is on screen */
  bar: Box | null;
  /** the chat tabs in view, and the content row's top edge */
  tabs: TabBox[];
  rowTop: number;
  /** a page is open over the chats: the way to the current tab is dim */
  pageOpen: boolean;
}

export interface Shape { kind: 'body' | 'line' | 'fill' | 'dot'; d: string; lit?: boolean; o?: number }
export interface Spark { d: string; dur: number; begin: number }

const n = (v: number): string => (Math.round(v * 10) / 10).toString();
const mid = (b: Box): number => (b.l + b.r) / 2;

export function strandGeometry(i: StrandInput): { shapes: Shape[]; sparks: Spark[] } {
  const shapes: Shape[] = [];
  const sparks: Spark[] = [];
  const x = i.logoX;
  const keyY = (i.key.t + i.key.b) / 2;

  // Down: two keys and what joins them read as one body that has just divided, with the
  // light running through it.
  let from = i.key.b;
  i.stops.forEach((s, k) => {
    const a = from - 1;
    const z = s.t + 1;
    const g = z - a;
    from = s.b;
    if (g <= 2) return;
    shapes.push({ kind: 'body', d: `M${n(x - 17)} ${n(a)}C${n(x - 5.5)} ${n(a + g * 0.32)} ${n(x - 5.5)} ${n(z - g * 0.32)} ${n(x - 17)} ${n(z)}`
      + `L${n(x + 17)} ${n(z)}C${n(x + 5.5)} ${n(z - g * 0.32)} ${n(x + 5.5)} ${n(a + g * 0.32)} ${n(x + 17)} ${n(a)}Z` });
    shapes.push({ kind: 'line', d: `M${n(x)} ${n(a)}V${n(z)}`, lit: k <= i.litStop, o: 0.5 - k * 0.07 });
  });

  const a = i.key.r - 1;
  if (i.bar) {
    const z = i.bar.l + 8;
    const g = z - a;
    if (g > 0) {
      shapes.push({ kind: 'body', d: `M${n(a)} ${n(keyY - 17)}C${n(a + g * 0.32)} ${n(keyY - 6)} ${n(z - g * 0.42)} ${n(keyY - 6)} ${n(z)} ${n(keyY - 15)}`
        + `L${n(z)} ${n(keyY + 15)}C${n(z - g * 0.42)} ${n(keyY + 6)} ${n(a + g * 0.32)} ${n(keyY + 6)} ${n(a)} ${n(keyY + 17)}Z` });
      shapes.push({ kind: 'line', d: `M${n(a)} ${n(keyY)}H${n(i.bar.l)}`, lit: true });
    }
    return { shapes, sparks };
  }
  if (!i.tabs.length) return { shapes, sparks };

  // Right: a root that thins into a thread under the tabs; the current tab rests on a
  // small swell of it, every other tab is a dot on it.
  const y = i.rowTop - 4.5;
  const x1 = i.key.r + 30;
  const root = `C${n(a + 8)} ${n(y - 3)} ${n(a + 13)} ${n(y)} ${n(x1)} ${n(y)}`;
  const lit = !i.pageOpen;
  shapes.push({ kind: 'body', d: `M${n(a)} ${n(keyY - 8)}C${n(a + 7)} ${n(keyY + 5)} ${n(a + 13)} ${n(y - 2.4)} ${n(x1 + 16)} ${n(y - 0.6)}`
    + `L${n(x1 + 16)} ${n(y + 0.6)}C${n(a + 8)} ${n(y + 2.2)} ${n(a + 3)} ${n(i.key.b - 6)} ${n(a - 6)} ${n(i.key.b - 2)}Z` });
  shapes.push({ kind: 'line', d: `M${n(a)} ${n(keyY + 5)}${root}`, lit, o: 0.34 });
  const last = mid(i.tabs[i.tabs.length - 1]);
  if (last > x1) shapes.push({ kind: 'line', d: `M${n(x1)} ${n(y)}H${n(last)}`, o: 0.34 });
  i.tabs.forEach((t, k) => {
    const c = mid(t);
    if (t.current) {
      if (lit && c > x1) shapes.push({ kind: 'line', d: `M${n(x1)} ${n(y)}H${n(c)}`, lit });
      shapes.push({ kind: 'fill', lit, o: 0.4, d: `M${n(c - 24)} ${n(y + 0.9)}C${n(c - 11)} ${n(y + 0.6)} ${n(c - 10)} ${n(t.b)} ${n(c - 5)} ${n(t.b)}`
        + `H${n(c + 5)}C${n(c + 10)} ${n(t.b)} ${n(c + 11)} ${n(y + 0.6)} ${n(c + 24)} ${n(y + 0.9)}Z` });
    } else {
      const r = t.marked ? 2.8 : 2;
      shapes.push({ kind: 'dot', o: t.marked ? 0.95 : 0.45, d: `M${n(c - r)} ${n(y)}a${r} ${r} 0 1 0 ${r * 2} 0a${r} ${r} 0 1 0 ${-r * 2} 0Z` });
    }
    if (t.working && sparks.length < MAX_SPARKS) {
      const dur = Math.round((2.2 + Math.max(0, c - x1) / 700) * 100) / 100;
      const end = c - 5 > x1 ? `L${n(c - 5)} ${n(y)}Q${n(c)} ${n(y)} ${n(c)} ${n(t.b)}` : `L${n(c)} ${n(t.b)}`;
      sparks.push({ d: `M${n(a)} ${n(keyY + 4)}${root}${end}`, dur, begin: -((k * 0.83) % dur) });
    }
  });
  return { shapes, sparks };
}

/** Which nav stop holds a place (LeftNav's order): the first is the shared key of the
 *  three rows. Settings is in the footer, off the strand. */
const STOP_OF: Partial<Record<PlaceId, number>> = { 'needs-you': 0, chats: 0, outputs: 0, 'swarm-out': 1, bots: 2, brain: 3 };

/** Reads the marked elements under *layer*'s parent, in the layer's CSS px. */
function measure(layer: Element, place: PlaceId | null, onSwarmOut: boolean): StrandInput | null {
  const host = layer.parentElement;
  const find = (name: string) => host?.querySelector(`[data-strand="${name}"]`) ?? null;
  const keyEl = find('key');
  const logoEl = find('logo');
  const rowEl = find('row');
  if (!host || !keyEl || !logoEl || !rowEl) return null;
  const k = clientToCssScale();
  const o = host.getBoundingClientRect();
  const box = (e: Element): Box => {
    const r = e.getBoundingClientRect();
    return { l: (r.left - o.left) * k, r: (r.right - o.left) * k, t: (r.top - o.top) * k, b: (r.bottom - o.top) * k };
  };
  const key = box(keyEl);
  if (key.r - key.l <= 0) return null;   // not laid out (jsdom, a hidden window)
  const barEl = find('bar');
  const list = find('tabs');
  const strip = list ? box(list) : null;
  const tabs = !list || !strip ? [] : [...list.querySelectorAll('[role="tab"]')].map((e): TabBox => ({
    ...box(e),
    current: e.getAttribute('aria-selected') === 'true',
    working: e.hasAttribute('data-working'),
    marked: e.hasAttribute('data-marked'),
  })).filter((t) => t.r > strip.l + 20 && mid(t) < strip.r - 12);
  return {
    key, logoX: mid(box(logoEl)),
    stops: [...host.querySelectorAll('[data-strand="stop"]')].map(box),
    litStop: place ? STOP_OF[place] ?? -1 : onSwarmOut ? 1 : -1,
    bar: barEl ? box(barEl) : null,
    tabs, rowTop: box(rowEl).t, pageOpen: place !== null,
  };
}

const reducedMotion = (): boolean => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

export function SwarmFlow() {
  const ref = useRef<SVGSVGElement>(null);
  const { activeOverlay } = useOverlay();
  const main = useMainPlace();
  const place = placeOf(activeOverlay);
  const onSwarmOut = main.at === 'swarm-out';
  const [drawn, setDrawn] = useState<{ key: string; shapes: Shape[]; sparks: Spark[] }>({ key: '', shapes: [], sparks: [] });
  const frame = useRef(0);

  const draw = useCallback(() => {
    if (frame.current) return;
    frame.current = requestAnimationFrame(() => {
      frame.current = 0;
      const input = ref.current && measure(ref.current, place, onSwarmOut);
      const next = input ? strandGeometry(input) : { shapes: [], sparks: [] };
      const key = JSON.stringify(next);
      setDrawn((d) => (d.key === key ? d : { key, ...next }));
    });
  }, [place, onSwarmOut]);

  useLayoutEffect(() => { draw(); }, [draw, main.strip]);

  // everything else that moves the elements: sizes (the window, the tab strip as tabs come
  // and go, a font that arrives), a scroll of the strip, the app's zoom
  useEffect(() => {
    const host = ref.current?.parentElement;
    if (!host) return undefined;
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(draw);
    ro?.observe(host);
    host.querySelectorAll('[data-strand]').forEach((e) => ro?.observe(e));
    const onScroll = (e: Event) => { if (e.target instanceof Element && e.target.matches('[data-strand="tabs"]')) draw(); };
    host.addEventListener('scroll', onScroll, { capture: true, passive: true });
    window.addEventListener(APP_ZOOM_EVENT, draw);
    return () => {
      ro?.disconnect();
      host.removeEventListener('scroll', onScroll, { capture: true });
      window.removeEventListener(APP_ZOOM_EVENT, draw);
      if (frame.current) { cancelAnimationFrame(frame.current); frame.current = 0; }
    };
  }, [draw, main.strip]);

  return (
    <>
      <svg ref={ref} className="swarm-flow" aria-hidden data-testid="swarm-flow">
        {drawn.shapes.map((s, k) => (
          <path key={k} d={s.d} className={`swarm-flow-${s.kind}${s.lit ? ' swarm-flow-lit' : ''}`}
            style={s.kind === 'body' || s.lit ? undefined : { opacity: s.o }} />
        ))}
      </svg>
      {drawn.sparks.length > 0 && !reducedMotion() && (
        <svg className="swarm-flow" aria-hidden data-testid="swarm-flow-sparks">
          {drawn.sparks.map((s) => (
            <circle key={s.d} r="2.6" className="swarm-spark">
              <animateMotion dur={`${s.dur}s`} begin={`${s.begin}s`} repeatCount="indefinite" path={s.d}
                calcMode="spline" keyTimes="0;1" keySplines=".45 0 .4 1" />
              <animate attributeName="opacity" dur={`${s.dur}s`} begin={`${s.begin}s`} repeatCount="indefinite"
                values="0;1;1;0" keyTimes="0;.12;.82;1" />
            </circle>
          ))}
        </svg>
      )}
    </>
  );
}
