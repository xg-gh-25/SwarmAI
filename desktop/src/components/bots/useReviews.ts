/** useReviews — a review Bot's changes of the last 7 days, for its page and the overview. */
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { overlayQuery } from '../layout/overlayQueries';

/** How often the page reads again: while the Bot runtime reads the review site, and otherwise. */
const REFRESH_POLL_MS = 1500;
const LOOK_MS = 60_000;

export function useReviews(botId: string, lastWake: string | null | undefined) {
  // read again after each wake, under another key: what was there stays until it is
  return useQuery({ ...overlayQuery.botReviews(botId, lastWake), placeholderData: keepPreviousData, refetchInterval: (x) => (x.state.data?.refreshing ? REFRESH_POLL_MS : LOOK_MS) });
}
