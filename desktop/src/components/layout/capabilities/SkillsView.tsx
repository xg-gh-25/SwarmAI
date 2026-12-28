/**
 * SkillsView — what Swarm can do, by what a person looks for: a search and the way to teach a new
 * skill, the two signature skills, the most used, then every skill by category. A card says what
 * the skill does and whether it works; the rest (where it is from, its version, its id) is in the
 * panel it opens (SkillPanel).
 *
 * Whether a skill works is read apart from the list and may fail: the cards are whole without it,
 * and say nothing about it then.
 *
 * @exports SkillsView
 */
import { useMemo, type ReactNode } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import type { Skill, SkillHealthMap } from '../../../types';
import { clearOnEscape } from '../../bots/kit';
import { Act, Chevron, Find, Icon, Section, Tag } from '../../look';
import { OverlayEmpty } from '../OverlayState';
import { HEALTH, healthFacts, TIER } from './skillText';
import { groupSkills, mostUsed, SIGNATURE } from './skillGroups';

const MOST_USED = 8;

const categoryName = (t: TFunction, cat = ''): string => t(`ui.CapabilitiesOverlay.category_${cat}`, { defaultValue: cat });

export function SkillsView({ skills, health, healthRead, loading, words, onWords, onOpen, onTeach }: {
  skills: Skill[]; health: SkillHealthMap; /** it was answered, whatever it said */ healthRead: boolean; loading: boolean;
  words: string; onWords: (w: string) => void; onOpen: (s: Skill) => void; onTeach: () => void;
}) {
  const { t } = useTranslation();
  const shown = useMemo(() => {
    const q = words.trim().toLowerCase();
    return q ? skills.filter((s) => [s.name, s.description, s.category, categoryName(t, s.category)].some((x) => (x ?? '').toLowerCase().includes(q))) : skills;
  }, [skills, words, t]);
  const { heroes, groups } = useMemo(() => groupSkills(shown), [shown]);
  const often = useMemo(() => mostUsed(shown, health, MOST_USED), [shown, health]);

  /** One skill may stand twice (the most used, and its category): `id` tells the cards apart. */
  const card = (s: Skill, id = s.folderName, top?: ReactNode) => (
    <button key={id} type="button" className="lk-door text-left cp-skill" data-hue={SIGNATURE[s.folderName]?.hue} data-testid={`cap-skill-${id}`} onClick={() => onOpen(s)}>
      <span className="lk-door-top">{top}<b className="lk-cut">{s.name}</b>
        <Loaded tier={s.tier} id={id} /><Chevron /></span>
      <small className="lk-cut2">{SIGNATURE[s.folderName] ? t(SIGNATURE[s.folderName].blurbKey) : s.description}</small>
      <Works s={s} id={id} health={health} read={healthRead} />
    </button>
  );

  return (
    <>
      <div className="cp-tools">
        <Find data-testid="cap-search" type="search" value={words} placeholder={t('ui.CapabilitiesOverlay.searchPlaceholder')} aria-label={t('ui.CapabilitiesOverlay.searchPlaceholder')}
          onChange={(e) => onWords(e.target.value)} onKeyDown={clearOnEscape(words, onWords)} />
        <span className="lk-gap" />
        <Act main icon="auto_awesome" onClick={onTeach} data-testid="cap-teach-skill">{t('ui.CapabilitiesOverlay.teachSkill')}</Act>
      </div>
      {heroes.length > 0 && (
        <section data-testid="cap-heroes">
          <Section icon="star" hue="soon" title={t('ui.CapabilitiesOverlay.signature')} />
          <div className="lk-doors cp-grid">{heroes.map((s) => card(s, undefined, <span className="lk-mark"><Icon n={SIGNATURE[s.folderName].icon} size="xs" /></span>))}</div>
        </section>
      )}
      {often.length > 0 && (
        <section data-testid="cap-most-used">
          <Section icon="trending_up" hue={0} title={t('ui.CapabilitiesOverlay.mostUsed')} />
          <div className="lk-doors cp-grid">{often.map((s) => card(s, `strip-${s.folderName}`))}</div>
        </section>
      )}
      {groups.map(([cat, list]) => (
        <section key={cat} data-testid={`cap-group-${cat}`}>
          <Section title={categoryName(t, cat)} />
          <div className="lk-doors cp-grid">{list.map((s) => card(s))}</div>
        </section>
      ))}
      {!loading && !groups.length && !heroes.length && (
        <OverlayEmpty testid="cap-empty">{t(words ? 'ui.CapabilitiesOverlay.noAbilitiesMatch' : 'ui.CapabilitiesOverlay.noAbilities')}</OverlayEmpty>
      )}
    </>
  );
}

/** When a chat loads it: a mark beside the name, in words in the panel. */
function Loaded({ tier, id }: { tier: string; id: string }) {
  const { t } = useTranslation();
  const look = TIER[tier];
  if (!look) return null;
  return <span className="material-symbols-outlined icon-xs" role="img" data-testid={`cap-tier-${id}`} data-tier={tier} title={t(look.labelKey)} aria-label={t(look.labelKey)}>{look.icon}</span>;
}

/** Its state, how often it succeeds and when it was used last. Its place is kept while that is
 *  being read; nothing when it is not known. */
function Works({ s, id, health, read }: { s: Skill; id: string; health: SkillHealthMap; read: boolean }) {
  const { t } = useTranslation();
  const h = health[s.folderName];
  const look = h && HEALTH[h.status];
  if (!look) return read ? null : <span className="cp-works" data-testid={`cap-healthline-${id}`}><Tag hue="off">{t('ui.CapabilitiesOverlay.loadingHealth')}</Tag></span>;
  return (
    <span className="cp-works" data-testid={`cap-healthline-${id}`} data-status={h.status} title={t(look.whyKey)}>
      <Tag hue={look.hue}>{t(look.labelKey)}</Tag><small>{healthFacts(h, t).join(' · ')}</small>
    </span>
  );
}
