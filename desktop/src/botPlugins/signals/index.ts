/** External Signals as the Bots page takes it in (components/bots/botPlugin). */
import { lazy } from 'react';
import type { BotPlugin } from '../../components/bots/botPlugin';
import { inboxService } from '../../services/inbox';
import { line, useHome } from './row';

const ID = 'signals';

export const signals: BotPlugin = {
  ids: [ID],
  icon: 'newspaper',
  hue: 3,
  name: (_id, t) => t('ui.Bots.name_signals'),
  line,
  Page: lazy(() => import('./SignalsPage').then((m) => ({ default: m.SignalsPage }))),
  channels: { Instead: lazy(() => import('./FeedSettings').then((m) => ({ default: m.FeedSettings }))) },
  useHome,
  refresh: { of: (id) => id === ID, run: () => inboxService.refresh(), reads: 'inbox' },
};
