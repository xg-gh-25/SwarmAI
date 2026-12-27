/**
 * RoundComments — the comments of the last round in the list of comments
 * (docs/design/2026-12-27-canvas-review-in-place.md §4): what became of each, a click to its
 * place, "Again" for one that was not answered, and "Done". For a page whose changes are being
 * looked at, also the words that are gone from it, which the page itself cannot show.
 *
 * @exports RoundComments (default), useRoundWords, useRoundComments, and the type
 */
import { useCallback, useEffect, useMemo, type MouseEvent } from 'react';
import { useTranslation } from 'react-i18next';
import {
  againCanvasComment, byFile, doneCanvasRound, placeCanvasComment, sameFile, useCanvasRound, type CanvasComment,
} from '../../services/canvasComments';
import { listVersions, versionText } from '../../services/canvasVersions';
import { decideOutcomes, isUnread, knownOutcome, useOutcomes } from '../file-viewer/review/outcomes';
import { useReview, type GoneFromPage } from '../file-viewer/review/fileReview';
import type { Outcome } from '../file-viewer/review/pageCompare';
import { changesOf, lineNow } from './changes/textChanges';

/** `here`: it is on the file on show, whose versions are being read: it is told in a moment. */
export interface RoundComment { comment: CanvasComment; outcome: Outcome | undefined; here: boolean }

/** The last round's comments, those on the shown file decided. `decideRest`: those on the
 *  others too (their versions are asked for, so only when the person looks). */
export function useRoundComments(session: string | null): { round: RoundComment[]; decideRest: () => void } {
  const round = useCanvasRound(session);
  const known = useOutcomes();
  const review = useReview();
  const path = review?.path;
  const versions = review?.fresh ? review.file?.versions : undefined;
  useEffect(() => {
    if (session && path && versions) void decideOutcomes(session, round.filter((c) => sameFile(c.path, path)), versions);
  }, [session, path, versions, round]);
  const running = !!review?.running;
  const missed = !!review?.missed;
  const reread = review?.reread;
  const decideRest = useCallback(() => {
    if (!session || running) return;
    // one on the shown file whose versions could not be read before
    if (missed) reread?.();
    else if (path && versions) void decideOutcomes(session, round.filter((c) => sameFile(c.path, path)), versions);
    const others = byFile(round.filter((c) => !knownOutcome(c))).filter((f) => !path || !sameFile(f.path, path));
    // one after the other: each may wait for the end of the turn's work
    void (async () => {
      for (const f of others) {
        try { await decideOutcomes(session, f.comments, (await listVersions(session, f.path)).versions); } catch { /* asked again when the list is opened again */ }
      }
    })();
  }, [session, running, round, path, versions, missed, reread]);
  return {
    round: useMemo(() => round.map((comment) => {
      const here = !!path && sameFile(comment.path, path);
      return { comment, here, outcome: knownOutcome(comment) ?? ((here && missed) || isUnread(comment) ? 'unknown' as const : undefined) };
      // eslint-disable-next-line react-hooks/exhaustive-deps -- `known` is what knownOutcome reads
    }), [round, known, path, missed]),
    decideRest,
  };
}

/** "3 changed · 1 not": the round in a few words, and "3 / 4" where there is no room. */
export function useRoundWords(round: RoundComment[]): { words: string; short: string } {
  const { t } = useTranslation();
  const of = (o: Outcome) => round.filter((r) => r.outcome === o).length;
  const [changed, not, unknown] = [of('changed'), of('unchanged'), of('unknown')];
  const open = round.filter((r) => !r.outcome && !r.here).length;
  const words = [
    changed > 0 && t('ui.CanvasReview.nChanged', { count: changed }),
    not > 0 && t(changed ? 'ui.CanvasReview.nNot' : 'ui.CanvasReview.nNotChanged', { count: not }),
    unknown > 0 && t('ui.CanvasReview.nUnknown', { count: unknown }),
    open > 0 && t('ui.CanvasReview.nOpen', { count: open }),
  ].filter(Boolean).join(' · ');
  return { words: words || (round.length ? t('ui.CanvasReview.checking') : ''), short: !round.length ? '' : round.some((r) => !r.outcome) ? '…' : `${changed} / ${round.length}` };
}

/** The lines of a comment in the file as it is now: they may have moved. Null when they cannot
 *  be told any more; its quote says where. */
async function linesNow(session: string, c: CanvasComment): Promise<[number, number] | null> {
  const { line_start: from, line_end: to } = c.anchor;
  const id = c.batch?.version_id;
  if (!from || !id) return null;
  const [newest] = (await listVersions(session, c.path)).versions;
  if (!newest) return null;
  const changes = changesOf(await versionText(id, session), await versionText(newest, session));
  const [first, last] = [lineNow(changes, from), lineNow(changes, to ?? from)];
  return first !== null && last !== null && last >= first ? [first, last] : null;
}

