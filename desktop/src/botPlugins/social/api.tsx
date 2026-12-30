/**
 * api: what every part of the Social Bot's page shares: the page as it was read, one action at a
 * time, and for the parts that come from the publishing engine what they ask of one channel
 * (`OfChannel`: ../publishing/api `PublishContext`).
 *
 * @exports SocialContext, useSocial, VIEWS, OfChannel, useMake, type SocialApi, type View
 */
import { createContext, useContext, useMemo, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useBots } from '../../components/bots/kit';
import { PublishContext, type PublishApi, type Run } from '../publishing/api';
import type { SocialPage } from '../publishing/social';
import { noteLimits } from './model';
import { social, type Channel, type Make, type PostRow, type SocialBot } from './routes';
import { nameOf } from './words';

export interface SocialApi {
  bot: SocialBot;
  run: Run;
  /** what runs now, `ELSEWHERE` where the Bot does not run: nothing here can be changed then */
  busy: string | null;
  channel: (id: string) => Channel | undefined;
  /** a platform's name in the UI language */
  name: (id: string | undefined | null) => string;
  /** the page of one published post */
  openPost: (p: PostRow) => void;
  show: (view: View) => void;
}
export const VIEWS = ['today', 'topics', 'published'] as const;
export type View = typeof VIEWS[number];
export const SocialContext = createContext<SocialApi | null>(null);
export function useSocial(): SocialApi {
  const api = useContext(SocialContext);
  if (!api) throw new Error('a part of the Social Bot\'s page is rendered outside it');
  return api;
}

const NO_TOTALS = { days: 30, notes: 0, views: null, likes: null, collects: null, comments: null, follows: null };
/** The parts of the publishing engine in here are about this channel. */
export function OfChannel({ id, children }: { id: string; children: ReactNode }) {
  const { bot, run, busy, channel, openPost } = useSocial();
  const { i18n } = useTranslation();
  const c = channel(id);
  const api = useMemo<PublishApi>(() => {
    const posts = bot.posts.filter((p) => p.channel === id);
    const page: SocialPage = { set_up: bot.set_up, here: bot.here, platform: { id, limits: c ? noteLimits(c) : {} as never }, run: null, window: c?.window_state ?? null,
      settings: bot.settings && c?.settings ? { ...bot.settings, reader: c.settings.reader, voice: c.settings.voice, language: c.settings.language, account: c.settings.account } : null,
      notes: posts, topics: [], comments: [], findings: [], totals: NO_TOTALS };
    return { platform: id, name: nameOf(c, i18n.language), page, run, busy, openNote: (n) => { const p = posts.find((x) => x.id === n); if (p) openPost(p); } };
  }, [bot, c, id, run, busy, openPost, i18n.language]);
  return <PublishContext.Provider value={api}>{children}</PublishContext.Provider>;
}

/** "Write": what is said is what came of it; without the AI it waits and nothing has begun. */
export function useMake(): (what: Make) => Promise<boolean> {
  const { t } = useTranslation();
  const { run } = useSocial();
  const { notify } = useBots();
  return (what) => run('make', async () => {
    const made = await social.make(what);
    notify(t(made?.result === 'waiting' ? 'ui.Social.ended_waiting' : 'ui.Social.started'));
  });
}
