/**
 * settingsPages — the Settings place as one list: its eight pages, in which group, each with
 * its mark, and where every older page id lands. The one definition SettingsRail (the list on
 * the left) and SettingsTabs (the page itself) read.
 *
 * A page is either a settings tab (`tab`: a page of SettingsTabs, opened by LayoutContext's
 * settingsTab, which is what a deep link sets) or a surface of its own (`surface`: an
 * overlay id, so a link or the agent can open it directly).
 *
 * An id that is no page of its own any more (`ai-models`, `aws-account`, `hive`, `backup`,
 * `system`, `about`) stays valid for deep links: it opens the page that holds its content, at
 * that part (kit `Part id`).
 *
 * Key exports: `SETTINGS_TABS`, `SETTINGS_GROUPS`, `pageId`, `landingOf(id)`.
 */
import type { OverlayId } from '../layout/overlayIds';

export const SETTINGS_TABS = ['general', 'human-settings', 'channels', 'account', 'app'] as const;
export type SettingsTabId = (typeof SETTINGS_TABS)[number];
export type SettingsPageId = SettingsTabId | 'capabilities' | 'eval' | 'usage';

export type SettingsPageRef = { labelKey: string; icon: string; hue: number }
  & ({ tab: SettingsTabId } | { surface: Extract<OverlayId, SettingsPageId> });

export const SETTINGS_GROUPS: { labelKey: string; pages: SettingsPageRef[] }[] = [
  { labelKey: 'ui.Settings.groupYou', pages: [
    { tab: 'general', labelKey: 'ui.Settings.general', icon: 'tune', hue: 0 },
    { tab: 'human-settings', labelKey: 'ui.Settings.allow', icon: 'verified_user', hue: 1 },
    { tab: 'channels', labelKey: 'ui.Settings.channels', icon: 'forum', hue: 2 },
  ] },
  { labelKey: 'ui.Settings.groupSwarm', pages: [
    { tab: 'account', labelKey: 'ui.Settings.account', icon: 'key', hue: 3 },
    { surface: 'capabilities', labelKey: 'ui.navTable.capabilities', icon: 'extension', hue: 4 },
    { surface: 'eval', labelKey: 'ui.navTable.osEval', icon: 'speed', hue: 1 },
    { surface: 'usage', labelKey: 'ui.navTable.usage', icon: 'payments', hue: 5 },
  ] },
  { labelKey: 'ui.Settings.groupApp', pages: [
    { tab: 'app', labelKey: 'ui.Settings.app', icon: 'deployed_code', hue: 5 },
  ] },
];

export const pageId = (p: SettingsPageRef): SettingsPageId => ('tab' in p ? p.tab : p.surface);

/** The part of a page a link opens it at (kit `Part id`). */
export type SettingsPart = 'state' | 'models' | 'backup' | 'service' | 'about';

const MOVED: Record<string, { tab: SettingsTabId; part?: SettingsPart }> = {
  'aws-account': { tab: 'account', part: 'state' },
  hive: { tab: 'account', part: 'state' },
  'ai-models': { tab: 'account', part: 'models' },
  backup: { tab: 'app', part: 'backup' },
  system: { tab: 'app', part: 'service' },
  about: { tab: 'app', part: 'about' },
  engine: { tab: 'general' },
  capabilities: { tab: 'general' },
};

/** What an id opens: its page, the page its content moved to (at that part), or Everyday. */
export function landingOf(id: string | undefined): { tab: SettingsTabId; part?: SettingsPart } {
  if (id && Object.prototype.hasOwnProperty.call(MOVED, id)) return MOVED[id];
  return { tab: SETTINGS_TABS.find((t) => t === id) ?? 'general' };
}
