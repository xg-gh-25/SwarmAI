/**
 * LongTextEditor — the Edit view of a file that is not short (TEXT_BOX_MAX_CHARS): CodeMirror,
 * which keeps only the lines near the screen on the page. The browser's own text box lays out all
 * of its text for every key: with 2 MB in it WebKit stood still for 0.4 to 0.8 s when it opened
 * and 0.1 to 0.2 s at each key, and Chromium for up to 50 s (scripts/canvas-large-files). Loaded when such a file is first
 * edited (FileEditorCore), never at startup.
 *
 * It has no opinion of its own: the text, the save, find, comments and every shortcut stay the
 * editor's round it. What it is told is what to mark; what it tells is the text, the selection
 * and a line number that was pressed.
 *
 * @exports default LongTextEditor, LongText, LongTextMarks
 */
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, type Ref } from 'react';
import { Annotation, Compartment, EditorSelection, EditorState, StateEffect, StateField, Text, Transaction, type Range } from '@codemirror/state';
import { Decoration, EditorView, GutterMarker, gutter, keymap, ViewPlugin, WidgetType, type DecorationSet, type ViewUpdate } from '@codemirror/view';
import { history, historyKeymap, insertNewline, standardKeymap } from '@codemirror/commands';
import { rectToCssScale } from '../../../utils/layoutViewport';
import { loadHighlighter } from '../../../utils/lazyLibs';
import { colouring } from './colours';

export interface LongTextMarks {
  /** Places found, in order, the end not included; and the one that is looked at. */
  found: [start: number, end: number][];
  at: number;
  /** What is being commented on. */
  comment: [start: number, end: number] | null;
  /** Lines that a reload changed. */
  changed: Set<number>;
}
/** How a line number looks and is called when it takes a press. */
export interface LineMark { tone: 'open' | 'done' | 'said' | 'none'; title: string; label: string }

export interface LongText {
  focus: () => void;
  /** Nothing selected any more; the caret stays. */
  deselect: () => void;
  /** Bring a line, or a place in the text, to a part of the height below the top. */
  showLine: (line: number, part: number) => void;
  showPlace: (start: number, part: number) => void;
  /** Where a piece of the text is now, layout CSS px, in view or not. */
  rectOf: (start: number, end: number) => { top: number; bottom: number; left: number } | null;
  /** Where a line is beside its number: in the column of the numbers, which scrolls with the text. */
  besideLine: (line: number) => { anchor: HTMLDivElement; top: number; height: number } | null;
}

/** The text was put in by the app: it is not told back, and not undone. */
const given = Annotation.define<boolean>();
const mark = StateEffect.define<LongTextMarks>();
const NOTHING: LongTextMarks = { found: [], at: 0, comment: null, changed: new Set() };
const marks = StateField.define<LongTextMarks>({
  create: () => NOTHING,
  update: (is, tr) => tr.effects.reduce((m, e) => (e.is(mark) ? e.value : m), is),
});

const FOUND = Decoration.mark({ class: 'long-text-found' });
const FOUND_AT = Decoration.mark({ class: 'long-text-found-at', attributes: { 'data-testid': 'current-search-match' } });
const COMMENT = Decoration.mark({ class: 'long-text-comment', attributes: { 'data-testid': 'comment-selection-mark' } });
const CHANGED = Decoration.line({ class: 'long-text-changed', attributes: { 'data-testid': 'changed-line' } });

/* ---- how the file ends its lines ----
 * The caret must not come between a \r and its \n, so the \r of a file with Windows line ends is
 * not in the text here. It is put back when the text is told; places are told and taken as they
 * are in the file. */

