/** The Social Bot as the Bots page takes it in (components/bots/botPlugin): one topic, a post for each
 *  platform in its own words (docs/design/2026-12-31-social-bot.md). It is in no list yet: the
 *  publishing Bot runs until the last step switches them. */
import { lazy } from 'react';
import type { BotPlugin } from '../../components/bots/botPlugin';
import { BOT } from './queries';
import { line, MARK, useHome } from './row';

export const social: BotPlugin = {
  ids: [BOT],
  ...MARK,
  name: (_id, t) => t('ui.Social.name'),
  line,
  Page: lazy(() => import('./SocialPage').then((m) => ({ default: m.SocialPage }))),
  Settings: lazy(() => import('./Settings').then((m) => ({ default: m.SocialSettings }))),
  AddCard: lazy(() => import('./SetUp').then((m) => ({ default: m.SocialCard }))),
  useHome,
  storeNames: { 'Services/social': 'ui.Social.name' },
};
