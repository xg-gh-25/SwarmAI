/**
 * Chat page constants and message factory utilities.
 *
 * - ``SYSTEM_COMMANDS``               — Built-in slash command definitions
 * - ``createWelcomeMessage``          — Factory for the default welcome assistant message
 */

// Time constants
export const MS_PER_DAY = 86400000;


// Slash command types
export type SlashCommandCategory = 'system' | 'skill';

export interface SlashCommand {
  name: string;
  /** i18n key of the description (built-in commands); the renderer calls t() on it */
  descriptionKey?: string;
  /** literal description (skill commands: the skill's own text) */
  description?: string;
  category: SlashCommandCategory;
}

// Built-in system commands (hardcoded)
export const SYSTEM_COMMANDS: SlashCommand[] = [
  { name: '/clear', descriptionKey: 'ui.constants.cmdClear', category: 'system' },
  { name: '/compact', descriptionKey: 'ui.constants.cmdCompact', category: 'system' },
  { name: '/plugin list', descriptionKey: 'ui.constants.cmdPluginList', category: 'system' },
  { name: '/plugin install', descriptionKey: 'ui.constants.cmdPluginInstall', category: 'system' },
  { name: '/plugin uninstall', descriptionKey: 'ui.constants.cmdPluginUninstall', category: 'system' },
  { name: '/plugin marketplace list', descriptionKey: 'ui.constants.cmdMarketplaceList', category: 'system' },
];

// Time group types for session grouping
export type TimeGroup = 'today' | 'yesterday' | 'thisWeek' | 'thisMonth' | 'older';

// i18n keys for time group labels
export const TIME_GROUP_LABEL_KEYS: Record<TimeGroup, string> = {
  today: 'chat.today',
  yesterday: 'chat.yesterday',
  thisWeek: 'chat.thisWeek',
  thisMonth: 'chat.thisMonth',
  older: 'chat.older',
};
