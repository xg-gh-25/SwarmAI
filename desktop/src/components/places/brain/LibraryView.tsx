/**
 * LibraryView — the library, a view of the Brain page (docs/design/2026-12-27-places.md):
 * Swarm's own notes and documents (`Knowledge/`) and the folders the person added, which are
 * read where they are. The search comes first and finds what a chat would find (librarySearch);
 * then how much is new this week and who wrote it, and the files day by day (libraryFresh).
 * Behind the tiles at the end: what scheduled jobs wrote, everything by topic (libraryTopics), the added folders
 * (libraryMounts), how the library is used (libraryHow).
 *
 * @exports LibraryView
 */
import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { overlayQuery } from '../../layout/overlayQueries';
import { groupByDay, sourceCounts, sourceOf } from '../../layout/libraryRecent';
import { PlacePage, PlaceSearch, Quiet, type QuietGroup } from '../kit';
import type { PageFile } from '../pageFiles';
import { useListed, useWords } from './betterParts';
import { LibraryFresh, LibraryJobs, fileOf, type FreshSource } from './libraryFresh';
import { LibraryHow } from './libraryHow';
import { LibraryMounts, mountPollMs, MOUNT_WATCH_MS } from './libraryMounts';
import { LibrarySearch } from './librarySearch';
import { LibraryTopics } from './libraryTopics';
import type { HealthReport, MountsList, NativeStore, RecentFeed } from './libraryData';

const NO_FILES: PageFile[] = [];
/** The days shown before "earlier" is asked for. */
const SHOWN_DAYS = 3;

export function LibraryView() {
  const { t } = useTranslation();
  const native = useQuery(overlayQuery.libraryNative<NativeStore>());
  const recent = useQuery(overlayQuery.libraryRecent<RecentFeed>());
  const health = useQuery(overlayQuery.libraryHealth<HealthReport>());
  // after a folder was added its files are read in the background: asked again until they are
  const [watchUntil, setWatchUntil] = useState(0);
  const mounts = useQuery({ ...overlayQuery.libraryMounts<MountsList>(), refetchInterval: (q) => mountPollMs(q.state.data, watchUntil, Date.now()) });
  const { typed, setTyped, words, waiting } = useWords(350);
  const [picked, setPicked] = useState<FreshSource>('all');
  const [allDays, setAllDays] = useState(false);

  const items = useMemo(() => (recent.data?.items ?? []).map((it) => ({ ...it, source: sourceOf(it.source) })), [recent.data]);
  const counts = useMemo(() => sourceCounts(recent.data), [recent.data]);
  // a source that has nothing any more takes its filter with it, for good
  if (picked !== 'all' && recent.data && !(counts[picked] > 0)) setPicked('all');
  const days = useMemo(() => groupByDay(items.filter((it) => it.source !== 'job' && (picked === 'all' || it.source === picked)),
    { today: t('ui.LibraryView.today'), yesterday: t('ui.LibraryView.yesterday') }), [items, picked, t]);
  const shown = allDays ? days : days.slice(0, SHOWN_DAYS);
  const jobs = useMemo(() => items.filter((it) => it.source === 'job'), [items]);

  const searching = typed.trim().length > 0;
  const listed = useMemo(() => (searching ? NO_FILES : (allDays ? days : days.slice(0, SHOWN_DAYS)).flatMap((d) => d.items.map(fileOf))), [searching, allDays, days]);
  const more = useListed(listed);

  const files = native.data?.categories.reduce((n, c) => n + c.file_count, 0);
  const quiet: QuietGroup[] = [
    { key: 'jobs', icon: 'schedule', label: t('ui.LibraryView.jobs'), count: recent.data ? counts.job : 0, body: () => <LibraryJobs items={jobs} total={counts.job} more={more} /> },
    { key: 'topics', icon: 'folder', hue: 0, label: t('ui.LibraryView.topics'), body: () => <LibraryTopics more={more} /> },
    // no folder yet is no reason to hide where one is added
    { key: 'mounts', icon: 'folder_shared', hue: 1, label: t('ui.LibraryView.mounts'), count: mounts.data?.count || undefined,
      body: () => <LibraryMounts mounts={mounts} onReading={() => setWatchUntil(Date.now() + MOUNT_WATCH_MS)} /> },
    { key: 'how', icon: 'help', label: t('ui.LibraryView.howLink'), body: () => <LibraryHow recent={recent.data} counts={counts} native={native.data} folders={mounts.data?.count} /> },
  ];
  return (
    <PlacePage testid="library-view" width="text">
      <div className="bv-page">
        <PlaceSearch big value={typed} onChange={setTyped} testid="library-search"
          label={files != null ? t('ui.LibraryView.searchIn', { count: files, n: files.toLocaleString() }) : t('ui.LibraryView.search')} />
        {searching ? <LibrarySearch typed={typed.trim()} words={words} waiting={waiting} more={more} /> : (
          <LibraryFresh recent={recent} counts={counts} days={shown} earlier={allDays ? [] : days.slice(SHOWN_DAYS)} onEarlier={() => setAllDays(true)}
            picked={picked} onPick={setPicked} archived={health.data?.auto_archived} />
        )}
        <Quiet testid="library-quiet" title={t('ui.BrainPage.seeMore')} groups={quiet} />
      </div>
    </PlacePage>
  );
}
