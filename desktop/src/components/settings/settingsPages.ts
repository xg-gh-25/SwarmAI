/**
 * settingsPages — the Settings place as one list: which pages it has, in which group, and
 * what each opens. The one definition SettingsRail (the list on the left of the page) and
 * SettingsTabs (the page itself) read.
 *
 * A page is either a settings tab (`tab`: a page of SettingsTabs, opened by LayoutContext's
 * settingsTab, which is what a deep link sets) or a surface of its own (`surface`: an
 * overlay id, so a link or the agent can open it directly).
 *
 * Key exports: `SETTINGS_GROUPS`, `resolveSettingsTab(id)` (an unknown or moved tab id).
 */
import type { OverlayId } from '../layout/overlayIds';

export const SETTINGS_TABS = ['general', 'human-settings', 'channels', 'ai-models', 'aws-account', 'backup', 'system', 'about'] as const;
export type SettingsTabId = (typeof SETTINGS_TABS)[number];

export type SettingsPageRef = { labelKey: string } & ({ tab: SettingsTabId } | { surface: OverlayId });

export const SETTINGS_GROUPS: { labelKey: string; pages: SettingsPageRef[] }[] = [
  { labelKey: 'ui.SettingsRail.you', pages: [
    { tab: 'general', labelKey: 'ui.SettingsTabs.general' },
    { tab: 'human-settings', labelKey: 'settings.human.title' },
    { tab: 'channels', labelKey: 'nav.channels' },
  ] },
  { labelKey: 'ui.SettingsRail.swarm', pages: [
    { tab: 'ai-models', labelKey: 'ui.SettingsRail.models' },
    { tab: 'aws-account', labelKey: 'ui.SettingsRail.awsAccount' },
    { surface: 'capabilities', labelKey: 'ui.navTable.capabilities' },
    { surface: 'eval', labelKey: 'ui.navTable.osEval' },
    { surface: 'usage', labelKey: 'ui.navTable.usage' },
  ] },
  { labelKey: 'ui.SettingsRail.app', pages: [
    { tab: 'backup', labelKey: 'ui.SettingsTabs.backup' },
    { tab: 'system', labelKey: 'common.label.system' },
    { tab: 'about', labelKey: 'settings.about.title' },
  ] },
];

/** Tab ids that no longer exist → where their content went (old deep links). */
const MOVED: Record<string, SettingsTabId> = { hive: 'aws-account', engine: 'general', capabilities: 'general' };

/** The page a tab id opens: itself, where its content moved, or General. */
export function resolveSettingsTab(id: string | undefined): SettingsTabId {
  const target = id && Object.prototype.hasOwnProperty.call(MOVED, id) ? MOVED[id] : id;
  return SETTINGS_TABS.find((t) => t === target) ?? 'general';
}
