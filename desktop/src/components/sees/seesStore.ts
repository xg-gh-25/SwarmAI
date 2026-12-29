/**
 * seesStore — what a chat's model was given, read once and shared by the two places that show it:
 * the panel's list and the Canvas (docs/design/2026-12-29-what-swarm-sees.md). Kept while one of
 * them shows it, then forgotten.
 *
 * - `useSees`     the three reads of a chat; the first place that shows it asks for them
 * - `readAgain`   once more: the panel was opened, a turn ended, a file was saved, "Try again".
 *                 Nothing here runs a recall: all three read what was kept
 * - `useSearch`   the words of "Find in all of it": how often each part has them, counted in the
 *                 text the Canvas shows by the parser and the search it shows it with
 * - `setTyped`, `typedIn`, `setStep`, `step`   the words; how the Canvas goes to their next place, and going
 *
 * @exports Load, Sees, Search, useSees, readAgain, useSearch, setTyped, typedIn, setStep, step, keepHeight
 */
import { useCallback, useDeferredValue, useEffect, useMemo, useSyncExternalStore } from 'react';
import { useTranslation } from 'react-i18next';
import type { PromptPart, RecallSnapshot, SecurityScanResult, SystemPromptMetadata } from '../../types';
import { getRecallSnapshot, getSecurityScan, getSystemPromptMetadata } from '../../services/tscc';
import { MarkdownDocument } from '../common/longMarkdown/markdownDocument';
import { findIn } from '../common/previewFind/previewText';
import { readable } from './seesData';
import { textOf } from './seesText';

export type Load = 'loading' | 'ready' | 'failed';

export interface Sees {
  meta: SystemPromptMetadata | null;
  metaLoad: Load;
  recall: RecallSnapshot | null;
  recallLoad: Load;
  scan: SecurityScanResult | null;
  scanLoad: Load;
  /** The scan is one of the texts on show, not of those before them. */
  scanned: boolean;
  /** What is typed in "Find in all of it". */
  typed: string;
  /** Another value whenever one more text was read for the search. */
  texts: number;
  /** How high the panel is with everything in it, once that is known (CSS px). */
  height: number;
}

const NONE: Sees = { meta: null, metaLoad: 'loading', recall: null, recallLoad: 'loading', scan: null, scanLoad: 'loading', scanned: false, typed: '', texts: 0, height: 0 };

interface Entry {
  is: Sees;
  heard: Set<() => void>;
  /** Of the reads under way, which is the newest. */
  asked: number;
  reading: number;
  docs: Map<string, MarkdownDocument>;
  timer?: ReturnType<typeof setTimeout>;
  step: ((by: 1 | -1) => void) | null;
}
const entries = new Map<string, Entry>();

function put(e: Entry, is: Partial<Sees>) {
  e.is = { ...e.is, ...is };
  e.heard.forEach((run) => run());
}

function read(sid: string, e: Entry) {
  const mine = ++e.asked;
  if (e.is.scanned) put(e, { scanned: false });
  e.reading = 3;
  const take = <T,>(from: Promise<T>, done: (v: T) => Partial<Sees>, failed: Partial<Sees>) => {
    const end = (is: Partial<Sees>) => { if (e.asked === mine) { e.reading -= 1; put(e, is); } };
    from.then((v) => end(done(v)), () => end(failed));
  };
  // a Hive with an older SwarmAI answers with a total and no parts: that is not "nothing yet"
  take(getSystemPromptMetadata(sid), (meta) => ({ meta, metaLoad: !meta.parts.length && meta.totalTokens > 0 ? 'failed' : 'ready' }), { metaLoad: 'failed' });
  take(getRecallSnapshot(sid), (recall) => ({ recall, recallLoad: 'ready' }), { recallLoad: 'failed' });
  take(getSecurityScan(sid), (scan) => ({ scan, scanLoad: 'ready', scanned: scan.scanned }),
    // that there is none in them was said of the texts before
    { scanLoad: 'failed', ...(!e.is.scan?.secretCount && { scan: null }) });
}

/** *retry*: what failed is waited for again. *unlessReading*: not when it is being read right now. */
export function readAgain(sid: string, { retry, unlessReading }: { retry?: boolean; unlessReading?: boolean } = {}): void {
  const e = entries.get(sid);
  if (!e || (unlessReading && e.reading)) return;
  if (retry) put(e, { metaLoad: 'loading', recallLoad: 'loading', scanLoad: 'loading' });
  read(sid, e);
}

