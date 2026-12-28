/**
 * BetterView — is it getting better, a view of the Brain page
 * (docs/design/2026-12-27-places.md): how many conversations needed no correction and whether
 * that got better or worse, its weeks, three numbers, all in the page's one tinted card
 * (betterLevel); then how much of what was written down is useful, place by place
 * (betterUseful). Outcomes only, never how much is stored.
 *
 * Behind the tiles at the end, one list at a time: what was learned (betterLearned), what Swarm is
 * fixing (betterFixes), where mistakes come from (betterCauses), the checks and the cost
 * (betterChecks), whether a search finds something (betterRecall), how it works (betterHow).
 *
 * @exports BetterView, BetterViewProps
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { classifyLoadError } from '../../../services/api';
import type { HealthWindow } from '../../../services/ingestion';
import type { DispatchPrompt } from '../../layout/overlayRegistry';
import type { OverlayId } from '../../layout/overlayIds';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { PlacePage, Quiet, type QuietGroup } from '../kit';
import './views.css';
import { BetterCauses } from './betterCauses';
import { BetterChecks, BetterCost, usd } from './betterChecks';
import { BetterFixes, useFixes } from './betterFixes';
import { BetterHow } from './betterHow';
import { BetterLearned } from './betterLearned';
import { LevelCard } from './betterLevel';
import { BetterRecall } from './betterRecall';
import { BetterUseful } from './betterUseful';

/** `onDispatch`, `close`: something stuck is handed over in a chat, and the page gives way to
 *  it. `onOpen`: another page of the app (where knowledge is kept leads there). */
export interface BetterViewProps { onDispatch: DispatchPrompt; close: () => void; onOpen: (id: OverlayId) => void }

export function BetterView({ onDispatch, close, onOpen }: BetterViewProps) {
  const { t } = useTranslation();
  const [window, setWindow] = useState<HealthWindow>('7d');
  const level = useQuery(overlayQuery.cognitionLevel());
  // a check that runs is asked for until it is done
  const health = useQuery({ ...overlayQuery.cognitionHealth(window), refetchInterval: (q) => (q.state.data?.running ? 5000 : false) });
  const learned = useQuery(overlayQuery.learned('7d'));
  const fixes = useFixes(health, learned);

  const h = health.data;
  const measured = h?.checks.filter((c) => c.status !== 'no_data') ?? [];
  const n = learned.data ? learned.data.totals.new + learned.data.totals.adds : undefined;
  const unread = health.isError ? <OverlayError compact message={t('cogHealth.loadFailed')} onRetry={() => { void health.refetch(); }} /> : <OverlayLoading />;
  const quiet: QuietGroup[] = [
    // 0 this week is no reason to hide the 30 days
    { key: 'learned', icon: 'school', hue: 3, label: t('ui.BetterView.learned'), count: n || undefined, body: () => <BetterLearned /> },
    // not counted until all of it was read: what is not known yet, or could not be, is no "nothing"
    { key: 'fixes', icon: 'build', label: t('ui.BetterView.fixes'), count: fixes.count, body: () => <BetterFixes fixes={fixes} onDispatch={onDispatch} close={close} /> },
    ...(level.data ? [{ key: 'causes', icon: 'troubleshoot', hue: 'error' as const, label: t('ui.BetterView.causes'), body: () => <BetterCauses audit={level.data.audit} /> }] : []),
    // there while the other days are read, without a number: an open list does not jump away
    { key: 'checks', icon: 'checklist', hue: 1, label: t(!h ? 'ui.BetterView.checksName' : h.checks.length ? 'ui.BetterView.checks' : 'ui.BetterView.checksNone'),
      count: h?.checks.length ? `${measured.filter((c) => c.status === 'pass').length} / ${measured.length}` : undefined,
      body: () => (h ? <BetterChecks checks={h.checks} /> : unread) },
    { key: 'cost', icon: 'payments', label: t(h ? `ui.BetterView.cost${window}` : 'ui.BetterView.costName'), count: h && usd(h.cost.cdfUsd), body: () => (h ? <BetterCost data={h} /> : unread) },
    { key: 'recall', icon: 'search', hue: 0, label: t('ui.BetterView.recall'), body: () => <BetterRecall onOpen={onOpen} /> },
    { key: 'how', icon: 'help', label: t('ui.BetterView.how'), body: () => <BetterHow /> },
  ];
  return (
    <PlacePage testid="better-view" width="text">
      <div className="bv-page">
        <LevelCard data={level.data}>
          {level.isError
            ? <OverlayError testid="better-level-error" retryTestid="better-level-retry" message={classifyLoadError(level.error, t('ui.BetterView.theLevel'), t('ui.BetterView.levelError'))} onRetry={() => { void level.refetch(); }} />
            : <OverlayLoading testid="better-level-loading" />}
        </LevelCard>
        <BetterUseful q={health} window={window} onWindow={setWindow} />
        <Quiet testid="better-quiet" title={t('ui.BrainPage.seeMore')} groups={quiet} />
      </div>
    </PlacePage>
  );
}
