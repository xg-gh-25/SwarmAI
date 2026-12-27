/**
 * fileReview — what the Canvas of a chat knows about the shown file after a round
 * (docs/design/2026-12-27-canvas-review-in-place.md §4, §6): its versions, the older one being
 * looked at, what the last turn changed, and a comment to go to. FileViewer keeps it; the bar,
 * the editor, the page and the comment list read it (`useReview`).
 *
 * **Asked once.** The list is read when the file is opened, after a turn, and after a save of
 * the person's; never while a turn streams. The backend answers when the ended turn's versions
 * and outcomes are there.
 *
 * **The round.** `round.base` is the version the person last saw: the newest known before the
 * turn, or their own save while it ran; for a file opened later, the one before the turn's. It
 * is over when the person edits or restores, and when the next turn starts. Taking a change back is not an edit: the others
 * are still there to look at.
 *
 * @exports useFileReview, ReviewContext, useReview, useReviewEscape, and the types
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type RefObject } from 'react';
import { useEscape } from '../../../hooks/useLayer';
import { CanvasShown } from '../CanvasBeside';
import type { CanvasComment } from '../../../services/canvasComments';
import { listVersions, versionText, type FileVersion, type FileVersions } from '../../../services/canvasVersions';

export interface Round {
  base: FileVersion;
  /** Its text; undefined while it is read, null when it is not text or not there any more. */
  text?: string | null;
}
export interface GoTo { comment: CanvasComment; n: number }

/** Words that are gone from a page; `show`: goes to what stands in their place. */
export interface GoneFromPage { text: string; show?: () => void }

export interface FileReview {
  session: string;
  path: string;
  /** The chat's turn runs: nothing is asked, nothing can be put back. */
  running: boolean;
  /** Null until read. */
  file: FileVersions | null;
  /** `file` was read after the last turn: what that turn left is in it. */
  fresh: boolean;
  /** The last read of it was not answered. */
  missed: boolean;
  /** The older version on show. */
  seeing: FileVersion | null;
  see: (v: FileVersion | null) => void;
  round: Round | null;
  endRound: () => void;
  /** The place of a comment to go to; `went` once it is there. */
  goTo: GoTo | null;
  go: (comment: CanvasComment) => void;
  went: () => void;
  /** What is gone from the page on show, while its changes are looked at: said in the list of
   *  comments, which `openList` opens. */
  gone: GoneFromPage[];
  setGone: (gone: GoneFromPage[]) => void;
  /** The list of comments is asked for; `listShown` once it is open. */
  listAsked: boolean;
  openList: () => void;
  listShown: () => void;
  /** Read the list again (after a save, after a restore). */
  reread: () => void;
  /** What Escape closes in this file's view before anything else: the changes while they are
   *  looked at. Set by whoever shows them; true when it was used. */
  escape: RefObject<(() => boolean) | null>;
  /** The file's own place. */
  area: RefObject<HTMLDivElement | null>;
  /** The versions button takes the focus once it is there: what had it is gone. */
  focusMenu: RefObject<boolean>;
}

export const ReviewContext = createContext<FileReview | null>(null);
export const useReview = () => useContext(ReviewContext);

const NONE = { file: null, fresh: false, missed: false, seeing: null, round: null } as const;
interface State { of: string; file: FileVersions | null; fresh: boolean; missed: boolean; seeing: FileVersion | null; round: Round | null }

const NO_GONE: GoneFromPage[] = [];

/** What the last turn changed: from the version known before it, or, for a file opened later,
 *  from the one before the turn's. */
function roundOf(list: FileVersion[], known: string | null | undefined): Round | null {
  const [newest, older] = list;
  if (!newest || newest.by !== 'swarm' || !(newest.why.kind === 'turn' || newest.why.kind === 'comments')) return null;
  if (known === newest.id) return null;                      // the turn left this file alone
  const seen = known === undefined || known === null ? undefined : list.slice(1).find((v) => v.id === known || v.by === 'person');
  const base = seen ?? older;
  return base ? { base } : null;
}

