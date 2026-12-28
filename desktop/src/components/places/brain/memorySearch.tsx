/**
 * memorySearch — what the search of MemoryView finds: the entries every reply carries (their
 * whole text is here already), then the archives (GET /eval/archive-search, both files').
 * An archive's hit opens in place on what was found, with its file beside the page.
 *
 * @exports MemorySearch
 */
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { classifyLoadError } from '../../../services/api';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError } from '../../layout/OverlayState';
import { Act, Section } from '../../look';
import { Entry, Rows } from '../kit';
import { usePageCanvas } from '../PageCanvas';
import { useMore, type More } from './betterParts';
import { EntryList } from './memoryEntries';
import { EntryText, Inline } from './memoryEntryText';
import { baseName, contextFile, matches, type ArchiveHit, type BrainEntry } from './memoryData';

/** `typed`: what is in the field; `words`: what the archives are asked, once typing stopped.
 *  `reading`, `unread`: entries still being read, or that could not be (the page says so): what
 *  was not searched is never "nothing". */
export function MemorySearch({ entries, reading, unread, typed, words, waiting, more }: {
  entries: BrainEntry[]; reading: boolean; unread: boolean; typed: string; words: string; waiting: boolean; more: More;
}) {
  const { t } = useTranslation();
  const { file, open } = usePageCanvas();
  const mem = useQuery({ ...overlayQuery.brainArchiveSearch<{ results: ArchiveHit[]; error?: string }>('memory', words), enabled: !!words });
  const evo = useQuery({ ...overlayQuery.brainArchiveSearch<{ results: ArchiveHit[]; error?: string }>('evolution', words), enabled: !!words });
  const main = entries.filter((e) => matches(e, typed));
  // while the typing goes on, what the archives hold belongs to the words before
  const hits = useMemo(() => (waiting ? [] : [...(mem.data?.results ?? []), ...(evo.data?.results ?? [])]), [waiting, mem.data, evo.data]);
  const pending = reading || waiting || mem.isFetching || evo.isFetching;
  const failed = !waiting && [mem, evo].some((q) => q.isError || q.data?.error);
  const found = main.length + hits.length;
  useMore(more, useMemo(() => [...new Set(hits.map((h) => h.shard))].map(contextFile), [hits]));
  return (
    <section data-testid="memory-found" aria-busy={pending}>
      {main.length > 0 && <Rows><EntryList all entries={main} words={typed} /></Rows>}
      {hits.length > 0 && <Section title={t('ui.MemoryView.inArchives')} icon="inventory_2" hue={5} count={hits.length} />}
      {hits.length > 0 && <Rows>{hits.map((h, i) => (
        <Entry key={`${h.shard}:${i}`} testid="memory-archive-hit" title={<Inline text={h.title || h.snippet} words={typed} />} side={baseName(h.shard)}>
          <EntryText text={h.snippet} words={typed} />
          <div className="bv-foot">
            <Act small icon="description" aria-pressed={file?.path === `.context/${h.shard}`} onClick={() => open(contextFile(h.shard))} data-testid="memory-archive-file">{h.shard}</Act>
          </div>
        </Entry>
      ))}</Rows>}
      {failed && <OverlayError className="my-4" testid="memory-search-error" message={classifyLoadError(mem.error ?? evo.error, t('ui.MemoryView.theSearch'))}
        onRetry={() => { void mem.refetch(); void evo.refetch(); }} />}
      <p role="status" className="bv-none" data-testid="memory-found-status">
        {pending ? t('ui.MemoryView.searching') : found ? <span className="sr-only">{t('ui.MemoryView.found', { count: found, query: typed })}</span>
          : failed || unread ? '' : t('ui.MemoryView.noMatches', { query: typed })}
      </p>
    </section>
  );
}
