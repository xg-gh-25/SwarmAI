/**
 * usePageEdit — words of an HTML page changed where they stand
 * (docs/design/2026-12-27-canvas-review-in-place.md §5): from what the page points at to a box
 * of the app's, and from there into the file.
 *
 * - The file is read when an edit begins, and that read is what is shown, changed and named as
 *   the version the save is checked against. The box opens only when the place is certain
 *   (`pageText.findText`); else `instead` gets what was pointed at and why.
 * - The page has no word in what follows: a message while a box is open, or while one is being
 *   opened, does nothing, and nothing it says saves or closes one.
 * - What is typed stays in the box until it is saved. A save that is refused because the file
 *   changed asks the editor's question (`asked`, common/SaveQuestion).
 * - An undo writes back the text that was read, over exactly the version the save made.
 *
 * @exports usePageEdit
 */
import { useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ToastContext } from '../../../contexts/ToastContext';
import type { BlockEditNote } from '../../common/blockEdit/useBlockEdit';
import { SaveConflict } from '../../common/saveConflict';
import { cutText } from '../../../utils/wellFormed';
import type { PageNode, PageSpot } from '../htmlPage';
import type { FoundText, WhyNot } from './pageText';

/** Saves a page's text over the version `expected`; with `overwrite`, over the one that was
 *  found there instead. Its new revision. Rejects with `SaveConflict`. */
export type SavePage = (content: string, opts: { expected: string; overwrite?: boolean }) => Promise<string | undefined>;

export interface PageFile { content: string; encoding?: string; revision?: string; readonly?: boolean }

export interface OpenEdit {
  n: number;
  spot: PageSpot;
  found: FoundText;
  revision: string;
  select: [number, number];
  /** The word that was picked, for a comment on it. */
  word: string;
  byPage: boolean;
}

/** A text on its way into the file. `back`: an undo. */
interface Write { text: string; before: string; expected: string; back?: boolean }

interface Options {
  /** The page is what is shown, with a chat that can be told. */
  on: boolean;
  /** Undefined: nothing here may be written. */
  save?: SavePage;
  running: boolean;
  fileName: string;
  read: () => Promise<PageFile>;
  /** The words cannot be changed here: tell Swarm. */
  instead: (spot: PageSpot, why: string) => void;
  /** They may not be changed now: what was picked stays picked, to be commented on. */
  stay: (spot: PageSpot, word: string) => void;
  /** The person changed the file. */
  onChanged: () => void;
  /** Show what is on disk. */
  reload: () => void;
  /** Give the keys back to the page. */
  toPage: () => void;
}

const WHY: Record<WhyNot, string> = { drawn: 'ui.PageEdit.drawn', unsure: 'ui.PageEdit.unsure', tooLarge: 'ui.PageEdit.tooLarge' };
const statusOf = (e: unknown) => (e as { statusCode?: number })?.statusCode ?? (e as { response?: { status?: number } })?.response?.status;

