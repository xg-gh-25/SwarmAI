/**
 * queries: the Social Bot's page and one of its channels. Under 'bots', so that an action there
 * reads the roster again too, and with the Bot's id in them, so that what was put away is waited for
 * (components/bots/kit `putAway`). Read anew at every opening: a chat may have changed a post or the topics.
 *
 * @exports BOT, botQuery, channelQuery, noteQuery
 */
import { asks } from '../../components/layout/overlayQueries';
import { social } from './routes';

export const BOT = 'social';
export const botQuery = () => ({
  queryKey: ['overlay', 'bots', BOT, 'page'] as const,
  queryFn: asks(() => social.page()),
  staleTime: 0,
});
export const channelQuery = (id: string) => ({
  queryKey: ['overlay', 'bots', BOT, 'channel', id] as const,
  queryFn: asks(() => social.channel(id)),
  staleTime: 0,
});
export const noteQuery = (channel: string, id: string) => ({
  queryKey: ['overlay', 'bots', BOT, 'post', channel, id] as const,
  queryFn: asks(() => social.note(channel, id)),
  staleTime: 0,
});
