/** The publishing Bot as the Bots page takes it in (components/bots/botPlugin). Its page, its settings and
 *  its card load when they are opened: Bots opens as fast for everybody who has no such Bot. */
import { lazy } from 'react';
import { PUBLISH_PLATFORMS } from './social';
import type { BotPlugin } from '../../components/bots/botPlugin';
import { line, MARK, nameOf, useHome } from './row';

export const publishing: BotPlugin = {
  ids: PUBLISH_PLATFORMS,
  ...MARK,
  name: nameOf,
  line,
  Page: lazy(() => import('./PublishPage').then((m) => ({ default: m.PublishPage }))),
  Settings: lazy(() => import('./Settings').then((m) => ({ default: m.PublishSettings }))),
  AddCard: lazy(() => import('./SetUp').then((m) => ({ default: m.PublisherCards }))),
  useHome,
  storeNames: { 'Services/social': 'ui.Publish.store' },
};