export function usePageEdit(options: Options) {
  const { on, save, running } = options;
  const { t } = useTranslation();
  const toast = useContext(ToastContext);
  const latest = useRef({ ...options, t, toast });
  latest.current = { ...options, t, toast };

  const [box, setBoxState] = useState<OpenEdit | null>(null);
  const boxRef = useRef<OpenEdit | null>(null);
  const setBox = useCallback((b: OpenEdit | null) => { boxRef.current = b; setBoxState(b); }, []);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const typed = useRef('');
  const opening = useRef(false);
  const [busy, setBusyState] = useState(false);
  const busyRef = useRef(false);
  const setBusy = useCallback((b: boolean) => { busyRef.current = b; setBusyState(b); }, []);
  const [asked, setAskedState] = useState<{ about: 'conflict' | 'gone'; write: Write } | null>(null);
  const askedRef = useRef(asked);
  const setAsked = useCallback((a: typeof asked) => { askedRef.current = a; setAskedState(a); }, []);
  const [undo, setUndo] = useState<{ text: string; revision: string } | null>(null);
  const [note, setNote] = useState<BlockEditNote | null>(null);
  const [readonly, setReadonly] = useState(false);
  const count = useRef(0);
  const live = useRef(true);
  const say = useCallback((kind: BlockEditNote['kind']) => setNote({ id: ++count.current, kind }), []);

  /* ---- opening ---- */

  // Loaded with the first edit: it brings an HTML parser with it.
  const begin = useCallback(async (spot: PageSpot, node: PageNode | null, word: string, byPage: boolean) => {
    if (opening.current || boxRef.current || busyRef.current || askedRef.current) return;
    const { save: may, running: turn } = latest.current;
    const notNow = (kind: 'readonly' | 'running') => { say(kind); latest.current.stay(spot, word); };
    if (!may || readonly) { notNow('readonly'); return; }
    if (turn) { notNow('running'); return; }
    setNote(null);
    opening.current = true;
    const from = document.activeElement;
    let found: FoundText | WhyNot | null = 'unsure';
    let file: PageFile | null = null;
    try {
      const [text, parser] = await Promise.all([latest.current.read(), import('./pageText')]);
      file = text;
      if (node && file.encoding !== 'base64' && typeof file.revision === 'string') found = parser.findText(file.content, node);
    } catch (e) {
      const status = statusOf(e);
      // 415: not UTF-8, so not a text this can write
      found = status === 413 ? 'tooLarge' : status === 415 ? 'unsure' : null;
    } finally { opening.current = false; }
    // the person went on to something else meanwhile
    const now = latest.current;
    if (!live.current || !now.on || (document.activeElement !== from && document.activeElement !== document.body)) return;
    if (file?.readonly && file.encoding !== 'base64') { setReadonly(true); notNow('readonly'); return; }
    if (now.running) { notNow('running'); return; }
    if (found === null || typeof found === 'string') { now.instead(spot, now.t(found ? WHY[found] : 'ui.PageEdit.notRead')); return; }
    const end = found.shown.length;
    typed.current = found.shown;
    setBox({
      n: ++count.current, spot, found, revision: file!.revision!, word, byPage,
      select: node!.select[1] > node!.select[0] ? [Math.min(node!.select[0], end), Math.min(node!.select[1], end)] : [end, end],
    });
  }, [readonly, say, setBox]);

  /* ---- writing ---- */

  const close = useCallback((by: 'key' | 'blur') => {
    if (!boxRef.current) return;
    setBox(null);
    if (by === 'key' || document.activeElement === document.body || document.activeElement === inputRef.current) latest.current.toPage();
  }, [setBox]);

  const write = useCallback(async (w: Write, by: 'key' | 'blur', overwrite = false) => {
    const { save: put, onChanged, fileName } = latest.current;
    if (!put || busyRef.current) return;
    setBusy(true);
    // with nothing left to ask in, the words are said, so that they can be typed again
    const notSaved = (reason: string) => latest.current.toast?.addToast({ severity: 'error',
      message: latest.current.t('ui.FileEditorCore.saveFailed', { reason: live.current || w.back ? reason : `${reason} · “${cutText(typed.current, 300)}”` }) });
    try {
      const revision = await put(w.text, { expected: w.expected, ...(overwrite && { overwrite }) });
      // over another version than the one that was read, there is no going back to it from here
      setUndo(w.back || overwrite || !revision ? null : { text: w.before, revision });
      if (w.back) setNote(null); else say('changed');
      onChanged();
      close(by);
    } catch (e) {
      if (!(e instanceof SaveConflict)) notSaved((e as { message?: string })?.message || String(e));
      else if (live.current) setAsked({ about: e.gone ? 'gone' : 'conflict', write: w });
      // nothing is left to ask in
      else { notSaved(`${fileName}: ${latest.current.t(e.gone ? 'ui.FileEditorCore.goneTitle' : 'ui.FileEditorCore.conflictTitle')}`); close('blur'); }
    } finally { setBusy(false); }
  }, [close, say, setAsked, setBusy]);

  /** The box is left: what was typed is saved, then it closes. */
  const leave = useCallback((by: 'key' | 'blur') => {
    const b = boxRef.current;
    if (!b || busyRef.current || askedRef.current) return;
    if (typed.current === b.found.shown) { close(by); return; }
    void import('./pageText').then(({ withText }) => {
      if (boxRef.current !== b || busyRef.current || askedRef.current) return;
      const text = withText(b.found, typed.current);
      if (text === b.found.base) close(by);
      else void write({ text, before: b.found.base, expected: b.revision }, by);
    });
  }, [close, write]);
  const giveUp = useCallback(() => { if (!busyRef.current) close('key'); }, [close]);

  // the page is not on show any more, or is taken away: that is leaving the box too
  const leaveRef = useRef(leave);
  leaveRef.current = leave;
  useLayoutEffect(() => { if (!on) leaveRef.current('blur'); }, [on]);
  useLayoutEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      leaveRef.current('blur');
      const { t: words, toast: tell, fileName } = latest.current;
      const a = askedRef.current;
      if (a) tell?.addToast({ severity: 'error', message: words('ui.FileEditorCore.saveFailed', { reason: `${fileName}: ${words(a.about === 'gone' ? 'ui.FileEditorCore.goneTitle' : 'ui.FileEditorCore.conflictTitle')}` }) });
    };
  }, []);

  // "Changed" is about the edit just made: over once a turn starts or the page is left
  const over = !on || running;
  useEffect(() => { if (over) setNote((n) => (n?.kind === 'changed' ? null : n)); }, [over]);

  /* ---- asked by the app's own Edit buttons: the page says what is chosen ---- */
  const askedPage = useRef(0);

  return {
    box,
    busy,
    inputRef,
    isOpen: useCallback(() => !!boxRef.current, []),
    begin,
    leave,
    giveUp,
    typed: useCallback((text: string) => { typed.current = text; }, []),
    /** Give the box up for a comment: what it was about. */
    giveOver: useCallback((): OpenEdit | null => {
      const b = boxRef.current;
      if (!b || busyRef.current) return null;
      setBox(null);
      return b;
    }, [setBox]),
    /** The selection bar offers it: not where nothing may be written now. */
    may: !!save && !readonly && !running,
    /** A press on Edit, about to ask the page; false when the answer is known to be no. */
    ask: useCallback(() => {
      if (!save || readonly) { say('readonly'); return false; }
      if (running) { say('running'); return false; }
      askedPage.current = Date.now();
      return true;
    }, [save, readonly, running, say]),
    /** Is this `edit` the answer to that press? Only one is, and only right after it. */
    wasAsked: useCallback(() => {
      const mine = Date.now() - askedPage.current < 1000;
      askedPage.current = 0;
      return mine;
    }, []),
    nothingChosen: useCallback(() => say('choose'), [say]),
    question: asked && {
      about: asked.about,
      goOn: () => setAsked(null),
      overwrite: () => { setAsked(null); void write(asked.write, 'key', true); },
      takeDisk: () => { setAsked(null); setUndo(null); setNote(null); close('key'); latest.current.reload(); },
    },
    bar: {
      note: box ? null : note,
      canUndo: !!undo && !over && !busy,
      onUndo: () => {
        if (!undo) return;
        void write({ text: undo.text, before: undo.text, expected: undo.revision, back: true }, 'key');
        latest.current.toPage();
      },
      onGone: useCallback(() => setNote(null), []),
    },
  };
}
