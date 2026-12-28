/**
 * DoneSection — what was done: by day for the last 72 hours, older ones by week once asked for
 * (../list/DoneList, a task per row that opens to its runs), in one card. Its heading carries
 * "pipelines only" and the search over names, which looks through everything, whatever its age.
 *
 * Exports: DoneSection
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { clearOnEscape } from '../../bots/kit';
import { Find, Go, Section } from '../../look';
import type { SwarmOutRun } from '../../../services/swarmOut';
import { DoneList } from '../list/DoneList';
import { doneDays, type DonePiece } from '../runGroups';
import { RECENT_MS } from '../runReview';
import { named, weekOf } from './doneModel';
import { Segs } from './Segs';

/** the pieces one more press brings, in whole weeks */
const MORE = 40;

/** As many whole weeks as hold *atLeast* pieces. */
function wholeWeeks(old: DonePiece[], atLeast: number): DonePiece[] {
  if (old.length <= atLeast) return old;
  const last = weekOf(old[Math.max(0, atLeast - 1)].endAt);
  return old.filter((p) => weekOf(p.endAt) >= last);
}

export function DoneSection({ done, known, now, pipes, onPipes, bar, onOpenRun, onOpenLocal, onReload }: {
  /** every piece that ended, the latest first (with "pipelines only": those) */
  done: DonePiece[];
  /** false while something of it was not read: no "nothing" then */
  known: boolean;
  now: number;
  pipes: boolean; onPipes: (only: boolean) => void;
  /** what narrows the pipelines, under the heading */
  bar?: ReactNode;
  onOpenRun: (r: SwarmOutRun, order?: string[]) => void; onOpenLocal: (id: string) => void; onReload: () => void;
}) {
  const { t, i18n } = useTranslation();
  const [words, setWords] = useState('');
  const [asked, setAsked] = useState(0);
  const find = (w: string) => { setWords(w); setAsked(0); };
  const found = useMemo(() => named(done, words), [done, words]);
  const isOld = (p: DonePiece) => p.endAt > 0 && now - p.endAt >= RECENT_MS;
  const recent = found.filter((p) => !isOld(p)), old = found.filter(isOld);
  const searching = !!words.trim();
  // a search shows what it found of the older ones at once
  const shown = wholeWeeks(old, searching ? Math.max(asked, MORE) : asked);
  const listed = asked || searching ? shown : [];
  const left = old.length - listed.length;
  // the last press takes the button away: focus goes to the first of what it brought
  const section = useRef<HTMLElement>(null);
  const [brought, setBrought] = useState<number | null>(null);
  const more = () => { setBrought(section.current?.querySelectorAll('[data-testid="rl-done"]').length ?? null); setAsked(listed.length + MORE); };
  useEffect(() => {
    if (brought === null) return;
    if (left === 0) section.current?.querySelectorAll<HTMLElement>('[data-testid="rl-done"]')[brought]?.focus({ preventScroll: true });
    setBrought(null);
  }, [brought, left]);
  const list = { bare: true, now, onOpen: onOpenRun, onOpenLocal, onReload };
  const week = (from: number) => {
    const d = (x: number) => new Date(x).toLocaleDateString(i18n.language, { month: 'short', day: 'numeric' });
    const end = new Date(from); end.setDate(end.getDate() + 6);
    return `${d(from)} – ${d(end.getTime())}`;
  };
  return (
    <section ref={section} data-testid="sh-done" aria-label={t('swarmOut.home.done.all')}>
      <Section icon="done_all" hue="good" title={t('swarmOut.home.done.all')}>
        <div className="sh-tools">
          <Segs value={pipes ? 'pipes' : 'all'} onChange={(k) => onPipes(k === 'pipes')} label={t('swarmOut.home.done.show')} testId="sh-kind"
            options={[{ value: 'all', label: t('swarmOut.hist.all') }, { value: 'pipes', label: t('swarmOut.home.done.pipes') }]} />
          <Find type="search" value={words} placeholder={t('swarmOut.home.done.find')} aria-label={t('swarmOut.home.done.find')} data-testid="sh-find"
            onChange={(e) => find(e.target.value)} onKeyDown={clearOnEscape(words, find)} />
        </div>
      </Section>
      {bar}
      <div className="lk-card sh-done">
        <DoneList days={doneDays(recent, now)} {...list} />
        {listed.length > 0 && <div data-testid="sh-weeks"><DoneList days={doneDays(listed, now, weekOf)} headOf={week} {...list} /></div>}
        {found.length === 0 && (known || searching) && <p className="sh-none" data-testid="sh-done-none">
          {t(searching ? (known ? 'swarmOut.home.done.noMatch' : 'swarmOut.home.done.noMatchYet') : pipes ? 'swarmOut.home.done.noPipes' : 'swarmOut.home.done.none')}</p>}
        {found.length === 0 && !known && !searching && <p className="sh-none">{t('swarmOut.home.done.unknown')}</p>}
        {found.length > 0 && !recent.length && !listed.length && <p className="sh-none">{t('swarmOut.board.emptyRecent')}</p>}
        {left > 0 && <div className="sh-earlier"><Go down onClick={more} data-testid="sh-earlier">{t('swarmOut.home.done.earlier', { count: left })}</Go></div>}
      </div>
    </section>
  );
}
