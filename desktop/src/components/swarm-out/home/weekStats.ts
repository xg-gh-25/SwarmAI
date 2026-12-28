/**
 * weekStats — the numbers of one stretch of time, as the "last 7 days" line and what it opens
 * to both say them: ../historyStats and ../costStats over the runs answer, put together once.
 *
 * Exports: useWeekStats, WeekStats, shortMoney
 */
import { useMemo } from 'react';
import type { SwarmOutRun, SwarmOutRuns } from '../../../services/swarmOut';
import { money } from '../CostSection';
import { costStats, costTotals, type CostView } from '../costStats';
import { bars, inRange, previousRange, rangeStart, summarize, unattendedShare, type Range, type Summary } from '../historyStats';

export interface WeekStats {
  days: Range;
  /** the runs of the range, the latest sent first */
  ranged: SwarmOutRun[];
  sum: Summary; prev: Summary | null;
  /** accepted with nobody stepping in, of the ended ones (0..1); null: none ended */
  share: number | null;
  chart: ReturnType<typeof bars>;
  /** when the range starts */
  from: number;
  cost: CostView; totals: ReturnType<typeof costTotals>;
}

export function useWeekStats(data: SwarmOutRuns | null, now: number, days: Range): WeekStats {
  return useMemo(() => {
    const all = data?.runs ?? [];
    const ranged = [...inRange(all, now, days)].sort((a, b) => Date.parse(b.sent_at) - Date.parse(a.sent_at));
    const sum = summarize(ranged);
    const from = rangeStart(all, now, days);
    const cost = costStats(ranged, data?.machines, from, now, 'all');
    return { days, ranged, sum, prev: days == null ? null : summarize(previousRange(all, now, days)), share: unattendedShare(sum),
      // every run: bars() keeps only the days of the range (and "all" starts at the first run)
      chart: bars(all, now, days), from, cost, totals: costTotals(cost) };
  }, [data, now, days]);
}

/** "$7.5k" past a thousand dollars, else as the cost table writes it. */
export const shortMoney = (v: number): string => (v >= 1000 ? `$${(v / 1000).toFixed(1)}k` : money(v));
