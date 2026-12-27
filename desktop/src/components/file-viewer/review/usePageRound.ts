/**
 * usePageRound — what the last turn changed in an HTML page: the two versions compared here
 * (pageCompare), the changed parts outlined by the page's own script, one after another brought
 * into view. Also where a comment of the last round is in the page.
 *
 * It is told to the page only while it is looked at, and it ends when the person closes it or
 * comments, and when the next turn starts.
 *
 * @exports usePageRound
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { sameFile } from '../../../services/canvasComments';
import { versionText } from '../../../services/canvasVersions';
import type { HtmlPage } from '../htmlPage';
import { useReview, useReviewEscape } from './fileReview';
import { knownOutcome } from './outcomes';
import { comparePages, pageChanges, type PageChanges, type PagePart } from './pageCompare';

const NONE: PageChanges = { parts: [], gone: [] };

/** *toPage*: the page is not on show (its source is): put it there. False when it is. *onLost*:
 *  the place of a comment is not in the page any more. */
export function usePageRound({ say, greeted, link }: Pick<HtmlPage, 'say' | 'greeted' | 'link'>, { toPage, onLost }: { toPage: () => boolean; onLost: () => void }) {
  const review = useReview();
  const round = review?.round;
  const session = review?.session;
  const base = round?.base.id;
  const was = round?.text;
  const newest = review?.file?.versions[0];
  const [found, setFound] = useState<{ of: string; is: PageChanges } | null>(null);
  const of = base && newest ? `${base} ${newest.id}` : '';
  useEffect(() => {
    if (!of || typeof was !== 'string' || !session || !newest) return undefined;
    let live = true;
    // the page is up: comparing it can wait for a quiet moment
    let timer: ReturnType<typeof setTimeout> | undefined;
    versionText(newest, session).then((is) => {
      if (!live) return;
      timer = setTimeout(() => {
        let changes = NONE;
        try { changes = pageChanges(was, is); } catch { /* a page this cannot read: it is shown without its changes */ }
        setFound({ of, is: changes });
      }, 0);
    }, () => { /* no longer kept: nothing to compare with */ });
    return () => { live = false; clearTimeout(timer); };
  // eslint-disable-next-line react-hooks/exhaustive-deps -- `of` is the version's id; the object is a new one after each read
  }, [of, was, session]);
  const changes = found && found.of === of ? found.is : NONE;

  const [shown, setShown] = useState({ of: '', at: 0 });
  const on = !!of && shown.of === of && changes !== NONE;
  const at = on ? shown.at : 0;
  const [spot, setSpot] = useState<PagePart | null>(null);        // a comment's place
  const { parts } = changes;
  const items = on ? parts : NONE.parts;
  const target = spot ?? (on ? parts[at] ?? null : null);

  // said again to a page that greets again; and once more, empty, to one that shows them
  const showing = useRef(false);
  useEffect(() => {
    if (!greeted || (!items.length && !target && !showing.current)) return;
    showing.current = items.length > 0 || !!target;
    say({ t: 'changes', items, at: target });
  }, [greeted, say, items, target]);
  // the place of a comment is pointed at for a moment
  useEffect(() => {
    if (!spot || !greeted) return undefined;
    const timer = setTimeout(() => setSpot(null), 2500);
    return () => clearTimeout(timer);
  }, [spot, greeted]);

  const close = useCallback(() => setShown({ of: '', at: 0 }), []);
  useReviewEscape(on, close);
  const show = useCallback((k: number) => { setSpot(null); setShown({ of, at: k }); }, [of]);

  const goTo = review?.goTo;
  const went = review?.went;
  const path = review?.path;
  const latest = useRef({ toPage, onLost, newest });
  latest.current = { toPage, onLost, newest };
  const goes = useRef(0);
  useEffect(() => () => { goes.current++; }, []);
  useEffect(() => {
    if (!goTo || !went || !path || !sameFile(goTo.comment.path, path)) return;
    const { element_path: place, quote } = goTo.comment.anchor;
    if (!place) { went(); return; }                          // on the whole page: it is there
    if (latest.current.toPage()) return;                         // once it greets
    if (link === 'mute') { went(); return; }                 // it takes no word from the app
    if (!greeted) return;
    close();
    went();
    const mine = ++goes.current;
    // The page is told only words it holds now: those of an older version are not in it any
    // more, and its scripts have no business with them.
    const outcome = knownOutcome(goTo.comment);
    const sent = goTo.comment.batch?.version_id;
    const now = latest.current.newest;
    if (outcome !== 'changed' || !sent || !now || !session) { setSpot({ path: place, text: outcome === 'unchanged' ? quote ?? '' : '' }); return; }
    // it says something else now, or something else is where it was: the two versions say which
    Promise.all([versionText(sent, session), versionText(now, session)]).then(([before, is]) => comparePages(before, is).place(place)).catch(() => undefined)
      .then((at) => {
        if (goes.current !== mine) return;
        if (at === null) latest.current.onLost(); else setSpot({ path: at ?? place, text: '' });
      });
  }, [goTo, went, path, session, greeted, link, close]);

  const setGone = review?.setGone;
  const gone = useMemo(() => (on ? changes.gone.map((g) => ({ text: g.text, ...(g.at !== null && { show: () => show(g.at!) }) })) : []), [on, changes, show]);
  useEffect(() => {
    if (!setGone || !gone.length) return undefined;
    setGone(gone);
    return () => setGone([]);
  }, [setGone, gone]);

  return {
    /** The outlined parts, one after another. */
    count: of ? parts.length : 0,
    /** The words that are gone; they are in the list of comments while the changes are on. */
    gone: of ? changes.gone.length : 0,
    on,
    at,
    toggle: () => (on ? close() : show(0)),
    step: (by: 1 | -1) => { if (parts.length) show((at + by + parts.length) % parts.length); },
    close,
    openGone: () => { if (!on) show(0); review?.openList(); },
  };
}
