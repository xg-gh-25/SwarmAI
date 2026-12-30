/**
 * GET /human-settings: the standing decisions only the person makes, with each value,
 * whether it is the default, where it comes from and how to change it (backend
 * core/human_settings.py). Read only: the settings page Who may do what changes a setting through the
 * existing write route its row names (services/ship.ts, services/bots.ts), never through
 * this one.
 *
 * Read when the page opens and after each change it makes; never polled.
 */
import api from './api';

export type HumanGroup = 'delivery' | 'hives' | 'aws' | 'bots' | 'inbox';

/** The kinds of setting (backend ``SETTINGS``): only the person's own decisions. */
export type HumanSettingKey =
  | 'ship_grant'
  | 'cloud_public_only'
  | 'hive_elastic_standby' | 'hive_elastic_account' | 'hive_fleet' | 'ssh_machine'
  | 'aws_account'
  | 'bot_paused'
  | 'inbox_source';

export interface HumanScope {
  kind: 'global' | 'repository' | 'bot' | 'ssh_machine' | 'inbox_source';
  /** repository: its checkout */
  path?: string;
  /** repository: the binding's branch (null: only the ship policy names it) */
  branch?: string | null;
  /** repository: the Brains that bind it */
  brains?: string[];
  /** bot / ssh_machine / inbox_source */
  id?: string;
  name?: string;
}

/** How a setting is changed: the write route (and its body's shape), or a richer editor
 *  that already exists. */
export type HumanChange =
  | { kind: 'endpoint'; method: string; path: string; body: Record<string, unknown> }
  | { kind: 'editor'; editor: 'swarm-out-settings' | 'aws-account' | 'bot-settings' | string;
      method: string; path: string; body: Record<string, unknown>; bot?: string };

export interface HumanSetting {
  id: string;
  key: HumanSettingKey | string;
  group: HumanGroup | string;
  /** what it is, in one plain sentence (English; the page shows its own translation) */
  what: string;
  scope: HumanScope;
  value: unknown;
  default: unknown;
  is_default: boolean;
  /** person: the person set it; toolkit: the internal toolkit gives it; default: nothing set */
  source: 'person' | 'toolkit' | 'default' | string;
  change: HumanChange;
  /** ship_grant: whether this repository's grant is the one most repositories follow
   *  (``HumanSettings.rules.ship_grant``) */
  follows_rule?: boolean;
  /** ship_grant: where SHIP fetches from and pushes to (backend ``ship_policy.grant_url``):
   *  on a Hive the work order's URL; while the person's grant holds, the URL it recorded or
   *  an older grant's pin; while not granted, the origin a grant would record now, which the
   *  grant sends back (refused when origin is another by then). null when there is none
   *  (no URL SHIP uses, or an older grant to confirm); absent on an older daemon */
  ship_url?: string | null;
}

/** The grant most repositories follow (backend ``ship_grant_rule``): its value and source,
 *  how many follow it, and how many repositories there are. */
export interface HumanRule {
  key: string;
  value: unknown;
  source: 'person' | 'toolkit' | 'default' | string;
  count: number;
  total: number;
}

export interface HumanSettings {
  groups: string[];
  settings: HumanSetting[];
  /** a part that could not be read: its group and why */
  problems: { group: string; why: string }[];
  /** the rule most rows of a kind follow (only ``ship_grant``; absent when there is none) */
  rules: { ship_grant?: HumanRule };
}

export const humanSettingsService = {
  async get(): Promise<HumanSettings> {
    const { data } = await api.get<Partial<HumanSettings>>('/human-settings');
    return {
      groups: Array.isArray(data?.groups) ? data.groups : [],
      settings: Array.isArray(data?.settings) ? data.settings : [],
      problems: Array.isArray(data?.problems) ? data.problems : [],
      rules: typeof data?.rules === 'object' && data.rules !== null ? data.rules : {},
    };
  },
};
