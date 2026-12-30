/** Where a Bot that cannot work now is put right: its own settings, or the app's when it is
 *  SwarmAI that cannot reach its model; nowhere for one that did not start. */
import { openSettings } from '../common/settingsEvents';
import { didNotStart, type T } from '../layout/botsText';
import type { BotRow } from './roster';

export function settingsOf(r: BotRow | undefined, own: () => void, t: T): { action?: string; onAction?: () => void } {
  if (didNotStart(r?.row)) return {};
  return r?.row?.status_code === 'no_model'
    ? { action: t('ui.Bots.modelSettings'), onAction: () => openSettings('ai-models') }
    : { action: t('ui.BotsOverlay.goSettings'), onAction: own };
}