/** Which lines end with \r\n, and how many \r stand before each. *all*: every line does; null: none. */
type Ends = { cr: boolean[]; before: Int32Array } | 'all' | null;
const endsAre = StateEffect.define<Ends>();
const counted = (cr: boolean[]): Ends => {
  const before = new Int32Array(cr.length + 1);
  cr.forEach((is, i) => { before[i + 1] = before[i] + (is ? 1 : 0); });
  return { cr, before };
};
const ends = StateField.define<Ends>({
  create: () => null,
  update: (is, tr) => {
    let e = is;
    if (tr.docChanged && e && e !== 'all') {
      // a line keeps its end, one that is added has the end most of them have
      const cr: boolean[] = [];
      const most = e.before[e.cr.length] * 2 > e.cr.length;
      const was = e.cr;
      const { doc } = tr.startState;
      let next = 0;
      tr.changes.iterChanges((from, to, _a, _b, put) => {
        const [first, last] = [doc.lineAt(from).number - 1, doc.lineAt(to).number - 1];
        for (; next < first; next++) cr.push(was[next]);
        for (let i = 1; i < put.lines; i++) cr.push(most);
        next = Math.max(next, last);
      });
      for (; next < was.length; next++) cr.push(was[next]);
      e = counted(cr);
    }
    return tr.effects.reduce<Ends>((x, f) => (f.is(endsAre) ? f.value : x), e);
  },
});
/** (The last line has no end.) */
function endsOf(text: string): Ends {
  if (!text.includes('\r\n')) return null;
  const cr: boolean[] = [];
  for (let at = text.indexOf('\n'); at >= 0; at = text.indexOf('\n', at + 1)) cr.push(text.charCodeAt(at - 1) === 13);
  return cr.every(Boolean) ? 'all' : counted(cr);
}
function told(state: EditorState): string {
  const e = state.field(ends);
  if (!e || e === 'all') return state.doc.sliceString(0, undefined, e ? '\r\n' : '\n');
  let out = '';
  let i = 0;
  for (const line of state.doc.iterLines()) { out += line; if (i < state.doc.lines - 1) out += e.cr[i] ? '\r\n' : '\n'; i += 1; }
  return out;
}
const withoutCr = (s: string) => (s.includes('\r\n') ? s.replace(/\r\n/g, '\n') : s);
const beforeLine = (e: Ends, line: number) => (e === 'all' ? line - 1 : e ? e.before[line - 1] : 0);
/** A place of the text here, in the file; and the other way. */
const inFile = (state: EditorState, pos: number) => { const e = state.field(ends); return e ? pos + beforeLine(e, state.doc.lineAt(pos).number) : pos; };
function inText(state: EditorState, at: number): number {
  const e = state.field(ends);
  const { doc } = state;
  if (!e) return Math.min(at, doc.length);
  let low = 1;
  let high = doc.lines;
  while (low < high) { const mid = (low + high + 1) >> 1; if (doc.line(mid).from + beforeLine(e, mid) <= at) low = mid; else high = mid - 1; }
  return Math.min(at - beforeLine(e, low), doc.line(low).to);
}

/** The marks of the lines that are drawn, and of no other. */
function drawMarks(view: EditorView): DecorationSet {
  const is = view.state.field(marks);
  const { doc } = view.state;
  const here = (at: number) => inText(view.state, at);
  const comment = is.comment && [here(is.comment[0]), here(is.comment[1])];
  const all: { from: number; to: number; deco: Decoration }[] = [];
  for (const { from, to } of view.visibleRanges) {
    if (is.changed.size) {
      for (let n = doc.lineAt(from).number; n <= doc.lines && doc.line(n).from <= to; n++) {
        if (is.changed.has(n)) all.push({ from: doc.line(n).from, to: doc.line(n).from, deco: CHANGED });
      }
    }
    let low = 0;
    let high = is.found.length;
    const start = inFile(view.state, from);
    const end = inFile(view.state, to);
    while (low < high) { const mid = (low + high) >> 1; if (is.found[mid][1] <= start) low = mid + 1; else high = mid; }
    for (let i = low; i < is.found.length && is.found[i][0] < end; i++) {
      const [a, b] = is.found[i].map(here);
      if (b > a) all.push({ from: a, to: b, deco: i === is.at ? FOUND_AT : FOUND });
    }
    if (comment && comment[0] < to && comment[1] > from) all.push({ from: Math.max(from, comment[0]), to: Math.min(to, comment[1]), deco: COMMENT });
  }
  return Decoration.set(all.map(({ from, to, deco }) => deco.range(from, to)), true);
}
const markPlugin = ViewPlugin.fromClass(class {
  decorations: DecorationSet;
  constructor(view: EditorView) { this.decorations = drawMarks(view); }
  update(u: ViewUpdate) {
    if (u.docChanged || u.viewportChanged || u.startState.field(marks) !== u.state.field(marks)) this.decorations = drawMarks(u.view);
  }
}, { decorations: (p) => p.decorations });

/* ---- the line numbers ---- */

