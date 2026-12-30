/**
 * BrainLevel — a project's level, and changing it: how far what it holds may go. One line in the
 * head of its page: the level (or that nobody chose one, and what it counts as), where it goes now, and what keeps it up when it cannot be
 * public. Raising a level is anyone's, lowering it the person's; the backend decides both
 * (PUT /ddd/brains/{name}/level) and its refusal is shown as it says it.
 *
 * @exports BrainLevel
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { extractErrorResponse } from '../../../services/api';
import { LEVELS, setBrainLevel, type BrainDetail, type BrainLevelView, type ContentLevel } from '../../../services/ddd';
import { openSettings } from '../../common/settingsEvents';
import { Go } from '../../look';

export function BrainLevel({ name, level: at }: { name: string; level: BrainLevelView }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const id = useId();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const held = at.floor.length > 0;
  const goes = at.oldList ? t('ui.BrainPage.levelOldList') : !at.cloud ? t('ui.BrainPage.levelStays') : held ? t('ui.BrainPage.levelGoesHeld')
    : at.level === 'public' ? t('ui.BrainPage.levelGoes') : t('ui.BrainPage.levelGoesNow');
  const change = async (level: ContentLevel) => {
    setBusy(true);
    setFailed(null);
    try {
      const now = await setBrainLevel(name, level);
      qc.setQueryData<BrainDetail>(['brain-detail', name], (d) => d && { ...d, level: now });
    } catch (e) {
      setFailed(extractErrorResponse(e).message);
    } finally { setBusy(false); }
  };
  return (
    <div className="br-level" data-testid="brain-level">
      <label htmlFor={id}>{t('ui.BrainPage.level')}</label>
      <select id={id} className="br-select" value={at.written ? at.level : ''} disabled={busy} data-testid="brain-level-pick"
        onChange={(e) => { void change(e.target.value as ContentLevel); }}>
        {!at.written && <option value="" disabled>{t(`ui.BrainPage.levelUnset_${at.level === 'public' ? 'public' : 'internal'}`)}</option>}
        {LEVELS.map((l) => <option key={l} value={l} disabled={held && l === 'public'}>{t(`ui.BrainPage.level_${l}`)}</option>)}
      </select>
      <span data-testid="brain-level-goes">{goes}</span>
      {at.cloud && at.level !== 'public' && at.switch && (
        <Go onClick={() => openSettings('human-settings')} data-testid="brain-level-switch">{t('ui.BrainPage.levelSwitch')}</Go>
      )}
      {at.floor.map((f) => <p key={`${f.kind}:${f.name}`} data-testid="brain-level-held">{t(`ui.BrainPage.levelHeld_${f.kind}`, { name: f.name })}</p>)}
      <p role="status" className="br-failed" data-testid="brain-level-failed">{failed && t('ui.BrainPage.levelFailed', { why: failed })}</p>
    </div>
  );
}
