/**
 * MemoryView — what every reply carries, a view of the Brain page
 * (docs/design/2026-12-27-places.md): the entries themselves, to be read. What the person
 * corrected is the page's one tinted card; below it, side by side, what was concluded across
 * chats and the person's own rules. Each opens in place, with where it is written and "This is
 * not right" (Withdraw).
 *
 * The search goes through the entries' whole text and the archives (memorySearch). Behind the
 * tiles at the end: the files and their size (memoryFiles), the archives, how a reply is put
 * together (memoryHow). A prompt over its budget is said above the entries, because nothing
 * is cut and only shortening a file helps. Rules waiting for approval are Needs You's.
 *
 * @exports MemoryView
 */
import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { classifyLoadError } from '../../../services/api';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { Act, Section, type Hue } from '../../look';
import { StopLine } from '../../bots/kit';
import { PlaceHead, PlacePage, PlaceSearch, Quiet, type QuietGroup } from '../kit';
import { usePageCanvas } from '../PageCanvas';
import { Choice, useListed, useWords } from './betterParts';
import { EntriesMore, EntryList, useLeft } from './memoryEntries';
import { MemoryArchives, MemoryFiles } from './memoryFiles';
import { MemoryHow } from './memoryHow';
import { MemorySearch } from './memorySearch';
import {
  GROUPS, SOURCES, contextFile, groupOf, k1, typeKey, withSource,
  type ArchiveList, type BrainEntry, type ContextLite, type EntryGraph, type Group, type Source,
} from './memoryData';

const NO_FILES: never[] = [];
const LOOK: Record<Group, { icon: string; hue: Hue }> = {
  corrections: { icon: 'school', hue: 3 }, judgments: { icon: 'lightbulb', hue: 0 }, rules: { icon: 'rule', hue: 2 },
};
const WEEK_MS = 7 * 24 * 3600 * 1000;
/** The order of the filter: corrections, then the seven types, then the rest. */
const TYPE_ORDER = ['correction', 'class', 'principle', 'decision', 'model', 'guideline', 'pitfall', 'process', 'competence'];

function useEntries() {
  const evolution = useQuery(overlayQuery.brainEntries<EntryGraph>('evolution'));
  const memory = useQuery(overlayQuery.brainEntries<EntryGraph>('memory'));
  const rules = useQuery(overlayQuery.brainEntries<EntryGraph>('rules'));
  const q: Record<Source, typeof memory> = { evolution, memory, rules };
  const entries = useMemo(() => [...withSource('evolution', evolution.data), ...withSource('memory', memory.data), ...withSource('rules', rules.data)]
    .sort((a, b) => (b.date ?? '').localeCompare(a.date ?? '')), [evolution.data, memory.data, rules.data]);
  return { q, entries };
}

