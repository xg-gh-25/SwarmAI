/**
 * useTextRound — what the last turn changed in the text on show, for the editor
 * (docs/design/2026-12-27-canvas-review-in-place.md §4): how many changes, the one stepped to,
 * and the place of a comment of that round.
 *
 * A Markdown file that has a preview shows them on it; any other text in the line view. The
 * comparison of a small text is made while drawing, so the marks are never those of an older
 * text; a large one is compared once the window has a quiet moment.
 *
 * @exports useTextRound
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { versionText } from '../../../services/canvasVersions';
import { sameFile } from '../../../services/canvasComments';
import { useReview, useReviewEscape } from '../../file-viewer/review/fileReview';
import { blocksOf } from '../longMarkdown/blocksOf';
import { changesOf, placeOf, type Changes } from './textChanges';

/** Up to this many characters, both texts together, it takes a few milliseconds. */
const AT_ONCE = 60_000;

function whenIdle(run: () => void): () => void {
  if (typeof requestIdleCallback === 'function') {
    const id = requestIdleCallback(run, { timeout: 1500 });
    return () => cancelIdleCallback(id);
  }
  const id = setTimeout(run, 50);                            // WebKit has no idle callback
  return () => clearTimeout(id);
}

/** The changes from *base* to *text*; null while there are none to tell. */
function useChanges(base: string | null, text: string, blocks: boolean, needed: boolean, read: boolean): Changes | null {
  const same = base === null || base === text || !read;
  const soon = !same && (needed || base.length + text.length <= AT_ONCE);
  const [later, setLater] = useState<{ base: string; blocks: boolean; is: Changes } | null>(null);
  const known = !!later && later.base === base && later.blocks === blocks && later.is.now === text;
  const at = useMemo(() => (soon && !known ? changesOf(base!, text, blocks ? blocksOf(text) : []) : null), [soon, known, base, text, blocks]);
  useEffect(() => {
    if (same || soon || known) return undefined;
    return whenIdle(() => setLater({ base: base!, blocks, is: changesOf(base!, text, blocks ? blocksOf(text) : []) }));
  }, [same, soon, known, base, text, blocks]);
  return same ? null : known ? later.is : at;
}

export function useTextRound({ text, drawable, read = true, onPlace, onLost }: {
  text: string;
  /** All of it is read (a long document is read in the background): its blocks are known. */
  read?: boolean;
  /** Its changes are drawn on the preview, by its blocks; else in the line view. */
  drawable: boolean;
  /** Go to a line of the text; *change*: it is in this one, to be looked at. */
  onPlace: (line: number, change: number) => void;
  /** The place of the comment is not in the text any more. */
  onLost: () => void;
}) {
  const review = useReview();
  const round = review?.round;
  const [on, setOn] = useState(false);
  const [at, setAt] = useState(0);
  const base = typeof round?.text === 'string' ? round.text : null;
  const changes = useChanges(base, text, drawable, on, read);
  const count = changes?.list.length ?? 0;
  const over = !round || base === text;
  // the round is over, or nothing is left of it: it does not come back by itself
  useEffect(() => { if (over) { setOn(false); setAt(0); } }, [over]);

  const latest = useRef({ text, drawable, onPlace, onLost, changes });
  latest.current = { text, drawable, onPlace, onLost, changes };
  const goTo = review?.goTo;
  const path = review?.path;
  const session = review?.session;
  const went = review?.went;
  // what the round is has to be known first: the place may be a change
  const ready = !!review && read && (review.running || review.missed || (review.fresh && (!round || round.text !== undefined)));
  useEffect(() => {
    if (!goTo || !went || !path || !session || !ready || !sameFile(goTo.comment.path, path)) return undefined;
    let live = true;
    const { anchor, batch } = goTo.comment;
    const go = (sent: string | null) => {
      if (!live) return;
      went();
      const { text: now, drawable: drawn, onPlace: place, onLost: lost, changes: of } = latest.current;
      if (anchor.kind === 'file') { place(1, -1); return; }
      let line = 0;
      if (anchor.line_start && sent !== null) line = placeOf(changesOf(sent, now, drawn ? blocksOf(now) : []), anchor.line_start).line;
      else if (anchor.quote) line = lineOfQuote(now, anchor.quote);
      if (!line) { lost(); return; }
      place(line, of ? of.list.findIndex((c) => c.hunks.some((h) => h.from <= line && line <= Math.max(h.from, h.to))
        || c.blocks.some((b) => b.from <= line && line <= b.to)) : -1);
    };
    if (anchor.line_start && batch?.version_id) versionText(batch.version_id, session).then(go, () => go(null));
    else go(null);
    return () => { live = false; };
  }, [goTo, went, path, session, ready]);

  // each step brings its change into view, also when it is the only one
  const [moves, setMoves] = useState(0);
  const step = useCallback((by: 1 | -1) => {
    setAt((k) => (count ? (Math.min(k, count - 1) + by + count) % count : 0));
    setMoves((n) => n + 1);
  }, [count]);
  const close = useCallback(() => setOn(false), []);
  useReviewEscape(on && count > 0, close);
  return {
    changes, count, at: Math.min(at, Math.max(0, count - 1)), moves, step,
    /** They are looked at. */
    on: on && count > 0,
    open: useCallback((k = 0) => { setAt(k); setOn(true); setMoves((n) => n + 1); }, []),
    close,
    /** The person wrote something: the round is over. Undefined when there is none. */
    end: round ? review.endRound : undefined,
  };
}

/** The line a quote begins on, by its letters (the preview shows the text without its markup);
 *  0: it is not there. */
function lineOfQuote(text: string, quote: string): number {
  const letters = (t: string) => t.replace(/[^\p{L}\p{N}]+/gu, '').toLowerCase();
  const wanted = letters(quote.replace(/…$/, ''));
  if (!wanted) return 0;
  const lines = text.split(/\r\n|\n|\r/).map(letters);
  let at = lines.join('').indexOf(wanted);
  if (at < 0) return 0;
  for (let i = 0; i < lines.length; i++) { if (at < lines[i].length) return i + 1; at -= lines[i].length; }
  return 0;
}
