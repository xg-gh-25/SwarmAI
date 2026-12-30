/** row: External Signals where it is one Bot among others: how many picks there are today, and on
 *  the overview the first of them. */
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import type { HomeLine } from '../../components/bots/botPlugin';
import type { T } from '../../components/layout/botsText';
import { overlayQuery } from '../../components/layout/overlayQueries';
import type { RosterRow } from '../../services/bots';

export const line = ({ fresh }: RosterRow, t: T): string => (fresh > 0 ? t('ui.Bots.short_picks', { count: fresh }) : '');

export function useHome(r: RosterRow): HomeLine {
  const { t } = useTranslation();
  const { data } = useQuery(overlayQuery.inboxTrends());
  return { text: r.fresh > 0 ? data?.points[0]?.title ?? '' : '', sub: line(r, t) };
}