function watch(sid: string, run: () => void): () => void {
  let e = entries.get(sid);
  if (!e) {
    e = { is: NONE, heard: new Set(), asked: 0, reading: 0, docs: new Map(), step: null };
    entries.set(sid, e);
    read(sid, e);
  }
  const mine = e;
  mine.heard.add(run);
  return () => {
    mine.heard.delete(run);
    // not when the next place that shows it comes in the same moment
    queueMicrotask(() => {
      if (mine.heard.size || entries.get(sid) !== mine) return;
      clearTimeout(mine.timer);
      mine.asked += 1;
      entries.delete(sid);
    });
  };
}

export function useSees(sid: string): Sees {
  return useSyncExternalStore(useCallback((run) => watch(sid, run), [sid]), () => entries.get(sid)?.is ?? NONE);
}

export function setTyped(sid: string, typed: string): void {
  const e = entries.get(sid);
  if (e && e.is.typed !== typed) put(e, { typed });
}
/** What is typed there, if anything. */
export const typedIn = (sid: string): string => entries.get(sid)?.is.typed ?? '';
export function keepHeight(sid: string, height: number): void {
  const e = entries.get(sid);
  if (e && !e.is.height) put(e, { height });
}
/** The text on show in the Canvas goes to the next place by *run*; null: it is gone. */
export function setStep(sid: string, run: Entry['step']): void {
  const e = entries.get(sid);
  if (e) e.step = run;
}
/** To the next place of the words, or the one before. False: no text on show has them. */
export function step(sid: string, by: 1 | -1): boolean {
  const go = entries.get(sid)?.step;
  go?.(by);
  return !!go;
}

/* ------------------------------ the search ------------------------------ */

/** Read at once when a search starts, then a little at a time between the keys. */
const AT_ONCE_MS = 24;
const SLICE_MS = 8;

function readTexts(sid: string, texts: string[]) {
  const e = entries.get(sid);
  if (!e) return;
  const wanted = new Set(texts);
  for (const text of e.docs.keys()) if (!wanted.has(text)) e.docs.delete(text);
  for (const text of wanted) if (!e.docs.has(text)) e.docs.set(text, new MarkdownDocument(text));
  const next = () => [...e.docs.values()].find((d) => !d.done);
  if (e.timer !== undefined || !next()) return;
  const until = performance.now() + AT_ONCE_MS;
  for (let d = next(); d && performance.now() < until; d = next()) d.run(SLICE_MS);
  put(e, { texts: e.is.texts + 1 });
  const go = () => {
    const d = next();
    if (!d) { e.timer = undefined; return; }
    d.run(SLICE_MS);
    if (d.done) put(e, { texts: e.is.texts + 1 });
    e.timer = setTimeout(go, 0);
  };
  if (next()) e.timer = setTimeout(go, 0);
}

/** How often each text has the words last searched for in it: three places ask at every key. */
const counted = new WeakMap<MarkdownDocument, { words: string; n: number }>();
function countIn(doc: MarkdownDocument, words: string): number {
  let is = counted.get(doc);
  if (is?.words !== words) {
    is = { words, n: words ? doc.blocks.reduce((n, b) => n + (b.kind ? findIn(b.shown, words).length : 0), 0) : 0 };
    counted.set(doc, is);
  }
  return is.n;
}

export interface Search {
  /** What is searched for; '' when nothing is. */
  words: string;
  /** How often each part has it; none yet for a part whose text is being read. */
  counts: ReadonlyMap<string, number>;
  /** Every part is counted. */
  ready: boolean;
  total: number;
  /** The parts that have it, in the list's order. */
  having: PromptPart[];
}

export function useSearch(sid: string, sees: Sees): Search {
  const { t, i18n } = useTranslation();
  const words = useDeferredValue(sees.typed.trim().replace(/\s+/g, ' '));
  const { meta, recall } = sees;
  const texts = useMemo(() => (words ? readable(meta?.parts ?? []).map((part) => ({ part, text: textOf(part, recall, t, i18n.language).text })) : []),
    [!!words, meta, recall, t, i18n.language]); // eslint-disable-line react-hooks/exhaustive-deps -- of the words only whether there are any
  useEffect(() => { if (texts.length) readTexts(sid, texts.map((x) => x.text)); }, [sid, texts]);
  return useMemo(() => {
    void sees.texts;
    const docs = entries.get(sid)?.docs;
    const counts = new Map<string, number>();
    for (const { part, text } of texts) {
      const doc = docs?.get(text);
      if (doc?.done) counts.set(part.id, countIn(doc, words));
    }
    const having = texts.map((x) => x.part).filter((p) => counts.get(p.id));
    return { words, counts, having, ready: !!words && !!meta && counts.size === texts.length, total: having.reduce((n, p) => n + counts.get(p.id)!, 0) };
  }, [sid, meta, texts, words, sees.texts]);
}
