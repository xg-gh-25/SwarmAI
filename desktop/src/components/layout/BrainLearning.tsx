/**
 * BrainLearning — two tabs of the Brain place about how it grows.
 *
 * - `LearningContent`: what Swarm took in lately and where it landed (the Cognition flow).
 * - `HealthContent`: is that working — the flow's checks and cost (CdfHealth), then whether
 *   knowledge is found when it is needed (the recall panel of Context & Memory).
 *
 * Both have the same "how it works" behind the header's "?" (CdfGuideline).
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { SurfaceTabs } from '../overlay';
import { CognitiveDistillationFlow } from './CognitiveDistillationFlow';
import { CdfGuideline } from './CdfGuideline';
import { CdfHealth } from './CdfHealth';
import { KnowledgeTab } from './CMBrainOverlay';
import type { DispatchPrompt } from './overlayRegistry';
import type { OverlayId } from './overlayIds';

type View = 'main' | 'how';

function useGuide(name: string) {
  const { t } = useTranslation();
  const [view, setView] = useState<View>('main');
  const tabs = (
    <SurfaceTabs label={name} value={view} onChange={setView} help="how" inline={(row) => <div className="mb-4">{row}</div>} items={[
      { key: 'main', label: name },
      { key: 'how', label: t('needYou.tabGuide'), testid: 'cdf-guide-tab' },
    ]} />
  );
  return { view, tabs };
}

export function LearningContent({ onDispatch, close, onOpen }: {
  onDispatch: DispatchPrompt; close: () => void; onOpen: (id: OverlayId) => void;
}) {
  const { t } = useTranslation();
  const { view, tabs } = useGuide(t('ui.navTable.learning'));
  return (
    <div className="page-col flex min-h-0 flex-1 flex-col px-7 py-5" data-testid="learning-overlay">
      {tabs}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {view === 'how' ? <CdfGuideline />
          : <CognitiveDistillationFlow onDispatch={onDispatch} close={close} onOpenHealth={() => onOpen('health')} />}
      </div>
    </div>
  );
}

export function HealthContent({ onOpen }: { onOpen: (id: OverlayId) => void }) {
  const { t } = useTranslation();
  const { view, tabs } = useGuide(t('ui.navTable.health'));
  return (
    <div className="page-col flex min-h-0 flex-1 flex-col px-7 py-5" data-testid="health-overlay">
      {tabs}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {view === 'how' ? <CdfGuideline /> : (
          <div className="flex flex-col gap-9">
            <CdfHealth />
            <KnowledgeTab onOpenOverlay={onOpen} onOpenMemory={() => onOpen('context')} />
          </div>
        )}
      </div>
    </div>
  );
}
