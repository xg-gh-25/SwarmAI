/** The Inbox as the Bots page takes it in (components/bots/botPlugin): the person's work messages.
 *  Its page reads its own data, so it is there before the list of Bots is read. */
import { lazy } from 'react';
import { whereShown } from '../../components/bots/agenda';
import type { BotPlugin } from '../../components/bots/botPlugin';
import { inboxItems } from '../../components/bots/inboxItems';
import { inboxService } from '../../services/inbox';
import { DUE, REPLY } from './kinds';
import { Waiting } from './Waiting';

const ID = 'inbox';

export const inbox: BotPlugin = {
  ids: [ID],
  icon: 'inbox',
  hue: 0,
  name: (_id, t) => t('ui.navTable.inbox'),
  early: true,
  Page: lazy(() => import('../../components/bots/InboxPage').then((m) => ({ default: m.InboxPage }))),
  channels: { sends: true, byHand: true },
  items: { lanes: ['reply', 'aware'], read: inboxItems, where: whereShown },
  waits: [REPLY, DUE],
  waitsFirst: true,
  Waiting,
  // whether it answers by itself: the Inbox Bot only, not every Bot that reads the Inbox
  adds: { to: (bot) => bot.id === ID, Group: lazy(() => import('../../components/bots/AutoReplySettings').then((m) => ({ default: m.AutoReplySettings }))) },
  refresh: { of: (id) => id === ID, run: () => inboxService.refresh(), reads: 'inbox' },
};
