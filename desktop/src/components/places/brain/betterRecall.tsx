/**
 * betterRecall — when knowledge is needed, is it found: the share of chats whose first
 * look-up brought something back against last week, the three moments something is looked up,
 * and how much there is to find in each place (each leads there). Under BetterView's quiet
 * line. A place that could not be read is a dash, never 0.
 *
 * @exports BetterRecall
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { classifyLoadError } from '../../../services/api';
import type { OverlayId } from '../../layout/overlayIds';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { Split } from './betterParts';
import { LEGS, type RecallKnowledge } from './betterRecallData';

const pctOf = (a: number, b: number) => (b > 0 ? Math.round((a / b) * 100) : 0);
const NONE = { runs: 0, hits: 0, prev_runs: 0, prev_hits: 0 };

export function BetterRecall({ onOpen }: { onOpen: (id: OverlayId) => void }) {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.recallKnowledge<RecallKnowledge>());
  if (!q.data) {
    return q.isError
      ? <OverlayError testid="better-recall-error" message={classifyLoadError(q.error, t('ui.BetterView.theRecall'))} onRetry={() => { void q.refetch(); }} />
      : <OverlayLoading testid="better-recall-loading" />;
  }
  const { contexts, stores: s } = q.data;
  const first = contexts.session_prompt ?? NONE;
  const places: Array<{ key: string; name: string; value: string | null; to?: OverlayId }> = [
    { key: 'projects', name: s.projects ? t('ui.BetterView.storeProjects', { count: s.projects.brains }) : t('ui.BetterView.storeProjectsName'), value: s.projects && t('ui.BetterView.entries', { count: s.projects.entries }), to: 'brain-hub' },
    { key: 'general', name: t('ui.BetterView.storeGeneral'), value: s.general && t('ui.BetterView.files', { count: s.general.files }), to: 'library' },
    { key: 'sessions', name: t('ui.BetterView.storeSessions'), value: s.sessions != null ? t('ui.BetterView.chats', { count: s.sessions }) : null, to: 'history' },
    { key: 'archives', name: t('ui.BetterView.storeArchives'), value: s.archives && `${t('ui.BetterView.files', { count: s.archives.files })} · ${t('ui.BetterView.entries', { count: s.archives.entries })}`, to: 'context' },
  ];
  return (
    <div data-testid="better-recall">
      {first.runs > 0 ? (
        <p className="bv-lead" data-testid="better-recall-first"><b>{pctOf(first.hits, first.runs)}%</b> {t('ui.BetterView.firstHit')}
          <small>{t('ui.BetterView.firstHitOf', { hits: first.hits, runs: first.runs })}{first.prev_runs > 0 && ` · ${t('ui.BetterView.lastWeek', { pct: pctOf(first.prev_hits, first.prev_runs) })}`}</small></p>
      ) : <p className="bv-none" data-testid="better-recall-none">{t('ui.BetterView.noRecall')}</p>}
      <h4 className="bv-label">{t('ui.BetterView.legs')}</h4>
      {LEGS.map((leg) => {
        const w = contexts[leg] ?? NONE;
        return (
          <div key={leg} className="bv-row" data-testid={`better-leg-${leg}`}>
            <span>{t(`ui.BetterView.leg_${leg}`)}<small>{t(`ui.BetterView.legW_${leg}`)}</small></span>
            <Split thin of={w.runs} parts={[{ key: 'hits', size: w.hits, tint: 'var(--color-zone-cognitive)' }]} />
            <b>{w.hits} / {w.runs}</b>
          </div>
        );
      })}
      <h4 className="bv-label">{t('ui.BetterView.stores')}</h4>
      {places.map((p) => (
        <button key={p.key} type="button" className="pl-file" onClick={() => p.to && onOpen(p.to)} data-testid={`better-store-${p.key}`}>
          <span>{p.name}</span><small>{p.value ?? '—'}</small></button>
      ))}
    </div>
  );
}