class NumberMarker extends GutterMarker {
  private readonly n: number;
  private readonly active: boolean;
  private readonly press: LineMark | null;
  constructor(n: number, active: boolean, press: LineMark | null) { super(); this.n = n; this.active = active; this.press = press; }
  eq(o: NumberMarker) {
    return o.n === this.n && o.active === this.active && o.press?.tone === this.press?.tone && o.press?.title === this.press?.title;
  }
  toDOM() {
    const el = document.createElement('div');
    el.textContent = String(this.n);
    el.className = `long-text-number${this.active ? ' is-active' : ''}`;
    if (this.press) {
      el.dataset.tone = this.press.tone;
      el.setAttribute('role', 'button');
      el.setAttribute('aria-label', this.press.label);
      el.title = this.press.title;
    }
    return el;
  }
}
const numbers = (press: ((line: number) => LineMark) | null, onLine: { current: ((line: number) => void) | undefined }) => gutter({
  class: `long-text-gutter${press ? ' takes-press' : ''}`,
  lineMarker: (view, line) => {
    const n = view.state.doc.lineAt(line.from).number;
    return new NumberMarker(n, !press && view.state.doc.lineAt(view.state.selection.main.head).number === n, press ? press(n) : null);
  },
  lineMarkerChange: (u) => u.docChanged || u.selectionSet,
  initialSpacer: (view) => new NumberMarker(Number('9'.repeat(Math.max(3, String(view.state.doc.lines).length))), false, null),
  updateSpacer: (_, u) => new NumberMarker(Number('9'.repeat(Math.max(3, String(u.state.doc.lines).length))), false, null),
  domEventHandlers: press ? {
    mousedown: (_view, _line, e) => { e.preventDefault(); return true; },
    // the whole press: the box it opens closes at the next one anywhere else
    click: (view, line) => { onLine.current?.(view.state.doc.lineAt(line.from).number); return true; },
  } : undefined,
});

/* ---- a very long line ----
 * Of a line longer than PARTLY the library puts only what is near the screen on the page, and a
 * space for the rest. In two cases it does not, and a line of a million characters is laid out
 * whole (0.5 s in WebKit at the second Enter in a file of one line). */
const PARTLY = 20_000;

/** What `sizeSpaces` needs of the library's own view state, which it does not document. */
type GapSize = (line: unknown, from: number, to: number, structure: unknown, current: readonly unknown[]) => number;

/** 1. How high the space is it works out from the part that is drawn: the height the line is
 *  thought to have, less the spaces it has now, for each character that is left. After a change
 *  that height is a guess, the difference may be anything, below zero too, and the next space is
 *  millions of px high or none at all. And as which part is drawn goes by the line's average, a
 *  few in a hundred between the two are thousands of px in such a line: after a pull at the
 *  scroll bar the text stood far from the view, which was empty. Told of no spaces, it takes the
 *  average as well. */
function sizeSpaces(view: EditorView) {
  const state = (view as unknown as { viewState?: { gapSize?: GapSize } }).viewState;
  const own = state?.gapSize;
  if (own) state.gapSize = function (line, from, to, structure) { return own.call(this, line, from, to, structure, []); };
}

/** 2. The line the caret is in is always on the page, and whole when it is out of view. */
class Space extends WidgetType {
  private readonly size: number;
  constructor(size: number) { super(); this.size = size; }
  eq(o: Space) { return o.size === this.size; }
  toDOM() { const el = document.createElement('div'); el.style.height = `${this.size}px`; return el; }
}
/** So much of it stays round the caret; less than LEAST is not worth a space. */
const ROUND = 10;
const LEAST = 1_000;
const caretLine = ViewPlugin.fromClass(class {
  decorations: DecorationSet = Decoration.none;
  /** Its height when it went out of view: with the spaces in it, it has no other one. */
  private high = new Map<number, number>();
  constructor(view: EditorView) { this.cut(view); }
  update(u: ViewUpdate) {
    if (u.docChanged) this.high.clear();
    if (u.docChanged || u.viewportChanged || u.selectionSet) this.cut(u.view);
  }
  private cut(view: EditorView) {
    const { doc, selection: { main } } = view.state;
    const { viewport } = view;
    const out: Range<Decoration>[] = [];
    const high = new Map<number, number>();
    for (const line of new Set([main.from, main.to].map((p) => doc.lineAt(p).from))) {
      const { from, to, length } = doc.lineAt(line);
      if (length < PARTLY || (from <= viewport.to && to >= viewport.from)) continue;
      const height = this.high.get(from) ?? view.lineBlockAt(from).height;
      high.set(from, height);
      let at = from;
      for (const stop of [...[main.from, main.to].filter((p) => p >= from && p <= to), to + ROUND]) {
        const end = stop - ROUND;
        if (end - at >= LEAST) out.push(Decoration.replace({ widget: new Space(height * ((end - at) / length)) }).range(at, end));
        at = Math.max(at, stop + ROUND);
      }
    }
    this.high = high;
    this.decorations = Decoration.set(out);
  }
}, { decorations: (p) => p.decorations });

