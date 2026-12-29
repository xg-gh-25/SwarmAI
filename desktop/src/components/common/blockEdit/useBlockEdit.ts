/**
 * useBlockEdit — direct edits in the Markdown preview of a file
 * (docs/design/2026-12-27-canvas-review-in-place.md §5): a double click (or Enter on a
 * focused block) turns a block into its own source text; leaving it puts that text back on
 * exactly the block's lines and saves through the editor's one save path.
 *
 * - The preview stands still while a box is open: a reload from disk changes the editor's
 *   text, not what is drawn round the box. On leaving, the block is looked up in the text as
 *   it is then (`locate`): there unchanged, the edit goes to its new place; else the editor
 *   asks its conflict question and nothing is written.
 * - An undo is the same step with the old source.
 * - Taking back a change of the last turn (`takeBack`, ../changes) is written and undone here
 *   too: one save, one "Changed · Undo".
 * - The caller owns the text, the save and the selection toolbar; this hook only decides
 *   which text to write and when.
 *
 * @exports useBlockEdit, BlockEditNote, FLOATS
 */
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react';
import type { BlockEditValue, OpenBox } from './blockEditContext';
import { FROM, TO, linesOf, locate, mapSelection, plainCut, replaceLines, wordNear, type LineRange, type Span } from './markdownBlocks';
import { blocksOf, isLong } from '../longMarkdown/blocksOf';
import type { LongView } from '../longMarkdown/LongMarkdown';
import { clientToCssScale, rectToCssScale } from '../../../utils/layoutViewport';

export interface BlockEditNote {
  id: number;
  kind: 'changed' | 'readonly' | 'running' | 'noBlock' | 'choose';
}

interface Options {
  /** The file's Markdown preview is what is shown, and not to comment on. */
  on: boolean;
  /** The last turn's changes are shown line by line, not in the preview: they are taken back
   *  there, and "Changed · Undo" stays also when that view closes with the last of them. */
  lines?: boolean;
  /** Why nothing may be changed now. */
  why: 'readonly' | 'running' | null;
  /** The editor's text now, and the (maybe older) text the preview is due to draw. */
  content: string;
  contentRef: RefObject<string>;
  rendered: string;
  /** The text is what is on disk, as far as the editor knows. */
  saved: boolean;
  /** The preview's scroll box. */
  viewRef: RefObject<HTMLDivElement | null>;
  /** The view of a long document, of which only a part is on the page; it holds none otherwise. */
  long?: RefObject<LongView | null>;
  /** Take *text* as the editor's text and save it. `back`: a change of the last turn was taken
   *  back (or that was undone); `edit`: the person wrote something. */
  write: (text: string, by: 'edit' | 'back') => void;
  /** The block is not there unchanged: ask which version stays. *mine* is the document the
   *  person saw, with their edit. */
  ask: (mine: string) => void;
  /** Put the selection toolbar at this height (layout CSS px), or take it away. */
  placeToolbar: (top: number | null) => void;
  /** The preview scrolled: the toolbar goes with the text it is about. */
  moveToolbar: () => void;
}

/** What is selected, when it is in one block. */
interface Picked extends LineRange { base: string; el: HTMLElement; select: Span; cut: Span | null }
interface Undo { after: string; lines: LineRange; source: string; back?: undefined }
/** Of a change taken back: the whole text before it (its lines may all be gone now). */
interface UndoBack { after: string; back: string; line: number }
/** What to do once the box is gone from the page. */
interface After { line: number; focus: boolean; scrollTop?: number; anchor?: { el: Element; top: number } }

const BLOCK = `[${FROM}]`;
/** What floats over the last px of the preview: the file's bar, and this feature's line on it. */
export const FLOATS = 96;
/** The selection toolbar's height, with some air. */
const TOOLBAR = 44;
const linesAt = (el: HTMLElement): LineRange => ({ from: Number(el.getAttribute(FROM)), to: Number(el.getAttribute(TO)) });