const WORDS: Record<Outcome, string> = {
  changed: 'ui.CanvasReview.changedHere', unchanged: 'ui.CanvasReview.notChanged', unknown: 'ui.CanvasReview.cannotTell',
};

export default function RoundComments({ session, round, gone, onClose }: {
  session: string;
  round: RoundComment[];
  gone: GoneFromPage[];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const review = useReview();
  const again = (e: MouseEvent<HTMLElement>, c: CanvasComment) => {
    // its row goes away, with the button that has the focus
    e.currentTarget.closest<HTMLElement>('[role="dialog"]')?.focus({ preventScroll: true });
    const back = againCanvasComment(session, c.id);
    if (back) linesNow(session, c).then((at) => { if (at) placeCanvasComment(session, back.id, ...at); }, () => { /* its quote says where */ });
  };
  const files = byFile(round.map((r) => r.comment));
  return (
    <div data-testid="round-comments">
      {round.length > 0 && (
        <div className="flex items-center justify-between gap-2 border-y border-[var(--color-border)] bg-[var(--color-hover)] px-3 py-1.5 first:border-t-0">
          <span className="text-xs font-semibold text-[var(--color-text-muted)]">{t('ui.CanvasReview.lastRound')}</span>
          <button type="button" className="btn-sm btn-ghost" onClick={() => { onClose(); void doneCanvasRound(session); }}
            title={t('ui.CanvasReview.doneTitle')} data-testid="round-done">{t('ui.CanvasReview.done')}</button>
        </div>
      )}
      <ul>
        {files.flatMap((f) => [
          ...(files.length > 1 ? [(
            <li key={f.path} className="truncate px-3 pt-2 text-[11.5px] font-semibold text-[var(--color-text)]" title={f.path}>{f.path.split('/').pop()}</li>
          )] : []),
          ...f.comments.map((c) => {
            const { outcome, here } = round.find((r) => r.comment === c)!;
            const { quote } = c.anchor;
            return (
              <li key={c.id} className="border-b border-[var(--color-border)] px-3 py-2 last:border-b-0" data-testid="round-comment">
                <button type="button" className="block w-full rounded text-left outline-offset-2 hover:bg-[var(--color-hover)]"
                  onClick={() => { onClose(); review?.go(c); }} title={t('ui.CanvasReview.goThere')} data-testid="round-go">
                  <span className="round-outcome" data-outcome={outcome ?? 'open'} data-testid="round-outcome">
                    <span className="material-symbols-outlined icon-xs" aria-hidden="true">
                      {outcome === 'changed' ? 'check' : outcome === 'unchanged' ? 'remove' : outcome === 'unknown' ? 'question_mark' : 'more_horiz'}
                    </span>
                    {t(outcome ? WORDS[outcome] : here ? 'ui.CanvasReview.checking' : 'ui.CanvasReview.looking')}
                  </span>
                  {quote?.trim() && (
                    <span className="mt-1 block border-l-2 border-[var(--color-border)] pl-2 text-xs text-[var(--color-text-muted)] whitespace-pre-wrap line-clamp-2">{quote}</span>
                  )}
                  <span className="mt-1 block whitespace-pre-wrap text-sm text-[var(--color-text)]">{c.text}</span>
                </button>
                {outcome && outcome !== 'changed' && (
                  <div className="mt-1 flex justify-end">
                    <button type="button" className="btn-sm btn-soft" onClick={(e) => again(e, c)}
                      title={t('ui.CanvasReview.againTitle')} data-testid="round-again">{t('ui.CanvasReview.again')}</button>
                  </div>
                )}
              </li>
            );
          }),
        ])}
      </ul>
      {gone.length > 0 && (
        <div data-testid="round-gone">
          <p className="border-y border-[var(--color-border)] bg-[var(--color-hover)] px-3 py-1.5 text-xs font-semibold text-[var(--color-text-muted)]">{t('ui.CanvasReview.goneTitle')}</p>
          <ul>
            {gone.map((g, i) => (
              <li key={i} className="border-b border-[var(--color-border)] px-3 py-1.5 last:border-b-0">
                {g.show ? (
                  <button type="button" className="block w-full rounded text-left hover:bg-[var(--color-hover)]" onClick={() => { onClose(); g.show!(); }} title={t('ui.CanvasReview.goThere')}>
                    <del className="text-xs text-[var(--color-text-muted)] line-clamp-3">{g.text}</del>
                  </button>
                ) : <del className="text-xs text-[var(--color-text-muted)] line-clamp-3">{g.text}</del>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
