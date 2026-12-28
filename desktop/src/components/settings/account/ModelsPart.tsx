/**
 * ModelsPart (Settings, Account and model) — the model new chats start with (the first few of
 * the list side by side, the others in a list that opens), the models there are to choose from
 * (./MoreModels), and how much the default model thinks. Saved at the click.
 *
 * Which ways of thinking the default model takes, and the one it really runs with, come from
 * the backend with every answer (`supportedThinkingModes`, `effectiveThinkingMode`:
 * model_registry is the one rule), so another default model can change what is offered. A
 * stored way that is not in effect is said. An older backend sends neither: all are offered.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { OverlayLoading } from '../../layout/OverlayState';
import { modelLabel } from '../../swarm-out/live';
import { Act, Go } from '../../look';
import { Part, Pick, ReadFailed, Row, Seg, useSave } from '../kit';
import type { Config } from '../settingsData';
import MoreModels from './MoreModels';

const MODES = ['adaptive', 'enabled', 'disabled'] as const;
/** How many of the list stand side by side; one more than that does too: it needs no list. */
const SIDE_BY_SIDE = 3;
const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'] as const;

export default function ModelsPart({ settings }: { settings: Config }) {
  const { t } = useTranslation();
  const { config, failed, reload, put } = settings;
  const [more, setMore] = useState(false);
  const model = useSave();
  const mode = useSave();
  const effort = useSave();
  const part = { id: 'models', icon: 'neurology', hue: 2, title: t('ui.Settings.models') } as const;
  if (!config) {
    return failed
      ? <Part {...part}><ReadFailed onRetry={reload} testid="models-failed">{t('ui.Settings.configFailed')}</ReadFailed></Part>
      : <Part {...part} bare><OverlayLoading /></Part>;
  }
  const models = config.availableModels ?? [];
  const takes = MODES.filter((m) => config.supportedThinkingModes?.includes(m));
  const stored = MODES.find((m) => m === (config.thinkingMode || 'adaptive'));
  const runs = config.effectiveThinkingMode ?? stored ?? 'adaptive';
  const modeName = (m: (typeof MODES)[number]) => t(`ui.Settings.mode_${m}`);
  const side = models.length > SIDE_BY_SIDE + 1 ? models.slice(0, SIDE_BY_SIDE) : models;
  const others = models.slice(side.length);
  const use = (m: string) => { if (m !== config.defaultModel) void model.run(() => put({ defaultModel: m })); };
  const saving = model.save.kind === 'saving';
  return (
    <Part {...part} side={<Go down aria-expanded={more} onClick={() => setMore(!more)} data-testid="models-more">{t(more ? 'ui.Settings.modelsLess' : 'ui.Settings.modelsMore')}</Go>}>
      <Row title={t('ui.Settings.defaultModel')} note={t('ui.Settings.defaultModelNote')} save={model.save} testid="default-model"
        more={more && <MoreModels settings={settings} models={models} defaultModel={config.defaultModel} />}>
        {side.length > 0 && (
          <Seg testid="default-model-pick" label={t('ui.Settings.defaultModel')} value={config.defaultModel} disabled={saving} onChange={use}
            items={side.map((m) => ({ key: m, label: modelLabel(m), hint: m, testid: `model-${m}` }))} />
        )}
        {others.length > 0 && (
          <Pick testid="default-model-others" label={t('ui.Settings.modelsOthersNamed')} disabled={saving} onChange={use}
            value={others.includes(config.defaultModel) ? config.defaultModel : ''} rest={t('ui.Settings.modelsOthers', { count: others.length })}
            items={others.map((m) => ({ id: m, name: modelLabel(m), testid: `model-${m}` }))} />
        )}
      </Row>
      <Row title={t('ui.Settings.effort')} note={t(runs === 'disabled' ? 'ui.Settings.effortUnused' : 'ui.Settings.effortNote')} save={effort.save} testid="thinking-effort">
        <Seg testid="thinking-effort-pick" label={t('ui.Settings.effort')} value={config.thinkingEffort || 'high'} disabled={runs === 'disabled'}
          items={EFFORTS.map((key) => ({ key, label: t(`ui.Settings.effort_${key}`) }))}
          onChange={(thinkingEffort) => { void effort.run(() => put({ thinkingEffort })); }} />
      </Row>
      <Row title={t('ui.Settings.mode')} note={t(`ui.Settings.modeNote_${runs}`)} save={mode.save} testid="thinking-mode"
        below={stored && config.effectiveThinkingMode && stored !== config.effectiveThinkingMode && (
          <div data-testid="thinking-mode-not-in-effect">
            <p className="st-quiet st-warn">{t('ui.Settings.modeNotInEffect', { stored: modeName(stored), shown: modeName(runs) })}</p>
            <Act small icon="check" onClick={() => { void mode.run(() => put({ thinkingMode: runs })); }} data-testid="thinking-mode-keep">
              {t('ui.Settings.modeKeep', { shown: modeName(runs) })}
            </Act>
          </div>
        )}>
        <Pick testid="thinking-mode-pick" label={t('ui.Settings.mode')} value={runs}
          items={(takes.length ? takes : MODES).map((id) => ({ id, name: modeName(id) }))}
          onChange={(thinkingMode) => { void mode.run(() => put({ thinkingMode })); }} />
      </Row>
    </Part>
  );
}
