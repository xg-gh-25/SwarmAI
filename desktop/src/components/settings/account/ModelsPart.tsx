/**
 * ModelsPart (Settings, Account and model) — the model new chats start with, the models there
 * are to choose from (./MoreModels), and how much the default model thinks. Saved at the click.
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
import { Part, ReadFailed, Row, Seg, useSave } from '../kit';
import type { Config } from '../settingsData';
import MoreModels from './MoreModels';

const MODES = ['adaptive', 'enabled', 'disabled'] as const;
const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'] as const;

export default function ModelsPart({ settings }: { settings: Config }) {
  const { t } = useTranslation();
  const { config, failed, reload, put } = settings;
  const [more, setMore] = useState(false);
  const model = useSave();
  const mode = useSave();
  const effort = useSave();
  if (!config) {
    return (
      <Part id="models" title={t('ui.Settings.models')}>
        {failed ? <ReadFailed onRetry={reload} testid="models-failed">{t('ui.Settings.configFailed')}</ReadFailed> : <OverlayLoading />}
      </Part>
    );
  }
  const models = config.availableModels ?? [];
  const takes = MODES.filter((m) => config.supportedThinkingModes?.includes(m));
  const stored = MODES.find((m) => m === (config.thinkingMode || 'adaptive'));
  const runs = config.effectiveThinkingMode ?? stored ?? 'adaptive';
  const modeName = (m: (typeof MODES)[number]) => t(`ui.Settings.mode_${m}`);
  return (
    <Part id="models" title={t('ui.Settings.models')}>
      <Row title={t('ui.Settings.defaultModel')} note={t('ui.Settings.defaultModelNote')} save={model.save} testid="default-model"
        below={(
          <div className="st-pills" role="group" aria-label={t('ui.Settings.defaultModel')}>
            {models.map((m) => (
              <button key={m} type="button" aria-pressed={m === config.defaultModel} title={m} disabled={model.save.kind === 'saving'} data-testid={`model-${m}`}
                onClick={() => { if (m !== config.defaultModel) void model.run(() => put({ defaultModel: m })); }}>{modelLabel(m)}</button>
            ))}
            <button type="button" aria-expanded={more} onClick={() => setMore(!more)} data-testid="models-more">{t(more ? 'ui.Settings.modelsLess' : 'ui.Settings.modelsMore')}</button>
          </div>
        )} more={more && <MoreModels settings={settings} models={models} defaultModel={config.defaultModel} />} />
      <Row title={t('ui.Settings.effort')} note={t(runs === 'disabled' ? 'ui.Settings.effortUnused' : 'ui.Settings.effortNote')} save={effort.save} testid="thinking-effort"
        below={(
          <Seg testid="thinking-effort-pick" label={t('ui.Settings.effort')} value={config.thinkingEffort || 'high'} disabled={runs === 'disabled'}
            items={EFFORTS.map((key) => ({ key, label: t(`ui.Settings.effort_${key}`) }))}
            onChange={(thinkingEffort) => { void effort.run(() => put({ thinkingEffort })); }} />
        )} />
      <Row title={t('ui.Settings.mode')} save={mode.save} testid="thinking-mode" note={(
        <>
          <p>{t(`ui.Settings.modeNote_${runs}`)}</p>
          {stored && config.effectiveThinkingMode && stored !== config.effectiveThinkingMode && (
            <p className="st-warn" data-testid="thinking-mode-not-in-effect">
              {t('ui.Settings.modeNotInEffect', { stored: modeName(stored), shown: modeName(runs) })}
              {' '}
              <button type="button" className="bt-link" onClick={() => { void mode.run(() => put({ thinkingMode: runs })); }} data-testid="thinking-mode-keep">
                {t('ui.Settings.modeKeep', { shown: modeName(runs) })}
              </button>
            </p>
          )}
        </>
      )}>
        <Seg testid="thinking-mode-pick" label={t('ui.Settings.mode')} value={runs}
          items={(takes.length ? takes : MODES).map((key) => ({ key, label: modeName(key) }))}
          onChange={(thinkingMode) => { void mode.run(() => put({ thinkingMode })); }} />
      </Row>
      <p className="st-foot">{t('ui.Settings.modelsNewChats')}</p>
    </Part>
  );
}
