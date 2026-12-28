/**
 * HomeView — the overview the Brain page opens on: the search over everything, the honeycomb on
 * its surface with what its colours mean, a row for each Brain with something unfinished, then
 * what the person corrected and what was decided this week.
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
import { Section, Tile, type Hue } from '../../look';
import { usePageFileOrder } from '../PageCanvas';
import { PlacePage, PlaceSearch } from '../kit';
import type { BrainRow, ViewKey } from './brainRows';
import { CellList } from './BrainList';
import { docsOf, KnowledgeEntries } from './KnowledgeEntry';
import { Honeycomb, type OwnCell } from './Honeycomb';
import { SearchBrains, searching } from './SearchBrains';

/** The steps of a cell's colour (brainRows `depthOf`). */
const DEPTHS = [0, 1, 2, 3, 4];

export function HomeView({ rows, own, facts, loading, error, onRetry, words, onWords, at, onOpen }: {
  rows: BrainRow[]; own: OwnCell[];
  /** how much there is, in words */
  facts: string;
  loading: boolean; error: string | null; onRetry: () => void;
  words: string; onWords: (w: string) => void;
  at?: ViewKey; onOpen: (key: ViewKey) => void;
}) {
  const { t } = useTranslation();
  const unfinished = rows.filter((r) => r.mark);
  return (
    <PlacePage width="text" testid="brain-home">
      <h2 className="sr-only" tabIndex={-1} data-testid="place-title">{t('ui.BrainPage.title')}</h2>
      <PlaceSearch big value={words} onChange={onWords} label={t('ui.BrainPage.searchAll')} testid="brain-search" />
      {searching(words) ? <SearchBrains words={words} /> : (
        <>
          {error && <OverlayError compact testid="brains-error" className="mb-4" message={t('ui.BrainPage.brainsFailed', { error })} onRetry={onRetry} />}
          <section className="lk-focus br-hive" data-hue={1}>
            <Honeycomb rows={rows} own={own} at={at} onOpen={onOpen} />
            <CellList rows={rows} own={own} onOpen={onOpen} />
            <div className="br-key" data-testid="brain-facts">
              <span>{loading ? t('ui.BrainPage.brainsLoading') : facts}</span>
              {rows.length > 0 && (
                <span className="br-ramp">{t('ui.BrainPage.share')} {t('ui.BrainPage.shareLess')}
                  <span aria-hidden>{DEPTHS.map((d) => <i key={d} data-tone={`depth-${d}`} />)}</span>{t('ui.BrainPage.shareMore')}</span>
              )}
              {unfinished.length > 0 && <span className="br-dot"><i aria-hidden />{t('ui.BrainPage.dotMeans')}</span>}
            </div>
          </section>
          {unfinished.length > 0 && (
            <div className="br-unfinished" role="group" aria-label={t('ui.BrainPage.dotMeans')} data-testid="brain-unfinished">
              {unfinished.map((r) => <Tile key={r.key} icon="warning" hue="soon" label={<><b>{r.name}</b> {r.mark}</>} onClick={() => onOpen(r.key)} data-testid={`unfinished-${r.key}`} />)}
            </div>
          )}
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
  const part = (icon: string, hue: Hue, title: string, none: string, hits: BrainHit[], testid: string) => (
    <section>
      <Section icon={icon} hue={hue} title={title} />
      {hits.length ? <KnowledgeEntries card hits={hits} testid={testid} /> : <p className="pl-quiet" data-testid={`${testid}-none`}>{none}</p>}
    </section>
  );
  return (
    <div className="lk-half br-week">
      {part('school', 3, t('ui.BrainPage.corrected'), t('ui.BrainPage.correctedNone'), data.corrections, 'brain-corrected')}
      {part('gavel', 0, t('ui.BrainPage.decided'), t('ui.BrainPage.decidedNone'), data.decisions, 'brain-decided')}
    </div>
  );
}
