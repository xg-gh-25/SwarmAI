/** External Signals as the Bots page takes it in (components/bots/botPlugin). */
import { lazy } from 'react';
import type { BotPlugin } from '../../components/bots/botPlugin';
import { inboxService } from '../../services/inbox';
import { line, useHome } from './row';
import { trendsQuery } from './trends';

const ID = 'signals';

export const signals: BotPlugin = {
  ids: [ID],
  icon: 'newspaper',
  hue: 3,
  name: (_id, t) => t('ui.Bots.name_signals'),
  line,
  Page: lazy(() => import('./SignalsPage').then((m) => ({ default: m.SignalsPage }))),
  channels: { Instead: lazy(() => import('./FeedSettings').then((m) => ({ default: m.FeedSettings }))) },
  sources: { feed: { icon: 'rss_feed', color: '--color-channel-feed', hue: 3 } },
  ahead: () => [trendsQuery()],
  useHome,
  refresh: { of: (id) => id === ID, run: () => inboxService.refresh(), reads: 'messages' },
};
