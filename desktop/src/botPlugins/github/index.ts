/** GitHub Community as the Bots page takes it in (components/bots/botPlugin). */
import { lazy } from 'react';
import type { BotPlugin } from '../../components/bots/botPlugin';
import { overlayQuery } from '../../components/layout/overlayQueries';
import { inboxService } from '../../services/inbox';
import { useHome, WAITS } from './row';
import { where } from './where';

const ID = 'github';

export const github: BotPlugin = {
  ids: [ID],
  icon: 'forum',
  hue: 2,
  name: (_id, t) => t('ui.Bots.name_github'),
  Page: lazy(() => import('./GithubPage').then((m) => ({ default: m.GithubPage }))),
  channels: { sends: true },
  sources: { github: { icon: 'commit', color: '--color-channel-github', hue: 5 } },
  items: { lanes: ['proposed', 'reply', 'aware'], read: (lane) => overlayQuery.inboxItems(lane, ID), where },
  waits: WAITS,
  useHome,
  refresh: { of: (id) => id === ID, run: () => inboxService.refresh(), reads: 'messages' },
};
