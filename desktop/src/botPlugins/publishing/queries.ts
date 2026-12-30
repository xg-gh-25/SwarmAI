/**
 * queries: a publishing Bot's page and one of its notes whole. Read anew at every opening: a
 * chat may have changed a note or the topics. Under 'bots', so an action there refreshes the
 * roster too.
 *
 * @exports pageQuery, noteQuery
 */
import { asks } from '../../components/layout/overlayQueries';
import { socialService } from './social';

export const pageQuery = (platform: string) => ({
  queryKey: ['overlay', 'bots', 'social', platform] as const,
  queryFn: asks(() => socialService.page(platform)),
  staleTime: 0,
});
export const noteQuery = (platform: string, id: string) => ({
  queryKey: ['overlay', 'bots', 'social-note', platform, id] as const,
  queryFn: asks(() => socialService.note(platform, id)),
  staleTime: 0,
});
