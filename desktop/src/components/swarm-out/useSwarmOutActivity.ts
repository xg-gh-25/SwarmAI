/**
 * useSwarmOutActivity — what Swarm Out says at the nav's key: how many runs are at work now
 * and how many things wait on the person. It is home/homeModel's own counting over the same
 * three reads the Runs view has (the shared runs poll, this machine's pipeline runs, whether
 * Swarm Out's own conversation asks), so the nav, the page's first line and its lists say one
 * number. ``known``: everything counted was read and the last read of each answered; otherwise
 * the numbers are what is known so far, never "nothing".
 *
 * Exports: useSwarmOutActivity, useHomeReads, SwarmOutActivity
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSwarmOutAsks } from '../../stores/mainPlaceStore';
import { NAV_BADGE_POLL_MS, overlayQuery } from '../layout/overlayQueries';
import type { PipelineRow } from '../layout/pipelineRows';
import type { SwarmOutRuns } from '../../services/swarmOut';
import { homeOf, localRows } from './home/homeModel';
import { reloadRuns, useSharedRuns } from './runsPoll';

export interface SwarmOutActivity { running: number; waiting: number; known: boolean }

export interface HomeReads {
  data: SwarmOutRuns | null; runsFailed: boolean;
  rows: PipelineRow[] | null; rowsError: unknown;
  itsChat: boolean;
  /** the last read of one of them failed: what is held of it may be past */
  stale: boolean;
  reload: () => void;
}

/** The three reads both have. A failed read keeps the last answer and says so (``stale``): an
 *  unreachable backend is not "nothing running". */
export function useHomeReads(): HomeReads {
  const { data, failed } = useSharedRuns(true);
  const q = useQuery({ ...overlayQuery.pipelineAnalytics(), refetchInterval: NAV_BADGE_POLL_MS, retry: false });
  const rows = useMemo(() => localRows(q.data), [q.data]);
  const itsChat = useSwarmOutAsks();
  // the query forgets its error while it asks again: the last failure stands until an answer
  const [refused, setRefused] = useState<unknown>(null);
  useEffect(() => { if (q.isError) setRefused(q.error); else if (q.isSuccess) setRefused(null); }, [q.isError, q.isSuccess, q.error]);
  const rowsError = q.isError ? q.error : q.isSuccess ? null : refused;
  const { refetch } = q;
  const reload = useCallback(() => { reloadRuns(); void refetch(); }, [refetch]);
  return { data, runsFailed: failed, rows, rowsError, itsChat, stale: failed || !!rowsError, reload };
}

export function useSwarmOutActivity(): SwarmOutActivity {
  const { data, rows, itsChat, stale } = useHomeReads();
  return useMemo(() => {
    const { counts, known } = homeOf({ data, plans: null, rows, itsChat, now: Date.now() });
    return { running: counts.running, waiting: counts.waiting, known: known && !stale };
  }, [data, rows, itsChat, stale]);
}
