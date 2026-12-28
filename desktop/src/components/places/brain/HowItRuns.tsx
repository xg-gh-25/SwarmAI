/**
 * HowItRuns — the Brain map (./BrainMap) with this Brain's numbers: its six parts, its Project
 * Agent, what it learned, and the runs under way on its loop. The runs are the very rows
 * Pipelines shows (`pipelineRows`, the same cached reads): a lane opens its run there, the Runs
 * title opens Pipelines on this Brain. A part opens where this page has it (`onPart`).
 *
 * @exports HowItRuns
 */
import { useMemo, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { BrainDetail, BrainEvalReport, ProjectAgent, SectionKey } from '../../../services/ddd';
import { StatusBadge } from '../../overlay';
import { openOverlayAt, openPipelinesFor } from '../../../utils/overlayTarget';
import { sectionCounts } from '../../layout/brainMapModel';
import { allRows, brainLanes } from '../../layout/pipelineRows';
import { overlayQuery } from '../../layout/overlayQueries';
import { useRuns } from '../../swarm-out/live';
import { BrainMap, type BrainMapProps, type BrainMapTarget, type MapTone } from './BrainMap';
import { healthLine } from './Evaluation';

/** undefined until this machine's runs are read (or could not be: then the Hives' alone). */
function useLanes(name: string) {
  const { data: analytics, isError } = useQuery(overlayQuery.pipelineAnalytics());
  const hive = useRuns(false);
  return useMemo(() => {
    if (!analytics && !isError) return undefined;
    const out = brainLanes(allRows(analytics?.byProject, hive.data?.runs, hive.data?.asks ?? []), name);
    return { lanes: out.lanes.map(({ key, place, title, waiting, progress }) => ({ key, place, title, waiting, progress })), more: out.more, total: out.total };
  }, [analytics, isError, hive.data, name]);
}

/** Status dots, from the same records as the numbers. */
function mapTones(detail: BrainDetail | null, week: number | null): BrainMapProps['tones'] {
  const base = (k: SectionKey): MapTone | undefined => {
    const s = detail?.sections.find((x) => x.key === k);
    if (!s?.members.length) return s?.completeNotBroken ? undefined : 'attention';     // empty may be complete
    return 'ok';
  };
  const pa = detail?.projectAgent;
  return { identity: base('identity'), knowledge: base('knowledge'), gates: base('gates'), capabilities: base('capabilities'),
    delivery: base('delivery'), refresher: base('refresher'),
    agent: pa === undefined ? undefined : pa === null ? 'attention' : pa.problems.length ? 'needs' : 'ok',
    reflect: week ? 'ok' : undefined };
}

function agentLine(pa: ProjectAgent | null | undefined, t: TFunction): string | undefined {
  if (pa === undefined) return undefined;
  if (pa === null) return t('ui.BrainPage.agentNotGenerated');
  return pa.problems.length ? t('ui.BrainPage.agentProblems') : t('ui.BrainPage.agentReady', { mode: pa.defaultMode ?? '--' });
}

export function HowItRuns({ name, detail, week, waits, ev, onPart }: {
  name: string; detail: BrainDetail | null; week: number | null; waits: number; ev: BrainEvalReport | null;
  /** `section`: which of the six parts was meant */
  onPart: (part: BrainMapTarget, section?: SectionKey) => void;
}) {
  const { t } = useTranslation();
  const runs = useLanes(name);
  return (
    <div className="br-pad" data-testid="brain-map-view">
      <p className="pl-quiet">{t('ui.BrainPage.mapHint')}</p>
      <div className="br-map">
        <BrainMap counts={sectionCounts(detail, t)} needs={waits} reflect={{ week }} agentLine={agentLine(detail?.projectAgent, t)}
          evalLine={ev ? healthLine(ev, t) : undefined} tones={mapTones(detail, week)} runs={runs}
          onOpen={(part, section) => (part === 'runs' ? openPipelinesFor(name) : onPart(part, section))} onOpenRun={(id) => openOverlayAt('pipeline', id)} />
      </div>
      <div className="br-legend">
        <StatusBadge tone="success">{t('ui.BrainPage.legendHealthy')}</StatusBadge>
        <StatusBadge tone="warning">{t('ui.BrainPage.legendAttention')}</StatusBadge>
        <StatusBadge tone="error">{t('ui.BrainPage.legendNeedsYou')}</StatusBadge>
        <StatusBadge tone="primary">{t('ui.BrainPage.legendRunning')}</StatusBadge>
        <LineKey v="--color-primary">{t('ui.BrainPage.lineRequest')}</LineKey>
        <LineKey v="--color-status-success">{t('ui.BrainPage.lineKnowledge')}</LineKey>
        <LineKey v="--color-status-warning" dashed>{t('ui.BrainPage.lineWaits')}</LineKey>
      </div>
    </div>
  );
}

/** The stroke the map draws for that kind of line. */
function LineKey({ v, dashed, children }: { v: string; dashed?: boolean; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <svg width="22" height="6" aria-hidden><line x1="1" y1="3" x2="21" y2="3" strokeWidth="2" strokeLinecap="round"
        strokeDasharray={dashed ? '5 4' : undefined} style={{ stroke: `var(${v})` }} /></svg>
      {children}
    </span>
  );
}