export function useFileReview({ session, path, running, open }: {
  /** The chat's session; null: no chat, or one whose files are not on this machine. */
  session: string | null;
  path: string | undefined;
  running: boolean;
  /** Show another file in this Canvas. */
  open: (path: string) => void;
}): FileReview | null {
  const of = session && path ? `${session}\n${path}` : '';
  const [state, setState] = useState<State>({ of, ...NONE });
  const now = state.of === of ? state : { of, ...NONE };
  const latest = useRef(of);
  latest.current = of;
  /** Change what is known of this file; nothing when another one is shown by then. */
  const patch = useCallback((change: (s: State) => Partial<State>) => {
    if (latest.current !== of) return;
    setState((s) => { const mine = s.of === of ? s : { of, ...NONE }; return { ...mine, ...change(mine) }; });
  }, [of]);
  const newest = useRef<{ of: string; id: string | null } | null>(null);
  const reads = useRef(0);

  const read = useCallback(async (after: 'turn' | 'save') => {
    if (!session || !path || latest.current !== of) return;  // a save of a file that is gone
    const mine = ++reads.current;
    let file: FileVersions;
    try { file = await listVersions(session, path); } catch {                  // the menu keeps what it has
      if (mine === reads.current) patch(() => ({ missed: true }));
      return;
    }
    if (mine !== reads.current || latest.current !== of) return;
    const known = newest.current?.of === of ? newest.current.id : undefined;
    newest.current = { of, id: file.versions[0]?.id ?? null };
    const round = after === 'turn' ? roundOf(file.versions, known) : null;
    patch((s) => ({ file, fresh: true, missed: false, ...(after === 'turn' && { round }), seeing: s.seeing && file.versions.find((v) => v.id === s.seeing!.id) ? s.seeing : null }));
    if (!round) return;
    const text = await versionText(round.base, session).catch(() => null);
    patch((s) => (s.round?.base.id === round.base.id ? { round: { ...s.round, text } } : {}));
  }, [session, path, of, patch]);

  // opened, or the turn is over
  useEffect(() => { if (!running) void read('turn'); else reads.current++; }, [running, read]);
  // the next turn: what the last one changed is old, and an answer still on its way too
  useEffect(() => { if (running) patch(() => ({ round: null, fresh: false, missed: false })); }, [running, patch]);

  const runningRef = useRef(running);
  runningRef.current = running;
  const reread = useCallback(() => { if (!runningRef.current) void read('save'); }, [read]);
  const see = useCallback((seeing: FileVersion | null) => patch(() => ({ seeing })), [patch]);
  const endRound = useCallback(() => patch((s) => (s.round ? { round: null } : {})), [patch]);

  const [goTo, setGoTo] = useState<GoTo | null>(null);
  const goes = useRef(0);
  const openRef = useRef(open);
  openRef.current = open;
  const go = useCallback((comment: CanvasComment) => {
    see(null);
    setGoTo({ comment, n: ++goes.current });
    openRef.current(comment.path);
  }, [see]);
  const went = useCallback(() => setGoTo(null), []);
  const [listAsked, setListAsked] = useState(false);
  const openList = useCallback(() => setListAsked(true), []);
  const listShown = useCallback(() => setListAsked(false), []);

  const escape = useRef<(() => boolean) | null>(null);
  const area = useRef<HTMLDivElement | null>(null);
  const focusMenu = useRef(false);
  const [gone, setGone] = useState<GoneFromPage[]>(NO_GONE);

  const { file, fresh, missed, seeing, round } = now;
  return useMemo(() => (session && path ? {
    session, path, running, file, fresh, missed, seeing, see, round, endRound, goTo, go, went, gone, setGone, listAsked, openList, listShown, reread, escape, area, focusMenu,
  } : null), [session, path, running, file, fresh, missed, seeing, see, round, endRound, goTo, go, went, gone, setGone, listAsked, openList, listShown, reread]);
}

/** While *open*, Escape does *close* first: before what the editor does with it (`escape`), and
 *  before the Canvas leaves the full row, also when the key is pressed in a framed page or with
 *  the focus nowhere. */
export function useReviewEscape(open: boolean, close: () => void) {
  const review = useReview();
  const escape = review?.escape;
  const shown = useContext(CanvasShown);
  useEscape(open && shown && !!review, close, review?.area, { lasting: true, fromPage: () => true });
  useEffect(() => {
    if (!open || !escape) return undefined;
    const mine = () => { close(); return true; };
    escape.current = mine;
    return () => { if (escape.current === mine) escape.current = null; };
  }, [open, close, escape]);
}
