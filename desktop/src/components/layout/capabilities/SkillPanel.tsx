/**
 * SkillPanel — one skill, opened from its card: all of what it does, how to use it, and the facts
 * a card leaves out.
 *
 * @exports SkillPanel
 */
import { useTranslation } from 'react-i18next';
import type { Skill, SkillHealthMap } from '../../../types';
import { Fact, Tag } from '../../look';
import { SurfacePanel } from '../../settings/SurfacePanel';
import { HEALTH, healthFacts, TIER } from './skillText';

export function SkillPanel({ skill, health, onClose }: { skill: Skill | null; health: SkillHealthMap; onClose: () => void }) {
  const { t } = useTranslation();
  const h = skill ? health[skill.folderName] : undefined;
  const look = h && HEALTH[h.status];
  return (
    <SurfacePanel open={!!skill} onClose={onClose} testid="cap-detail-drawer" label={skill?.name ?? ''}>
      {skill && (
        <>
          <div className="sf-drawer-head">
            {skill.visibility === 'internal' && <Tag>{t('ui.CapabilitiesOverlay.internalOwnerOnly')}</Tag>}
            <h3>{skill.name}</h3>
          </div>
          <p className="sf-body">{skill.description}</p>
          <h4>{t('ui.CapabilitiesOverlay.howToUse')}</h4>
          <p className="sf-body">{t('ui.CapabilitiesOverlay.howToUseBody')}</p>
          <dl className="cp-facts">
            {h && <Fact label={t('ui.CapabilitiesOverlay.metaHealth')}>{look ? <Tag hue={look.hue}>{t(look.labelKey)}</Tag> : h.status}<span className="sf-note">{healthFacts(h, t).join(' · ')}</span></Fact>}
            <Fact label={t('ui.CapabilitiesOverlay.metaLoad')}>{t((TIER[skill.tier] ?? TIER.lazy)!.labelKey)}</Fact>
            <Fact label={t('ui.CapabilitiesOverlay.metaSource')}>{t(`ui.CapabilitiesOverlay.source_${skill.sourceTier.replace('-', '_')}`, { defaultValue: skill.sourceTier })}</Fact>
            <Fact label={t('ui.CapabilitiesOverlay.metaVersion')}>{skill.version}</Fact>
            <Fact label={t('ui.CapabilitiesOverlay.metaId')}>{skill.folderName}</Fact>
          </dl>
        </>
      )}
    </SurfacePanel>
  );
}