/** Only \n ends a line, as in the text the editor holds. *s*: without the \r of its line ends. */
const textOf = (s: string) => Text.of(s.split('\n'));
// The keys of a text box and no other: Enter puts in a line end and nothing with it, and Escape and
// the rest stay the file's.
const KEYS = [{ key: 'Enter', run: insertNewline, shift: insertNewline }, ...standardKeymap.filter((k) => k.key !== 'Enter'), ...historyKeymap];

export default function LongTextEditor({ value, language, readOnly, label, bottomPad = 0, marks: marked, lineMark = null, onLine, onChange, onSelect, onScroll, handle }: {
  value: string;
  /** Its syntax colours; none for a text too long for them (./colours). */
  language?: string;
  readOnly?: boolean;
  label: string;
  /** Room under the last line for what floats there. */
  bottomPad?: number;
  marks?: LongTextMarks;
  /** The line numbers take a press (review); a new function when one of them looks otherwise. */
  lineMark?: ((line: number) => LineMark) | null;
  onLine?: (line: number) => void;
  onChange?: (value: string) => void;
  /** After a press or a key: what is selected (start and end are the same for a mere caret). */
  onSelect?: (start: number, end: number, text: string, lines: [number, number]) => void;
  onScroll?: () => void;
  handle?: Ref<LongText>;
}) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const last = useRef(value);
  const latest = useRef({ onChange, onSelect, onScroll });
  latest.current = { onChange, onSelect, onScroll };
  const press = useRef(onLine);
  press.current = onLine;
  const parts = useRef({ reads: new Compartment(), gutter: new Compartment(), colours: new Compartment(), past: new Compartment() });

  // Made once; what changes later is given to it below.
  useLayoutEffect(() => {
    const { reads, gutter: left, colours, past } = parts.current;
    const tell = (v: EditorView) => {
      const { from, to } = v.state.selection.main;
      const { doc } = v.state;
      latest.current.onSelect?.(inFile(v.state, from), inFile(v.state, to), v.state.sliceDoc(from, to), [doc.lineAt(from).number, doc.lineAt(to).number]);
    };
    const v = new EditorView({
      parent: host.current!,
      state: EditorState.create({
        doc: textOf(withoutCr(last.current)),
        extensions: [
          ends.init(() => endsOf(last.current)),
          EditorState.tabSize.of(4),
          left.of(numbers(null, press)),
          reads.of([]),
          colours.of([]),
          past.of(history()),
          keymap.of(KEYS),
          EditorView.lineWrapping,
          caretLine,
          marks,
          markPlugin,
          EditorView.contentAttributes.of({ spellcheck: 'false', autocapitalize: 'off', autocorrect: 'off', 'data-testid': 'long-text-content' }),
          EditorView.updateListener.of((u) => {
            if (!u.docChanged || u.transactions.every((tr) => !tr.docChanged || tr.annotation(given))) return;
            last.current = told(u.state);
            latest.current.onChange?.(last.current);
          }),
          EditorView.domEventHandlers({
            keyup: (_, w) => { tell(w); },
            // wherever the button is let go: a selection is often dragged out of the text
            mousedown: (_, w) => { window.addEventListener('mouseup', () => setTimeout(() => { if (w.dom.isConnected) tell(w); }, 0), { capture: true, once: true }); },
            scroll: () => { latest.current.onScroll?.(); },
            // a file that is dropped is for the chat (ChatDropZone), which hears of it next
            drop: (e) => !!e.dataTransfer && (e.dataTransfer.files.length > 0 || e.dataTransfer.types.includes('application/json')),
          }),
        ],
      }),
    });
    sizeSpaces(v);
    v.scrollDOM.dataset.testid = 'long-text';
    view.current = v;
    return () => { view.current = null; v.destroy(); };
  }, []);

  // Another text from outside (a reload, a change taken back): only what differs is put in, so the
  // place and the caret stay. What was typed before it cannot be undone any more, as in a text box:
  // put back into another text it would stand there twice.
  useLayoutEffect(() => {
    const v = view.current;
    if (!v || value === last.current) return;
    const was = withoutCr(last.current);
    const now = withoutCr(value);
    last.current = value;
    const most = Math.min(was.length, now.length);
    let a = 0;
    while (a < most && was.charCodeAt(a) === now.charCodeAt(a)) a += 1;
    let b = 0;
    while (b < most - a && was.charCodeAt(was.length - 1 - b) === now.charCodeAt(now.length - 1 - b)) b += 1;
    v.dispatch({
      changes: { from: a, to: was.length - b, insert: textOf(now.slice(a, now.length - b)) },
      effects: endsAre.of(endsOf(value)),
      annotations: [given.of(true), Transaction.addToHistory.of(false)],
    });
    const { past } = parts.current;
    v.dispatch({ effects: past.reconfigure([]) });
    v.dispatch({ effects: past.reconfigure(history()) });
  }, [value]);

  useLayoutEffect(() => {
    view.current?.dispatch({ effects: parts.current.reads.reconfigure([
      EditorState.readOnly.of(!!readOnly), EditorView.contentAttributes.of({ 'aria-label': label, 'aria-readonly': String(!!readOnly) }),
    ]) });
  }, [readOnly, label]);
  useLayoutEffect(() => {
    view.current?.dispatch({ effects: parts.current.gutter.reconfigure(numbers(lineMark, press)) });
    // the numbers are buttons then
    const column = view.current?.dom.querySelector('.cm-gutters');
    if (lineMark) column?.removeAttribute('aria-hidden'); else column?.setAttribute('aria-hidden', 'true');
  }, [lineMark]);
  useEffect(() => {
    view.current?.dispatch({ effects: parts.current.colours.reconfigure(language ? colouring(language, loadHighlighter) : []) });
  }, [language]);
  useEffect(() => { view.current?.dispatch({ effects: mark.of(marked ?? NOTHING) }); }, [marked]);
  useLayoutEffect(() => { view.current?.requestMeasure(); }, [bottomPad]);

  useImperativeHandle(handle, (): LongText => {
    const show = (at: number, part: number) => {
      const v = view.current;
      if (!v) return;
      v.dispatch({ effects: EditorView.scrollIntoView(at, { y: 'start', yMargin: v.scrollDOM.clientHeight * part }) });
    };
    const rect = (start: number, end: number) => {
      const v = view.current;
      if (!v) return null;
      const [from, to] = [inText(v.state, start), inText(v.state, end)];
      const a = v.coordsAtPos(from, 1);
      const b = v.coordsAtPos(to, -1);
      const s = rectToCssScale();
      // what is not drawn: by its line, whose place is known about
      const top = a?.top ?? v.documentTop + v.lineBlockAt(from).top;
      const bottom = b?.bottom ?? v.documentTop + v.lineBlockAt(to).bottom;
      return { top: top * s, bottom: bottom * s, left: (b ?? a ?? v.contentDOM.getBoundingClientRect()).left * s };
    };
    return {
      focus: () => view.current?.focus(),
      deselect: () => { const v = view.current; v?.dispatch({ selection: EditorSelection.cursor(v.state.selection.main.to) }); },
      showLine: (line, part) => { const v = view.current; if (v) show(v.state.doc.line(Math.max(1, Math.min(line, v.state.doc.lines))).from, part); },
      showPlace: (start, part) => { const v = view.current; if (v) show(inText(v.state, start), part); },
      rectOf: rect,
      besideLine: (line) => {
        const v = view.current;
        const anchor = v?.dom.querySelector<HTMLDivElement>('.cm-gutters');
        if (!v || !anchor || line < 1 || line > v.state.doc.lines) return null;
        const at = v.lineBlockAt(v.state.doc.line(line).from);
        return { anchor, top: at.top + v.documentPadding.top, height: at.height };
      },
    };
  }, []);

  return <div ref={host} className="long-text absolute inset-0" style={{ ['--long-text-pad' as string]: `${bottomPad}px` }} />;
}
