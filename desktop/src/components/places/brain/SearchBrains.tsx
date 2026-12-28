/**
 * SearchBrains — what was found for the words typed above it: whole entries, best first, of
 * everything Swarm knows, or of one Brain (`brain`). Asked once the person paused; what was
 * found before stays until the next answer is there. A store that could not be searched is
 * named, so "nothing" is never said for what was not read.
 *
 * @exports SearchBrains, searching
 */
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { usePageFileOrder } from '../PageCanvas';
import type { ViewKey } from './brainRows';
import { docsOf, KnowledgeEntries } from './KnowledgeEntry';
import { errorText } from './betterParts';

const PAUSE_MS = 350;
/** From two characters on: the search has no word of one, in any script. */
export const searching = (words: string) => words.trim().length > 1;
/** The most one answer holds (backend brain_find.MAX_HITS). */
const MAX = 40;

const STORE: Record<string, string> = { brain: 'ui.BrainPage.allBrains', memory: 'ui.BrainPage.storeMemory', corrections: 'ui.BrainPage.storeCorrections',
  library: 'ui.BrainPage.library', repository: 'ui.BrainPage.repositories', code: 'ui.BrainPage.codeGraph' };

export function SearchBrains({ words, brain, within }: { words: string; brain?: string; within?: ViewKey }) {
  const { t } = useTranslation();
  const [asked, setAsked] = useState('');
  useEffect(() => {
    const id = setTimeout(() => setAsked(words.trim()), PAUSE_MS);
    return () => clearTimeout(id);
  }, [words]);
  const q = useQuery({ ...overlayQuery.brainSearch(asked, brain), enabled: searching(asked), placeholderData: keepPreviousData });
  const hits = useMemo(() => q.data?.items ?? [], [q.data]);
  usePageFileOrder(useMemo(() => docsOf(hits), [hits]));
  const { data } = q;
  if (q.isError) return <OverlayError testid="brain-search-error" message={t('ui.BrainPage.searchFailed', { error: errorText(q.error) })} onRetry={() => { void q.refetch(); }} />;
  if (!data) return <OverlayLoading label={t('ui.BrainPage.searching')} testid="brain-searching" />;
  const busy = q.isPlaceholderData || asked !== words.trim();
  return (
    <section aria-busy={busy} data-testid="brain-found">
      <h3 className="br-found" role="status">{hits.length === 0 ? t('ui.BrainPage.foundNone', { words: data.query })
        : hits.length < MAX ? t('ui.BrainPage.found', { count: hits.length, words: data.query }) : t('ui.BrainPage.foundMost', { n: MAX, words: data.query })}</h3>
      {data.unread.length > 0 && (
        <OverlayError compact testid="brain-search-unread" onRetry={() => { void q.refetch(); }}
          message={t('ui.BrainPage.notSearched', { stores: data.unread.map((s) => t(STORE[s] ?? s)).join(t('ui.BrainPage.comma')) })} />
      )}
      <KnowledgeEntries card key={data.query} hits={hits} first={MAX} words={data.query} within={within} preview testid="brain-hits" />
    </section>
  );
}