/** The part of *range* inside *el*. */
function clip(range: Range, el: Element): Range {
  const r = document.createRange();
  r.selectNodeContents(el);
  if (range.compareBoundaryPoints(Range.START_TO_START, r) > 0) r.setStart(range.startContainer, range.startOffset);
  if (range.compareBoundaryPoints(Range.END_TO_END, r) < 0) r.setEnd(range.endContainer, range.endOffset);
  return r;
}

function textBefore(range: Range, el: Element): string {
  const r = document.createRange();
  r.selectNodeContents(el);
  r.setEnd(range.startContainer, range.startOffset);
  return r.toString();
}

export function useBlockEdit(options: Options) {
  const { on, lines = false, why, content, rendered, saved, viewRef, long } = options;
  const latest = useRef(options);
  latest.current = options;

  const [box, setBoxState] = useState<OpenBox | null>(null);
  const boxRef = useRef<OpenBox | null>(null);
  const setBox = useCallback((b: OpenBox | null) => { boxRef.current = b; setBoxState(b); }, []);
  const areaRef = useRef<HTMLTextAreaElement | null>(null);
  const draftRef = useRef('');
  const [dirty, setDirty] = useState(false);
  const [asking, setAsking] = useState(false);
  const askingRef = useRef(false);
  askingRef.current = asking;
  // the text this hook wrote last: drawn at once, so the old block never shows again
  const [written, setWritten] = useState<string | null>(null);
  const [undo, setUndo] = useState<Undo | UndoBack | null>(null);
  const [note, setNote] = useState<BlockEditNote | null>(null);
  const [picked, setPicked] = useState<Picked | null>(null);
  const hintId = useId();
  const boxHintId = useId();

  const shown = box ? box.base : written === content ? content : rendered;
  const shownRef = useRef(shown);
  useLayoutEffect(() => { shownRef.current = shown; }, [shown]);

  const noteId = useRef(0);
  const say = useCallback((kind: BlockEditNote['kind']) => setNote({ id: ++noteId.current, kind }), []);

  const blocks = useCallback(() => [...(viewRef.current?.querySelectorAll<HTMLElement>(BLOCK) ?? [])], [viewRef]);
  /** The block on that line, else the last one before it, else the first. */
  const blockAt = useCallback((line: number) => {
    const all = blocks();
    const there = long?.current?.element(line);
    if (there?.matches(BLOCK)) return there;
    return all.filter((b) => linesAt(b).from <= line).pop() ?? all[0];
  }, [blocks, long]);

  /* ---- where the view stands before and after a box ---- */

  // The scroll place before the box opened, and the one it was given to meet the pointer.
  const scroll = useRef({ before: 0, given: 0 });
  // What the last mouse press in the preview was on: the press that leaves a box must stay on
  // what it hit, though the box closes under it.
  const pressed = useRef<{ el: Element; top: number } | null>(null);
  // whether the focus in the preview came by the mouse, and whether its button is down
  const byPointer = useRef(false);
  const pressing = useRef(false);
  const after = useRef<After | null>(null);

  useLayoutEffect(() => {
    const todo = after.current;
    const view = viewRef.current;
    if (!todo || box || !view) return;
    after.current = null;
    if (todo.scrollTop !== undefined) view.scrollTop = todo.scrollTop;
    else if (todo.anchor?.el.isConnected) {
      view.scrollTop += (todo.anchor.el.getBoundingClientRect().top - todo.anchor.top) * rectToCssScale();
    }
    if (todo.focus) blockAt(todo.line)?.focus({ preventScroll: true });
  });

  const close = useCallback((by: 'key' | 'blur', line: number) => {
    const view = viewRef.current;
    const todo: After = { line, focus: by === 'key' };
    if (view && by === 'blur' && pressed.current) todo.anchor = pressed.current;
    else if (view && Math.abs(view.scrollTop - scroll.current.given) <= 1) todo.scrollTop = scroll.current.before;
    else if (view) {
      // scrolled on while the box was open: what is read now stays
      const top = view.getBoundingClientRect().top;
      const el = blocks().find((b) => !b.hidden && b.getBoundingClientRect().bottom > top);
      if (el) todo.anchor = { el, top: el.getBoundingClientRect().top };
    }
    pressed.current = null;
    after.current = todo;
    areaRef.current = null;
    setAsking(false);
    setDirty(false);
    setBox(null);
  }, [blocks, setBox, viewRef]);

  /* ---- opening ---- */

  const open = useCallback((el: HTMLElement, how: { select?: Span; clientY?: number } = {}) => {
    if (boxRef.current) return;
    const base = shownRef.current;
    const lines = linesAt(el);
    const source = linesOf(base, lines);
    draftRef.current = source;
    pressed.current = null;
    scroll.current.before = viewRef.current?.scrollTop ?? 0;
    setNote(null);
    setPicked(null);
    setBox({ ...lines, base, source, select: how.select ?? [0, 0], clientY: how.clientY });
  }, [setBox, viewRef]);

  const opened = useCallback<BlockEditValue['opened']>((area, caret) => {
    areaRef.current = area;
    const view = viewRef.current;
    const b = boxRef.current;
    if (!view || !b) return;
    const sc = rectToCssScale();
    const frame = view.getBoundingClientRect();
    const lowest = frame.bottom - FLOATS / sc;
    const start = view.scrollTop;
    // the word under the pointer that opened the box, but never under what floats there
    let by = 0;
    if (caret && b.clientY !== undefined) by = (caret.top + caret.bottom) / 2 - b.clientY;
    else if (caret && (caret.top < frame.top || caret.bottom > lowest)) by = caret.top - frame.top - frame.height / 3;
    if (caret) by = Math.max(by, caret.bottom - lowest);
    view.scrollTop += by * sc;
    scroll.current.given = view.scrollTop;
    // The toolbar of the double-clicked word stays: under the box, or above the word's line
    // in a box that goes on below.
    if (b.clientY === undefined) latest.current.placeToolbar(null);
    if (b.clientY === undefined || !caret) return;
    const moved = (view.scrollTop - start) / sc;
    const below = area.getBoundingClientRect().bottom + 6;
    latest.current.placeToolbar((below + TOOLBAR / sc <= lowest ? below : caret.top - moved - TOOLBAR / sc) * sc);
  }, [viewRef]);

  const follow = useCallback<BlockEditValue['follow']>((caret) => {
    const view = viewRef.current;
    // the toolbar is about the word the box was opened on, not about where the caret is now
    latest.current.placeToolbar(null);
    if (!view || !caret) return;
    const sc = rectToCssScale();
    const frame = view.getBoundingClientRect();
    const under = caret.bottom - (frame.bottom - FLOATS / sc);
    const over = frame.top + 4 - caret.top;
    if (under > 0) view.scrollTop += under * sc;
    else if (over > 0) view.scrollTop -= over * sc;
  }, [viewRef]);

  /** The selection, when all of it is in one block. */
  const read = useCallback((range: Range): Picked | null => {
    const inside = blocks().filter((b) => range.intersectsNode(b) && clip(range, b).toString().trim());
    const el = inside[0];
    if (inside.length !== 1 || el.hidden) return null;
    const part = clip(range, el);
    const selected = part.toString();
    if (selected.trim() !== range.toString().trim()) return null;
    const lines = linesAt(el);
    const base = shownRef.current;
    const source = linesOf(base, lines);
    const drawn = el.textContent ?? '';
    const before = textBefore(part, el);
    return {
      ...lines, base, el,
      select: mapSelection(source, drawn, before, selected) ?? wordNear(source, before, selected.trim()),
      cut: plainCut(source, drawn, before, selected),
    };
  }, [blocks]);

  /** The source lines of a selection: its own when the source says exactly what is shown, else
   *  those of its blocks. Null when the preview does not draw *text*. */
  const selectedLines = useCallback((range: Range, text: string): [number, number] | null => {
    if (shownRef.current !== text) return null;
    const inside = blocks().filter((b) => !b.hidden && range.intersectsNode(b) && clip(range, b).toString().trim());
    if (!inside.length) return null;
    const [first, last] = [linesAt(inside[0]), linesAt(inside[inside.length - 1])];
    if (inside.length === 1) {
      const el = inside[0];
      const part = clip(range, el);
      const source = linesOf(text, first);
      const span = mapSelection(source, el.textContent ?? '', textBefore(part, el), part.toString());
      if (span) return [0, 1].map((i) => first.from + source.slice(0, span[i]).split('\n').length - 1) as [number, number];
    }
    return [first.from, last.to];
  }, [blocks]);

  /** Bring the block on that line into view. */
  const showLine = useCallback((line: number) => {
    const view = viewRef.current;
    if (long?.current && view) { long.current.goTo(line, view.clientHeight / 4); return; }
    const el = blockAt(line);
    if (!el || !view) return;
    const frame = view.getBoundingClientRect();
    view.scrollTop += (el.getBoundingClientRect().top - frame.top - frame.height / 4) * rectToCssScale();
  }, [blockAt, long, viewRef]);

  /** The preview's selection changed (null: nothing is selected there). */
  const onSelect = useCallback((range: Range | null) => {
    if (boxRef.current) return;
    setPicked(range && latest.current.on && !latest.current.why ? read(range) : null);
  }, [read]);

  /* ---- writing ---- */

  /** Put *draft* on *lines* of *base*, wherever they are now. False: they are not there. */
  const put = useCallback((base: string, lines: LineRange, draft: string): LineRange | null => {
    const now = latest.current.contentRef.current;
    const place = locate(base, lines, now, isLong(base) ? blocksOf : undefined);
    if (!place) return null;
    const next = replaceLines(now, place, draft);
    setUndo({ after: next, lines: { from: place.from, to: place.from + draft.split('\n').length - 1 }, source: linesOf(now, place) });
    setWritten(next);
    say('changed'); // shown once the save is through (`note` below)
    latest.current.write(next, 'edit');
    return place;
  }, [say]);

  const ask = useCallback((mine: string) => { setAsking(true); latest.current.ask(mine); }, []);

  const leave = useCallback((by: 'key' | 'blur') => {
    const b = boxRef.current;
    if (!b || askingRef.current) return;
    latest.current.placeToolbar(null);
    const draft = draftRef.current;
    if (draft === b.source) { close(by, b.from); return; }
    const place = put(b.base, b, draft);
    if (place) { close(by, place.from); return; }
    const question = () => { if (boxRef.current === b) ask(replaceLines(b.base, b, draft)); };
    // a blur comes before the focus lands: the question takes the focus after it
    if (by === 'blur') setTimeout(question, 0);
    else question();
  }, [ask, close, put]);
  /** Close the box and drop what was typed; the selection toolbar is left as it is. */
  const drop = useCallback(() => { if (boxRef.current) close('key', boxRef.current.from); }, [close]);
  const giveUp = useCallback(() => { drop(); latest.current.placeToolbar(null); }, [drop]);

  /** Nothing is left of the edits: the version on disk was taken instead of them. */
  const forget = useCallback(() => { drop(); setUndo(null); setNote(null); setWritten(null); }, [drop]);

  const typed = useCallback((draft: string) => {
    draftRef.current = draft;
    setDirty(draft !== boxRef.current?.source);
    latest.current.placeToolbar(null);
  }, []);

  const canUndo = !!undo && saved && (on || lines) && !why;
  // "Changed" is about the edit just made. Once a turn starts, the preview is left, or more
  // was typed over an edit that is not saved, it is over: it never comes back later as if
  // it were about something newer. (A box left while a turn runs says it without the Undo.)
  const over = (!on && !lines) || why === 'running';
  const dropChanged = useCallback(() => setNote((n) => (n?.kind === 'changed' ? null : n)), []);
  useEffect(() => { if (over) dropChanged(); }, [over, dropChanged]);
  // What was selected in the preview is nothing to edit or delete from another view.
  useEffect(() => { if (!on) setPicked(null); }, [on]);
  const typedOver = !saved && !!undo && content !== undo.after;
  useEffect(() => { if (typedOver) dropChanged(); }, [typedOver, dropChanged]);
  /** Write *next* over *base*, the text the change was read in. Nothing happens, and it says
   *  false, when the text is another one by now: what is shown is about to be drawn again. */
  const takeBack = useCallback((base: string, next: string, line: number): boolean => {
    if (boxRef.current || latest.current.why || latest.current.contentRef.current !== base) return false;
    if (viewRef.current) after.current = { line, focus: true, scrollTop: viewRef.current.scrollTop };
    setUndo({ after: next, back: base, line });
    setWritten(next);
    say('changed');
    latest.current.write(next, 'back');
    return true;
  }, [say, viewRef]);
  const undoNow = useCallback(() => {
    if (!undo) return;
    if (undo.back !== undefined) {
      setUndo(null);
      setNote(null);
      if (latest.current.contentRef.current !== undo.after) { ask(undo.back); return; }
      if (viewRef.current) after.current = { line: undo.line, focus: true, scrollTop: viewRef.current.scrollTop };
      setWritten(undo.back);
      latest.current.write(undo.back, 'back');
      return;
    }
    after.current = { line: undo.lines.from, focus: true, scrollTop: viewRef.current?.scrollTop };
    const place = put(undo.after, undo.lines, undo.source);
    setUndo(null);
    setNote(null);
    if (!place) { after.current = null; ask(replaceLines(undo.after, undo.lines, undo.source)); }
  }, [ask, put, undo, viewRef]);

  const editPicked = useCallback(() => {
    // the preview was drawn again since: its lines are the ones on the block now
    if (picked?.el.isConnected) open(picked.el, picked.base === shownRef.current ? { select: picked.select } : {});
  }, [open, picked]);
  const deletePicked = useCallback(() => {
    if (!picked?.cut) return;
    const source = linesOf(picked.base, picked);
    const left = source.slice(0, picked.cut[0]) + source.slice(picked.cut[1]);
    after.current = { line: picked.from, focus: true, scrollTop: viewRef.current?.scrollTop };
    if (!put(picked.base, picked, left)) { after.current = null; ask(replaceLines(picked.base, picked, left)); }
    setPicked(null);
    latest.current.placeToolbar(null);
  }, [ask, picked, put, viewRef]);

  // The preview goes away with a box in it (Edit was chosen, the tab was switched by a key):
  // that is leaving it too.
  useLayoutEffect(() => { if (!on) leave('blur'); }, [on, leave]);
  const leaveRef = useRef(leave);
  leaveRef.current = leave;
  useLayoutEffect(() => () => leaveRef.current('blur'), []);

  /* ---- the preview's own events ---- */

  const onDoubleClick = useCallback((e: React.MouseEvent) => {
    const target = e.target as Element;
    if (!on || target === viewRef.current || target.closest('button, a, summary, textarea, [role="button"], [role="link"]')) return;
    if (why) { say(why); return; }
    const el = target.closest<HTMLElement>(BLOCK);
    if (!el) { if (target.textContent?.trim() && !target.querySelector(BLOCK)) say('noBlock'); return; }
    const sel = window.getSelection();
    const range = sel && sel.rangeCount && !sel.isCollapsed ? sel.getRangeAt(0) : null;
    const word = range && range.intersectsNode(el) ? read(range) : null;
    open(el, { select: word?.el === el ? word.select : undefined, clientY: e.clientY * clientToCssScale() / rectToCssScale() }); // in the unit rects are in
  }, [on, why, open, read, say, viewRef]);

  const onKeyDown = useCallback((e: React.KeyboardEvent) => {
    const el = e.target as HTMLElement;
    if (!on || e.nativeEvent.isComposing || el.closest('textarea, input')) return;
    if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'z') {
      if (canUndo && content === undo?.after) { e.preventDefault(); undoNow(); }
      return;
    }
    if (!el.matches(BLOCK) || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      if (e.repeat) return; // still held from the outline, which put the focus here
      if (why) say(why);
      else open(el);
    } else if (!byPointer.current && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      // from block to block for the keyboard; after a click the arrows scroll, as ever
      const by = e.key === 'ArrowDown' ? 1 : -1;
      const all = blocks();
      const next = long?.current ? long.current.beside(el, by) : all[all.indexOf(el) + by];
      if (next) { e.preventDefault(); next.focus(); }
    }
  }, [on, why, blocks, canUndo, content, long, open, say, undo, undoNow]);

  const onScroll = useCallback(() => {
    if (!boxRef.current) latest.current.moveToolbar();
    // scrolled away from where it was put beside the box, it would stand on other text
    else if (Math.abs((viewRef.current?.scrollTop ?? 0) - scroll.current.given) > 4) latest.current.placeToolbar(null);
  }, [viewRef]);
  const onMouseDownCapture = useCallback((e: React.MouseEvent) => {
    byPointer.current = true;
    pressing.current = true;
    // wherever the button is let go: a selection is often dragged out of the preview
    window.addEventListener('mouseup', () => { pressing.current = false; }, { capture: true, once: true });
    const el = e.target as Element;
    pressed.current = el === viewRef.current || el.closest('[data-testid="block-edit"]')
      ? null : { el, top: el.getBoundingClientRect().top };
  }, [viewRef]);

  // One block is the Tab stop: the one that had the focus last.
  const stop = useRef(1);
  const reachable = on && why !== 'readonly';
  const setStop = useCallback((el: HTMLElement | undefined) => {
    for (const b of blocks()) b.tabIndex = b === el ? 0 : -1;
  }, [blocks]);
  /** Other blocks of a long document are on the page: the Tab stop is one of them, the one that
   *  had the focus last or else the first one in view. */
  const redrawn = useCallback(() => {
    const view = long?.current;
    if (!reachable || !view) return;
    const was = view.element(stop.current);
    const line = view.lineAt(0);
    const all = blocks();
    // (the first one in view may be none that is edited here: front matter)
    setStop(was?.matches(BLOCK) ? was : all.find((b) => linesAt(b).from >= line) ?? all[all.length - 1]);
  }, [blocks, long, reachable, setStop]);
  useLayoutEffect(() => { if (reachable) setStop(blockAt(stop.current)); }, [reachable, shown, box, blockAt, setStop]);
  const onFocus = useCallback((e: React.FocusEvent) => {
    const el = e.target as HTMLElement;
    if (!reachable || !el.matches(BLOCK)) return;
    if (!pressing.current) byPointer.current = false;
    stop.current = linesAt(el).from;
    setStop(el);
  }, [reachable, setStop]);

  const value = useMemo<BlockEditValue>(() => ({
    box, hintId: reachable ? hintId : undefined, boxHintId, draft: () => draftRef.current, opened, typed, follow, leave, giveUp,
  }), [box, reachable, hintId, boxHintId, opened, typed, follow, leave, giveUp]);

  return {
    /** The text the preview draws. */
    shown,
    /** A box is open and its text was changed. */
    dirty: !!box && dirty,
    /** The conflict question is open: the version it is about must stay the one read last. */
    asking,
    canEdit: !!picked && !why && !box,
    canDelete: !!picked?.cut && !why && !box,
    editPicked,
    deletePicked,
    onSelect,
    selectedLines,
    showLine,
    redrawn,
    takeBack,
    drop,
    forget,
    /** The conflict question was answered with "go on editing": back to the box, if any. */
    backToBox: useCallback(() => { setAsking(false); areaRef.current?.focus(); }, []),
    value,
    hintId,
    view: { onDoubleClick, onKeyDown, onMouseDownCapture, onFocus, onScroll },
    /** The line above the file's bar; "Changed" only once the save is through. */
    bar: {
      note: note?.kind === 'changed' && !saved ? null : note,
      open: !!box, hintId: boxHintId, canUndo, onUndo: undoNow,
      onGone: useCallback(() => setNote(null), []),
    },
  };
}
