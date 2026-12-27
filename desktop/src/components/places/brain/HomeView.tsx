/**
 * HomeView — the overview the Brain page opens on: the search over everything, the honeycomb,
 * and under it what the person corrected and what was decided this week.
 *
 * The fixed cells and the new one are drawn at once, the Brains when they come; the last answer
 * stays while it is read again.
 *
 * @exports HomeView
 */
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import type { BrainHit } from '../../../services/ddd';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { usePageFileOrder } from '../PageCanvas';
import { PlacePage, PlaceSearch } from '../kit';
import type { BrainRow, ViewKey } from './brainRows';
import { CellList } from './BrainList';
import { docsOf, KnowledgeEntries } from './KnowledgeEntry';
import { Honeycomb, type OwnCell } from './Honeycomb';
import { SearchBrains, searching } from './SearchBrains';

export function HomeView({ rows, own, facts, loading, error, onRetry, words, onWords, at, onOpen }: {
  rows: BrainRow[]; own: OwnCell[];
  /** how much there is, in words */
  facts: string;
  loading: boolean; error: string | null; onRetry: () => void;
  words: string; onWords: (w: string) => void;
  at?: ViewKey; onOpen: (key: ViewKey) => void;
}) {
  const { t } = useTranslation();
  return (
    <PlacePage width="text" testid="brain-home">
      <h2 className="sr-only" tabIndex={-1} data-testid="place-title">{t('ui.BrainPage.title')}</h2>
      <PlaceSearch big value={words} onChange={onWords} label={t('ui.BrainPage.searchAll')} testid="brain-search" />
      {searching(words) ? <SearchBrains words={words} /> : (
        <>
          {error && <OverlayError compact testid="brains-error" className="mb-4" message={t('ui.BrainPage.brainsFailed', { error })} onRetry={onRetry} />}
          <Honeycomb rows={rows} own={own} at={at} onOpen={onOpen} />
          <CellList rows={rows} own={own} onOpen={onOpen} />
          <p className="br-key" data-testid="brain-facts">
            {loading ? t('ui.BrainPage.brainsLoading') : <>{facts}{rows.length > 0 && <span className="br-deeper"> {t('ui.BrainPage.deeper')}</span>}{rows.some((r) => r.mark) && ` ${t('ui.BrainPage.dotMeans')}`}</>}
          </p>
          <ThisWeek />
        </>
      )}
    </PlacePage>
  );
}

function ThisWeek() {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.brainRecent());
  const { data } = q;
  usePageFileOrder(useMemo(() => docsOf([...(data?.corrections ?? []), ...(data?.decisions ?? [])]), [data]));
  if (!data) {
    return q.isError ? <OverlayError testid="brain-recent-error" message={t('ui.BrainPage.recentFailed')} onRetry={() => { void q.refetch(); }} />
      : <OverlayLoading testid="brain-recent-loading" />;
  }
  const part = (title: string, none: string, hits: BrainHit[], testid: string) => (
    <section>
      <h3 className="pl-zone" data-first>{title}</h3>
      {hits.length ? <KnowledgeEntries hits={hits} testid={testid} /> : <p className="pl-quiet" data-testid={`${testid}-none`}>{none}</p>}
    </section>
  );
  return (
    <div className="br-week">
      {part(t('ui.BrainPage.corrected'), t('ui.BrainPage.correctedNone'), data.corrections, 'brain-corrected')}
      {part(t('ui.BrainPage.decided'), t('ui.BrainPage.decidedNone'), data.decisions, 'brain-decided')}
    </div>
  );
}
