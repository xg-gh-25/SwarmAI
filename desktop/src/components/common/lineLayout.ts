/**
 * lineLayout — where each source line sits in the editor's text box.
 *
 * The editor wraps long lines, so line N is not at (N - 1) × line height. This measures
 * how many rows every line takes, with the text box's own width and typography, and
 * gives each line's top. Everything placed beside the text by line number (both gutters,
 * the comment box, the search jump) reads it from here.
 *
 * A line that cannot wrap at this width (even were every character as wide as the widest
 * there is) is one row without being measured; the others are laid out together in one
 * hidden box, and a line measured once at this width is not measured again, so a key
 * press measures the line it changed. While the width moves (the Canvas is dragged) the
 * last layout stays until it rests for WIDTH_SETTLE_MS. Past MEASURE_MAX_CHARS nothing is
 * measured and every line counts as one row.
 *
 * @exports useLineLayout, LineLayout, lineTop, lineBoxHeight, textHeight, lineAt, uniformLayout
 */
import { useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react';

/** The editor's line height (leading-6) and top padding (p-4) before they were measured;
 *  both are rem, so their px follow the app's root font size. */
const FALLBACK_LINE_HEIGHT = 24;
const FALLBACK_PADDING_TOP = 16;
const MEASURE_MAX_CHARS = 1_000_000;
const WIDTH_SETTLE_MS = 120;
/** No character is wider than this many ems (CJK is 1, an emoji about 1.4). */
const WIDEST_EM = 1.5;

export interface LineLayout {
  lineHeight: number;
  /** The text box's own top padding, CSS px. */
  paddingTop: number;
  /** rows above line i (0-based); the last entry is the total. */
  rowsBefore: ArrayLike<number>;
}

/** Every line one row high: the layout before the first measurement. */
export function uniformLayout(
  lines: number, lineHeight = FALLBACK_LINE_HEIGHT, paddingTop = FALLBACK_PADDING_TOP,
): LineLayout {
  return { lineHeight, paddingTop, rowsBefore: Array.from({ length: lines + 1 }, (_, i) => i) };
}

/** Top of 1-based line *n* inside the text (padding not included), CSS px. */
export function lineTop(l: LineLayout, n: number): number {
  const i = Math.max(0, Math.min(l.rowsBefore.length - 1, n - 1));
  return l.rowsBefore[i] * l.lineHeight;
}

/** Height of 1-based line *n*: its rows × the line height. */
export function lineBoxHeight(l: LineLayout, n: number): number {
  return Math.max(l.lineHeight, lineTop(l, n + 1) - lineTop(l, n));
}

/** Height of the whole text, both paddings included. */
export function textHeight(l: LineLayout): number {
  return l.rowsBefore[l.rowsBefore.length - 1] * l.lineHeight + 2 * l.paddingTop;
}

/** The 1-based line at *y* px inside the text (padding not included). */
export function lineAt(l: LineLayout, y: number): number {
  const row = y / l.lineHeight;
  let lo = 0;
  let hi = Math.max(0, l.rowsBefore.length - 2);
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (l.rowsBefore[mid] <= row) lo = mid; else hi = mid - 1;
  }
  return lo + 1;
}

const TEXT_STYLE = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'fontVariantLigatures', 'letterSpacing',
  'lineHeight', 'tabSize', 'whiteSpace', 'wordBreak', 'overflowWrap', 'lineBreak'] as const;

/** Rows laid out together to read one row's real height. */
const PROBE_ROWS = 20;

/** Heights of each of *lines*, laid out like *box* at *width*. */
function measure(box: HTMLElement, width: number, lines: string[]): number[] {
  const cs = window.getComputedStyle(box);
  const holder = document.createElement('div');
  holder.setAttribute('aria-hidden', 'true');
  for (const p of TEXT_STYLE) holder.style[p] = cs[p];
  Object.assign(holder.style, {
    position: 'absolute', visibility: 'hidden', pointerEvents: 'none', top: '0', left: '0',
    width: `${width}px`, height: '0', overflow: 'hidden', contain: 'strict',
  });
  for (const line of lines) {
    const row = document.createElement('div');
    row.textContent = line;
    holder.appendChild(row);
  }
  box.parentElement!.appendChild(holder);
  const heights = Array.from(holder.children, (c) => (c as HTMLElement).offsetHeight);
  holder.remove();
  return heights;
}

