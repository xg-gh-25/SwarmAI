/**
 * api: what every part of the Social Bot's page shares: the page as it was read, one action at a
 * time, and what the parts about one channel ask of it (`OfChannel`).
 *
 * @exports SocialContext, useSocial, VIEWS, ELSEWHERE, OfChannel, useChannel, useMake, type SocialApi, type View
 */
import { createContext, useContext, useMemo, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useBots } from '../../components/bots/kit';
import type { Run } from './edit';
import { social, type Channel, type Make, type PostRow, type SocialBot, type SocialWindow } from './routes';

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
export const ELSEWHERE = 'elsewhere';
export const VIEWS = ['today', 'topics', 'published'] as const;
export type View = typeof VIEWS[number];
export const SocialContext = createContext<SocialApi | null>(null);
export function useSocial(): SocialApi {
  const api = useContext(SocialContext);
  if (!api) throw new Error('a part of the Social Bot\'s page is rendered outside it');
  return api;
}

export interface OneChannel { platform: string; /** in the UI language */ name: string; window: SocialWindow | null }
const ChannelContext = createContext<OneChannel | null>(null);
export function useChannel(): OneChannel {
  const one = useContext(ChannelContext);
  if (!one) throw new Error('a part about one platform is rendered outside it');
  return one;
}
/** What is in here is about this channel. */
export function OfChannel({ id, children }: { id: string; children: ReactNode }) {
  const { channel, name } = useSocial();
  const window = channel(id)?.window_state ?? null;
  const one = useMemo<OneChannel>(() => ({ platform: id, name: name(id), window }), [id, name, window]);
  return <ChannelContext.Provider value={one}>{children}</ChannelContext.Provider>;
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
