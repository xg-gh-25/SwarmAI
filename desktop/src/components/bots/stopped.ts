/** Where a Bot that cannot work now is put right: its own settings, or the app's when it is
 *  SwarmAI that cannot reach its model. */
import { openSettings } from '../common/settingsEvents';
import type { T } from '../layout/botsText';
import type { BotRow } from './roster';

export function settingsOf(r: BotRow | undefined, own: () => void, t: T): { action: string; onAction: () => void } {
  return r?.row?.status_code === 'no_model'
    ? { action: t('ui.Bots.modelSettings'), onAction: () => openSettings('ai-models') }
    : { action: t('ui.BotsOverlay.goSettings'), onAction: own };
}
