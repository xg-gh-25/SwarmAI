/**
 * What the two frames of a run share (the pop-up ../RunOverlay, the page ./RunPage): walking to
 * the previous and the next run (J / K), reading it again, and where to go once a command
 * settled it. What the run's part has open (words, an answer half given) comes from ./RunBody.
 *
 * After accepting or discarding it moves to the next run, or closes (from the history: closes).
 * A run merged from here stays in view, and leaves the order once the person moves on; so does a
 * settled one that something beside it keeps in view.
 *
 * @exports useRunFrame, RunFrame
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService } from '../../../services/swarmOut';
import { resultErrorLabel } from '../live';
import { inScope } from '../RunActions';
import { typingIn } from '../runReview';
import type { RunWalk } from './openRunPage';

export interface RunFrame {
  /** a box is open or an answer half given */
  keeps: boolean;
  setKeeps: (keeps: boolean) => void;
  /** one step back inside the run's part; false: nothing to step back from */
  stepBack: React.RefObject<() => boolean>;
  /** changes when the result is to be read again */
  fetchKey: number;
  refetch: () => void;
  refreshing: boolean;
  refreshError: string | null;
  refresh: () => Promise<void>;
  /** its place in the order, -1 when it is not in it */
  pos: number;
  step: (d: number) => void;
  /** there is a run that way */
  can: (d: number) => boolean;
  /** a command went through; ``closed``: the run is settled now */
  onDone: (closed: boolean) => void;
  onMerged: (all: boolean) => void;
}

export function useRunFrame({ id, order, walk, onSelect, onSettled, onClose, onReload, scope, own = false, task }: {
  /** the queue it was opened from: where to go once it is settled, and what is walked when no
   *  *task* is given */
  id: string; order: string[]; walk: RunWalk;
  /** the runs of its task: previous and next walk these, from its first to its last */
  task?: string[] | null;
  /** false: it stayed where it is */
  onSelect: (id: string) => boolean | void;
  onSettled?: (id: string) => void;
  onClose: () => void; onReload: () => void;
  /** the frame's own element */
  scope: React.RefObject<HTMLElement | null>;
  /** only a key pressed inside it is the run's: the page stands beside a chat */
  own?: boolean;
}): RunFrame {
  const { t } = useTranslation();
  const [keeps, setKeeps] = useState(false);
  const keepsRef = useRef(keeps);
  keepsRef.current = keeps;
  const stepBack = useRef<() => boolean>(() => false);
  const [fetchKey, setFetchKey] = useState(0);
  const refetch = useCallback(() => setFetchKey((k) => k + 1), []);

  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const idNow = useRef(id);
  idNow.current = id;
  const refresh = useCallback(async () => {
    // an answer that comes once another run is shown is not that run's
    const here = () => idNow.current === id;
    setRefreshing(true); setRefreshError(null);
    try {
      const got = await swarmOutService.refresh(id);
      if (got?.result_error && here()) setRefreshError(resultErrorLabel(got.result_error));
      onReload(); refetch();
    } catch {
      if (here()) setRefreshError(t('swarmOut.detail.failed'));
    } finally { setRefreshing(false); }
  }, [id, onReload, refetch, t]);
  useEffect(() => { setRefreshError(null); }, [id]);

  const pos = order.indexOf(id);
  const merged = useRef(new Set<string>());
  const beside = useCallback((d: number): string | undefined => {
    if (task) return task.includes(id) ? task[task.indexOf(id) + d] : undefined;
    const next = pos < 0 ? undefined : order[(pos + d + order.length) % order.length];
    return next === id ? undefined : next;
  }, [id, order, pos, task]);
  const step = useCallback((d: number) => {
    const next = beside(d);
    if (!next || onSelect(next) === false) return;
    if (walk !== 'records' && merged.current.has(id)) onSettled?.(id);
  }, [beside, id, onSelect, onSettled, walk]);
  const onDone = useCallback((closed: boolean) => {
    onReload();
    if (!closed) { refetch(); return; }
    // the history's records are not a queue of work: settling one ends the look at it
    if (walk === 'records') { onSettled?.(id); onClose(); return; }
    const rest = order.filter((x) => x !== id);
    const next = rest[pos >= 0 ? Math.min(pos, rest.length - 1) : 0];
    if (next && onSelect(next) === false) { merged.current.add(id); return; }
    onSettled?.(id);
    if (!next) onClose();
  }, [id, onClose, onReload, onSelect, onSettled, order, pos, refetch, walk]);
  const onMerged = useCallback((all: boolean) => { if (all) merged.current.add(id); onReload(); refetch(); }, [id, onReload, refetch]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (keepsRef.current || typingIn(e.target) || !inScope(scope, e.target, own) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === 'j' || e.key === 'J') { e.preventDefault(); step(1); }
      if (e.key === 'k' || e.key === 'K') { e.preventDefault(); step(-1); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [step, scope, own]);

  return { keeps, setKeeps, stepBack, fetchKey, refetch, refreshing, refreshError, refresh, pos, step, can: (d) => !!beside(d), onDone, onMerged };
}
