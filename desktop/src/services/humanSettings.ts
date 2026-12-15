/**
 * GET /human-settings: every standing setting only the person may change, with its value,
 * whether it is the default, where it comes from and how to change it (backend
 * core/human_settings.py). Read only: the Human settings tab changes a setting through the
 * existing write route its row names (services/ship.ts, services/settings.ts,
 * services/bots.ts), never through this one.
 *
 * Read when the tab opens and after each change it makes; never polled.
 */
import api from './api';

export type HumanGroup = 'delivery' | 'running' | 'hives' | 'aws' | 'bots' | 'inbox';

/** The kinds of setting (backend ``SETTINGS``). */
export type HumanSettingKey =
  | 'ship_grant' | 'ci_command' | 'delivery'
  | 'internal_toolkit_dir' | 'toolkit_profiles' | 'worktree_inplace_markers'
  | 'hive_elastic_standby' | 'hive_elastic_account' | 'hive_agentcore_image' | 'hive_fleet' | 'ssh_machine'
  | 'aws_account'
  | 'bot_policy' | 'bot_paused' | 'brain_visibility' | 'brain_harness'
  | 'inbox_source';

export interface HumanScope {
  kind: 'global' | 'repository' | 'bot' | 'brain' | 'ssh_machine' | 'inbox_source';
  /** repository: its checkout */
  path?: string;
  /** repository: the binding's branch (null: only the ship policy names it) */
  branch?: string | null;
  /** repository: the Brains that bind it */
  brains?: string[];
  /** bot / brain / ssh_machine / inbox_source */
  id?: string;
  name?: string;
}

/** How a setting is changed: the write route (and its body's shape), a richer editor that
 *  already exists, or a file only the person's own edit sets. */
export type HumanChange =
  | { kind: 'endpoint'; method: string; path: string; body: Record<string, unknown> }
  | { kind: 'editor'; editor: 'swarm-out-settings' | 'aws-account' | 'bot-settings' | string;
      method: string; path: string; body: Record<string, unknown>; bot?: string }
  | { kind: 'file'; file: string; key: string };

export interface HumanSetting {
  id: string;
  key: HumanSettingKey | string;
  group: HumanGroup | string;
  /** what it is, in one plain sentence (English; the tab shows its own translation) */
  what: string;
  scope: HumanScope;
  value: unknown;
  default: unknown;
  is_default: boolean;
  /** person: the person set it; toolkit: the internal toolkit gives it; default: nothing set */
  source: 'person' | 'toolkit' | 'default' | string;
  change: HumanChange;
  /** toolkit_profiles: why the profiles cannot be read */
  problem?: string;
  /** delivery: a toolkit profile delivers the repository (clearing the person's own setting
   *  hands it back to the toolkit) */
  toolkit_available?: boolean;
}

export interface HumanSettings {
  groups: string[];
  settings: HumanSetting[];
  /** a part that could not be read: its group and why */
  problems: { group: string; why: string }[];
}

export const humanSettingsService = {
  async get(): Promise<HumanSettings> {
    const { data } = await api.get<Partial<HumanSettings>>('/human-settings');
    return {
      groups: Array.isArray(data?.groups) ? data.groups : [],
      settings: Array.isArray(data?.settings) ? data.settings : [],
      problems: Array.isArray(data?.problems) ? data.problems : [],
    };
  },
};
