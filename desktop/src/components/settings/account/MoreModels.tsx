/**
 * MoreModels (Settings, Account and model) — which models there are to choose from: the Claude
 * models this Bedrock account can call, read when this opens, one more by its id, and the ones
 * on the list, each of which but the default can be taken off.
 *
 * The list and the map of names to Bedrock ids are saved whole, so each change is made from
 * what is stored at that moment (`Config.change`), and the buttons wait while one is saved. A
 * list Bedrock could not give keeps the one there is. Adding never changes the default.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { settingsService, type BedrockModel } from '../../../services/settings';
import { modelLabel } from '../../swarm-out/live';
import { reasonOf, SaveNote, useSave } from '../kit';
import type { Config } from '../settingsData';

type Found = { models: BedrockModel[] } | { why: string } | null;

export default function MoreModels({ settings, models, defaultModel }: { settings: Config; models: string[]; defaultModel: string }) {
  const { t } = useTranslation();
  const { save, run } = useSave();
  const [found, setFound] = useState<Found>(null);
  const [id, setId] = useState('');
  const top = useRef<HTMLDivElement>(null);
  const saving = save.kind === 'saving';

  const look = useCallback(async () => {
    setFound(null);
    try {
      const got = await settingsService.getBedrockModels();
      setFound(got.available ? { models: got.models } : { why: got.error ?? '' });
    } catch (e) {
      setFound({ why: reasonOf(e) });
    }
  }, []);
  useEffect(() => { void look(); }, [look]);

  const add = (name: string, bedrockId?: string) => run(() => settings.change((now) => {
    const has = now.availableModels ?? [];
    if (has.includes(name)) return null;
    return { availableModels: [...has, name], ...(bedrockId && { bedrockModelMap: { ...now.bedrockModelMap, [name]: bedrockId } }) };
  }));
  const addFound = async (m: BedrockModel) => {
    if (await add(m.shortName, m.bedrockId)) top.current?.focus({ preventScroll: true });   // its row is gone
  };
  const remove = async (name: string) => {
    await run(() => settings.change((now) => {
      const left = (now.availableModels ?? []).filter((m) => m !== name);
      if (!left.length || name === now.defaultModel) throw new Error(t('ui.Settings.modelIsDefault'));
      return { availableModels: left };
    }));
    top.current?.focus({ preventScroll: true });   // its row is gone
  };
  const typed = id.trim();
  const others = found && 'models' in found ? found.models.filter((m) => !models.includes(m.shortName)) : [];
  return (
    <div ref={top} tabIndex={-1} data-testid="more-models">
      <h4 className="st-quiet">{t('ui.Settings.modelsOnBedrock')}</h4>
      {!found && <p role="status" className="st-quiet">{t('ui.Settings.modelsLooking')}</p>}
      {found && 'why' in found && <p role="status" className="st-warn st-quiet" data-testid="models-look-failed">{t('ui.Settings.modelsLookFailed', { why: found.why })}</p>}
      {found && 'models' in found && !others.length && <p role="status" className="st-quiet" data-testid="models-none-new">{t('ui.Settings.modelsNoneNew')}</p>}
      <ul className="st-list">
        {others.map((m) => (
          <li key={m.bedrockId} data-testid={`found-${m.shortName}`}>
            <Name id={m.shortName} />
            <button type="button" className="bt-link" disabled={saving} onClick={() => { void addFound(m); }}
              aria-label={t('ui.Settings.modelAddNamed', { name: modelLabel(m.shortName) })}>{t('ui.Settings.modelAdd')}</button>
          </li>
        ))}
      </ul>
      {found && <button type="button" className="bt-link" onClick={() => { void look(); }} data-testid="models-look">{t('ui.Settings.modelsLookAgain')}</button>}
      <form className="st-form" onSubmit={(e) => { e.preventDefault(); if (typed) void add(typed).then((ok) => { if (ok) setId(''); }); }}>
        <label>{t('ui.Settings.modelById')}
          <span className="flex items-center gap-3">
            <input className="st-field" value={id} onChange={(e) => setId(e.target.value)} spellCheck={false} data-testid="model-id" />
            <button type="submit" className="btn-md btn-secondary" disabled={!typed || saving || models.includes(typed)} data-testid="model-id-add">{t('ui.Settings.modelAdd')}</button>
          </span>
        </label>
      </form>
      <h4 className="st-quiet">{t('ui.Settings.modelsListed')}</h4>
      <ul className="st-list">
        {models.map((m) => (
          <li key={m}>
            <Name id={m} />
            {m === defaultModel ? <span className="st-quiet">{t('ui.Settings.modelDefault')}</span> : (
              <button type="button" className="bt-link" disabled={saving} onClick={() => { void remove(m); }} data-testid={`model-remove-${m}`}
                aria-label={t('ui.Settings.modelRemoveNamed', { name: modelLabel(m) })}>{t('ui.Settings.modelRemove')}</button>
            )}
          </li>
        ))}
      </ul>
      <SaveNote save={save} testid="more-models-saved" />
    </div>
  );
}

/** As a person reads it, and its id where that is something else. */
function Name({ id }: { id: string }) {
  const name = modelLabel(id);
  return <span>{name}{name !== id && <> <span className="st-code st-quiet">{id}</span></>}</span>;
}
