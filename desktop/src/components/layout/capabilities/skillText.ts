/**
 * skillText — a skill's state and when it is loaded, in words, for its card and its panel.
 *
 * @exports HEALTH, healthFacts, TIER
 */
import type { TFunction } from 'i18next';
import type { SkillHealth, SkillHealthStatus } from '../../../types';
import type { Hue } from '../../look';

export const HEALTH: Record<SkillHealthStatus, { hue: Hue; labelKey: string; whyKey: string }> = {
  healthy: { hue: 'good', labelKey: 'ui.CapabilitiesOverlay.status_healthy', whyKey: 'ui.CapabilitiesOverlay.healthHealthy' },
  low_success: { hue: 'error', labelKey: 'ui.CapabilitiesOverlay.status_low_success', whyKey: 'ui.CapabilitiesOverlay.healthLowSuccess' },
  stale: { hue: 'soon', labelKey: 'ui.CapabilitiesOverlay.status_stale', whyKey: 'ui.CapabilitiesOverlay.healthStale' },
  never_used: { hue: 'off', labelKey: 'ui.CapabilitiesOverlay.status_never_used', whyKey: 'ui.CapabilitiesOverlay.healthNeverUsed' },
};

/** What is known and nothing else: no share and no day for a skill that never ran. */
export const healthFacts = (h: SkillHealth, t: TFunction): string[] => [
  ...(typeof h.success_rate === 'number' ? [t('ui.CapabilitiesOverlay.successPct', { pct: Math.round(h.success_rate * 100) })] : []),
  ...(h.last_used ? [t('ui.CapabilitiesOverlay.lastUsed', { date: h.last_used })] : []),
];

export const TIER: Record<string, { icon: string; labelKey: string } | undefined> = {
  always: { icon: 'bolt', labelKey: 'ui.CapabilitiesOverlay.tierAlways' },
  lazy: { icon: 'bedtime', labelKey: 'ui.CapabilitiesOverlay.tierLazy' },
};
