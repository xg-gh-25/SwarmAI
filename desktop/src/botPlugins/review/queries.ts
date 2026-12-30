/**
 * queries: the reviewed changes of a Bot and the review sources. Under 'bots', so a set-up or an action
 * there reads them again.
 *
 * @exports reviewsQuery, sourcesQuery
 */
import { OVERLAY_STALE_MS, asks } from '../../components/layout/overlayQueries';
import { reviewService } from './api';

/** A Bot's changes of the last 7 days, with their state as the Bot runtime keeps it fresh in the
 *  background (no review-source read when the page opens): read again when the Bot woke since (a wake
 *  reviews more). */
export const reviewsQuery = (id: string, lastWake?: string | null) => ({
  queryKey: ['overlay', 'bots', 'reviews', id, lastWake ?? null] as const,
  queryFn: asks(() => reviewService.reviews(id)),
  staleTime: OVERLAY_STALE_MS,
});
/** Read fresh on every open: a source's health changes with every poll. */
export const sourcesQuery = () => ({
  queryKey: ['overlay', 'bots', 'review-sources'] as const,
  queryFn: asks(() => reviewService.reviewSources()),
  staleTime: 0,
});