function same(a: LineLayout, b: LineLayout): boolean {
  if (a.lineHeight !== b.lineHeight || a.paddingTop !== b.paddingTop || a.rowsBefore.length !== b.rowsBefore.length) return false;
  for (let i = 0; i < a.rowsBefore.length; i++) if (a.rowsBefore[i] !== b.rowsBefore[i]) return false;
  return true;
}

/** The line layout of the text box in *ref*. `key`: changes when the box is another
 *  element (the editor swaps its text box for a preview and back). */
export function useLineLayout(ref: RefObject<HTMLTextAreaElement | null>, content: string, key: unknown): LineLayout {
  const lines = useMemo(() => content.split('\n'), [content]);
  const [width, setWidth] = useState(0);
  const [layout, setLayout] = useState<LineLayout>(() => uniformLayout(lines.length));
  const known = useRef({ style: '', lineHeight: 0, rows: new Map<string, number>() });

  useLayoutEffect(() => {
    const ta = ref.current;
    if (!ta) return undefined;
    const read = () => {
      const cs = window.getComputedStyle(ta);
      return ta.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
    };
    setWidth(read());
    if (typeof ResizeObserver === 'undefined') return undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const ro = new ResizeObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(() => setWidth(read()), WIDTH_SETTLE_MS);
    });
    ro.observe(ta);
    return () => { clearTimeout(timer); ro.disconnect(); };
  }, [ref, key]);

  useLayoutEffect(() => {
    const ta = ref.current;
    if (!ta) return;
    const cs = window.getComputedStyle(ta);
    const cssLineHeight = parseFloat(cs.lineHeight) || FALLBACK_LINE_HEIGHT;
    const em = parseFloat(cs.fontSize) || 16;
    const paddingTop = parseFloat(cs.paddingTop);
    const put = (next: LineLayout) => setLayout((prev) => (same(prev, next) ? prev : next));
    if (width <= 0) {
      put(uniformLayout(lines.length, cssLineHeight, Number.isNaN(paddingTop) ? undefined : paddingTop));
      return;
    }
    const style = `${width}|${cssLineHeight}|${em}|${cs.fontFamily}`;
    if (known.current.style !== style) {
      // The height rows are really drawn at: WebKit draws a 19.5px line height as 19px.
      const probe = measure(ta, width, [Array(PROBE_ROWS).fill('x').join('\n')])[0] / PROBE_ROWS;
      known.current = { style, lineHeight: probe || cssLineHeight, rows: new Map() };
    }
    const { rows, lineHeight } = known.current;
    if (content.length > MEASURE_MAX_CHARS) {
      put(uniformLayout(lines.length, lineHeight, paddingTop || 0));
      return;
    }
    const fits = Math.floor(width / (em * WIDEST_EM));
    const todo = new Set<string>();
    for (const l of lines) {
      if ((l.length > fits || l.includes('\t')) && !rows.has(l)) todo.add(l);
    }
    if (todo.size > 0) {
      const list = [...todo];
      measure(ta, width, list).forEach((h, i) => rows.set(list[i], Math.max(1, Math.round(h / lineHeight))));
    }
    const before = new Float64Array(lines.length + 1);
    lines.forEach((l, i) => { before[i + 1] = before[i] + (rows.get(l) ?? 1); });
    // every version of a line being typed is remembered; drop the ones no longer there
    if (rows.size > 2 * lines.length + 500) {
      const now = new Set(lines);
      for (const l of rows.keys()) if (!now.has(l)) rows.delete(l);
    }
    put({ lineHeight, paddingTop: paddingTop || 0, rowsBefore: before });
  }, [ref, key, lines, width, content]);

  return layout;
}
