/**
 * PipesBar — which pipelines are shown while the page shows only them: everywhere, this
 * machine or the Hives, and one Brain (made from what there is, with counts). The list of
 * what was done and the pipeline evaluation share the choice.
 *
 * Exports: PipesBar
 */
import { useTranslation } from 'react-i18next';
import type { Pipes } from './doneModel';
import { Segs } from './Segs';

export function PipesBar({ of, value, onChange }: {
  /** every pipeline there is (./doneModel pipesOf) */
  of: { where: 'local' | 'hive'; brain: string }[];
  value: Pipes; onChange: (p: Pipes) => void }) {
  const { t } = useTranslation();
  const n = new Map<string, number>();
  for (const p of of) if (value.where === 'all' || p.where === value.where) n.set(p.brain, (n.get(p.brain) ?? 0) + 1);
  const chips = [...n].map(([brain, count]) => ({ brain, count })).sort((a, b) => b.count - a.count || a.brain.localeCompare(b.brain));
  const brains = value.brain && !chips.some((c) => c.brain === value.brain) ? [...chips, { brain: value.brain, count: 0 }] : chips;
  return (
    <div className="sh-pipes" data-testid="sh-pipes">
      <Segs value={value.where} onChange={(where) => onChange({ where, brain: null })} label={t('ui.PipelineOverlay.whereLabel')} testId="pipeline-where"
        options={[{ value: 'all', label: t('ui.PipelineOverlay.whereAll') }, { value: 'local', label: t('ui.PipelineOverlay.local') }, { value: 'hive', label: 'Hive' }]} />
      {brains.length > 1 || value.brain ? (
        <select className="sh-select" value={value.brain ?? ''} onChange={(e) => onChange({ ...value, brain: e.target.value || null })}
          aria-label={t('ui.PipelineOverlay.brainFilter')} data-testid="pipeline-brain-filter">
          <option value="">{t('ui.PipelineOverlay.brainAll')}</option>
          {brains.map((c) => <option key={c.brain} value={c.brain}>{c.brain} ({c.count})</option>)}
        </select>
      ) : null}
    </div>
  );
}
