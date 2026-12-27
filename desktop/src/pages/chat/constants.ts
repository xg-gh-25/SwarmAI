/**
 * Chat page constants and message factory utilities.
 *
 * - ``SYSTEM_COMMANDS``               — Built-in slash command definitions
 * - ``createWelcomeMessage``          — Factory for the default welcome assistant message
 */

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
];
