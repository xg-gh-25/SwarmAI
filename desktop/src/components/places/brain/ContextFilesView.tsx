/**
 * ContextFilesView — the files every reply carries, a view of the Brain page: how much they take
 * against the budget, then every file by whose it is, each opening beside the page. What is
 * written in them, entry by entry, is MemoryView.
 *
 * @exports ContextFilesView
 */
import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { overlayQuery } from '../../layout/overlayQueries';
import { PlaceHead, PlacePage } from '../kit';
import { useListed } from './betterParts';
import type { ContextLite } from './memoryData';
import { MemoryFiles, OverBudget } from './memoryFiles';

const NO_FILES: never[] = [];

/** `title`: its name and, while the list is folded, the way to another view (BrainList `Switch`). */
export function ContextFilesView({ title }: { title: ReactNode }) {
  const { t } = useTranslation();
  const lite = useQuery(overlayQuery.contextLite<ContextLite>());
  const more = useListed(NO_FILES);
  return (
    <PlacePage testid="context-files-view">
      <div className="bv-page">
        <PlaceHead title={title} sub={t('ui.BrainPage.contextFilesAbout')} />
        <OverBudget block={lite.data?.token_block} />
        <div className="lk-card bv-first"><MemoryFiles lite={lite} more={more} /></div>
      </div>
    </PlacePage>
  );
}
