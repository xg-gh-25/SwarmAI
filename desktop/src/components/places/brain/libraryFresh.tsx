/**
 * libraryFresh — what is new in the library this week: how many files against last week and
 * who wrote them, as one bar, with the choice of whose to list (what Swarm distilled, what
 * chats wrote); then the files day by day, two beside each other. A file Swarm distilled into
 * says how many entries it got. What scheduled jobs wrote is part of the total and a list of
 * its own, only once asked for.
 *
 * @exports LibraryFresh, LibraryJobs, fileOf, FreshSource
 */
import { useMemo } from 'react';
import type { UseQueryResult } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { pad, readableName, type DayGroup, type RecentItem, type RecentSource } from '../../layout/libraryRecent';
import { Act, Section, type Hue } from '../../look';
import { FileRow } from '../kit';
import { usePageCanvas } from '../PageCanvas';
import type { PageFile } from '../pageFiles';
import { Choice, Legend, Split, useMore, type More } from './betterParts';
import type { HealthReport, RecentFeed } from './libraryData';

export type FreshSource = 'all' | 'cdf' | 'chat';
const ICON: Record<RecentSource, string> = { cdf: 'auto_stories', chat: 'description', job: 'schedule' };
const HUE: Record<RecentSource, Hue> = { cdf: 1, chat: 0, job: 5 };
const WEEK_MS = 7 * 24 * 3600 * 1000;

const titleOf = (it: RecentItem) => it.title || readableName(it.path);
export const fileOf = (it: RecentItem): PageFile => ({ path: it.path, title: titleOf(it) });
const clock = (it: RecentItem) => { const d = new Date(it.mtime * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };

export function LibraryFresh({ recent, counts, days, earlier, onEarlier, picked, onPick, archived }: {
  recent: UseQueryResult<RecentFeed>; counts: Record<RecentSource, number>;
  days: DayGroup[]; earlier: DayGroup[]; onEarlier: () => void;
  picked: FreshSource; onPick: (s: FreshSource) => void; archived: HealthReport['auto_archived'];
}) {
  const { t } = useTranslation();
  const feed = recent.data;
  if (!feed) {
    return recent.isError
      ? <OverlayError testid="library-recent-error" retryTestid="library-recent-retry" message={t('ui.LibraryView.recentFailed')} onRetry={() => { void recent.refetch(); }} />
      : <OverlayLoading testid="library-recent-loading" />;
  }
  const total = feed.this_week ?? feed.count;
  // of what this list is about: the source chosen, never the scheduled jobs' files
  const own = picked === 'all' ? counts.cdf + counts.chat : counts[picked];
  const listed = days.reduce((n, g) => n + g.items.length, 0);
  const folded = earlier.reduce((n, g) => n + g.items.length, 0);
  const kinds = (['cdf', 'chat'] as const).filter((s) => counts[s] > 0);
  const parts = (['cdf', 'chat', 'job'] as const).filter((s) => counts[s] > 0)
    .map((s) => ({ key: s, size: counts[s], value: counts[s].toLocaleString(), hue: HUE[s], label: t(s === 'job' ? 'ui.LibraryView.jobs' : `ui.LibraryView.source_${s}`) }));
  const tidied = archived && archived.count > 0 && Date.now() - archived.at * 1000 < WEEK_MS ? archived.count : 0;
  return (
    <section data-testid="library-fresh">
      <div className="lk-focus" data-hue={0}>
        <div className="bv-week">
          <div data-testid="library-week">
            <h3>{total ? t('ui.LibraryView.week', { count: total, n: total.toLocaleString() }) : t('ui.LibraryView.nothingNew')}</h3>
            {feed.last_week != null && <p className="pl-quiet">{t('ui.LibraryView.lastWeek', { n: feed.last_week.toLocaleString() })}</p>}
          </div>
          {kinds.length > 1 && (
            <Choice<FreshSource> value={picked} onChange={onPick} label={t('ui.LibraryView.bySource')} testid="library-source"
              items={[{ key: 'all', label: t('ui.LibraryView.all') }, ...kinds.map((s) => ({ key: s, label: t(`ui.LibraryView.source_${s}`), n: counts[s] }))]} />
          )}
        </div>
        {parts.length > 0 && <><Split parts={parts} testid="library-week-bar" /><Legend parts={parts} testid="library-week-by" /></>}
      </div>
      {total > 0 && days.length === 0 && <p className="bv-none bv-below" data-testid="library-recent-none">{counts.job === total ? t('ui.LibraryView.onlyJobs') : t('ui.LibraryView.noneListed')}</p>}
      {days.map((g) => (
        <section key={g.key} className="bv-day" data-testid={`library-day-${g.key}`}>
          <Section title={g.label} count={g.items.length} />
          <div className="lk-card"><div className="lk-rows bv-two">{g.items.map((it) => <Row key={it.path} it={it} />)}</div></div>
        </section>
      ))}
      {(folded > 0 || tidied > 0) && (
        <div className="lk-acts bv-after">
          {folded > 0 && <Act icon="expand_more" onClick={onEarlier} data-testid="library-recent-more">
            {t('ui.LibraryView.earlier', { count: earlier.length, files: t('ui.LibraryView.files', { count: folded }) })}</Act>}
          {tidied > 0 && <span className="pl-quiet" data-testid="library-auto-archived">{t('ui.LibraryView.autoArchived', { count: tidied })}</span>}
        </div>
      )}
      {own > listed && listed > 0 && folded === 0 && (
        <p className="bv-none" data-testid="library-recent-capped">{t('ui.LibraryView.capped', { shown: listed, total: own.toLocaleString() })}</p>
      )}
    </section>
  );
}

function Row({ it, day }: { it: RecentItem; day?: boolean }) {
  const { t } = useTranslation();
  const { file, open } = usePageCanvas();
  const at = new Date(it.mtime * 1000);
  const units = it.source === 'cdf' ? it.cdf_units ?? 0 : 0;
  return (
    <FileRow testid="library-recent-item" icon={ICON[it.source]} hue={HUE[it.source]} hint={it.path} open={file?.path === it.path} onOpen={() => open(fileOf(it))}
      title={titleOf(it)}
      side={[t(`ui.LibraryView.by_${it.source}`), units > 0 && t('ui.LibraryView.units', { count: units }),
        it.category === '(root)' ? 'Knowledge' : it.category, `${day ? `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ` : ''}${clock(it)}`].filter(Boolean).join(' · ')} />
  );
}

export function LibraryJobs({ items, total, more }: { items: RecentItem[]; total: number; more: More }) {
  const { t } = useTranslation();
  useMore(more, useMemo(() => items.map(fileOf), [items]));
  return (
    <div data-testid="library-jobs">
      <div className="bv-two">{items.map((it) => <Row key={it.path} it={it} day />)}</div>
      {total > items.length && <p className="bv-none bv-pad">{t('ui.LibraryView.capped', { shown: items.length, total: total.toLocaleString() })}</p>}
    </div>
  );
}