export function MemoryView() {
  const { t } = useTranslation();
  const { open } = usePageCanvas();
  const { q, entries } = useEntries();
  const lite = useQuery(overlayQuery.contextLite<ContextLite>());
  const memArchives = useQuery(overlayQuery.brainArchives<ArchiveList>('memory'));
  const evoArchives = useQuery(overlayQuery.brainArchives<ArchiveList>('evolution'));
  const { typed, setTyped, words, waiting } = useWords();
  const [picked, setPicked] = useState('all');
  const more = useListed(NO_FILES);

  const pending = SOURCES.some((s) => q[s].isPending);
  const failed = SOURCES.filter((s) => q[s].isError && !q[s].data);
  const counts = useMemo(() => {
    const n = new Map<string, number>();
    for (const e of entries) n.set(e.type, (n.get(e.type) ?? 0) + 1);
    return n;
  }, [entries]);
  // a type whose last entry left takes its filter with it
  const type = picked === 'all' || counts.has(picked) ? picked : 'all';
  const of = (g: Group) => entries.filter((e) => groupOf(e) === g);
  const zones = GROUPS.map((g) => [g, of(g).filter((e) => type === 'all' || e.type === type)] as const).filter(([, list]) => list.length > 0);
  const week = entries.filter((e) => e.date && Date.now() - new Date(`${e.date}T00:00:00`).getTime() < WEEK_MS).length;
  const shards = [memArchives, evoArchives];
  const archives = shards.flatMap((a) => a.data?.files ?? []);
  // one that could not be read is no "0": the line stays, and says so once opened
  const archivesUnread = shards.some((a) => a.isError && !a.data);
  const block = lite.data?.token_block;
  const over = block?.over_budget ? [...block.per_file].filter((f) => f.tokens > 0).sort((a, b) => b.tokens - a.tokens).slice(0, 2) : [];

  const typeName = (k: string) => t(`ui.MemoryView.type_${typeKey(k)}`, { defaultValue: k });
  const kinds = [{ key: 'all', label: t('ui.MemoryView.all') },
    ...[...counts].sort(([a], [b]) => rank(a) - rank(b)).map(([k, n]) => ({ key: k, label: typeName(k), n }))];
  const quiet: QuietGroup[] = [
    { key: 'files', icon: 'description', label: t('ui.MemoryView.files'), count: block?.per_file.length, body: () => <MemoryFiles lite={lite} more={more} /> },
    { key: 'archives', icon: 'inventory_2', label: t('ui.MemoryView.archives'), count: archivesUnread ? undefined : archives.length, body: () => <MemoryArchives files={archives} unread={shards.filter((a) => a.isError && !a.data)} more={more} /> },
    { key: 'how', icon: 'layers', label: t('ui.MemoryView.how'), body: () => <MemoryHow /> },
  ];

  return (
    <PlacePage testid="memory-view">
      <div className="bv-page">
      <PlaceHead
        title={pending || failed.length ? t('ui.MemoryView.name') : entries.length ? t('ui.MemoryView.title', { count: entries.length }) : t('ui.MemoryView.titleNone')}
        sub={!pending && !failed.length && entries.length > 0 && [
          ...GROUPS.map((g) => [g, of(g).length] as const).filter(([, n]) => n > 0).map(([g, n]) => t(`ui.MemoryView.sub_${g}`, { count: n })),
          ...(week ? [t('ui.MemoryView.week', { count: week })] : [])].join(' · ')}>
        <PlaceSearch value={typed} onChange={setTyped} testid="memory-search"
          label={archives.length ? t('ui.MemoryView.searchArchives', { count: archives.length }) : t('ui.MemoryView.search')} />
      </PlaceHead>

      {over.length > 0 && block && (
        <StopLine testid="memory-over">
          <b className="font-semibold">{t('ui.MemoryView.over', { amount: k1(block.total_tokens - block.budget) })}</b>{' '}
          {t('ui.MemoryView.overWhy', { files: over.map((f) => `${f.name} ${k1(f.tokens)}`).join(', ') })}
          <span className="lk-acts mt-2">{over.map((f, i) => (
            <Act key={f.name} small icon="description" onClick={() => open(contextFile(f.name))} data-testid={i ? 'memory-over-next' : 'memory-over-action'}>{t('ui.MemoryView.openFile', { name: f.name })}</Act>))}</span>
        </StopLine>
      )}
      {failed.length > 0 && (
        <OverlayError testid="memory-error" retryTestid="memory-retry" className="mb-6"
          message={classifyLoadError(q[failed[0]].error, t('ui.MemoryView.theEntries'), t('ui.MemoryView.loadError'))}
          onRetry={() => { failed.forEach((s) => { void q[s].refetch(); }); }} />
      )}

      {typed.trim() ? <MemorySearch entries={entries} reading={pending} unread={failed.length > 0} typed={typed.trim()} words={words} waiting={waiting} more={more} /> : (
        <>
          {counts.size > 1 && <Choice value={type} onChange={setPicked} label={t('ui.MemoryView.kinds')} testid="memory-type" items={kinds} />}
          {pending && <OverlayLoading testid="memory-loading" />}
          {zones.filter(([g]) => g === 'corrections').map(([g, list]) => <Zone key={`${g}:${type}`} group={g} entries={list} />)}
          <div className="lk-half bv-below">{zones.filter(([g]) => g !== 'corrections').map(([g, list]) => <Zone key={`${g}:${type}`} group={g} entries={list} />)}</div>
          {!pending && !failed.length && entries.length === 0 && <p className="lk-card bv-none bv-pad" data-testid="memory-none">{t('ui.MemoryView.none')}</p>}
        </>
      )}
      <Quiet testid="memory-quiet" title={t('ui.BrainPage.seeMore')} groups={quiet} />
      </div>
    </PlacePage>
  );
}

const rank = (k: string) => (TYPE_ORDER.indexOf(k) + 1) || (k === 'rule' ? 99 : 50);

function Zone({ group, entries }: { group: Group; entries: BrainEntry[] }) {
  const { t } = useTranslation();
  const [whole, setWhole] = useState(false);
  const count = useLeft(entries).length;
  const { icon, hue } = LOOK[group];
  return (
    <section data-testid={`memory-zone-${group}`}>
      <Section title={t(`ui.MemoryView.zone_${group}`)} icon={icon} hue={hue} count={count} />
      <div className={group === 'corrections' ? 'lk-focus bv-first' : 'lk-card bv-first'} data-hue={group === 'corrections' ? hue : undefined}>
        <EntryList entries={entries} all={whole} plain={group === 'corrections' ? 'correction' : group === 'rules' ? 'rule' : undefined} />
        <EntriesMore count={count} whole={whole} onWhole={setWhole} />
      </div>
    </section>
  );
}
